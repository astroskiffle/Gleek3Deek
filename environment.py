"""Gleek3Deek environment: sky, lighting and tone-mapping settings, panorama loading and re-projection, shader code, and the Environment panel."""
from __future__ import annotations

import copy
import json
import math
import os
import sys
from pathlib import Path
import numpy as np
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer, Signal
from settings_isolation import app_settings
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QFileDialog, QFormLayout, QGridLayout, QMessageBox, QPushButton,
    QSlider)
from PySide6.QtWidgets import QDoubleSpinBox
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonDataModel import vtkImageData
try:
    from vtkmodules.vtkIOImage import vtkHDRReader
except Exception:  # pragma: no cover
    vtkHDRReader = None
from matcap import _vec3
import theme
import ground_material


# ---------------------------------------------------------------------------
# Environment: panorama sky, hemispheric ambient, one sun, blob shadow.
# Deliberately cheap: no ray tracing, no bounces. "PBR materials" adds a roughness/metallic look
# (GGX sun highlight + blurred sky reflections from nine numbers) without any extra textures.
# ---------------------------------------------------------------------------
ENV_DEFAULTS = {
    "enabled": False, "skybox": True, "lighting": True, "shadow": True, "path": "",
    "sky": [0.50, 0.65, 0.85], "equator": [0.78, 0.80, 0.82], "ground": [0.30, 0.27, 0.24],
    "sun_color": [1.0, 0.95, 0.85], "sun_az": 35.0, "sun_el": 50.0, "sun_int": 0.85,
    "highlight": 0.25, "ambient": 1.0, "yaw": 0.0, "shadow_opacity": 0.5, "shadow_size": 1.0,
    "exposure": 0.0, "tonemap": "none", "sky_blur": 0.0, "gradient_bg": False,
    "fake_ao": False, "ao_strength": 0.6, "pano_light": 0.0, "pbr": False,
    "floor": False, "floor_size": 1.0,
    "floor_material": "matte", "floor_rough": 1.0, "floor_reflect": 0.0, "floor_color": None,       # see ground_material.py
}


ENV_FLAGS = [("enabled", "Environment on"), ("skybox", "Skybox"), ("lighting", "Lighting"),
             ("shadow", "Blob shadow"), ("floor", "Ground floor"), ("gradient_bg", "Sky gradient"), ("fake_ao", "Fake AO"),
             ("pbr", "PBR materials")]
# "lighting" and "pbr" stay separate saved settings, but the panel shows them as one choice
SURFACE_MODES = [("off", "Off (plain VTK shading)"), ("standard", "Standard"), ("pbr", "PBR materials")]
ENV_CHECKBOX_KEYS = [k for k, _l in ENV_FLAGS if k not in ("lighting", "pbr")]


def surface_mode(env: dict) -> str:
    """'off', 'standard' or 'pbr' from the two stored flags (PBR means nothing without lighting)."""
    if not env.get("lighting"):
        return "off"
    return "pbr" if env.get("pbr") else "standard"


def set_surface_mode(env: dict, mode: str) -> None:
    env["lighting"] = mode != "off"
    env["pbr"] = mode == "pbr"


TONEMAPS = [("none", "None (clamp)"), ("reinhard", "Soft highlights (Reinhard)"),
            ("aces", "Filmic (ACES)")]


ENV_COLORS = [("sky", "Sky"), ("equator", "Equator"), ("ground", "Ground"), ("sun_color", "Sun")]


# (key, label, min, max, step, decimals)
ENV_SLIDERS = [
    ("sun_az", "Sun direction °", -180, 180, 1, 0),
    ("sun_el", "Sun height °", -10, 90, 1, 0),
    ("sun_int", "Sun intensity", 0.0, 2.0, 0.01, 2),
    ("highlight", "Sun highlight", 0.0, 1.0, 0.01, 2),
    ("ambient", "Ambient strength", 0.0, 1.5, 0.01, 2),
    ("yaw", "Rotate environment °", -180, 180, 1, 0),
    ("shadow_opacity", "Shadow opacity", 0.0, 1.0, 0.01, 2),
    ("shadow_size", "Shadow size", 0.5, 2.0, 0.05, 2),
    ("floor_size", "Floor size", 0.25, 3.0, 0.05, 2),
    ("floor_rough", "Ground roughness", 0.0, 1.0, 0.01, 2),
    ("floor_reflect", "Ground reflectivity", 0.0, 1.0, 0.01, 2),
    ("exposure", "Exposure (stops)", -3.0, 3.0, 0.1, 1),
    ("sky_blur", "Sky blur", 0.0, 1.0, 0.01, 2),
    ("ao_strength", "Fake AO strength", 0.0, 1.0, 0.01, 2),
    ("pano_light", "Panorama light", 0.0, 1.0, 0.01, 2),
]


# Built-in lighting presets: colours only (no panorama needed). Applied on top of ENV_DEFAULTS.
ENV_BUILTIN_PRESETS = {
    "Studio Soft": {"sky": [0.82, 0.84, 0.88], "equator": [0.62, 0.63, 0.66], "ground": [0.26, 0.26, 0.28],
                    "sun_color": [1.0, 0.97, 0.92], "sun_az": 35.0, "sun_el": 45.0, "sun_int": 0.65,
                    "highlight": 0.25, "shadow_opacity": 0.45, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    "Overcast": {"sky": [0.74, 0.77, 0.80], "equator": [0.64, 0.66, 0.68], "ground": [0.38, 0.38, 0.38],
                 "sun_color": [0.95, 0.96, 1.0], "sun_az": 0.0, "sun_el": 75.0, "sun_int": 0.15,
                 "highlight": 0.05, "shadow_opacity": 0.22, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    "Midday Sun": {"sky": [0.45, 0.62, 0.90], "equator": [0.78, 0.82, 0.86], "ground": [0.36, 0.32, 0.27],
                   "sun_color": [1.0, 0.96, 0.88], "sun_az": 30.0, "sun_el": 62.0, "sun_int": 1.0,
                   "highlight": 0.35, "shadow_opacity": 0.6, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True,
                   "tonemap": "reinhard", "exposure": 0.5},
    "Golden Hour": {"sky": [0.38, 0.48, 0.75], "equator": [0.95, 0.62, 0.38], "ground": [0.30, 0.20, 0.14],
                    "sun_color": [1.0, 0.72, 0.42], "sun_az": -60.0, "sun_el": 12.0, "sun_int": 1.0,
                    "highlight": 0.35, "shadow_opacity": 0.5, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    "Blue Hour": {"sky": [0.10, 0.14, 0.30], "equator": [0.30, 0.34, 0.52], "ground": [0.08, 0.08, 0.12],
                  "sun_color": [0.62, 0.72, 1.0], "sun_az": 140.0, "sun_el": 25.0, "sun_int": 0.45,
                  "highlight": 0.2, "shadow_opacity": 0.4, "exposure": 0.3, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    "Dramatic Rim": {"sky": [0.12, 0.13, 0.16], "equator": [0.10, 0.10, 0.13], "ground": [0.05, 0.05, 0.06],
                     "sun_color": [1.0, 0.95, 0.9], "sun_az": 80.0, "sun_el": 25.0, "sun_int": 1.2,
                     "highlight": 0.5, "shadow_opacity": 0.6, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    "Neutral Grey": {"sky": [0.56, 0.56, 0.56], "equator": [0.50, 0.50, 0.50], "ground": [0.40, 0.40, 0.40],
                     "sun_color": [1.0, 1.0, 1.0], "sun_az": 20.0, "sun_el": 40.0, "sun_int": 0.55,
                     "highlight": 0.2, "shadow_opacity": 0.35, "gradient_bg": True, "skybox": False, "lighting": True, "pbr": True, "pano_proc": True},
    # a photo studio (softboxes and an umbrella in a dark room); its panorama is drawn in code like the others
    # (keep_sun: fitting the lighting to its panorama would aim the sun at the bright ceiling, about 88 degrees up, and make it
    # too strong; the sun is instead aimed at the umbrella, the biggest light, sits low like the softboxes and has its own strength)
    "Photo Studio": {"sky": [0.82, 0.84, 0.88], "equator": [0.62, 0.63, 0.66], "ground": [0.26, 0.26, 0.28],
                     "sun_color": [1.0, 0.97, 0.92], "sun_az": -41.0, "sun_el": 28.0, "sun_int": 0.77, "keep_sun": True,
                     "highlight": 0.25, "shadow_opacity": 0.45, "gradient_bg": True,
                     "lighting": True, "pbr": True, "pano_proc": True},
}


PANO_MAX_W = 2048                       # panoramas are shrunk to this width on load


SKY_TEX_W = 1024                        # width of the (re-projected) skybox texture


def clean_env(raw) -> dict:
    e = copy.deepcopy(ENV_DEFAULTS)
    if isinstance(raw, dict):
        for k, _l in ENV_FLAGS:
            if k in raw:
                e[k] = bool(raw[k])
        if isinstance(raw.get("path"), str):
            e["path"] = raw["path"]
        if raw.get("tonemap") in dict(TONEMAPS):
            e["tonemap"] = raw["tonemap"]
        for key, _l, lo, hi, _s, _d in ENV_SLIDERS:
            if key in raw:
                try:
                    e[key] = min(hi, max(lo, float(raw[key])))
                except (TypeError, ValueError):
                    pass
        for key, _l in ENV_COLORS:
            v = raw.get(key)
            if isinstance(v, (list, tuple)) and len(v) == 3:
                try:
                    e[key] = [min(1.0, max(0.0, float(x))) for x in v]
                except (TypeError, ValueError):
                    pass
        ground_material.clean_into(e, raw)
    return e


PRESET_ENV_KEYS = [k for k, _l in ENV_FLAGS if k != "enabled"] + ["tonemap", "floor_material", "floor_color"] + \
                  [k for k, _l in ENV_COLORS] + [k for k, _l, *_rest in ENV_SLIDERS]


def env_to_preset(env: dict, name: str) -> dict:
    """Everything except the on/off master switch. The panorama is stored as a path."""
    return {"gleek3deek_environment": 1, "name": name,
            "settings": {k: env[k] for k in PRESET_ENV_KEYS},
            "panorama": env.get("path", "")}


def preset_to_env(d, base_dir: str = ""):
    """-> (env, missing_panorama_name, preset_name). Raises ValueError for non-presets.
    A missing panorama is looked for next to the preset file before giving up."""
    if not isinstance(d, dict) or d.get("gleek3deek_environment") != 1:
        raise ValueError("This is not a Gleek3Deek environment preset.")
    settings = d.get("settings")
    if not isinstance(settings, dict):
        raise ValueError("The preset has no settings.")
    env = clean_env({k: v for k, v in settings.items() if k in PRESET_ENV_KEYS})
    env["enabled"] = True
    env["path"], missing = "", ""
    pano = d.get("panorama")
    if isinstance(pano, str) and pano:
        base = os.path.basename(pano.replace("\\", "/"))
        for cand in (pano, os.path.join(base_dir, base) if base_dir else ""):
            if cand and pano_available(cand):
                env["path"] = cand
                break
        else:
            missing = base
    return env, missing, str(d.get("name") or "Environment")[:40]


# ----- direction maths. "Frame" = Y-up coordinates; Z-up worlds map into it with M ---------
def _rot_y(v, a):
    c, s = math.cos(a), math.sin(a)
    x, y, z = v[..., 0], v[..., 1], v[..., 2]
    return np.stack([x * c + z * s, y, -x * s + z * c], -1)


def frame_to_world(v, up: str):
    v = np.asarray(v, dtype=np.float64)
    return v if up != "Z" else np.stack([v[..., 0], -v[..., 2], v[..., 1]], -1)


def world_to_frame(v, up: str):
    v = np.asarray(v, dtype=np.float64)
    return v if up != "Z" else np.stack([v[..., 0], v[..., 2], -v[..., 1]], -1)


def sun_dir_frame(az: float, el: float):
    return np.array([math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az)])


def dir_to_azel(d):
    d = np.asarray(d, dtype=np.float64)
    d = d / max(np.linalg.norm(d), 1e-9)
    return math.degrees(math.atan2(d[0], d[2])), math.degrees(math.asin(max(-1.0, min(1.0, d[1]))))


def equirect_dir(u, v):
    """VTK's sphere-skybox convention: u = 0.5 + atan2(z, x)/2pi, v = 0.5 + elevation/pi."""
    phi, theta = (u - 0.5) * 2 * math.pi, (v - 0.5) * math.pi
    return np.stack([np.cos(theta) * np.cos(phi), np.sin(theta), np.cos(theta) * np.sin(phi)], -1)


def dir_to_equirect(d):
    return (0.5 + np.arctan2(d[..., 2], d[..., 0]) / (2 * math.pi),
            0.5 + np.arctan2(d[..., 1], np.hypot(d[..., 0], d[..., 2])) / math.pi)


def _block_mean(arr: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return arr
    h, w = arr.shape[0] // k * k, arr.shape[1] // k * k
    return arr[:h, :w].reshape(h // k, k, w // k, k, arr.shape[2]).mean((1, 3))


def pano_available(path: str) -> bool:
    """A file that exists, or one of the built-in procedural panoramas ("studio:<name>")."""
    from procedural_pano import is_procedural
    return bool(path) and (is_procedural(path) or os.path.isfile(path))


def read_panorama(path: str) -> np.ndarray:
    """Equirectangular panorama -> float32 HxWx3 (row 0 = top), at most PANO_MAX_W wide."""
    from procedural_pano import PROC_PREFIX, is_procedural, procedural_panorama
    if is_procedural(path):                                    # a built-in preset's panorama, drawn in code
        return procedural_panorama(path[len(PROC_PREFIX):])
    if not os.path.isfile(path):                               # (VTK's .hdr reader crashes on a missing file)
        raise ValueError("That file does not exist.")
    ext = Path(path).suffix.lower()
    if ext == ".exr":
        raise ValueError("EXR isn't supported. Save the panorama as .hdr (Radiance) or PNG/JPG.")
    if ext == ".hdr":
        if vtkHDRReader is None:
            raise ValueError("This VTK build has no .hdr reader.")
        r = vtkHDRReader()
        r.SetFileName(path)
        r.Update()
        img = r.GetOutput()
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        if sc is None or w == 0:
            raise ValueError("The .hdr file could not be read.")
        arr = numpy_support.vtk_to_numpy(sc).reshape(h, w, -1)[..., :3][::-1].astype(np.float32)
    else:
        q = QImage(path)
        if q.isNull():
            raise ValueError("That image could not be read.")
        q = q.convertToFormat(QImage.Format_RGB888)
        w, h, bpl = q.width(), q.height(), q.bytesPerLine()
        raw = np.frombuffer(q.constBits(), dtype=np.uint8, count=bpl * h).reshape(h, bpl)[:, :w * 3]
        arr = raw.reshape(h, w, 3).astype(np.float32) / 255.0
    return _block_mean(arr, max(1, math.ceil(arr.shape[1] / PANO_MAX_W))).astype(np.float32)


_LUMA = np.array([0.2126, 0.7152, 0.0722])


def tonemap_exposure(lin: np.ndarray):
    """None for ordinary 0-1 images; an exposure factor for HDR data (or the one a built-in panorama asks for)."""
    fixed = getattr(lin, "exposure", None)
    if fixed is not None:
        return float(fixed)
    if float(lin.max()) <= 1.0001:
        return None
    p90 = float(np.percentile((lin @ _LUMA)[::4, ::4], 90))
    return 0.5 / max(p90, 1e-6)


def tonemap(arr: np.ndarray, k) -> np.ndarray:
    if k is None:
        return np.clip(arr, 0.0, 1.0)
    x = arr * k
    return np.clip((x / (1.0 + x)) ** (1 / 2.2), 0.0, 1.0)


def analyze_panorama(lin: np.ndarray, k) -> dict:
    """Pick sky/equator/ground colours and the brightest spot (the 'sun') from a panorama."""
    ds = _block_mean(lin, max(1, lin.shape[1] // 256))
    h, w, _ = ds.shape
    disp = tonemap(ds, k)
    lum = ds @ _LUMA
    lat = (0.5 - (np.arange(h) + 0.5) / h) * math.pi
    cosw = np.cos(lat)

    def band(lo, hi):
        rows = (np.degrees(lat) >= lo) & (np.degrees(lat) <= hi)
        if not rows.any():
            return [0.5, 0.5, 0.5]
        wt = cosw[rows][:, None, None]
        return [float(v) for v in (disp[rows] * wt).sum((0, 1)) / (wt.sum() * w)]

    pad = np.pad(lum, 1, mode="edge")
    blur = sum(pad[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)) / 9.0
    r, c = np.unravel_index(int(np.argmax(blur)), blur.shape)
    uu, vv = np.meshgrid((np.arange(w) + 0.5) / w, 1.0 - (np.arange(h) + 0.5) / h)
    dirs = equirect_dir(uu, vv)                                    # (h, w, 3)
    d0 = dirs[r, c]
    near = (dirs @ d0) > math.cos(math.radians(20))
    lmax = float(lum[near].max())
    wts = np.maximum(lum - 0.6 * lmax, 0.0) * near
    if wts.sum() <= 0:
        wts = near * lum
    sun = (dirs * wts[..., None]).sum((0, 1))
    sun = sun / max(np.linalg.norm(sun), 1e-9)
    col = (disp * wts[..., None]).sum((0, 1)) / max(float(wts.sum()), 1e-9)
    col = col / max(float(col.max()), 1e-6)
    col = 0.8 * col + 0.2
    mean_lum = float((lum * cosw[:, None]).sum() / (cosw.sum() * w))
    ratio = lmax / max(mean_lum, 1e-6)
    return {"sky": band(30, 90), "equator": band(-15, 15), "ground": band(-90, -30), "floor": band(-45, -8),
            "sun_dir": sun, "sun_color": [float(x) for x in col],
            "sun_int": float(np.clip(0.35 + 0.13 * math.log2(max(ratio, 1.0)), 0.35, 1.2))}


_SH_C = np.array([0.282095, 0.488603, 0.488603, 0.488603, 1.092548, 1.092548, 0.315392, 1.092548, 0.546274])
_SH_BAND = np.array([1.0, 2 / 3, 2 / 3, 2 / 3, 0.25, 0.25, 0.25, 0.25, 0.25])    # cosine lobe, divided by pi


def _sh_project(disp: np.ndarray) -> np.ndarray:
    """Project a panorama onto the nine spherical-harmonic basis functions: (9 x 3) raw coefficients."""
    ds = _block_mean(disp, max(1, disp.shape[1] // 128)).astype(np.float64)
    h, w, _ = ds.shape
    uu, vv = np.meshgrid((np.arange(w) + 0.5) / w, 1.0 - (np.arange(h) + 0.5) / h)
    d = equirect_dir(uu, vv)
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    poly = np.stack([np.ones_like(x), y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y], -1)
    dw = np.cos((0.5 - (np.arange(h) + 0.5) / h) * math.pi)[:, None] * (2 * math.pi / w) * (math.pi / h)
    basis = poly * _SH_C                                         # (h, w, 9) real spherical harmonics
    return np.einsum("hwk,hwc,h->kc", basis, ds, dw[:, 0])


def sh_irradiance(disp: np.ndarray) -> np.ndarray:
    """Diffuse light from a whole panorama as nine colour coefficients (9 x 3).
    For a unit direction n = (x, y, z) in the panorama's own frame the light is
    K0 + K1 y + K2 z + K3 x + K4 xy + K5 yz + K6 (3zz - 1) + K7 xz + K8 (xx - yy)
    (the constants of the spherical-harmonic basis are already folded into K)."""
    return (_sh_project(disp) * (_SH_BAND * _SH_C)[:, None]).astype(np.float64)


_SH_L = np.array([0, 1, 1, 1, 2, 2, 2, 2, 2])


def sh_radiance(disp: np.ndarray) -> np.ndarray:
    """The panorama itself (not its cosine-weighted diffuse light) in the same nine-number form as
    sh_irradiance. Evaluated along a mirror direction it gives a very blurry reflection."""
    return (_sh_project(disp) * _SH_C[:, None]).astype(np.float64)


def sh_gloss(k_rad: np.ndarray, roughness: float) -> np.ndarray:
    """Blur the radiance coefficients for a surface of this roughness (0 = mirror .. 1 = matte). Each band is
    scaled by exp(-l(l+1) t), the response of a Gaussian lobe; at roughness 1 the result is close to the
    diffuse light, at 0 nothing is removed (but nine numbers can only ever show a very soft sky)."""
    r = float(min(max(roughness, 0.0), 1.0))
    t = 0.15
    return np.asarray(k_rad, float) * np.exp(-_SH_L * (_SH_L + 1) * t * r * r)[:, None]


def sh_eval(k: np.ndarray, n) -> np.ndarray:
    x, y, z = [float(v) for v in n]
    poly = np.array([1.0, y, z, x, x * y, y * z, 3 * z * z - 1, x * z, x * x - y * y])
    return poly @ k


def pano_frame_matrix(up: str, yaw_deg: float) -> np.ndarray:
    """3x3: a world-space direction -> the panorama's frame (the same turn the sky texture gets)."""
    cols = [_rot_y(world_to_frame(np.eye(3)[i], up), -math.radians(yaw_deg)) for i in range(3)]
    return np.stack(cols, 1)


def sky_actor_matrix(up: str, yaw_deg: float) -> np.ndarray:
    """3x3: how to orient the skybox actor so its *unrotated* texture (the panorama, resized but otherwise untouched --
    see _sync_skybox) reads the same as reproject_panorama(disp, up, yaw_deg) would have. vtkSkybox samples its texture
    by applying the actor's own inverse transform to the camera's view ray before looking it up (the standard way a
    'rotate the skybox' feature is done cheaply, e.g. in Roblox or Unity) -- the inverse of pano_frame_matrix, which
    goes the other way (a world direction into the panorama's frame, for the lighting math). Setting this as the
    actor's matrix every frame costs a 3x3 of arithmetic; re-resampling and re-uploading the image did not."""
    return pano_frame_matrix(up, yaw_deg).T


REFL_TEX_W = 512                 # the reflection map: 512 x 256, mipmapped (about 0.5 MB on the GPU)
REFL_MAX_LOD = 5.0               # the blurriest mip used for rough surfaces: 16 x 8 texels
REFL_SH_FROM = 0.55              # from this roughness the nine-number reflection is blended in ...
REFL_SH_TO = 0.95                # ... and fully used from here (a plain mip chain is too blocky that blurry)


def reflection_map(disp: np.ndarray) -> np.ndarray:
    """The panorama in its own frame (y up, no yaw) as a small uint8 equirectangular image for the PBR
    reflection lookup. Only the direction is turned in the shader, so rotating the environment is free."""
    return reproject_panorama(disp, "Y", 0.0, REFL_TEX_W)


def prepare_panorama(lin: np.ndarray) -> dict:
    k = tonemap_exposure(lin)
    disp = tonemap(lin, k).astype(np.float32)
    return {"disp": disp, "info": analyze_panorama(lin, k), "sh": sh_irradiance(disp),
            "sh_rad": sh_radiance(disp), "refl": reflection_map(disp)}


def pano_prefilter(disp: np.ndarray, out_w: int) -> np.ndarray:
    """The source panorama averaged down to roughly `out_w` wide, the part of reproject_panorama's work that depends only
    on the panorama and the output size -- not on the yaw -- so a caller that re-projects the same panorama at many yaws
    (the sky turning with the camera through an animation) can do this once and pass the result back in as `disp`."""
    k = max(1, disp.shape[1] // out_w)
    return _block_mean(disp, k) if k > 1 else disp


def reproject_panorama(disp: np.ndarray, up: str, yaw_deg: float, out_w: int = SKY_TEX_W, prefiltered: bool = False) -> np.ndarray:
    """Resample the panorama so its 'up' matches the model's up axis and apply the yaw. `prefiltered=True` means `disp`
    already went through pano_prefilter at this `out_w`, so that (the expensive part) isn't redone here."""
    oh, ow = out_w // 2, out_w
    jj, ii = np.meshgrid((np.arange(ow) + 0.5) / ow, 1.0 - (np.arange(oh) + 0.5) / oh)
    d_img = _rot_y(world_to_frame(equirect_dir(jj, ii), up), -math.radians(yaw_deg))
    us, vs = dir_to_equirect(d_img)
    if not prefiltered:
        disp = pano_prefilter(disp, out_w)            # pre-filter so small textures blur, not alias
    sh, sw, _ = disp.shape
    col = us * sw - 0.5
    row = np.clip((1.0 - vs) * sh - 0.5, 0, sh - 1)
    c0 = np.floor(col).astype(int)
    r0 = np.clip(np.floor(row).astype(int), 0, sh - 2)
    fx, fy = (col - c0)[..., None], (row - r0)[..., None]
    c0w, c1w = c0 % sw, (c0 + 1) % sw
    out = (disp[r0, c0w] * (1 - fx) * (1 - fy) + disp[r0, c1w] * fx * (1 - fy)
           + disp[r0 + 1, c0w] * (1 - fx) * fy + disp[r0 + 1, c1w] * fx * fy)
    return np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


def mitsuba_envmap(disp: np.ndarray, up: str, yaw_deg: float, out_w: int = 1024) -> np.ndarray:
    """The panorama as the path tracer wants it: an equirectangular float image (row 0 = up) in which every pixel shows what
    the app's sky shows in that world direction (same up axis, same yaw). The path tracer reads pixel (u, v) as the direction
    x = sin(t) sin(p), y = cos(t), z = -sin(t) cos(p) with p = 2 pi u and t = pi v."""
    oh, ow = out_w // 2, out_w
    u, v = (np.arange(ow) + 0.5) / ow, (np.arange(oh) + 0.5) / oh
    p, t = np.meshgrid(2 * math.pi * u, math.pi * v)
    d = np.stack([np.sin(t) * np.sin(p), np.cos(t), -np.sin(t) * np.cos(p)], -1)
    d_img = _rot_y(world_to_frame(d, up), -math.radians(yaw_deg))
    us, vs = dir_to_equirect(d_img)
    k = max(1, disp.shape[1] // out_w)
    if k > 1:
        disp = _block_mean(disp, k)
    return _bilinear_equirect(disp, us, vs)


def _bilinear_equirect(disp: np.ndarray, us: np.ndarray, vs: np.ndarray) -> np.ndarray:
    """The panorama (display values, row 0 = up) read at equirect coordinates, smoothly (wrapping sideways)."""
    sh, sw, _ = disp.shape
    col = us * sw - 0.5
    row = np.clip((1.0 - vs) * sh - 0.5, 0, sh - 1)
    c0 = np.floor(col).astype(int)
    r0 = np.clip(np.floor(row).astype(int), 0, sh - 2)
    fx, fy = (col - c0)[..., None], (row - r0)[..., None]
    c0w, c1w = c0 % sw, (c0 + 1) % sw
    out = (disp[r0, c0w] * (1 - fx) * (1 - fy) + disp[r0, c1w] * fx * (1 - fy)
           + disp[r0 + 1, c0w] * (1 - fx) * fy + disp[r0 + 1, c1w] * fx * fy)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def sky_view(disp: np.ndarray, up: str, yaw_deg: float, dirs: np.ndarray, blur: float = 0.0) -> np.ndarray:
    """What the sky shows along each of `dirs` (h x w x 3 world directions): the panorama at its own resolution, so a large
    one stays sharp. `blur` is the Environment panel's *Sky blur*: the same smaller-picture-smoothly-enlarged softening the
    normal view applies to its skybox (a width of SKY_TEX_W x (1 - 0.94 x blur)); 0 means no softening at all."""
    sw = disp.shape[1]
    if blur > 0.0:
        target = min(sw, max(64, int(SKY_TEX_W * (1.0 - 0.94 * float(blur))) // 2 * 2))
        k = max(1, sw // target)
        if k > 1:
            disp = _block_mean(disp, k)
    d = _rot_y(world_to_frame(dirs, up), -math.radians(yaw_deg))
    us, vs = dir_to_equirect(d)
    return _bilinear_equirect(disp, us, vs)


def hemisphere_envmap(env: dict, up: str, ambient: float = 1.0, out_w: int = 128) -> np.ndarray:
    """The sky/equator/ground ambient colours as an equirectangular float image for the path tracer (same layout as
    mitsuba_envmap): equator colour at the horizon, sky colour overhead, ground colour below, all times `ambient`.
    The blend is the one the shaded view uses: mix(mix(equator, sky, up), ground, down)."""
    oh, ow = out_w // 2, out_w
    u, v = (np.arange(ow) + 0.5) / ow, (np.arange(oh) + 0.5) / oh
    p, t = np.meshgrid(2 * math.pi * u, math.pi * v)
    d = np.stack([np.sin(t) * np.sin(p), np.cos(t), -np.sin(t) * np.cos(p)], -1)
    h = world_to_frame(d, up)[..., 1:2]
    col = lambda key: np.asarray(env[key], np.float64) * float(ambient)
    hp, hn = np.maximum(h, 0.0), np.maximum(-h, 0.0)
    out = (1 - hn) * ((1 - hp) * col("equator") + hp * col("sky")) + hn * col("ground")
    return out.astype(np.float32)


def numpy_to_vtk_image(arr: np.ndarray, reuse: "vtkImageData | None" = None):
    """uint8 HxWxC (row 0 = top) -> vtkImageData (VTK rows run bottom to top). With `reuse` of the same width and
    height, this overwrites that image's existing pixel buffer in place instead of building a new vtkImageData and
    a new scalar array -- worth it for a texture refreshed every frame (the skybox while the sky turns with the
    camera): swapping in a whole new vtkImageData each time makes VTK treat the texture's input as newly connected,
    which some GPU drivers answer by tearing down and recreating the GL texture object from scratch rather than
    just re-uploading its pixels, and that churn costs the same every frame regardless of how small the image is."""
    h, w, c = arr.shape
    flat = np.ascontiguousarray(arr[::-1]).reshape(-1, c)
    if reuse is not None:
        dims = reuse.GetDimensions()
        vtk_arr = reuse.GetPointData().GetScalars()
        if (dims[0], dims[1]) == (w, h) and vtk_arr is not None \
                and vtk_arr.GetNumberOfTuples() == flat.shape[0] and vtk_arr.GetNumberOfComponents() == c:
            numpy_support.vtk_to_numpy(vtk_arr)[:] = flat
            reuse.Modified()
            return reuse
    img = reuse if reuse is not None else vtkImageData()
    img.SetDimensions(w, h, 1)
    img.GetPointData().SetScalars(numpy_support.numpy_to_vtk(flat, deep=True))
    return img


PANO_THUMB_W = 224


def panorama_thumbnail(disp: np.ndarray, w: int = PANO_THUMB_W) -> np.ndarray:
    """A small uint8 RGB preview (w x w/2) of the tone-mapped panorama: averages blocks of pixels, so it stays smooth."""
    h, wd = disp.shape[:2]
    oh = max(1, w // 2)
    ys = np.linspace(0, h, oh + 1).astype(int)
    xs = np.linspace(0, wd, w + 1).astype(int)
    out = np.empty((oh, w, 3), np.float32)
    rows = np.add.reduceat(disp[..., :3].astype(np.float32), ys[:-1], axis=0) / np.maximum(np.diff(ys), 1)[:, None, None]
    out[:] = np.add.reduceat(rows, xs[:-1], axis=1) / np.maximum(np.diff(xs), 1)[None, :, None]
    return np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)


def blob_texture_array(n: int = 128) -> np.ndarray:
    u = np.linspace(-1.0, 1.0, n)
    r = np.hypot(*np.meshgrid(u, u))
    alpha = (1.0 - np.clip(r, 0.0, 1.0)) ** 2
    out = np.zeros((n, n, 4), np.uint8)
    out[..., 3] = (alpha * 255).astype(np.uint8)
    return out


def floor_texture_array(color, n: int = 256) -> np.ndarray:
    """The ground floor: one flat colour (0..1 RGB), solid in the middle and fading smoothly to nothing at the rim."""
    u = np.linspace(-1.0, 1.0, n)
    r = np.hypot(*np.meshgrid(u, u))
    t = np.clip((r - 0.25) / 0.75, 0.0, 1.0)
    alpha = 1.0 - t * t * (3.0 - 2.0 * t)                  # smoothstep: no visible ring where the fade starts
    out = np.empty((n, n, 4), np.uint8)
    out[..., :3] = (np.clip(np.asarray(color, float), 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    out[..., 3] = (alpha * 255.0 + 0.5).astype(np.uint8)
    return out


def _sh_expr(k, v: str) -> str:
    """GLSL for the nine-coefficient light along the panorama-frame direction v (a vec3 variable)."""
    kk = [_vec3(k[i]) for i in range(9)]
    return (f"{kk[0]} + {kk[1]} * {v}.y + {kk[2]} * {v}.z + {kk[3]} * {v}.x\n"
            f"    + {kk[4]} * ({v}.x * {v}.y) + {kk[5]} * ({v}.y * {v}.z)\n"
            f"    + {kk[6]} * (3.0 * {v}.z * {v}.z - 1.0) + {kk[7]} * ({v}.x * {v}.z)\n"
            f"    + {kk[8]} * ({v}.x * {v}.x - {v}.y * {v}.y)")


def _to_pano_frame(rot, src: str, dst: str) -> str:
    """GLSL: from a view-space direction (src) to the panorama's frame (dst); needs envAxX/Y/Z."""
    return (f"  vec3 {dst}W = vec3(dot({src}, envAxX), dot({src}, envAxY), dot({src}, envAxZ));\n"
            f"  vec3 {dst} = vec3(dot({_vec3(rot[0])}, {dst}W), dot({_vec3(rot[1])}, {dst}W), "
            f"dot({_vec3(rot[2])}, {dst}W));\n")


PBR_MIN_ROUGHNESS = 0.06
SUN_LINEAR_FROM = 0.15           # the sun highlight of a surface that reflects little is added in linear light (as a real display
SUN_LINEAR_TO = 0.45             # shows it), fully below the first value of its reflectivity F0 and not at all above the second
PBR_REFLECTION_GAIN = 1.8        # brightness of the colourless reflection and highlights (texture brightness unaffected)
PBR_METAL_TINT_GAIN = 1.2        # brightness of the part of the reflection tinted by the material (metals)


def _uv_glsl(xf) -> str:
    """GLSL for a map's texture coordinates: the mesh's, or corrected by six numbers (see formats.uv_correction)."""
    if not xf:
        return "tcoordVCVSOutput"
    a, b, c, d, e, f = (float(x) for x in xf)
    return (f"vec2({a:.6f} * tcoordVCVSOutput.x + {b:.6f} * tcoordVCVSOutput.y + {c:.6f}, "
            f"{d:.6f} * tcoordVCVSOutput.x + {e:.6f} * tcoordVCVSOutput.y + {f:.6f})")


_PBR_DEBUG = {"sunlit": "envSunLit * 3.0", "nl": "vec3(envNL)", "sundir": "envSun * 0.5 + 0.5", "up": "envUp * 0.5 + 0.5",
              "refl": "envRefl", "specamb": "envSpecAmb * 3.0", "normal": "envN * 0.5 + 0.5", "axx": "envAxX * 0.5 + 0.5"}


def _pbr_debug_code() -> str:
    """Developer aid: with the environment variable GK_PBR_DEBUG set to one of _PBR_DEBUG's names the shaded PBR view paints that
    one value instead of the lit colour (for finding out what the shader really computes). Empty when unset (the normal case)."""
    name = os.environ.get("GK_PBR_DEBUG", "").strip().lower()
    if not name:                                  # or a file pbr_debug.txt beside the program (the renders of the AI tools cannot see variables)
        for folder in (Path(sys.executable).parent, Path(__file__).resolve().parent):
            try:
                name = (folder / "pbr_debug.txt").read_text(encoding="utf-8").strip().lower()
            except OSError:
                continue
            break
    return f"  envCol = {_PBR_DEBUG[name]};\n" if name in _PBR_DEBUG else ""



def env_shader_code(env: dict, sun_frame, view_locked: bool = False, ao: bool = False,
                    sh=None, up_axis: str = "Y", pbr=None, tex_refl: bool = False, mr=None, ao_map: float = 0.0, ao_xf=None, mr_xf=None, tex_albedo: bool = False) -> str:
    """Hemispheric ambient + one sun, as GLSL for the 'Light::Impl' slot (literals only).
    World-up and the sun come from two VTK scene lights (lightDirectionVC0 / 1), so they stay
    fixed in the world as the camera orbits. view_locked=True is the fallback that keeps them
    fixed relative to the screen instead. ao=True multiplies the ambient light by a per-vertex 'fake AO'
    (gkAOv: x = crease amount, y = height 0 at the bottom .. 1 at the top of the model).
    sh = (diffuse coefficients, 3x3 world->panorama matrix[, radiance coefficients]).
    pbr = (metallic, roughness) of one material; with env['pbr'] on, the surface gets a GGX sun highlight,
    Fresnel and a blurred reflection of the sky instead of the plain Phong-like highlight.
    tex_refl = the actor carries the small reflection map as a texture named 'gkRefl' (VTK declares the sampler):
    smooth surfaces then reflect the real panorama, and rough ones fade to the nine-number blur.
    mr = (metallic factor, roughness factor) of a material whose metallic-roughness map ('materialTex', green =
    roughness, blue = metallic) is read per pixel instead of using the map's average (needs texture coordinates).
    ao_map = strength (0..1) of an ambient occlusion map carried as a texture named 'aoTex' (red channel): it darkens the
    AMBIENT light (and the ambient reflection) only, never the sun, the glow or the sun highlight (needs texture coordinates).
    tex_albedo = the actor's colour texture is read here (the sampler VTK names 'actortexture') and the caller drops VTK's own multiply of the finished colour
    by that texture (see takes_albedo_here): otherwise VTK would multiply the reflections and the sun highlight by the colour too, which
    crushes them on dark paint, rubber and the like. Only used with the PBR look."""
    amb = env["ambient"]

    def col(key):
        return _vec3([v * amb for v in env[key]])
    sun = [v * env["sun_int"] for v in env["sun_color"]]
    if view_locked:
        up_src, sun_src = "vec3(0.0, 1.0, 0.0)", f"normalize({_vec3(sun_frame)})"
    else:
        up_src, sun_src = "normalize(-lightDirectionVC0)", "normalize(-lightDirectionVC1)"
    expo = 2.0 ** float(env.get("exposure", 0.0))
    tone = {"reinhard": "  envCol = envCol * (1.0 + envCol * 0.25) / (1.0 + envCol);\n",
            "aces": ("  envCol = (envCol * (2.51 * envCol + 0.03)) / "
                     "(envCol * (2.43 * envCol + 0.59) + 0.14);\n")}.get(env.get("tonemap"), "")
    use_pbr = pbr is not None and bool(env.get("pbr", False))
    mix = float(env.get("pano_light", 0.0))
    sh_diffuse = sh is not None and mix > 0 and not view_locked
    sh_refl = use_pbr and sh is not None and len(sh) > 2 and sh[2] is not None and not view_locked
    sh_code = ""
    if sh_diffuse or sh_refl:
        # Light 2 points along world +X, light 0 along 'up'.
        rot = np.asarray(sh[1], float)
        if up_axis == "Z":
            sh_code = "  vec3 envAxZ = envUp;\n  vec3 envAxX = normalize(-lightDirectionVC2);\n  vec3 envAxY = cross(envAxZ, envAxX);\n"
        else:
            sh_code = "  vec3 envAxY = envUp;\n  vec3 envAxX = normalize(-lightDirectionVC2);\n  vec3 envAxZ = cross(envAxX, envAxY);\n"
    if sh_diffuse:
        k = np.asarray(sh[0], float)
        sh_code += (_to_pano_frame(rot, "envN", "envNF")
                    + f"  vec3 envIrr = {_sh_expr(k, 'envNF')};\n"
                    + f"  envAmb = mix(envAmb, max(envIrr, vec3(0.0)) * {amb:.4f}, {min(mix, 1.0):.4f});\n")
    s = float(env.get("ao_strength", 0.6))
    ao_code = (f"  float envAO = (1.0 - {s:.4f} * gkAOv.x) * "
               f"(1.0 - 0.5 * {s:.4f} * (1.0 - gkAOv.y) * (1.0 - gkAOv.y));\n"
               "  envAmb *= envAO;\n") if ao else ""
    ao_map_code = (f"  float envAOmap = mix(1.0, clamp(texture(aoTex, {_uv_glsl(ao_xf)}).r, 0.0, 1.0), {min(max(float(ao_map), 0.0), 1.0):.4f});\n"
                   "  envAmb *= envAOmap;\n") if ao_map > 0.0 else ""
    head = f"""
  vec3 envN = normalize(normalVCVSOutput);
  if (!gl_FrontFacing) envN = -envN;
  vec3 envUp = {up_src};
  vec3 envSun = {sun_src};
  float envH = dot(envN, envUp);
  vec3 envAmb = mix(mix({col('equator')}, {col('sky')}, max(envH, 0.0)), {col('ground')}, max(-envH, 0.0));
{sh_code}{ao_code}{ao_map_code}"""
    if not use_pbr:
        return head + f"""  float envNL = max(dot(envN, envSun), 0.0);
  vec3 envHalf = normalize(envSun + vec3(0.0, 0.0, 1.0));
  float envSpec = pow(max(dot(envN, envHalf), 0.0), 32.0) * step(0.001, envNL);
  vec3 envCol = diffuseColor * (envAmb + {_vec3(sun)} * envNL)
              + {_vec3(env['sun_color'])} * (envSpec * {env['highlight'] * env['sun_int']:.4f});
  envCol *= {expo:.4f};
{tone}  fragOutput0 = vec4(clamp(envCol, 0.0, 1.0), opacity);
"""
    metal = min(max(float(pbr[0]), 0.0), 1.0)
    rough = min(max(float(pbr[1]), PBR_MIN_ROUGHNESS), 1.0)
    pix = mr is not None
    t_blend = min(max((rough - REFL_SH_FROM) / (REFL_SH_TO - REFL_SH_FROM), 0.0), 1.0)
    t_blend = t_blend * t_blend * (3.0 - 2.0 * t_blend)
    if pix and sh_refl and tex_refl:               # roughness changes per pixel: blend and blur level in the shader
        sh_part = f"max({_sh_expr(sh_gloss(sh[2], 1.0), 'envRF')}, vec3(0.0))"
        refl = (_to_pano_frame(rot, "envRefV", "envRF")
                + "  vec2 envRuv = vec2(0.5 + atan(envRF.z, envRF.x) * 0.15915494, "
                  "0.5 + asin(clamp(envRF.y, -1.0, 1.0)) * 0.31830989);\n"
                + f"  vec3 envRtex = textureLod(gkRefl, envRuv, {REFL_MAX_LOD:.4f} * envRough).rgb;\n"
                + f"  vec3 envRefl = mix(envRtex, {sh_part}, smoothstep({REFL_SH_FROM:.4f}, {REFL_SH_TO:.4f}, envRough)) "
                  f"* {amb:.4f};\n")
    elif sh_refl and tex_refl and t_blend < 0.999:
        sh_part = f"max({_sh_expr(sh_gloss(sh[2], rough), 'envRF')}, vec3(0.0))"
        refl = (_to_pano_frame(rot, "envRefV", "envRF")
                + "  vec2 envRuv = vec2(0.5 + atan(envRF.z, envRF.x) * 0.15915494, "
                  "0.5 + asin(clamp(envRF.y, -1.0, 1.0)) * 0.31830989);\n"
                + f"  vec3 envRtex = textureLod(gkRefl, envRuv, {REFL_MAX_LOD * rough:.4f}).rgb;\n"
                + (f"  vec3 envRefl = mix(envRtex, {sh_part}, {t_blend:.4f}) * {amb:.4f};\n" if t_blend > 0.001
                   else f"  vec3 envRefl = envRtex * {amb:.4f};\n"))
    elif sh_refl:
        refl = (_to_pano_frame(rot, "envRefV", "envRF")
                + f"  vec3 envRefl = max({_sh_expr(sh_gloss(sh[2], rough), 'envRF')}, vec3(0.0)) * {amb:.4f};\n")
    else:                                         # no panorama: reflect the three-colour sky
        refl = (f"  float envRh = dot(envRefV, envUp);\n"
                f"  vec3 envRefl = mix(mix({col('equator')}, {col('sky')}, max(envRh, 0.0)), "
                f"{col('ground')}, max(-envRh, 0.0));\n"
                + (f"  envRefl = mix(envRefl, {col('equator')}, 0.6 * envRough * envRough);\n" if pix else
                   f"  envRefl = mix(envRefl, {col('equator')}, {0.6 * rough * rough:.4f});\n"))
    spec_ao = "  envSpecAO = envAO;\n" if ao else ""
    if pix:
        rough_metal = (f"  vec3 envMR = texture(materialTex, {_uv_glsl(mr_xf)}).rgb;\n"
                       f"  float envRough = clamp({min(max(float(mr[1]), 0.0), 1.0):.4f} * envMR.g, {PBR_MIN_ROUGHNESS:.4f}, 1.0);\n"
                       f"  float envMetal = clamp({min(max(float(mr[0]), 0.0), 1.0):.4f} * envMR.b, 0.0, 1.0);")
    else:
        rough_metal = f"  float envRough = {rough:.4f};\n  float envMetal = {metal:.4f};"
    spec_map = "  envSpecAO *= envAOmap;\n" if ao_map > 0.0 else ""
    alb_code = ("  vec4 envTc = texture(actortexture, tcoordVCVSOutput);\n  vec3 envAlb = diffuseColor * envTc.rgb;\n" if tex_albedo
                else "  vec4 envTc = vec4(1.0);\n  vec3 envAlb = diffuseColor;\n")
    return head + f"""  float envSpecAO = 1.0;
{spec_ao}{spec_map}  float envNL = max(dot(envN, envSun), 0.0);
{rough_metal}
{alb_code}  vec3 envF0 = mix(vec3(0.04), envAlb, envMetal);
  vec3 envDiff = envAlb * (1.0 - envMetal);
  vec3 envV = vec3(0.0, 0.0, 1.0);
  float envNV = max(dot(envN, envV), 0.001);
  vec3 envRefV = reflect(-envV, envN);
{refl}  vec4 envC0 = vec4(-1.0, -0.0275, -0.572, 0.022);
  vec4 envC1 = vec4(1.0, 0.0425, 1.04, -0.04);
  vec4 envRr = envRough * envC0 + envC1;
  float envA004 = min(envRr.x * envRr.x, exp2(-9.28 * envNV)) * envRr.x + envRr.y;
  vec2 envAB = vec2(-1.04, 1.04) * envA004 + envRr.zw;
  vec3 envWhiteRefl = envRefl * (vec3(0.04) * envAB.x + vec3(envAB.y));
  vec3 envTintRefl = envRefl * (max(envF0 - vec3(0.04), vec3(0.0)) * envAB.x);
  vec3 envSpecAmb = envWhiteRefl * (envSpecAO * {PBR_REFLECTION_GAIN:.4f})
                  + envTintRefl * (envSpecAO * {PBR_METAL_TINT_GAIN:.4f});
  vec3 envHv = normalize(envSun + envV);
  float envNH = max(dot(envN, envHv), 0.0);
  float envVH = max(dot(envV, envHv), 0.0);
  float envAl = envRough * envRough;
  float envAl2 = envAl * envAl;
  float envDd = envNH * envNH * (envAl2 - 1.0) + 1.0;
  float envD = envAl2 / (3.14159265 * envDd * envDd);
  float envK = (envRough + 1.0) * (envRough + 1.0) / 8.0;
  float envG = (envNL / (envNL * (1.0 - envK) + envK)) * (envNV / (envNV * (1.0 - envK) + envK));
  vec3 envFs = envF0 + (1.0 - envF0) * pow(1.0 - envVH, 5.0);
  vec3 envSunSpec = min(envFs * (envD * envG / max(4.0 * envNL * envNV, 0.001)), vec3(8.0));
  vec3 envCol = envDiff * (envAmb + {_vec3(sun)} * envNL) + envSpecAmb;
  vec3 envSunLit = {_vec3(env['sun_color'])} * (envSunSpec * {env['sun_int'] * 4.0 * env['highlight']:.4f} * envNL);
  float envDark = 1.0 - smoothstep({SUN_LINEAR_FROM:.4f}, {SUN_LINEAR_TO:.4f}, dot(envF0, vec3(0.3333)));
  envCol = mix(envCol + envSunLit, pow(pow(max(envCol, vec3(0.0)), vec3(2.2)) + envSunLit, vec3(0.454545)), envDark);
  envCol *= {expo:.4f};
{tone}{_pbr_debug_code()}  fragOutput0 = vec4(clamp(envCol, 0.0, 1.0), opacity * envTc.a);
"""


def takes_albedo_here(env: dict, pbr, tex_albedo: bool) -> bool:
    """True when env_shader_code(...) with these arguments reads the colour texture itself, so VTK's own multiply by it (the shader
    slot //VTK::TCoord::Impl) must be dropped."""
    return bool(tex_albedo and pbr is not None and env.get("pbr", False))


class EnvironmentPanel(QWidget):
    """Floating panel for the environment: panorama, three ambient colours, sun and shadow."""
    changed = Signal(object)
    load_requested = Signal(str)
    fit_requested = Signal()
    clear_requested = Signal()
    preset_loaded = Signal(object, str, str)      # env, missing panorama name, preset name
    builtin_requested = Signal(str)
    floor_offset_changed = Signal(float)           # the floor height offset box (this model only, not part of the saved settings)

    def __init__(self, parent, env: dict, pano_path: str = "", preview=None):
        super().__init__(parent)
        self._preview = preview                 # () -> small RGB array of the loaded panorama, or None
        self.setWindowTitle("Environment")
        self.setMinimumWidth(300)
        self.settings = app_settings()
        self.env = copy.deepcopy(env)
        self._checks: dict = {}
        self._sliders: dict = {}
        self._ground_tips: dict = {}              # each ground control's own tooltip, put back when the floor is ticked
        self._labels: dict = {}
        self._row_labels: dict = {}
        self._color_btns: dict = {}
        self._has_pano = bool(pano_path)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self.changed.emit(copy.deepcopy(self.env)))

        root = QVBoxLayout(self)
        root.setSpacing(8)
        row = QHBoxLayout()
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Light preset"))
        self.preset_box = QComboBox()
        self.preset_box.addItem("Choose…")
        self.preset_box.addItems(list(ENV_BUILTIN_PRESETS))
        self.preset_box.activated.connect(self._builtin_chosen)
        prow.addWidget(self.preset_box, 1)
        root.addLayout(prow)
        for text, fn in (("Load panorama…", self.load_pano),
                         ("Fit lighting to panorama", lambda _=False: self.fit_requested.emit()),
                         ("Clear panorama", lambda _=False: self.clear_requested.emit())):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        root.addLayout(row)
        self.pano_thumb = QLabel("")
        self.pano_thumb.setFixedSize(PANO_THUMB_W, PANO_THUMB_W // 2)
        self.pano_thumb.setStyleSheet(theme.frame_style())
        self.pano_thumb.hide()
        root.addWidget(self.pano_thumb, 0, Qt.AlignLeft)
        self.pano_label = QLabel("")
        self.pano_label.setObjectName("barLabel")
        self.pano_label.setWordWrap(True)
        root.addWidget(self.pano_label)
        row = QHBoxLayout()
        for text, fn in (("Load preset…", self.load_preset), ("Save preset…", self.save_preset)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)

        flags = QGridLayout()
        for i, (key, label) in enumerate((k, l) for k, l in ENV_FLAGS if k in ENV_CHECKBOX_KEYS):
            cb = QCheckBox(label)
            cb.toggled.connect(lambda on, k=key: self._flag(k, on))
            self._checks[key] = cb
            flags.addWidget(cb, i // 3, i % 3)
        root.addLayout(flags)

        grid = QGridLayout()
        for i, (key, label) in enumerate(ENV_COLORS):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, k=key, lb=label: self.pick_color(k, lb))
            self._color_btns[key] = b
            grid.addWidget(b, 0, i)
        root.addLayout(grid)

        form = QFormLayout()
        self.mode_box = QComboBox()
        self.mode_box.addItems([lab for _k, lab in SURFACE_MODES])
        self.mode_box.setToolTip("Off: VTK's plain shading. Standard: sky, sun and shadows with a simple highlight. "
                                 "PBR: also uses each material's metallic and roughness (glTF) with sky reflections.")
        self.mode_box.currentIndexChanged.connect(self._mode_changed)
        form.addRow("Surface lighting", self.mode_box)
        self.tone_box = QComboBox()
        self.tone_box.addItems([lab for _k, lab in TONEMAPS])
        self.tone_box.currentIndexChanged.connect(self._tone_changed)
        form.addRow("Tone mapping", self.tone_box)
        for key, label, lo, hi, step, dec in ENV_SLIDERS:
            s = QSlider(Qt.Horizontal)
            s.setRange(round(lo / step), round(hi / step))
            lab = QLabel("")
            lab.setFixedWidth(48)
            s.valueChanged.connect(lambda v, k=key, st=step, d=dec: self._slider_changed(k, v * st, d))
            holder = QHBoxLayout()
            holder.addWidget(s, 1)
            holder.addWidget(lab)
            row_label = QLabel(label)
            if key == "floor_rough":
                self._add_ground_rows(form)
            form.addRow(row_label, holder)
            self._row_labels[key] = row_label
            self._sliders[key] = (s, step, dec)
            self._labels[key] = lab
        self.floor_off = QDoubleSpinBox()
        self.floor_off.setDecimals(3)
        self.floor_off.setRange(-1e6, 1e6)
        self.floor_off.setSingleStep(0.01)
        self.floor_off.setKeyboardTracking(False)
        self._floor_off_tip = ("Raises (+) or lowers (-) the ground floor, grid and shadow, in the model's own units. 0 puts them on "
                                  "the model's lowest point (or, in a pack of many parts, on the level most of them stand at). "
                                  "Only for the model that is open: it is not saved.")
        self.floor_off.setToolTip(self._floor_off_tip)
        self.floor_off.valueChanged.connect(self.floor_offset_changed.emit)
        self._floor_off_row = QHBoxLayout()
        self._floor_off_row.addWidget(self.floor_off, 1)
        zero = QPushButton("0")
        zero.setFixedWidth(32)
        zero.setToolTip("Back to the automatic height")
        zero.clicked.connect(lambda _=False: self.floor_off.setValue(0.0))
        self._floor_off_row.addWidget(zero)
        self._floor_off_label = QLabel("Floor height offset")
        form.addRow(self._floor_off_label, self._floor_off_row)
        root.addLayout(form)

        row = QHBoxLayout()
        reset = QPushButton("Reset")
        reset.clicked.connect(self.reset)
        row.addWidget(reset)
        row.addStretch(1)
        root.addLayout(row)
        root.addStretch(1)
        self.set_env(self.env, pano_path)

    def set_floor_offset(self, value: float, step: float = 0.01):
        """Show the open model's floor offset (and a step that suits its size) without sending it back."""
        self.floor_off.blockSignals(True)
        self.floor_off.setSingleStep(max(float(step), 1e-6))
        self.floor_off.setValue(float(value))
        self.floor_off.blockSignals(False)

    def _add_ground_rows(self, form):
        """The ground material pulldown and the ground colour, above the roughness and reflectivity sliders."""
        self.ground_box = QComboBox()
        self.ground_box.addItems([v[0] for v in ground_material.GROUND_MATERIALS.values()] + ["Custom"])
        self.ground_box.setToolTip("The ground floor's material. Reflections show in the path-traced view (Look > Path-traced view); "
                                   "the normal view shows the colour only. Changing the colour, roughness or reflectivity makes it Custom.")
        self.ground_box.currentIndexChanged.connect(self._ground_chosen)
        self._ground_label = QLabel("Ground material")
        form.addRow(self._ground_label, self.ground_box)
        self.ground_color_btn = QPushButton("")
        self.ground_color_btn.setToolTip("The floor's colour. Automatic follows the panorama's own floor colour.")
        self.ground_color_btn.clicked.connect(self._ground_pick_color)
        self.ground_auto_btn = QPushButton("Auto")
        self.ground_auto_btn.setFixedWidth(48)
        self.ground_auto_btn.setToolTip("Back to the colour of the panorama's floor")
        self.ground_auto_btn.clicked.connect(self._ground_auto_color)
        row = QHBoxLayout()
        row.addWidget(self.ground_color_btn, 1)
        row.addWidget(self.ground_auto_btn)
        self._ground_color_label = QLabel("Ground colour")
        form.addRow(self._ground_color_label, row)

    def _sync_ground_widgets(self):
        """Show the settings' ground material, colour and sliders without sending anything back."""
        key = self.env.get("floor_material") if self.env.get("floor_material") in ground_material.GROUND_MATERIALS else None
        idx = list(ground_material.GROUND_MATERIALS).index(key) if key else len(ground_material.GROUND_MATERIALS)
        self.ground_box.blockSignals(True)
        self.ground_box.setCurrentIndex(idx)
        self.ground_box.blockSignals(False)
        for k in ("floor_rough", "floor_reflect"):
            self._set_slider(k, float(self.env.get(k, 0.0)))
        c = ground_material.color_override(self.env)
        if c is None:
            self.ground_color_btn.setText("Automatic (from the panorama)")
            self.ground_color_btn.setStyleSheet("")
        else:
            lum = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
            self.ground_color_btn.setText("")
            self.ground_color_btn.setStyleSheet(
                f"background:rgb({int(c[0] * 255)},{int(c[1] * 255)},{int(c[2] * 255)});"
                f"color:{'#101418' if lum > 0.55 else '#f2f5f8'};border:1px solid #3a4656;")

    def _ground_changed_by_hand(self):
        """A colour or slider was changed: the material is the preset that matches, else Custom."""
        self.env["floor_material"] = ground_material.preset_for(self.env)
        self._sync_ground_widgets()
        self._touched()

    def _ground_chosen(self, index: int):
        keys = ground_material.keys()
        if index < len(keys):
            ground_material.apply_material(self.env, keys[index])
        else:
            self.env["floor_material"] = ground_material.GROUND_CUSTOM
        self._sync_ground_widgets()
        self._touched()

    def _ground_pick_color(self):
        c0 = ground_material.color_override(self.env) or self._ground_auto_guess()
        c = QColorDialog.getColor(QColor.fromRgbF(c0[0], c0[1], c0[2]), self, "Ground colour")
        if c.isValid():
            self.env["floor_color"] = [c.redF(), c.greenF(), c.blueF()]
            self._ground_changed_by_hand()

    def _ground_auto_guess(self) -> list:
        return [float(x) for x in self.env.get("ground", [0.4, 0.4, 0.4])]

    def _ground_auto_color(self):
        self.env["floor_color"] = None
        self._ground_changed_by_hand()

    def set_env(self, env: dict, pano_path=None):
        self.env = copy.deepcopy(env)
        for key, cb in self._checks.items():
            cb.blockSignals(True)
            cb.setChecked(bool(self.env[key]))
            cb.blockSignals(False)
        for key in self._sliders:
            self._set_slider(key, self.env[key])
        self._sync_ground_widgets()
        self.mode_box.blockSignals(True)
        self.mode_box.setCurrentIndex([k for k, _l in SURFACE_MODES].index(surface_mode(self.env)))
        self.mode_box.blockSignals(False)
        self.tone_box.blockSignals(True)
        self.tone_box.setCurrentIndex(max(0, [k for k, _l in TONEMAPS].index(self.env.get("tonemap", "none"))))
        self.tone_box.blockSignals(False)
        for key in self._color_btns:
            self._style_color(key)
        if pano_path is not None:
            self._has_pano = bool(pano_path)
        self._sync_enabled()
        if pano_path is not None:
            self.pano_label.setText(f"Panorama: {Path(pano_path).name}" if pano_path else
                                    "No panorama loaded: using the three colours below.")
            self._refresh_thumb(pano_path)

    def _refresh_thumb(self, pano_path: str):
        """Show a small preview of the loaded panorama above its file name (hidden when there is none)."""
        arr = None
        if pano_path and self._preview is not None:
            try:
                arr = self._preview()
            except Exception:
                arr = None
        if arr is None:
            self.pano_thumb.hide()
            self.pano_thumb.setToolTip("")
            return
        arr = np.ascontiguousarray(arr)
        h, w = arr.shape[:2]
        self.pano_thumb.setPixmap(QPixmap.fromImage(QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()))
        self.pano_thumb.setToolTip(str(pano_path))
        self.pano_thumb.show()

    def set_pano_path(self, pano_path: str):
        """Update only the panorama name and what depends on it (the panorama can load after the panel was built,
        for example when it is restored from the saved settings)."""
        self._has_pano = bool(pano_path)
        self._sync_enabled()
        self.pano_label.setText(f"Panorama: {Path(pano_path).name}" if pano_path else
                                "No panorama loaded: using the three colours below.")
        self._refresh_thumb(pano_path)

    def _builtin_chosen(self, index: int):
        if index > 0:
            self.builtin_requested.emit(self.preset_box.itemText(index))
        self.preset_box.setCurrentIndex(0)

    def _mode_changed(self, index: int):
        set_surface_mode(self.env, SURFACE_MODES[index][0])
        self._sync_enabled()
        self._touched()

    def _tone_changed(self, index: int):
        self.env["tonemap"] = TONEMAPS[index][0]
        self._touched()

    def _set_slider(self, key: str, value: float):
        s, step, dec = self._sliders[key]
        s.blockSignals(True)
        s.setValue(round(value / step))
        s.blockSignals(False)
        self._labels[key].setText(f"{value:.{dec}f}")

    def _style_color(self, key: str):
        c = self.env[key]
        lum = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
        self._color_btns[key].setStyleSheet(
            f"background:rgb({int(c[0] * 255)},{int(c[1] * 255)},{int(c[2] * 255)});"
            f"color:{'#101418' if lum > 0.55 else '#f2f5f8'};border:1px solid #3a4656;")

    def _touched(self):
        self._timer.start(120)

    def _flag(self, key: str, on: bool):
        self.env[key] = bool(on)
        self._sync_enabled()
        self._touched()

    def _sync_enabled(self):
        """Sliders that do nothing in the current state are greyed out."""
        lit = bool(self.env.get("lighting"))
        self._checks["fake_ao"].setEnabled(lit)
        self._checks["fake_ao"].setToolTip("" if lit else "Needs Surface lighting (Standard or PBR)")
        fl = bool(self.env.get("floor"))
        for w in (self.floor_off, self._floor_off_label):
            w.setEnabled(fl)
            w.setToolTip(self._floor_off_tip if fl else "Needs Ground floor ticked")
        for w in (self._sliders["floor_size"][0], self._labels["floor_size"], self._row_labels["floor_size"],
                  self._sliders["floor_rough"][0], self._labels["floor_rough"], self._row_labels["floor_rough"],
                  self._sliders["floor_reflect"][0], self._labels["floor_reflect"], self._row_labels["floor_reflect"],
                  self.ground_box, self._ground_label, self.ground_color_btn, self.ground_auto_btn, self._ground_color_label):
            self._ground_tips.setdefault(w, w.toolTip())
            w.setEnabled(fl)
            w.setToolTip(self._ground_tips[w] if fl else "Needs Ground floor ticked")
        for key, on, tip in (
                ("pano_light", self._has_pano and lit,
                 "Needs a loaded panorama (Load panorama…)" if lit else "Needs Surface lighting (Standard or PBR)"),
                ("ao_strength", lit, "Needs Surface lighting (Standard or PBR)")):
            if key in self._sliders:
                s = self._sliders[key][0]
                for w in (s, self._labels[key], self._row_labels[key]):
                    w.setEnabled(on)              # the dark style greys out disabled sliders and labels
                    w.setToolTip("" if on else tip)

    def _slider_changed(self, key: str, value: float, dec: int):
        if key == "yaw" and self.env.get("path"):          # keep the sun glued to the image
            az = (self.env["sun_az"] + (value - self.env["yaw"]) + 180.0) % 360.0 - 180.0
            self.env["sun_az"] = az
            self._set_slider("sun_az", az)
        self.env[key] = value
        self._labels[key].setText(f"{value:.{dec}f}")
        if key in ("floor_rough", "floor_reflect"):
            self._ground_changed_by_hand()
            return
        self._touched()

    def pick_color(self, key: str, label: str):
        c0 = self.env[key]
        c = QColorDialog.getColor(QColor.fromRgbF(c0[0], c0[1], c0[2]), self, f"{label} colour")
        if c.isValid():
            self.env[key] = [c.redF(), c.greenF(), c.blueF()]
            self._style_color(key)
            self._touched()

    def _preset_dir(self) -> str:
        d = str(self.settings.value("env_dir", ""))
        return d if d and os.path.isdir(d) else (
            QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home()))

    def load_preset(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Load environment preset", self._preset_dir(),
                                            "Environment preset (*.json)")
        if not fn:
            return
        self.settings.setValue("env_dir", os.path.dirname(fn))
        try:
            with open(fn, "r", encoding="utf-8") as f:
                env, missing, name = preset_to_env(json.load(f), os.path.dirname(fn))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Environment preset", f"Could not load this preset.\n\n{e}")
            return
        self.preset_loaded.emit(env, missing, name or Path(fn).stem)

    def save_preset(self):
        safe = "".join(ch for ch in (self.env.get("name") or "Environment") if ch.isalnum() or ch in " -_")
        fn, _ = QFileDialog.getSaveFileName(self, "Save environment preset",
                                            os.path.join(self._preset_dir(), f"{safe.strip() or 'Environment'}.json"),
                                            "Environment preset (*.json)")
        if not fn:
            return
        if not fn.lower().endswith(".json"):
            fn += ".json"
        self.settings.setValue("env_dir", os.path.dirname(fn))
        try:
            with open(fn, "w", encoding="utf-8") as f:
                json.dump(env_to_preset(self.env, Path(fn).stem[:40]), f, indent=2)
        except OSError as e:
            QMessageBox.warning(self, "Environment preset", f"Could not save the preset.\n\n{e}")

    def reset(self):
        keep = {"path": self.env.get("path", ""), "enabled": self.env["enabled"]}
        self.set_env({**copy.deepcopy(ENV_DEFAULTS), **keep})
        self._touched()

    def load_pano(self):
        d = str(self.settings.value("pano_dir", ""))
        d = d if d and os.path.isdir(d) else (
            QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home()))
        fn, _ = QFileDialog.getOpenFileName(
            self, "Load an equirectangular panorama (2:1)", d,
            "Panoramas (*.hdr *.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)")
        if fn:
            self.settings.setValue("pano_dir", os.path.dirname(fn))
            self.load_requested.emit(fn)
