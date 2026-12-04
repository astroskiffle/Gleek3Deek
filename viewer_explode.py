"""Exploded view: the parts of a model move apart so an assembly can be looked into.

Styles: **radial** (each part moves away from the centre of the whole model) and **along X, Y or Z** (parts move only along
that world axis, like a technical drawing). With "keep parts from overlapping" a short pass then pushes apart any parts
whose boxes still overlap, using their real sizes, so a small part inside a shell comes out of it and a large part no longer
slides through its neighbour. The slider scales the finished movement, so 0 % is always the model as it is.

The offset is kept in each actor's position, which VTK applies before the actor's user matrix (the Z-up fix and moved parts),
so the movement is worked out in world coordinates and converted. The mesh data is never touched."""
from __future__ import annotations

import numpy as np

EXPLODE_REACH = 1.5            # at 100 % a part's distance from the centre has grown by this much (1.0 = doubled)
STYLES = (("radial", "Radial (away from the centre)"), ("x", "Along X"), ("y", "Along Y"), ("z", "Along Z"))
MAX_SPREAD_PARTS = 500         # the overlap pass compares every pair of parts: skipped above this many
SPREAD_ROUNDS = 80


def explode_offsets(centres, factor: float, reach: float = EXPLODE_REACH) -> list:
    """The offset of every part for an explode `factor` of 0..1: (centre of the part - centre of the model) * factor * reach.
    `centres` are the part centres; the model centre is the middle of the box around them all."""
    if not centres:
        return []
    c = np.asarray(centres, float)
    mid = (c.min(axis=0) + c.max(axis=0)) / 2.0
    return [tuple(x) for x in (c - mid) * (float(factor) * reach)]


def count_overlaps(lo, hi, offsets, tol: float = 0.0) -> int:
    """How many pairs of part boxes still overlap with these offsets."""
    a, b = np.asarray(lo, float) + offsets, np.asarray(hi, float) + offsets
    n = len(a)
    ov = np.ones((n, n), bool)
    for k in range(3):
        ov &= (np.minimum(b[:, None, k], b[None, :, k]) - np.maximum(a[:, None, k], a[None, :, k])) > tol
    return int(np.triu(ov, 1).sum())


def spread_offsets(lo, hi, offsets, axes=(0, 1, 2), gap: float = 0.0, rounds: int = SPREAD_ROUNDS, weights=None):
    """Push parts apart until no two of their boxes overlap (or `rounds` are used up).
    `lo`/`hi` are the corners of each part's box, `offsets` how far each is already moved; `axes` the directions it may move
    in. For two overlapping parts the axis that needs the least movement to separate them is used, and each moves half of it
    (the one with the higher centre goes up). `weights` (one per axis) scale what each axis costs when the cheapest is chosen:
    without them the flattest direction of the model, usually the vertical one, always wins. Returns the new offsets as an (n, 3) array."""
    lo = np.asarray(lo, float)
    hi = np.asarray(hi, float)
    off = np.array(offsets, float)
    n = len(lo)
    if n < 2:
        return off
    w = np.ones(3) if weights is None else np.asarray(weights, float)
    diag = float(np.linalg.norm(hi.max(axis=0) - lo.min(axis=0))) or 1.0
    tol = diag * 1e-5                                  # boxes that merely touch do not overlap
    for _ in range(rounds):
        a, b = lo + off, hi + off
        ov = np.ones((n, n), bool)
        for k in range(3):
            ov &= (np.minimum(b[:, None, k], b[None, :, k]) - np.maximum(a[:, None, k], a[None, :, k])) > tol
        ov = np.triu(ov, 1)
        pairs = np.argwhere(ov)
        if not len(pairs):
            break
        move = np.zeros_like(off)
        for i, j in pairs:
            best = None
            for k in axes:
                ci, cj = (a[i, k] + b[i, k]) / 2.0, (a[j, k] + b[j, k]) / 2.0
                up = ci > cj or (ci == cj and i > j)              # is i the one that goes up this axis?
                need = (b[j, k] - a[i, k]) if up else (b[i, k] - a[j, k])
                if best is None or need * w[k] < best[0] * w[best[1]]:
                    best = (need, k, 1.0 if up else -1.0)
            need, k, s = best
            half = (need + gap) / 2.0
            move[i, k] += s * half
            move[j, k] -= s * half
        off += move
    return off


class ExplodeMixin:
    def _explode_init(self):
        self.explode = 0.0

    def _explode_style(self) -> str:
        s = str(self.settings.value("explode_style", "radial"))
        return s if s in {k for k, _l in STYLES} else "radial"

    def _explode_avoid(self) -> bool:
        return str(self.settings.value("explode_avoid", "true")).lower() in ("1", "true")

    def set_explode_style(self, style: str):
        self.settings.setValue("explode_style", style)
        self._explode_cache = None
        self.set_explode(self.explode)

    def set_explode_avoid(self, on: bool):
        self.settings.setValue("explode_avoid", "true" if on else "false")
        self._explode_cache = None
        self.set_explode(self.explode)

    def _part_boxes(self):
        """(lo, hi) of every part's box in world coordinates, as the model sits without any explode."""
        lo, hi = [], []
        for a in self.actors:
            pos = a.GetPosition()
            a.SetPosition(0.0, 0.0, 0.0)
            b = a.GetBounds()
            a.SetPosition(*pos)
            lo.append((b[0], b[2], b[4]))
            hi.append((b[1], b[3], b[5]))
        return np.asarray(lo, float), np.asarray(hi, float)

    def _explode_full(self):
        """World offsets of every part at 100 %, cached for the model, style and overlap setting."""
        style, avoid = self._explode_style(), self._explode_avoid()
        key = (style, avoid, len(self.actors), id(self.actors[0]) if self.actors else 0)
        cache = getattr(self, "_explode_cache", None)
        if cache is not None and cache[0] == key:
            return cache[1]
        lo, hi = self._part_boxes()
        centres = (lo + hi) / 2.0
        mid = (lo.min(axis=0) + hi.max(axis=0)) / 2.0
        off = (centres - mid) * EXPLODE_REACH
        axes = (0, 1, 2)
        if style in ("x", "y", "z"):
            k = "xyz".index(style)
            keep = np.zeros_like(off)
            keep[:, k] = off[:, k]
            off, axes = keep, (k,)
        if avoid and 1 < len(lo) <= MAX_SPREAD_PARTS:
            diag = float(np.linalg.norm(hi.max(axis=0) - lo.min(axis=0))) or 1.0
            weights = None
            if style == "radial":                       # cost of an axis relative to the model's size on it, so the model's
                ext = np.maximum(hi.max(axis=0) - lo.min(axis=0), diag * 1e-3)   # flattest direction (the height of a car) is not favoured
                weights = 1.0 / ext
            off = spread_offsets(lo, hi, off, axes, gap=diag * 0.01, weights=weights)
        self._explode_cache = (key, off)
        return off

    def can_explode(self) -> bool:
        return len(self.actors) > 1

    def set_explode(self, factor: float, render: bool = True):
        """Move the parts apart (0 = together, 1 = fully apart). Works on every part, hidden ones included."""
        factor = max(0.0, min(1.0, float(factor)))
        if not self.can_explode():
            factor = 0.0
        if factor > 0 and getattr(self, "measure_on", False):
            self.set_measure_mode(False)              # distances would be measured between moved parts
            self.message.emit("Measure turned off: it measures the model as it is, not exploded")
        self.explode = factor
        full = self._explode_full() if factor > 0 else np.zeros((len(self.actors), 3))
        for a, o in zip(self.actors, full * factor):
            um = a.GetUserMatrix()
            if um is not None:                         # the position is applied before the matrix: take the matrix out
                m = np.array([[um.GetElement(r, c) for c in range(3)] for r in range(3)])
                try:
                    o = np.linalg.solve(m, o)
                except np.linalg.LinAlgError:
                    pass
            a.SetPosition(float(o[0]), float(o[1]), float(o[2]))
        self._sync_ground()
        self._sync_floor()
        self._sync_shadow()
        self._pwire_update(render=False)
        self.sharp_update(render=False)
        if render:
            self.rw.Render()
