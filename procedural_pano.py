"""Procedural studio and sky panoramas for the built-in lighting presets.

Each preset is drawn as an equirectangular HDR image in code: smooth sky gradients plus bright soft boxes, strips and a
sun, so a metal or glossy surface reflects something with shape (a window of light, a rim strip, a sun glint) and not
just three flat colours. No files, no licences, and the values go above 1.0 like a real HDR image, which is what makes
highlights look right. Used through the path "studio:<preset name>" (see environment.read_panorama).
"""
from __future__ import annotations

import math

import numpy as np

PROC_PREFIX = "studio:"
WIDTH, HEIGHT = 1024, 512


def _grid():
    """(azimuth, elevation) in degrees for every pixel: azimuth -180..180 (0 = the image centre), elevation -90..90."""
    u = (np.arange(WIDTH) + 0.5) / WIDTH
    v = 1.0 - (np.arange(HEIGHT) + 0.5) / HEIGHT
    uu, vv = np.meshgrid(u, v)
    return (uu - 0.5) * 360.0, (vv - 0.5) * 180.0


def _wrap(a):
    return (a + 180.0) % 360.0 - 180.0


def _smooth(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _box(az, el, az0, el0, half_w, half_h, soft=0.35):
    """0..1 mask of a soft-edged rectangle centred on (az0, el0), sized in degrees (half width and half height). Width
    is stretched by 1/cos(elevation) so it stays rectangular away from the horizon."""
    stretch = 1.0 / max(math.cos(math.radians(min(abs(el0), 80.0))), 0.2)
    dx = np.abs(_wrap(az - az0)) / (half_w * stretch)
    dy = np.abs(el - el0) / half_h
    return _smooth((1.0 - np.maximum(dx, dy)) / soft)


def _disc(az, el, az0, el0, radius_deg, glow_deg):
    """A bright disc (the sun) with a soft halo; returns (core 0..1, halo 0..1)."""
    a0, e0 = math.radians(az0), math.radians(el0)
    a, e = np.radians(az), np.radians(el)
    cosang = np.sin(e) * math.sin(e0) + np.cos(e) * math.cos(e0) * np.cos(a - a0)
    ang = np.degrees(np.arccos(np.clip(cosang, -1.0, 1.0)))
    return _smooth((radius_deg - ang) / max(radius_deg * 0.3, 0.3)), np.exp(-ang / glow_deg)


def _gradient(el, zenith, horizon, ground, ground_fall=25.0):
    """Sky colour by elevation: horizon -> zenith above the horizon, and horizon -> ground below it."""
    z, h, g = (np.asarray(c, np.float32) for c in (zenith, horizon, ground))
    up = _smooth(el / 90.0 * 1.4)[..., None]
    down = _smooth(-el / ground_fall)[..., None]
    sky = h * (1.0 - up) + z * up
    return sky * (1.0 - down) + g * down


def _add(img, mask, colour, power):
    img += mask[..., None].astype(np.float32) * (np.asarray(colour, np.float32) * float(power))


def _studio_soft(az, el):
    img = _gradient(el, (0.34, 0.35, 0.38), (0.26, 0.27, 0.29), (0.07, 0.07, 0.08))
    _add(img, _box(az, el, 0, 78, 70, 14), (1.0, 0.99, 0.97), 5.0)          # big overhead softbox
    _add(img, _box(az, el, -45, 25, 24, 28), (1.0, 0.97, 0.92), 8.0)         # key light, front left
    _add(img, _box(az, el, 75, 8, 7, 40), (0.92, 0.95, 1.0), 3.0)            # fill strip, right
    _add(img, _box(az, el, 165, 5, 6, 36), (1.0, 1.0, 1.0), 4.5)             # rim strip behind
    return img


def _overcast(az, el):
    img = _gradient(el, (1.0, 1.02, 1.05), (0.62, 0.64, 0.67), (0.24, 0.24, 0.25), 18.0)
    _add(img, _box(az, el, 20, 68, 55, 20, 0.6), (1.0, 1.0, 1.0), 0.6)       # a brighter patch of cloud
    return img


def _midday_sun(az, el):
    img = _gradient(el, (0.10, 0.26, 0.72), (0.60, 0.76, 0.96), (0.22, 0.20, 0.16))
    core, halo = _disc(az, el, 30, 62, 2.6, 9.0)
    _add(img, core, (1.0, 0.96, 0.88), 60.0)
    _add(img, halo, (1.0, 0.93, 0.8), 1.4)
    return img


def _golden_hour(az, el):
    img = _gradient(el, (0.10, 0.17, 0.42), (0.95, 0.52, 0.24), (0.14, 0.09, 0.06), 20.0)
    core, halo = _disc(az, el, -60, 12, 2.8, 14.0)
    _add(img, core, (1.0, 0.72, 0.42), 40.0)
    _add(img, halo, (1.0, 0.6, 0.3), 2.2)
    return img


def _blue_hour(az, el):
    img = _gradient(el, (0.01, 0.025, 0.09), (0.13, 0.17, 0.32), (0.025, 0.027, 0.045), 20.0)
    core, halo = _disc(az, el, 140, 25, 3.0, 12.0)                            # a cool moon-like light
    _add(img, core, (0.7, 0.8, 1.0), 6.0)
    _add(img, halo, (0.5, 0.6, 1.0), 0.5)
    _add(img, _box(az, el, -40, 4, 40, 6, 0.9), (1.0, 0.55, 0.3), 0.35)       # a last warm glow on the horizon
    return img


def _dramatic_rim(az, el):
    img = _gradient(el, (0.015, 0.016, 0.02), (0.012, 0.012, 0.016), (0.004, 0.004, 0.005))
    _add(img, _box(az, el, 80, 25, 6, 50), (1.0, 0.93, 0.85), 16.0)           # hard strip, right and behind
    _add(img, _box(az, el, -105, 15, 4, 45), (0.7, 0.82, 1.0), 10.0)          # cool strip, left and behind
    _add(img, _box(az, el, 0, 75, 40, 10), (1.0, 1.0, 1.0), 0.8)              # a faint top light
    return img


def _neutral_grey(az, el):
    img = _gradient(el, (0.52, 0.52, 0.52), (0.46, 0.46, 0.46), (0.30, 0.30, 0.30), 20.0)
    _add(img, _box(az, el, 0, 70, 60, 18, 0.6), (1.0, 1.0, 1.0), 1.6)         # soft overhead panel
    _add(img, _box(az, el, -35, 20, 30, 25, 0.6), (1.0, 1.0, 1.0), 1.0)
    return img


MAKERS = {"Studio Soft": _studio_soft, "Overcast": _overcast, "Midday Sun": _midday_sun, "Golden Hour": _golden_hour,
          "Blue Hour": _blue_hour, "Dramatic Rim": _dramatic_rim, "Neutral Grey": _neutral_grey}


# The viewer normally sets a panorama's exposure so its 90th-percentile pixel lands at mid grey. Studio Soft has big bright
# softboxes covering more than a tenth of the picture, so that rule would key the exposure to the boxes and crush the
# ambient light (a dark result). Here the exposure is chosen by hand, so the light level matches the other presets.
EXPOSURE = {"Studio Soft": 0.8}


class PanoArray(np.ndarray):
    """A float image that carries the exposure to use for it (environment.tonemap_exposure reads `.exposure`)."""
    exposure = None


def is_procedural(path: str) -> bool:
    return isinstance(path, str) and path.startswith(PROC_PREFIX) and path[len(PROC_PREFIX):] in MAKERS


def procedural_panorama(name: str) -> np.ndarray:
    """The preset's panorama as float32 HxWx3 (row 0 = top), linear values that go above 1.0 where the lights are."""
    fn = MAKERS.get(name)
    if fn is None:
        raise ValueError(f"There is no built-in panorama called '{name}'.")
    az, el = _grid()
    img = np.maximum(fn(az, el), 0.0).astype(np.float32)
    if name in EXPOSURE:
        img = img.view(PanoArray)
        img.exposure = EXPOSURE[name]
    return img
