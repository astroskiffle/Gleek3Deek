"""Bloom: the soft halo of light around glowing (emissive) parts. Pure numpy, no VTK or Qt, so it can be tested alone.

The viewer draws the emissive map alone on black (the glow picture), and this module turns that picture into a halo:
  halo_from_glow     keep the bright parts, shrink the picture to a quarter, blur it, scale it by the strength
  apply_halo         add the halo to a normal picture (a screen blend, so it can never pass white)
  halo_rgba          the same halo as a see-through picture the viewer lays over the 3D view (alpha = how much light)
All pictures are height x width x 3 (or 4) arrays; rows can run either way as long as both pictures use the same order."""
from __future__ import annotations

import numpy as np

THRESHOLD = 16.0                     # glow darker than this (of 255) is ignored: faint edges and grid lines do not bloom
FACTOR = 4                           # the halo is made at a quarter of the picture size: a blur does not need more


def box_blur(img: np.ndarray, radius: int, passes: int = 3) -> np.ndarray:
    """Separable box blur, repeated (three passes look like a gaussian). img is H x W x C float32."""
    out = np.asarray(img, dtype=np.float32)
    radius = int(radius)
    if radius < 1:
        return out
    n = 2 * radius + 1
    for _ in range(passes):
        for axis in (0, 1):
            pad = [(0, 0)] * out.ndim
            pad[axis] = (radius + 1, radius)
            c = np.cumsum(np.pad(out, pad, mode="edge"), axis=axis, dtype=np.float32)
            size = c.shape[axis]
            out = (np.take(c, np.arange(n, size), axis=axis) - np.take(c, np.arange(0, size - n), axis=axis)) / n
    return out


def downsize(img: np.ndarray, factor: int = FACTOR) -> np.ndarray:
    """Average blocks of factor x factor pixels (the edge rows and columns that do not fill a block are dropped)."""
    h, w, c = img.shape
    hh, ww = max(h // factor, 1), max(w // factor, 1)
    if h < factor or w < factor:
        return np.asarray(img, dtype=np.float32)
    return img[: hh * factor, : ww * factor].astype(np.float32).reshape(hh, factor, ww, factor, c).mean(axis=(1, 3))


def resize_linear(img: np.ndarray, height: int, width: int) -> np.ndarray:
    """Enlarge (or shrink) with bilinear interpolation to height x width."""
    sh, sw = img.shape[:2]
    if (sh, sw) == (height, width):
        return np.asarray(img, dtype=np.float32)
    ys = np.clip((np.arange(height) + 0.5) * sh / height - 0.5, 0, sh - 1)
    xs = np.clip((np.arange(width) + 0.5) * sw / width - 0.5, 0, sw - 1)
    y0, x0 = np.floor(ys).astype(int), np.floor(xs).astype(int)
    y1, x1 = np.minimum(y0 + 1, sh - 1), np.minimum(x0 + 1, sw - 1)
    fy, fx = (ys - y0)[:, None, None].astype(np.float32), (xs - x0)[None, :, None].astype(np.float32)
    a = img[y0][:, x0] * (1 - fx) + img[y0][:, x1] * fx
    b = img[y1][:, x0] * (1 - fx) + img[y1][:, x1] * fx
    return (a * (1 - fy) + b * fy).astype(np.float32)


def halo_from_glow(glow: np.ndarray, radius_px: float, strength: float, factor: int = FACTOR) -> np.ndarray:
    """The halo at 1/factor of the glow picture's size, values 0..255. radius_px is the blur radius in glow-picture pixels."""
    small = downsize(glow, factor)
    small = np.maximum(small - THRESHOLD, 0.0) * (255.0 / (255.0 - THRESHOLD))
    if float(small.max()) <= 0.0:
        return np.zeros_like(small)
    blurred = box_blur(small, max(1, int(round(radius_px / factor))))
    return np.clip(blurred * float(strength), 0.0, 255.0)


def apply_halo(base: np.ndarray, halo: np.ndarray) -> np.ndarray:
    """Screen-blend the halo onto base (uint8 H x W x 3); the halo is enlarged to base's size first. Returns uint8."""
    h, w = base.shape[:2]
    big = resize_linear(halo, h, w)
    b = base.astype(np.float32)
    out = b + big - b * big / 255.0
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def halo_rgba(halo: np.ndarray, glow: np.ndarray | None = None) -> np.ndarray:
    """The halo as an RGBA picture (uint8) for laying over the view: alpha is the brightest channel, colour is what is left.
    A see-through layer can only mix colours, not add light, so where the part itself glows (glow, the full-size glow picture)
    the layer is left clear: the surface already shines there and an orange layer on top would turn a white-hot lamp orange.
    With glow given, the result has glow's size; without it, the halo's own size."""
    if glow is not None:
        halo = resize_linear(halo, glow.shape[0], glow.shape[1])
    a = np.clip(halo.max(axis=2) / 255.0, 0.0, 1.0)
    if glow is not None:
        a = a * (1.0 - np.clip(glow.max(axis=2).astype(np.float32) / 64.0, 0.0, 1.0))
    rgb = np.where(a[..., None] > 1e-3, halo / np.maximum(halo.max(axis=2), 1e-3)[..., None] * 255.0, 0.0)
    out = np.empty(halo.shape[:2] + (4,), np.uint8)
    out[..., :3] = np.clip(rgb + 0.5, 0, 255).astype(np.uint8)
    out[..., 3] = np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return out
