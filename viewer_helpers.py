"""Small pure helpers and constants shared by the viewer modules (grid sizes, turntable maths, backgrounds, shader names)."""

from __future__ import annotations

import math
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage


try:                                          # 2D overlay props for the split-compare divider
    from vtkmodules.vtkRenderingCore import vtkActor2D, vtkPolyDataMapper2D
except Exception:  # pragma: no cover
    vtkActor2D = vtkPolyDataMapper2D = None
try:                                          # 3D text for measurement labels
    from vtkmodules.vtkRenderingCore import vtkBillboardTextActor3D
except Exception:  # pragma: no cover
    vtkBillboardTextActor3D = None


# ---------------------------------------------------------------------------
# Scene helpers: ground grid, camera, display and screenshot options
# ---------------------------------------------------------------------------
def nice_step(x: float) -> float:
    """Round a length up to 1, 2, 5 or 10 times a power of ten."""
    x = max(float(x), 1e-12)
    p = 10.0 ** math.floor(math.log10(x))
    for m in (1, 2, 5, 10):
        if m * p >= x * 0.999:
            return m * p
    return 10 * p


# How far below the ground level the shadow blob, the grid and the floor sit, as fractions of the model's largest extent. They
# only need to differ enough not to flicker against each other; large steps made a big scene's floor hang well under its objects.
BLOB_DROP, GRID_DROP, FLOOR_DROP = 0.0002, 0.0004, 0.0006
PT_FLOOR_DROP = 0.0001                  # the path tracer has no grid or blob to clear, so its floor sits almost on the ground


def ground_level(mins, big: float) -> float:
    """The height the ground sits at: the lowest point of the model, except in a big collection of parts (a pack of vehicles,
    a kitbash) where a few parts dip a little below where the rest stand. Those few are ignored when most of the parts agree on one
    level and the dip is small next to the size of the whole scene, so the objects rest on the ground and are not left hovering."""
    m = np.sort(np.asarray(mins, float).ravel())
    if m.size == 0:
        return 0.0
    low = float(m[0])
    if m.size < 10 or big <= 0:
        return low
    med = float(np.median(m))
    tol = 0.002 * big
    dips = m < med - tol
    near = np.abs(m - med) <= tol
    if near.sum() >= 0.5 * m.size and 0 < dips.sum() <= 0.1 * m.size and (med - low) <= 0.01 * big:
        return float(m[~dips][0])
    return low


def ground_grid_geometry(lo, hi, up: str, ground=None):
    """Grid plane under the model. Returns (origin, point1, point2, cells_per_side, cell_size).
    Lines are aligned to whole multiples of the cell size, so they line up with the world axes.
    point1 / point2 are ordered so the plane's normal points up."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    h0, h1, vax = (0, 1, 2) if up == "Z" else (0, 2, 1)
    ext = np.maximum(hi - lo, 1e-9)
    foot = 2.2 * max(ext[h0], ext[h1])
    cell = nice_step(foot / 12.0)
    half_cells = min(max(int(math.ceil(foot / 2.0 / cell)), 2), 40)
    half = half_cells * cell
    c0 = round(((lo[h0] + hi[h0]) / 2.0) / cell) * cell
    c1 = round(((lo[h1] + hi[h1]) / 2.0) / cell) * cell
    level = (lo[vax] if ground is None else ground) - GRID_DROP * float(ext.max())      # a hair below the shadow blob
    o0, o1, s = c0 - half, c1 - half, 2.0 * half
    if up == "Z":
        o, p1, p2 = (o0, o1, level), (o0 + s, o1, level), (o0, o1 + s, level)
    else:
        o, p1, p2 = (o0, level, o1), (o0, level, o1 + s), (o0 + s, level, o1)
    return o, p1, p2, 2 * half_cells, cell


def fov_distance(dist: float, old_deg: float, new_deg: float) -> float:
    """Camera distance that keeps the subject the same size when the field of view changes."""
    return dist * math.tan(math.radians(old_deg / 2.0)) / math.tan(math.radians(new_deg / 2.0))


def turntable_rel(rel, up, view_up, theta: float, d_el: float, limit_deg: float = 88.0):
    """Turntable orbit: new camera offset (camera position minus focal point).
    Turn by `theta` about the world up axis, then tilt by `d_el`, never past +/- limit_deg from the
    horizon. The horizon never rolls and the camera can't flip over the poles."""
    rel, up = np.asarray(rel, float), np.asarray(up, float)
    r = float(np.linalg.norm(rel))
    if r < 1e-12:
        return rel
    c, s = math.cos(theta), math.sin(theta)
    rel = rel * c + np.cross(up, rel) * s + up * float(np.dot(up, rel)) * (1.0 - c)   # azimuth about up
    height = float(np.dot(rel, up))
    horiz = rel - height * up
    hn = float(np.linalg.norm(horiz))
    if hn < 1e-9 * r:                                   # looking straight along the up axis
        vu = np.asarray(view_up, float)
        horiz = vu - float(np.dot(vu, up)) * up
        hn = float(np.linalg.norm(horiz))
        if hn < 1e-9:
            horiz = np.cross(up, [1.0, 0.0, 0.0] if abs(up[0]) < 0.9 else [0.0, 1.0, 0.0])
            hn = float(np.linalg.norm(horiz))
    el = math.atan2(height, hn) + d_el
    lim = math.radians(limit_deg)
    el = max(-lim, min(lim, el))
    return r * (math.cos(el) * (horiz / hn) + math.sin(el) * up)


def matte_rgba(on_black: np.ndarray, on_white: np.ndarray) -> np.ndarray:
    """Recover colour + transparency from the same render on a black and on a white backdrop.
    A pixel is alpha*colour + (1-alpha)*backdrop, so the two renders differ by (1-alpha)*255."""
    a, b = on_black.astype(np.float32), on_white.astype(np.float32)
    alpha = np.clip(1.0 - (b - a).mean(axis=2) / 255.0, 0.0, 1.0)
    color = np.where(alpha[..., None] > 1e-3, a / np.maximum(alpha[..., None], 1e-3), 0.0)
    return np.dstack([np.clip(color, 0, 255), alpha * 255.0]).astype(np.uint8)


# ---------------------------------------------------------------------------
# Material viewing: channel views (albedo / normals), texture list, parts list
# ---------------------------------------------------------------------------
# Fragment-shader bodies for the 'Light::Impl' slot. Literals only, no uniforms.
VIEW_SHADERS = {
    "emissive": """
  fragOutput0 = vec4(0.0, 0.0, 0.0, opacity);
""",                  # the map itself is drawn after the texture step (cutout_attach)
    "albedo": """
  fragOutput0 = vec4(clamp(diffuseColor, 0.0, 1.0), opacity);
""",
    "lines_see": """
  discard;
""",                  # Outline only (see-through): the surface draws nothing, only the sharp-edge lines remain
    "lines_fill": """
  fragOutput0 = vec4(@FILL@, opacity);
""",                  # Outline only (hidden lines): a flat fill in the background colour hides the lines behind the model
    "normals": """
  vec3 nvCol = normalize(normalVCVSOutput) * 0.5 + 0.5;
  if (!gl_FrontFacing) nvCol = mix(nvCol, vec3(0.95, 0.10, 0.10), 0.65);
  fragOutput0 = vec4(nvCol, opacity);
""",
}


# (name, bottom colour, top colour); equal colours = flat background
BACKGROUNDS = [
    ("Dark gradient", (0.07, 0.08, 0.10), (0.17, 0.19, 0.23)),
    ("Mid grey", (0.30, 0.31, 0.33), (0.45, 0.46, 0.49)),
    ("Light grey", (0.74, 0.76, 0.80), (0.92, 0.93, 0.95)),
    ("White", (1.0, 1.0, 1.0), (1.0, 1.0, 1.0)),
    ("Black", (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
]


CUSTOM_BG = len(BACKGROUNDS)


ORBIT_SPEEDS = [("Slow", 12.0), ("Medium", 30.0), ("Fast", 60.0)]   # degrees per second
BLOOM_STRENGTHS = [("Soft", 0.8), ("Normal", 1.5), ("Strong", 2.5)]            # how bright the halo is
AA_MSAA_LEVELS = [("Off", 0), ("2×", 2), ("4×", 4), ("8×", 8)]         # MSAA samples; applies at the next start
BLOOM_SIZES = [("Small", 0.02), ("Medium", 0.04), ("Large", 0.07)]            # halo radius as a share of the picture height
EMISSIVE_STRENGTHS = [("Half", 0.5), ("Normal", 1.0), ("Double", 2.0), ("Four times", 4.0)]   # glow added to the lit look


def _setting_float(settings, key: str, default: float) -> float:
    try:
        return float(settings.value(key, default))
    except (TypeError, ValueError):
        return default


VIEW_LABELS = [("front", "Front\t1"), ("back", "Back\t2"), ("right", "Right\t3"),
               ("left", "Left\t4"), ("top", "Top\t5"), ("bottom", "Bottom\t6"),
               ("iso", "Isometric\t7")]


SEE_THROUGH_BELOW = 0.5                       # control maps leave out parts whose opacity is below this


def _tex_has_alpha(a) -> bool:
    """True when the actor's base texture carries an alpha channel (the viewer shows it as actortexture)."""
    try:
        tex = a.GetTexture()
        img = tex.GetInput() if tex is not None else None
        sc = img.GetPointData().GetScalars() if img is not None else None
        return sc is not None and sc.GetNumberOfComponents() in (2, 4)
    except Exception:
        return False


def _fit_long_side(arr, target: int):
    """Resample an RGB uint8 array so its long side is `target` px (0 = leave it). Smooth, aspect kept."""
    if not target:
        return arr
    h, w, _ = arr.shape
    if max(h, w) == target:
        return arr
    img = QImage(np.ascontiguousarray(arr).data, w, h, 3 * w, QImage.Format_RGB888)
    img = img.scaled(target if w >= h else max(1, round(w * target / h)),
                     target if h > w else max(1, round(h * target / w)),
                     Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888)
    ow, oh = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), np.uint8).reshape(oh, img.bytesPerLine())[:, :3 * ow]
    return buf.reshape(oh, ow, 3).copy()          # copy: buf views the QImage's memory, freed on return
