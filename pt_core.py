"""Path-traced view, the parts that need neither Qt, VTK nor a GPU (so they can be tested anywhere).

A PtMesh is one model part as plain arrays in world space. `write_obj` hands it to the renderer, `camera_params` turns the
viewer's camera into the renderer's, and `ProgressiveImage` adds up the noisy passes of a still camera into one clean image."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import os
import numpy as np

MAX_SPP = 512                      # a still camera stops refining here
MOVING_SECONDS = 0.30              # after the last camera change the view counts as moving for this long
MAX_SHOT_SIDE = 4096               # the longest side of a screenshot
SHOT_SPP = 256                     # samples per pixel in a screenshot
SHOT_SPP_GLASS = 512               # ... of a scene with glass, whose shadows converge slowly
SHOT_BATCH = 32                    # samples per pass while it renders (the window stays alive between passes)
MAX_SIDE = 1600                    # the longest side of the rendered image, in pixels
# Viewport quality levels (the turntable offers the same sample counts): samples when the camera is still, the size of that
# picture relative to the view, samples and size while the camera moves, and the most samples in one pass (a long pass freezes the window).
PT_QUALITY = {
    "draft": {"label": "Draft", "spp": 64, "scale": 0.5, "move_spp": 1, "move_scale": 0.35, "batch": 8, "depth": 8},
    "good": {"label": "Good", "spp": 128, "scale": 0.75, "move_spp": 2, "move_scale": 0.5, "batch": 16},
    "high": {"label": "High", "spp": 256, "scale": 1.0, "move_spp": 2, "move_scale": 0.5, "batch": 32},
    "best": {"label": "Best", "spp": 512, "scale": 1.0, "move_spp": 2, "move_scale": 0.5, "batch": 32},
}
LIVE_DEPTH_MAX = 12               # light bounces of the full-quality path tracer; a quality's "depth" lowers it for the live view only


def live_depth(q: dict):
    """The bounce limit the live view passes to render() for a quality (None = the full 12). Screenshots and turntables always use all."""
    d = q.get("depth")
    return int(d) if d and int(d) < LIVE_DEPTH_MAX else None


PT_QUALITY_DEFAULT = "best"        # what the viewport did before there was a choice


_T0 = [None]


def tlog(what: str, t0: float | None = None) -> float:
    """With GLEEK_PT_TIMING=1 in the environment, print how long a step of the path tracer took (to stderr). Returns the time."""
    import os, sys, time
    now = time.perf_counter()
    if os.environ.get("GLEEK_PT_TIMING"):
        print(f"[pt-timing] {what}" + ("" if t0 is None else f": {now - t0:.2f} s"), file=sys.stderr, flush=True)
    return now


@dataclass
class PtMesh:
    """One part: geometry in the part's own coordinates plus the 4x4 matrix that places it, and its material as arrays."""
    name: str
    verts: np.ndarray                          # N x 3 float32
    faces: np.ndarray                          # M x 3 int
    normals: np.ndarray | None = None          # N x 3 or None
    uv: np.ndarray | None = None               # N x 2 (glTF convention, v down) or None
    matrix: np.ndarray = field(default_factory=lambda: np.eye(4))
    base_rgb: tuple = (0.8, 0.8, 0.8)
    base_tex: np.ndarray | None = None         # H x W x 3 uint8
    rough: float = 0.5
    metal: float = 0.0
    orm_tex: np.ndarray | None = None          # H x W x 3 uint8: R occlusion, G roughness, B metal (glTF)
    normal_tex: np.ndarray | None = None
    emissive_tex: np.ndarray | None = None
    emissive_rgb: tuple | None = None          # a flat glow colour (no map)
    emissive_k: float = 1.0
    opacity: float = 1.0
    alpha_tex: np.ndarray | None = None        # H x W uint8: the colour map's alpha (cut-outs such as leaves), picture order
    glass: bool = False                        # see-through like glass: reflects, and light passes through it
    glass_closed: bool = False                 # a closed shell (a bottle) rather than a single sheet (a window pane)
    two_sided: bool = False                    # a plain diffuse sheet seen from either side (the ground)
    specular: float = 1.0                      # glTF KHR_materials_specular strength: scales the plain-surface highlight (1 = the default)
    uv_wrap: dict | None = None                # per-map edge handling {'base',...} -> 'clamp' | 'mirror' (glTF sampler wrapS/T; repeat when absent)
    uv_xf: dict | None = None                  # per-map 3x3 texture-coordinate transforms {'base','normal','mr','emissive'} (glTF KHR_texture_transform)
    coat: float = 0.0                          # clear-coat strength (a lacquer layer; 0 = none)
    coat_rough: float = 0.1                    # how soft the clear coat's highlight is
    vcol: np.ndarray | None = None             # N x 3 uint8: per-vertex colours (display values) used as the base colour when there is no map
    orm_k: tuple | None = None                 # (metallic factor, roughness factor) that multiply the metal/roughness map per pixel (glTF); None = 1, 1


def srgb_encode(lin: np.ndarray) -> np.ndarray:
    """Linear 0..1 float image -> display-ready uint8 (sRGB curve, clipped)."""
    x = np.clip(np.asarray(lin, np.float32), 0.0, 1.0)
    y = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055)
    return np.clip(y * 255.0 + 0.5, 0, 255).astype(np.uint8)


def render_size(w: int, h: int, scale: float = 1.0, cap: int = MAX_SIDE) -> tuple:
    """The pixel size to render for a widget of w x h: scaled, capped to `cap` on the long side, never below 16, even."""
    w, h = max(int(w), 1), max(int(h), 1)
    k = min(1.0, cap / max(w, h)) * float(scale)
    rw, rh = max(16, int(round(w * k / 2)) * 2), max(16, int(round(h * k / 2)) * 2)
    return rw, rh


def camera_params(pos, focal, up, fov_y_deg: float, w: int, h: int) -> dict:
    """Everything the renderer needs of the viewer's camera; fov is the vertical angle (as in VTK)."""
    return {"origin": [float(x) for x in pos], "target": [float(x) for x in focal], "up": [float(x) for x in up],
            "fov_y": float(fov_y_deg), "w": int(w), "h": int(h)}


def camera_key(pos, focal, up, fov_y, parallel: bool, w: int, h: int) -> tuple:
    """A value that changes whenever the picture would change (rounded so float noise does not restart the refinement)."""
    r = lambda v: tuple(round(float(x), 6) for x in v)
    return (r(pos), r(focal), r(up), round(float(fov_y), 4), bool(parallel), int(w), int(h))


def write_obj(path: str, mesh: PtMesh):
    """A Wavefront OBJ the renderer can read: positions, normals and texture coordinates, one of each per vertex."""
    v, f = np.asarray(mesh.verts, np.float64), np.asarray(mesh.faces, np.int64) + 1
    uv = None if mesh.uv is None else np.asarray(mesh.uv, np.float64)
    nr = None if mesh.normals is None else np.asarray(mesh.normals, np.float64)
    with open(path, "w", encoding="ascii") as fh:
        np.savetxt(fh, v, fmt="v %.7g %.7g %.7g")
        if uv is not None:
            np.savetxt(fh, uv, fmt="vt %.7g %.7g")
        if nr is not None:
            np.savetxt(fh, nr, fmt="vn %.7g %.7g %.7g")
        if uv is not None and nr is not None:
            np.savetxt(fh, np.stack([f, f, f], 2).reshape(len(f), 9), fmt="f %d/%d/%d %d/%d/%d %d/%d/%d")
        elif uv is not None:
            np.savetxt(fh, np.stack([f, f], 2).reshape(len(f), 6), fmt="f %d/%d %d/%d %d/%d")
        elif nr is not None:
            np.savetxt(fh, np.stack([f, f], 2).reshape(len(f), 6), fmt="f %d//%d %d//%d %d//%d")
        else:
            np.savetxt(fh, f, fmt="f %d %d %d")


def write_ply(path: str, mesh: PtMesh):
    """A binary PLY the renderer can read, for a part with per-vertex colours (an OBJ cannot carry them): positions, normals
    when there are any, and the colours as linear floats (the renderer takes them as they are)."""
    n = len(mesh.verts)
    fields = [("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
    if mesh.normals is not None:
        fields += [("nx", "<f4"), ("ny", "<f4"), ("nz", "<f4")]
    fields += [("r", "<f4"), ("g", "<f4"), ("b", "<f4")]
    vtx = np.zeros(n, dtype=fields)
    v = np.asarray(mesh.verts, np.float32)
    vtx["x"], vtx["y"], vtx["z"] = v[:, 0], v[:, 1], v[:, 2]
    if mesh.normals is not None:
        nr = np.asarray(mesh.normals, np.float32)
        vtx["nx"], vtx["ny"], vtx["nz"] = nr[:, 0], nr[:, 1], nr[:, 2]
    lin = srgb_decode(np.asarray(mesh.vcol, np.float32)[:, :3] / 255.0)
    vtx["r"], vtx["g"], vtx["b"] = lin[:, 0], lin[:, 1], lin[:, 2]
    f = np.asarray(mesh.faces, np.int32)
    fac = np.zeros(len(f), dtype=[("n", "u1"), ("i", "<i4", (3,))])
    fac["n"], fac["i"] = 3, f
    head = ["ply", "format binary_little_endian 1.0", f"element vertex {n}"]
    head += [f"property float {name}" for name, _ in fields]
    head += [f"element face {len(f)}", "property list uchar int vertex_indices", "end_header"]
    with open(path, "wb") as fh:
        fh.write(("\n".join(head) + "\n").encode("ascii"))
        fh.write(vtx.tobytes())
        fh.write(fac.tobytes())


class Stopped(Exception):
    """Raised inside a picture that is being rendered when the caller asked it to stop (the Cancel button of an export)."""


def render_samples(render, prog, total: int, batch: int = SHOT_BATCH, seed: int = 1000, between=None, should_stop=None) -> None:
    """Add passes of `batch` samples to `prog` until it holds `total`. render(n, seed) draws one pass. `between(samples_so_far)` runs after
    each pass (the window is kept alive there) and `should_stop()` is asked before each pass and once more after the last, so a
    cancelled picture stops within one pass and is not cleaned up or denoised afterwards. Raises Stopped."""
    while prog.spp < total:
        if should_stop is not None and should_stop():
            raise Stopped()
        n = min(int(batch), int(total) - prog.spp)
        prog.add(despeckle(render(n, int(seed) + prog.spp)), n)
        if between is not None:
            between(prog.spp)
    if should_stop is not None and should_stop():
        raise Stopped()


class ProgressiveImage:
    """Adds up the passes of a still camera: mean of everything rendered so far, and how many samples that is."""

    def __init__(self, max_spp: int = MAX_SPP, max_batch: int = 32):
        self.max_spp = int(max_spp)
        self.max_batch = int(max_batch)
        self.reset()

    def reset(self):
        self.sum = None
        self.spp = 0

    def add(self, img: np.ndarray, spp: int):
        img = np.asarray(img, np.float32)
        if self.sum is None or self.sum.shape != img.shape:
            self.sum, self.spp = np.zeros_like(img), 0
        self.sum += img * spp
        self.spp += int(spp)

    def mean(self):
        return None if self.sum is None or not self.spp else self.sum / float(self.spp)

    def done(self) -> bool:
        return self.spp >= self.max_spp

    def next_batch(self) -> int:
        """Samples for the next pass: small first (quick first picture), larger later (less overhead)."""
        return min(4 if self.spp < 16 else 16 if self.spp < 64 else 32, self.max_batch, max(1, self.max_spp - self.spp))


# ----- colour: the app works in display values (what you see), the path tracer in linear light
def srgb_decode(x):
    """Display value(s) 0..1 -> linear light. Inputs above 1 keep going up (the curve is extended)."""
    x = np.maximum(np.asarray(x, np.float32), 0.0)
    return np.where(x <= 0.04045, x / 12.92, np.power((x + 0.055) / 1.055, 2.4)).astype(np.float32)


def tint_texture(arr, rgb):
    """A colour picture multiplied by the part's colour, as the shaded view does (a glTF base colour factor tints its map: a
    glass pane of factor 0.013 over a white soot map is nearly black, a flame of (1, .24, 0) over white is orange). The
    product is taken in linear light, like the plain colour case. White (or no colour) returns the picture unchanged."""
    if arr is None or rgb is None or os.environ.get("GLEEK_PT_NO_TINT"):      # a test switch: does a look come from the tint?
        return arr
    c = np.asarray(rgb, np.float32)[:3]
    if c.shape != (3,) or float(np.min(c)) >= 0.999:
        return arr
    k = srgb_decode(np.clip(c, 0.0, 1.0))
    lin = srgb_decode(np.asarray(arr, np.float32)[..., :3] / 255.0) * k
    out = np.ascontiguousarray(srgb_encode(lin))
    return out


def bake_emission(tex, factor=None, alpha=None, opacity: float = 1.0):
    """An emissive picture as the shaded view shows it: the map times the material's emissive factor (glTF: a factor of
    0.06 on a map is a faint glow, not a lamp), and only where the part is see-through-free. The renderer's area light
    ignores a surface's cut-out mask and its factor, so both are folded into the picture here. Both maps are in picture
    order; a mask of another size is sampled to match. Returns the picture unchanged when nothing needs folding in."""
    if tex is None:
        return None
    f = None if factor is None else np.clip(np.asarray(factor, np.float32).reshape(-1)[:3], 0.0, None)
    if f is not None and f.size == 1:
        f = np.repeat(f, 3)
    need_f = f is not None and f.size == 3 and bool(np.any(np.abs(f - 1.0) > 1e-3))
    need_a = alpha is not None
    need_o = float(opacity) < 0.999
    if not (need_f or need_a or need_o):
        return tex
    arr = np.asarray(tex)
    lin = srgb_decode(arr[..., :3].astype(np.float32) / 255.0)
    if need_f:
        lin = lin * f
    k = np.ones(lin.shape[:2], np.float32)
    if need_a:
        a = np.asarray(alpha)
        if a.shape[:2] != lin.shape[:2]:
            iy = np.minimum((np.arange(lin.shape[0]) * a.shape[0]) // lin.shape[0], a.shape[0] - 1)
            ix = np.minimum((np.arange(lin.shape[1]) * a.shape[1]) // lin.shape[1], a.shape[1] - 1)
            a = a[iy][:, ix]
        k = k * (a.astype(np.float32) / 255.0)
    if need_o:
        k = k * min(max(float(opacity), 0.0), 1.0)
    lin = np.clip(lin * k[..., None], 0.0, 1.0)
    return np.ascontiguousarray(srgb_encode(lin))


def _welded_directions(v: np.ndarray, nn: np.ndarray) -> np.ndarray:
    """For each point the unit average of the normals `nn` of all points at the same place (a hard edge, a UV seam), so
    points that share a place move together. Points whose normals cancel keep their own."""
    span = float(np.linalg.norm(v.max(axis=0) - v.min(axis=0))) or 1.0
    key = np.round(v / (span * 1e-6)).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    acc = np.zeros((int(inv.max()) + 1, 3), np.float64)
    np.add.at(acc, inv, nn)
    d = acc[inv]
    ln = np.linalg.norm(d, axis=1)[:, None]
    return np.where(ln > 1e-6, d / np.maximum(ln, 1e-12), nn)


def _lit_faces(m) -> np.ndarray:
    """Which faces of the part glow: the emissive map is lit (above JPEG noise) at or next to one of the face's corners or its
    middle. All faces for a flat glow colour, and when that cannot be told (no texture coordinates)."""
    f = np.asarray(m.faces, np.int64)
    if m.emissive_tex is None or m.uv is None:
        return np.ones(len(f), bool)
    tex = np.asarray(m.emissive_tex)
    h, w = tex.shape[:2]
    uv = np.asarray(m.uv, np.float64)
    pts = np.concatenate([uv[f[:, 0]], uv[f[:, 1]], uv[f[:, 2]], uv[f].mean(axis=1)])
    xf = (m.uv_xf or {}).get("emissive")
    if xf is not None:
        a = np.asarray(xf, np.float64)
        pts = pts @ a[:2, :2].T + a[:2, 2]
    x = np.clip(np.floor((pts[:, 0] % 1.0) * w).astype(np.int64), 0, w - 1)
    y = np.clip(np.floor((pts[:, 1] % 1.0) * h).astype(np.int64), 0, h - 1)
    lit = np.zeros(len(pts), bool)
    for dy in (-1, 0, 1):                      # the texels around each point too, so a thin glowing line is not missed
        for dx in (-1, 0, 1):
            lit |= tex[np.clip(y + dy, 0, h - 1), np.clip(x + dx, 0, w - 1)].reshape(len(pts), -1).max(axis=1) > 8
    return lit.reshape(4, len(f)).any(axis=0)  # JPEG noise in the black areas is not a glow


def _glows_anywhere(m) -> bool:
    """Whether the part's emissive map is lit anywhere the part uses it (see _lit_faces)."""
    return bool(len(m.faces)) and bool(_lit_faces(m).any())


def glow_both_sides(m: PtMesh) -> PtMesh:
    """A glowing sheet that is lit from either side (a flame card: double-sided, alpha-blended) shines on both faces. The
    renderer's area light shines only the way its surface faces, so the faces that glow get a second copy facing the other way
    (reversed winding, flipped normals), a hair behind them: a card moves, explodes and is selected as one part, since it stays
    in the part's own mesh. The part's own surface is never moved. Meshes that don't glow, or are solid, are returned unchanged."""
    glows = m.emissive_tex is not None or bool(m.emissive_rgb)
    if os.environ.get("GLEEK_PT_NO_GLOWBOTH"):                                # a test switch: does a look come from the doubled sheet?
        return m
    if not glows or not (m.two_sided or m.alpha_tex is not None) or m.glass or len(m.faces) == 0:
        return m
    lit = np.ones(len(m.faces), bool) if m.emissive_rgb else _lit_faces(m)
    if not lit.any():
        return m                                  # a shared emissive map that is black everywhere this part samples it
    n = len(m.verts)
    f0 = np.asarray(m.faces)
    faces = np.concatenate([f0, f0[lit][:, ::-1] + n])                 # only the faces that glow are doubled
    v0 = np.asarray(m.verts, np.float64)
    if m.normals is not None:
        nn = np.asarray(m.normals, np.float64)
    else:                                                                   # no normals: average the faces' own
        fn = np.cross(v0[f0[:, 1]] - v0[f0[:, 0]], v0[f0[:, 2]] - v0[f0[:, 0]])
        nn = np.zeros_like(v0)
        for k in range(3):
            np.add.at(nn, f0[:, k], fn)
    ln = np.linalg.norm(nn, axis=1)[:, None]
    nn = np.where(ln > 1e-12, nn / np.maximum(ln, 1e-12), 0.0)
    push = _welded_directions(v0, nn)
    # The two sheets must not lie exactly on each other: a ray that meets the one facing away first would then have to get
    # through the see-through map to reach the one that glows at it, and the glow would be mostly lost from that side. So the
    # copy sits a hair behind the part's own surface, and a viewer meets the sheet that faces them first. The part itself is
    # not moved: moving it by a share of its size inflated a big part's thin details (a bicycle wheel inside the pavement part
    # of a scan grew by 8 mm). A cut-out card keeps a wider gap than a solid part, whose copy is hidden inside it.
    span = float(np.linalg.norm(v0.max(axis=0) - v0.min(axis=0)))
    eps = (0.002 if m.alpha_tex is not None else 0.0005) * span
    # The copy's points move along the average normal of all the points at their place, not their own: at a hard edge the file
    # keeps one point per face with that face's normal, and moving those apart would open a crack along the edge.
    verts = np.concatenate([v0, v0 - push * eps]).astype(np.asarray(m.verts).dtype, copy=False)
    normals = None if m.normals is None else np.concatenate([m.normals, -np.asarray(m.normals)])
    uv = None if m.uv is None else np.concatenate([m.uv, m.uv])
    vcol = None if m.vcol is None else np.concatenate([m.vcol, m.vcol])
    return replace(m, verts=verts, faces=faces, normals=normals, uv=uv, vcol=vcol)


def to_display(lin: np.ndarray, ev: float = 0.0, tone: str = "none") -> np.ndarray:
    """Linear light -> display floats 0..1 the way the shaded view finishes a picture: the sRGB curve, then exposure
    (stops) and the chosen tone curve on the display value, then a clamp."""
    x = np.maximum(np.asarray(lin, np.float32), 0.0)
    c = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(x, 1 / 2.4) - 0.055) * (2.0 ** float(ev))
    if tone == "reinhard":
        c = c * (1.0 + c * 0.25) / (1.0 + c)
    elif tone == "aces":
        c = (c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14)
    return np.clip(c, 0.0, 1.0).astype(np.float32)


def to_uint8(disp: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(disp, np.float32) * 255.0 + 0.5, 0, 255).astype(np.uint8)


def composite_background(disp: np.ndarray, alpha: np.ndarray, bottom, top) -> np.ndarray:
    """Lay the picture over the view's background (a vertical gradient from `top` to `bottom`, display colours) by its coverage."""
    h = disp.shape[0]
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    bg = np.asarray(top, np.float32) * (1 - t) + np.asarray(bottom, np.float32) * t
    a = np.clip(np.asarray(alpha, np.float32), 0.0, 1.0)[..., None]
    return disp * a + bg * (1 - a)


def camera_dirs(cam: dict, rows: tuple | None = None) -> np.ndarray:
    """The world direction of the ray through the centre of every pixel (h x w x 3, unit length) for a camera as given to
    camera_params: looking from `origin` at `target`, `up` up, vertical angle fov_y. `rows` = (first, last+1) gives only
    those picture rows (a big picture is worked on in strips)."""
    w, h = int(cam["w"]), int(cam["h"])
    o, t, up = (np.asarray(cam[k], np.float64) for k in ("origin", "target", "up"))
    f = t - o
    f = f / (np.linalg.norm(f) or 1.0)
    r = np.cross(f, up)
    r = r / (np.linalg.norm(r) or 1.0)
    u = np.cross(r, f)
    th = math.tan(math.radians(float(cam["fov_y"])) / 2.0)
    x = ((np.arange(w) + 0.5) / w * 2.0 - 1.0) * th * (w / float(h))
    r0, r1 = (0, h) if rows is None else (int(rows[0]), int(rows[1]))
    y = (1.0 - (np.arange(r0, r1) + 0.5) / h * 2.0) * th
    d = f[None, None, :] + x[None, :, None] * r[None, None, :] + y[:, None, None] * u[None, None, :]
    return (d / np.linalg.norm(d, axis=-1, keepdims=True)).astype(np.float32)


def env_lookup(img: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    """What the path tracer's environment picture (equirectangular, row 0 = up, in the layout environment.mitsuba_envmap
    writes) shows along each of `dirs` (any shape ... x 3, unit vectors): the radiance the renderer saw there."""
    oh, ow, _ = img.shape
    d = np.asarray(dirs, np.float32)
    u = (np.arctan2(d[..., 0], -d[..., 2]) / (2.0 * math.pi)) % 1.0
    v = np.arccos(np.clip(d[..., 1], -1.0, 1.0)) / math.pi
    col = u * ow - 0.5
    row = np.clip(v * oh - 0.5, 0.0, oh - 1.0)
    c0 = np.floor(col).astype(np.int64)
    r0 = np.minimum(np.floor(row).astype(np.int64), max(oh - 2, 0))
    fx, fy = (col - c0)[..., None], (row - r0)[..., None]
    c0w, c1w = c0 % ow, (c0 + 1) % ow
    r1 = np.minimum(r0 + 1, oh - 1)
    out = (img[r0, c0w] * (1 - fx) * (1 - fy) + img[r0, c1w] * fx * (1 - fy) + img[r1, c0w] * (1 - fx) * fy + img[r1, c1w] * fx * fy)
    return out.astype(np.float32)


def unpremultiply(rgb: np.ndarray, alpha: np.ndarray, env: np.ndarray) -> np.ndarray:
    """The model's own colour (linear) in pixels it only partly covers. The renderer averages the model and the sky it saw
    there, so the sky's share (`env` x (1 - alpha)) is taken off and the rest divided by the coverage."""
    a = np.clip(np.asarray(alpha, np.float32), 0.0, 1.0)[..., None]
    prem = np.maximum(np.asarray(rgb, np.float32) - (1.0 - a) * np.asarray(env, np.float32), 0.0)
    return np.minimum(prem / np.maximum(a, 1e-3), 1e4)


def clear_under_transparent(disp: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Black colour under fully clear pixels of a transparent picture: whatever sky colour is left there shows in viewers that
    ignore the alpha channel (a glow band behind the model) and bleeds in as a halo when the picture is resized."""
    return np.where((np.asarray(alpha) <= 0.002)[..., None], np.float32(0.0), disp)


def composite_over(disp: np.ndarray, alpha: np.ndarray, bg: np.ndarray) -> np.ndarray:
    """Lay the picture over a background picture of the same size (display colours) by its coverage."""
    a = np.clip(np.asarray(alpha, np.float32), 0.0, 1.0)[..., None]
    return disp * a + np.asarray(bg, np.float32) * (1 - a)


def plan_lighting(env: dict, has_pano: bool) -> dict:
    """How the path tracer is lit, from the Environment panel's settings.
    - Environment on with lighting: the ambient colours (sky, equator, ground) or, when a panorama is loaded and used for
      light (panorama light or PBR on), the panorama; a sun from the sun settings; the ground plane if it is on.
    - Environment off: the loaded panorama if there is one (else the default sky colours), and no sun.
    The sky itself shows only when the panorama is shown as a skybox; otherwise the view's background colour does."""
    on = bool(env.get("enabled"))
    lit = on and bool(env.get("lighting"))
    use_pano = has_pano and (not lit or float(env.get("pano_light", 0.0)) > 0 or bool(env.get("pbr")))
    return {"source": "pano" if use_pano else "hemisphere", "sun": lit, "ambient": float(env.get("ambient", 1.0)) if lit else 1.0,
            "show_sky": bool(has_pano and on and env.get("skybox") and use_pano), "floor": on and bool(env.get("floor")),
            "ev": float(env.get("exposure", 0.0)) if on else 0.0, "tone": env.get("tonemap", "none") if on else "none"}


def despeckle(img: np.ndarray, k: float = 4.0, floor: float = 0.5) -> np.ndarray:
    """Remove fireflies: the odd pixel a few samples left far brighter than its surroundings (a ray that happened to hit a
    bright window or the sun through a shiny surface). A pixel brighter than `k` times the mean of its eight neighbours
    (plus `floor`) is pulled down to that limit, colour kept. Smooth areas, edges and glows spread over several pixels
    are left alone. Works on h x w x 3 or h x w x 4 (the fourth channel, coverage, is not touched)."""
    img = np.asarray(img, np.float32)
    rgb = img[..., :3]
    lum = rgb.mean(-1)
    p = np.pad(lum, 1, mode="edge")
    h, w = lum.shape
    nsum = sum(p[i:i + h, j:j + w] for i in range(3) for j in range(3) if (i, j) != (1, 1))
    limit = k * nsum / 8.0 + floor
    scale = np.where(lum > limit, limit / np.maximum(lum, 1e-9), 1.0).astype(np.float32)
    if np.all(scale == 1.0):
        return img
    out = img.copy()
    out[..., :3] = rgb * scale[..., None]
    return out


def final_clean(img: np.ndarray) -> np.ndarray:
    """Last clean-up of a finished screenshot. The per-batch pass uses a generous floor so live detail survives, which lets
    stray bright dots through in dark areas (a shadow seen through glass). On the averaged picture a tight floor and a lower
    ratio catch those; two passes also take out pairs of neighbouring dots."""
    for _ in range(2):
        img = despeckle(img, k=2.5, floor=0.03)
    return img


def _box(a: np.ndarray, r: int) -> np.ndarray:
    """Mean over a (2r+1) square, edges repeated."""
    p = np.pad(a, r, mode="edge")
    h, w = a.shape
    n = 2 * r + 1
    return sum(p[i:i + h, j:j + w] for i in range(n) for j in range(n)) / float(n * n)


def blend_denoised(orig: np.ndarray, den: np.ndarray) -> np.ndarray:
    """Mix a denoised picture into the original only where the original is grainy. Grain is measured as the local spread of
    brightness relative to its mean; flat grainy areas (a shadow seen through glass) take the denoised value, while crisp
    texture, edges and highlights stay as rendered. The coverage channel always comes from the original."""
    o = np.asarray(orig, np.float32)
    d = np.asarray(den, np.float32)
    lum = o[..., :3].mean(-1)
    mean = _box(lum, 1)
    var = np.maximum(_box(lum * lum, 1) - mean * mean, 0.0)
    rel = np.sqrt(var) / (mean + 0.02)
    wgt = _box(np.clip((rel - 0.05) / 0.20, 0.0, 1.0), 3)[..., None]
    out = o.copy()
    out[..., :3] = o[..., :3] * (1.0 - wgt) + d[..., :3] * wgt
    return out


def section_plane(lo, hi, axis: int, frac: float, flip: bool):
    """The cross-section plane of the Measure panel as (origin, normal): through the middle of the model, moved along `axis`
    to `frac` of its extent. Geometry on the side the normal points to is kept (the same side the normal view keeps)."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    o = (lo + hi) / 2.0
    o[axis] = lo[axis] + (hi[axis] - lo[axis]) * min(1.0, max(0.0, float(frac)))
    n = np.zeros(3)
    n[axis] = -1.0 if flip else 1.0
    return o, n


def section_segments(meshes, origin, normal) -> np.ndarray:
    """Where the plane cuts the parts' surfaces: line segments (n x 2 x 3, world coordinates), the same line the normal view
    draws as the yellow cross-section outline."""
    out = []
    o = np.asarray(origin, float)
    nrm = np.asarray(normal, float)
    for m in meshes:
        M = np.asarray(m.matrix, float)
        v = np.asarray(m.verts, np.float64) @ M[:3, :3].T + M[:3, 3]
        d = (v - o) @ nrm
        f = np.asarray(m.faces, np.int64)
        df = d[f]                                                   # (F, 3)
        mixed = (df.min(axis=1) < 0.0) & (df.max(axis=1) > 0.0)
        if not mixed.any():
            continue
        f, df = f[mixed], df[mixed]
        pts, ok = [], []
        for a, b in ((0, 1), (1, 2), (2, 0)):
            da, db = df[:, a], df[:, b]
            c = (da * db) < 0.0
            t = np.where(c, da / np.where(c, da - db, 1.0), 0.0)
            pts.append(v[f[:, a]] + (v[f[:, b]] - v[f[:, a]]) * t[:, None])
            ok.append(c)
        ok = np.stack(ok)                                           # (3, F)
        pts = np.stack(pts)                                         # (3, F, 3)
        good = ok.sum(axis=0) == 2
        if not good.any():
            continue
        order = np.argsort(~ok, axis=0, kind="stable")[:2]          # the two crossed edges of each triangle
        cols = np.arange(ok.shape[1])
        seg = np.stack([pts[order[0], cols], pts[order[1], cols]], axis=1)
        out.append(seg[good])
    return np.concatenate(out) if out else np.zeros((0, 2, 3))


def draw_segments(disp: np.ndarray, segs: np.ndarray, cam: dict, color=(1.0, 0.8, 0.1), radius: int = 1) -> np.ndarray:
    """Lines laid over a display picture (h x w x 3, 0..1): world segments projected through the camera as given to
    camera_params, about 2 x radius + 1 pixels wide. Returns a new picture."""
    if len(segs) == 0:
        return disp
    w, h = int(cam["w"]), int(cam["h"])
    o, t, up = (np.asarray(cam[k], np.float64) for k in ("origin", "target", "up"))
    f = t - o
    f = f / (np.linalg.norm(f) or 1.0)
    r = np.cross(f, up)
    r = r / (np.linalg.norm(r) or 1.0)
    u = np.cross(r, f)
    th = math.tan(math.radians(float(cam["fov_y"])) / 2.0)
    q = np.asarray(segs, np.float64).reshape(-1, 3) - o
    z = q @ f
    zc = np.maximum(z, 1e-6)
    px = ((q @ r) / zc / (th * w / float(h)) + 1.0) * 0.5 * w
    py = (1.0 - (q @ u) / zc / th) * 0.5 * h
    P = np.stack([px, py], axis=1).reshape(-1, 2, 2)
    keep = (z.reshape(-1, 2) > 1e-4).all(axis=1)                     # a segment behind the camera is not drawn
    P = P[keep]
    if len(P) == 0:
        return disp
    ln = np.hypot(*(P[:, 1] - P[:, 0]).T)
    ln = np.where(np.isfinite(ln), ln, 0.0)
    cnt = np.clip(np.ceil(ln).astype(np.int64) + 1, 1, 400)
    idx = np.repeat(np.arange(len(P)), cnt)
    k = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    tt = k / np.maximum(np.repeat(cnt - 1, cnt), 1)
    xy = P[idx, 0] + (P[idx, 1] - P[idx, 0]) * tt[:, None]
    ix, iy = np.round(xy[:, 0]).astype(np.int64), np.round(xy[:, 1]).astype(np.int64)
    inside = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)
    mask = np.zeros((h, w), bool)
    mask[iy[inside], ix[inside]] = True
    if radius > 0:
        grown = mask.copy()
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx or dy:
                    grown[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)] |= mask[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
        mask = grown
    out = np.array(disp, np.float32, copy=True)
    out[mask] = np.asarray(color, np.float32)
    return out


def clip_mesh(m: PtMesh, origin, normal) -> PtMesh | None:
    """A part cut by a plane given in world coordinates: triangles on the positive side stay, triangles across it are
    split, the rest go. Positions, normals and uv are interpolated at the cut. Returns the part unchanged when the plane
    misses it, None when nothing is left. The cut is open (like the normal view), so the part is made two-sided to show its
    inner skin, and a closed glass shell becomes a sheet."""
    M = np.asarray(m.matrix, float)
    Mi = np.linalg.inv(M)
    n = M[:3, :3].T @ np.asarray(normal, float)                 # the plane in the part's own coordinates
    o = (Mi @ np.append(np.asarray(origin, float), 1.0))[:3]
    v = np.asarray(m.verts, np.float64)
    d = (v - o) @ n
    f = np.asarray(m.faces, np.int64)
    df = d[f] >= 0.0
    k = df.sum(1)
    if np.all(k == 3):
        return m
    if np.all(k == 0):
        return None
    attrs = [v.astype(np.float32)]
    if m.normals is not None:
        attrs.append(np.asarray(m.normals, np.float32))
    if m.uv is not None:
        attrs.append(np.asarray(m.uv, np.float32))
    cat = np.concatenate(attrs, axis=1)                         # one array so a cut point interpolates everything at once
    new_pts, tris = [], [f[k == 3]]
    base = len(cat)

    def cutpoints(a, b):                                        # point where edge a-b crosses the plane
        t = (d[a] / (d[a] - d[b]))[:, None]
        return cat[a] * (1.0 - t) + cat[b] * t

    one = f[k == 1]
    if len(one):
        rot = np.argmax(df[k == 1], axis=1)                     # the inside corner, then the next two in order
        idx = np.stack([(rot + i) % 3 for i in range(3)], 1)
        a, b, c = (np.take_along_axis(one, idx[:, i:i + 1], 1)[:, 0] for i in range(3))
        pb, pc = cutpoints(a, b), cutpoints(a, c)
        n0 = base + sum(len(x) for x in new_pts)
        new_pts += [pb, pc]
        cnt = len(a)
        tris.append(np.stack([a, n0 + np.arange(cnt), n0 + cnt + np.arange(cnt)], 1))
    two = f[k == 2]
    if len(two):
        rot = np.argmin(df[k == 2], axis=1)                     # the outside corner, then the next two in order
        idx = np.stack([(rot + i) % 3 for i in range(3)], 1)
        o_, p, q = (np.take_along_axis(two, idx[:, i:i + 1], 1)[:, 0] for i in range(3))
        xp, xq = cutpoints(o_, p), cutpoints(q, o_)
        n0 = base + sum(len(x) for x in new_pts)
        new_pts += [xp, xq]
        cnt = len(p)
        ixp, ixq = n0 + np.arange(cnt), n0 + cnt + np.arange(cnt)
        tris.append(np.stack([ixp, p, q], 1))
        tris.append(np.stack([ixp, q, ixq], 1))
    allp = np.concatenate([cat] + new_pts, axis=0) if new_pts else cat
    faces = np.concatenate(tris, axis=0)
    used, faces = np.unique(faces, return_inverse=True)         # drop the corners that were cut away
    faces = faces.reshape(-1, 3)
    allp = allp[used]
    col = 3
    verts = allp[:, :3].astype(np.float32)
    normals = uv = None
    if m.normals is not None:
        normals = allp[:, col:col + 3].astype(np.float32)
        ln = np.linalg.norm(normals, axis=1, keepdims=True)
        normals = normals / np.maximum(ln, 1e-9)
        col += 3
    if m.uv is not None:
        uv = allp[:, col:col + 2].astype(np.float32)
    return replace(m, verts=verts, faces=faces, normals=normals, uv=uv, two_sided=True,
                   glass_closed=False if m.glass else m.glass_closed)


_FADE_CACHE: dict = {}


def fade_alpha(n: int = 1024, inner: float = 0.3) -> np.ndarray:
    """A round opacity picture (n x n, uint8): fully opaque out to `inner` of the radius, then a smooth fade to nothing at
    the rim. Used as the cut-out of the ground, so the floor ends in a soft circle instead of a hard edge."""
    key = (n, round(inner, 4))
    if key not in _FADE_CACHE:
        g = (np.arange(n, dtype=np.float32) + 0.5) / n * 2.0 - 1.0
        r = np.sqrt(g[None, :] ** 2 + g[:, None] ** 2)
        t = np.clip((r - inner) / max(1e-6, 1.0 - inner), 0.0, 1.0)
        a = 1.0 - t * t * (3.0 - 2.0 * t)                       # smoothstep: no visible start or end of the fade
        _FADE_CACHE[key] = np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return _FADE_CACHE[key]


def floor_disc(center, normal, u_axis, radius: float, rgb, rough: float = 1.0, metal: float = 0.0, specular: float = 1.0,
               coat: float = 0.0, coat_rough: float = 0.1) -> PtMesh:
    """The ground for the path-traced view: a big sheet through `center` (perpendicular to `normal`) that is cut out to a
    round disc of `radius` with a soft rim. Light, shadows and reflections all see the same fade."""
    c = np.asarray(center, np.float64)
    n = np.asarray(normal, np.float64)
    n = n / (np.linalg.norm(n) or 1.0)
    u = np.asarray(u_axis, np.float64)
    u = u - n * float(u @ n)
    u = u / (np.linalg.norm(u) or 1.0)
    v = np.cross(n, u)
    R = float(radius)
    verts = np.array([c - u * R - v * R, c + u * R - v * R, c - u * R + v * R, c + u * R + v * R], np.float32)
    uv = np.array([[0, 0], [1, 0], [0, 1], [1, 1]], np.float32)
    return PtMesh("ground", verts, np.array([[0, 1, 3], [0, 3, 2]]), uv=uv, base_rgb=tuple(rgb), rough=rough, metal=metal,
                  specular=specular, coat=coat, coat_rough=coat_rough, two_sided=True, alpha_tex=fade_alpha())


def is_closed(verts: np.ndarray, faces: np.ndarray) -> bool:
    """True when the triangles form a closed shell (every edge shared by exactly two triangles). Vertices that sit at the same
    place but were split for texture seams or hard edges count as one."""
    v = np.asarray(verts, np.float64)
    f = np.asarray(faces, np.int64)
    if len(f) < 4:
        return False
    span = float(np.ptp(v, axis=0).max()) or 1.0
    key = np.round((v - v.min(0)) / span * 1e5).astype(np.int64)
    _u, ids = np.unique(key, axis=0, return_inverse=True)
    ids = np.asarray(ids).reshape(-1)
    g = ids[f]
    e = np.sort(np.concatenate([g[:, [0, 1]], g[:, [1, 2]], g[:, [2, 0]]]), axis=1)
    e = e[e[:, 0] != e[:, 1]]                                  # collapsed (degenerate) edges do not count
    if len(e) == 0:
        return False
    _e, counts = np.unique(e, axis=0, return_counts=True)
    return bool(np.all(counts == 2))


def repair_normals(verts, faces, normals):
    """Vertex normals with no usable direction (zero length or not a number: sliver triangles on trimmed CAD surfaces) become the
    area-weighted normal of the faces around the vertex, so the shading cannot go black or turn into noise there."""
    n = np.nan_to_num(np.asarray(normals, np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    bad = np.linalg.norm(n, axis=1) < 1e-4
    if not bad.any():
        return n
    v = np.asarray(verts, np.float64)
    f = np.asarray(faces, np.int64)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    acc = np.zeros_like(v)
    for k in range(3):
        np.add.at(acc, f[:, k], fn)
    ln = np.linalg.norm(acc, axis=1)
    use = bad & (ln > 1e-18)
    n = n.copy()
    n[use] = (acc[use] / ln[use][:, None]).astype(np.float32)
    n[bad & ~use] = (0.0, 0.0, 1.0)
    return n


def colours_to_u8(raw) -> np.ndarray | None:
    """Per-vertex colours as N x 3 uint8 display values, from whatever number type the file carried: 8-bit as they are, 16-bit
    from the top byte, floats from 0..1 (a glTF COLOR_0 is usually floats) or from 0..255 when they run past 1. None for a shape
    that is not N x 3 or N x 4."""
    a = np.asarray(raw)
    if a.ndim != 2 or a.shape[1] not in (3, 4) or a.shape[0] == 0:
        return None
    a = a[:, :3]
    if a.dtype == np.uint8:
        return np.ascontiguousarray(a)
    if a.dtype == np.uint16:
        return np.ascontiguousarray((a >> 8).astype(np.uint8))
    f = a.astype(np.float32)
    top = float(np.nanmax(f)) if f.size else 0.0
    if top > 1.0001:
        f = f / 255.0 if top <= 255.0 else f / 65535.0
    return np.ascontiguousarray(np.rint(np.clip(np.nan_to_num(f), 0.0, 1.0) * 255.0).astype(np.uint8))


def scale_map(ch, k) -> np.ndarray:
    """A one-channel uint8 map multiplied by a factor (1 returns it unchanged), as the shaded view multiplies a glTF
    roughness or metallic factor into its map."""
    a = np.asarray(ch)
    if k is None or abs(float(k) - 1.0) < 1e-6:
        return a
    return np.ascontiguousarray(np.clip(np.rint(a.astype(np.float32) * float(k)), 0, 255).astype(np.uint8))


def glass_alpha_map(orm, factor=1.0) -> np.ndarray:
    """A closed glass part's microfacet roughness (alpha) per texel as an H x W uint8 picture, from its roughness map (the
    green channel of the occlusion/roughness/metal picture) times the roughness factor. Without the map the factor alone
    would stand for the whole part, and a glTF part with no factor (which means 1.0) would frost over, though its map says
    it is glossy. Alpha is the roughness squared, kept between smooth glass (0.02) and the limit the scalar case uses (0.3)."""
    g = np.asarray(orm)[..., 1].astype(np.float32) / 255.0 * float(factor)
    a = np.clip(g * g, 0.02, 0.3)
    return np.ascontiguousarray(np.rint(a * 255.0).astype(np.uint8))


def bsdf_dict(m: PtMesh, tex) -> dict:
    """The material of a part as a renderer description. `tex(array, name, mode, raw)` turns an image array into the
    renderer's bitmap entry. Colours are display values and are decoded to linear light here."""
    xf = m.uv_xf or {}
    wr = m.uv_wrap or {}
    if os.environ.get("GLEEK_PT_NO_ORM"):                        # a test switch: does a seam come from the roughness/metal map?
        m = replace(m, orm_tex=None)
    if os.environ.get("GLEEK_PT_NO_NORMALMAPS"):                 # a test switch: does a seam in a surface come from its normal map?
        m = replace(m, normal_tex=None)

    def T(arr, name, mode, raw=False, k=None):
        """tex() with the map's own texture-coordinate transform when it has one."""
        if k == "normal" and os.environ.get("GLEEK_PT_NO_NORMAL_TILING"):          # a test switch: a bump map seam from tiling?
            return tex(arr, name, mode, raw)
        kw = {}
        if k in xf:
            kw["xf"] = xf[k]
        if k in wr:
            kw["wrap"] = wr[k]
        return tex(arr, name, mode, raw, **kw)
    base = (T(m.base_tex, "base", "RGB", False, "base") if m.base_tex is not None
            else {"type": "mesh_attribute", "name": "vertex_color"} if m.vcol is not None and not m.glass
            else {"type": "rgb", "value": [float(x) for x in srgb_decode(np.array(m.base_rgb))]})
    if m.glass:
        op = min(max(float(m.opacity), 0.0), 1.0)
        c = srgb_decode(np.array(m.base_rgb if m.base_tex is None else (1.0, 1.0, 1.0)))
        tint = [float(x) for x in (1 - op) * 1.0 + op * c]                # clear glass stays clear, a high opacity tints
        rough = float(m.rough)
        if not m.glass_closed:
            b = {"type": "thindielectric", "int_ior": 1.5, "specular_transmittance": {"type": "rgb", "value": tint}}
        elif m.orm_tex is not None and not os.environ.get("GLEEK_PT_NO_ORM"):          # a roughness map: glossy glass with rough patches, not frosted all over
            b = {"type": "roughdielectric", "int_ior": 1.5, "alpha": T(glass_alpha_map(m.orm_tex, (m.orm_k or (1.0, 1.0))[1]), "rough", "L", True, "mr"),
                 "specular_transmittance": {"type": "rgb", "value": tint}}
        elif rough > 0.05:
            b = {"type": "roughdielectric", "int_ior": 1.5, "alpha": min(rough * rough, 0.3),
                 "specular_transmittance": {"type": "rgb", "value": tint}}
        else:
            b = {"type": "dielectric", "int_ior": 1.5, "specular_transmittance": {"type": "rgb", "value": tint}}
        if m.normal_tex is not None:
            b = {"type": "normalmap", "normalmap": T(m.normal_tex, "normal", "RGB", True, "normal"), "bsdf": b}
        return b
    b = {"type": "principled", "base_color": base}
    if float(m.coat) > 0:
        b["clearcoat"] = min(max(float(m.coat), 0.0), 1.0)
        b["clearcoat_gloss"] = min(max(1.0 - (float(m.coat_rough) - 0.05) * 5.0, 0.0), 1.0)    # 0.02-0.05 is glass-smooth, 0.15 is soft
    if abs(float(m.specular) - 1.0) > 1e-6:
        b["specular"] = min(max(0.5 * float(m.specular), 0.0), 1.0)          # Mitsuba's default 0.5 is glTF's default strength
    if m.orm_tex is not None:
        a = np.asarray(m.orm_tex)
        km, kr = m.orm_k or (1.0, 1.0)                            # glTF: the factor times the map, so a factor of 0.3 on a pale map stays glossy
        b["roughness"] = T(scale_map(a[..., 1], kr), "rough", "L", True, "mr")
        b["metallic"] = T(scale_map(a[..., 2], km), "metal", "L", True, "mr")
    else:
        b["roughness"] = float(m.rough)
        b["metallic"] = float(m.metal)
    if m.normal_tex is not None:
        b = {"type": "normalmap", "normalmap": T(m.normal_tex, "normal", "RGB", True, "normal"), "bsdf": b}
    if m.two_sided or m.alpha_tex is not None:           # a cut-out sheet (a fringe, a leaf) is lit from both sides, as in the normal view
        b = {"type": "twosided", "bsdf": b}
    if m.alpha_tex is not None:
        b = {"type": "mask", "opacity": tex(m.alpha_tex, "alpha", "L", True), "material": b}
    elif m.opacity < 0.999:
        b = {"type": "mask", "opacity": float(m.opacity), "material": b}
    return b


def _array_key(a, memo: dict):
    """A value that is equal for equal images (hashed once per array object)."""
    if a is None:
        return None
    k = memo.get(id(a))
    if k is None:
        import hashlib
        b = np.ascontiguousarray(a)
        k = memo[id(a)] = (hashlib.blake2b(b.tobytes(), digest_size=16).digest(), b.shape, a)[:2]
    return k


def merge_same_material(meshes: list) -> list:
    """Parts that share one material become one mesh, placed in world coordinates. A model of dozens of parts that all use
    one texture then costs the renderer one shape, one material and one texture instead of dozens of each (compiling and
    loading those was most of the wait). Glass, glows, cut-outs, per-vertex colours and sheets are left as they are."""
    memo, groups, order = {}, {}, []
    for i, m in enumerate(meshes):
        plain = (not m.glass and m.emissive_tex is None and not m.emissive_rgb and m.alpha_tex is None and m.vcol is None
                 and m.opacity >= 0.999)
        if not plain:
            order.append(("one", i))
            continue
        key = (_array_key(m.base_tex, memo), _array_key(m.orm_tex, memo), _array_key(m.normal_tex, memo),
               tuple(round(float(x), 6) for x in m.base_rgb), round(float(m.rough), 6), round(float(m.metal), 6),
               round(float(m.coat), 4), round(float(m.coat_rough), 4), repr(m.orm_k), m.normals is not None, m.uv is not None, repr(m.uv_xf), repr(m.uv_wrap), round(float(m.specular), 4), bool(m.two_sided))
        if key not in groups:
            groups[key] = []
            order.append(("grp", key))
        groups[key].append(i)
    out = []
    for kind, ref in order:
        if kind == "one":
            out.append(meshes[ref])
            continue
        idx = groups[ref]
        if len(idx) < 2:
            out.append(meshes[idx[0]])
            continue
        vs, fs, ns, us, base = [], [], [], [], 0
        for i in idx:
            m = meshes[i]
            mat = np.asarray(m.matrix, np.float64)
            a3, t = mat[:3, :3], mat[:3, 3]
            vs.append((np.asarray(m.verts, np.float64) @ a3.T + t).astype(np.float32))
            if m.normals is not None:
                try:
                    n = np.asarray(m.normals, np.float64) @ np.linalg.inv(a3)
                except np.linalg.LinAlgError:
                    n = np.asarray(m.normals, np.float64)
                ln = np.linalg.norm(n, axis=1, keepdims=True)
                ns.append((n / np.where(ln == 0, 1.0, ln)).astype(np.float32))
            if m.uv is not None:
                us.append(np.asarray(m.uv, np.float32))
            fs.append(np.asarray(m.faces, np.int64) + base)
            base += len(m.verts)
        first = meshes[idx[0]]
        out.append(replace(first, verts=np.concatenate(vs), faces=np.concatenate(fs),
                           normals=np.concatenate(ns) if ns else None, uv=np.concatenate(us) if us else None,
                           matrix=np.eye(4), name=first.name))
    return out
