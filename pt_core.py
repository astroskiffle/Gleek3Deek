"""Path-traced view, the parts that need neither Qt, VTK nor a GPU (so they can be tested anywhere).

A PtMesh is one model part as plain arrays in world space. `write_obj` hands it to the renderer, `camera_params` turns the
viewer's camera into the renderer's, and `ProgressiveImage` adds up the noisy passes of a still camera into one clean image."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

MAX_SPP = 512                      # a still camera stops refining here
MOVING_SECONDS = 0.30              # after the last camera change the view counts as moving for this long
MAX_SIDE = 1600                    # the longest side of the rendered image, in pixels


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


class ProgressiveImage:
    """Adds up the passes of a still camera: mean of everything rendered so far, and how many samples that is."""

    def __init__(self):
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
        return self.spp >= MAX_SPP

    def next_batch(self) -> int:
        """Samples for the next pass: small first (quick first picture), larger later (less overhead)."""
        return 4 if self.spp < 16 else 16 if self.spp < 64 else 32
