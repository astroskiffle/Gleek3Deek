"""Exploded view: the parts of a model move apart so an assembly can be looked into.

Styles: **radial** (each part moves away from the centre of the whole model) and **along X, Y or Z** (parts move only along
that world axis, like a technical drawing). With "keep parts from overlapping" a short pass then pushes apart any parts
whose boxes still overlap, using their real sizes, so a small part inside a shell comes out of it and a large part no longer
slides through its neighbour. The slider scales the finished movement, so 0 % is always the model as it is.

With "split parts into pieces" a part that is really many separate pieces in one mesh (a whole car body, wheels and
interior in one object) is cut into groups of pieces - by which side of the part's middle each piece lies on, along each axis -
and every group moves like a part of its own. The groups' points are moved in place and put back exactly when the slider
returns to 0.

The offset is kept in each actor's position, which VTK applies before the actor's user matrix (the Z-up fix and moved parts),
so the movement is worked out in world coordinates and converted. The mesh data is never touched."""
from __future__ import annotations

import numpy as np
from settings_util import setting_bool

EXPLODE_REACH = 1.5            # at 100 % a part's distance from the centre has grown by this much (1.0 = doubled)
STYLES = (("radial", "Radial (away from the centre)"), ("x", "Along X"), ("y", "Along Y"), ("z", "Along Z"))
MAX_SPREAD_PARTS = 500         # the overlap pass compares every pair of parts: skipped above this many
SPREAD_ROUNDS = 80
AUTO_SPLIT_BELOW = 30          # "auto": models with fewer parts than this (everything merged into a few meshes) are split into pieces
MAX_SPLIT_TRIS = 600_000       # a mesh with more faces than this is never split (finding its pieces would take too long)


def explode_offsets(centres, factor: float, reach: float = EXPLODE_REACH) -> list:
    """The offset of every part for an explode `factor` of 0..1: (centre of the part - centre of the model) * factor * reach.
    `centres` are the part centres; the model centre is the middle of the box around them all."""
    if not centres:
        return []
    c = np.asarray(centres, float)
    mid = (c.min(axis=0) + c.max(axis=0)) / 2.0
    return [tuple(x) for x in (c - mid) * (float(factor) * reach)]


def mesh_components(tris, n_points: int):
    """Label every point with the connected piece of the mesh it belongs to (pieces share no points). `tris` is an (m, 3+)
    array of point indices per face. Returns an int array of length n_points; points no face uses get their own label."""
    lab = np.arange(n_points)
    tris = np.asarray(tris, np.int64)
    if not len(tris):
        return lab
    while True:
        mn = lab[tris].min(axis=1)
        new = lab.copy()
        for k in range(tris.shape[1]):
            np.minimum.at(new, tris[:, k], mn)
        while True:                                   # follow the labels to their roots
            jump = new[new]
            if (jump == new).all():
                break
            new = jump
        if (new == lab).all():
            return lab
        lab = new


def piece_groups(points, labels, tol: float = 0.08):
    """Group the pieces of one mesh. Each piece (all points with one label) is placed by its centre: below, near or above the
    middle of the whole mesh's box on each axis (`tol` of the box size counts as near), which gives up to 27 groups.
    Returns an int group number per point."""
    points = np.asarray(points, float)
    labels = np.asarray(labels)
    nlab = int(labels.max()) + 1 if len(labels) else 0
    cnt = np.bincount(labels, minlength=nlab).astype(float)
    lo, hi = points.min(axis=0), points.max(axis=0)
    mid, band = (lo + hi) / 2.0, (hi - lo) * tol
    code = np.zeros(nlab, int)
    for k in range(3):
        c = np.bincount(labels, weights=points[:, k], minlength=nlab) / np.maximum(cnt, 1.0)
        code = code * 3 + np.where(c < mid[k] - band[k], 0, np.where(c > mid[k] + band[k], 2, 1))
    return code[labels]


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
        return setting_bool(self.settings, "explode_avoid", True)

    def _explode_split_mode(self) -> str:
        """'auto' until the person ticks or unticks the box for the open model; then 'on' or 'off' (not remembered for the next model)."""
        s = getattr(self, "_explode_split_choice", "auto")
        return s if s in ("auto", "on", "off") else "auto"

    def _explode_splitting(self) -> bool:
        m = self._explode_split_mode()
        return m == "on" or (m == "auto" and 0 < len(self.actors) < AUTO_SPLIT_BELOW)

    def set_explode_style(self, style: str):
        self.settings.setValue("explode_style", style)
        self._explode_cache = None
        self.set_explode(self.explode)

    def set_explode_avoid(self, on: bool):
        self.settings.setValue("explode_avoid", "true" if on else "false")
        self._explode_cache = None
        self.set_explode(self.explode)

    def _explode_visible_only(self) -> bool:
        return bool(getattr(self, "_explode_visible", False))

    def set_explode_visible_only(self, on: bool):
        """True: work the explode out from the parts that are shown (the model centre, the spread and the order are theirs), so a
        chosen few open up around their own middle. Hidden parts do not move. False (the default): every part, hidden ones included,
        so a part moves as it does in the full explode."""
        self._explode_visible = bool(on)
        self._explode_cache = None
        self.set_explode(self.explode)

    def set_explode_split(self, mode: str):
        self._explode_split_choice = mode if mode in ("auto", "on", "off") else "auto"
        self._explode_cache = None
        self.set_explode(self.explode)

    # ---- pieces -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _matrix_at_rest(a):
        """The 4x4 matrix the actor's points are drawn with, without the explode movement."""
        pos = a.GetPosition()
        a.SetPosition(0.0, 0.0, 0.0)
        mat = a.GetMatrix()
        full = np.array([[mat.GetElement(r, c) for c in range(4)] for r in range(4)])
        a.SetPosition(*pos)
        return full

    def _split_info(self, a):
        """How actor `a`'s mesh divides into groups of pieces: {'gid', 'orig', 'n', 'moved', ...}, or None when it stays whole."""
        from vtkmodules.util import numpy_support as ns
        from vtkmodules.vtkCommonDataModel import vtkPolyData
        from vtkmodules.vtkFiltersCore import vtkTriangleFilter
        m = a.GetMapper()
        pd = m.GetInput() if m is not None else None
        if pd is None or pd.GetNumberOfPoints() < 2 or pd.GetPoints() is None:
            return None
        info = getattr(a, "_xg", None)
        full = self._matrix_at_rest(a)
        key = (pd.GetAddressAsString("vtkPolyData"), pd.GetNumberOfPoints())     # not id(): wrappers come and go
        if info is not None and info["key"] == key:
            fresh = info["moved"] or info["n"] == 1 or np.array_equal(info["matrix"], full)   # turned since: the sides are not the same
            if fresh and (info["moved"] or info["n"] == 1 or np.array_equal(
                    info["orig"], np.asarray(ns.vtk_to_numpy(pd.GetPoints().GetData()), float))):
                return info if info["n"] > 1 else None
        if info is not None and info["moved"]:                       # the mesh was replaced while apart: nothing to put back
            info["moved"] = False
        a._xg = None
        if pd.GetNumberOfPolys() == 0 or pd.GetNumberOfPolys() > MAX_SPLIT_TRIS:
            a._xg = {"key": key, "n": 1, "moved": False}
            return None
        tf = vtkTriangleFilter()
        tf.SetInputData(pd)
        tf.PassLinesOff()
        tf.PassVertsOff()
        tf.Update()
        conn = ns.vtk_to_numpy(tf.GetOutput().GetPolys().GetConnectivityArray()).astype(np.int64).reshape(-1, 3)
        npts = pd.GetNumberOfPoints()
        orig = ns.vtk_to_numpy(pd.GetPoints().GetData()).astype(float).copy()
        ext = float(np.ptp(orig, axis=0).max()) or 1.0
        _u, weld = np.unique(np.round(orig / (ext * 1e-6)).astype(np.int64), axis=0, return_inverse=True)   # points at one place are one
        raw = mesh_components(weld.reshape(-1)[conn], len(_u))[weld.reshape(-1)]                      # (hard edges and UV seams copy points)
        _u, lab = np.unique(raw, return_inverse=True)
        world = orig @ full[:3, :3].T + full[:3, 3]
        gid = piece_groups(world, lab)
        _u, gid = np.unique(gid, return_inverse=True)
        n = int(gid.max()) + 1
        if n > 1 and a._xg is None:
            shared = sum(1 for b in self.actors if b is not a and b.GetMapper() is not None and b.GetMapper().GetInput() is pd)
            if shared:                                                  # an instance: give this actor a mesh of its own
                own = vtkPolyData()
                own.DeepCopy(pd)
                m.SetInputData(own)
                pd = own
                key = (pd.GetAddressAsString("vtkPolyData"), pd.GetNumberOfPoints())
        a._xg = {"key": key, "n": n, "gid": gid, "orig": orig, "world": world, "matrix": full, "moved": False}
        return a._xg if n > 1 else None

    def _split_apply(self, a, info, group_offsets):
        """Put every group of the mesh at its offset (world units); None puts all of it back where it was."""
        from vtkmodules.util import numpy_support as ns
        pd = a.GetMapper().GetInput()
        arr = ns.vtk_to_numpy(pd.GetPoints().GetData())
        if group_offsets is None:
            if info["moved"]:
                arr[:] = info["orig"]
                info["moved"] = False
            else:
                return
        else:
            um = a.GetUserMatrix()
            d = np.asarray(group_offsets, float)
            if um is not None:
                m = np.array([[um.GetElement(r, c) for c in range(3)] for r in range(3)])
                try:
                    d = np.linalg.solve(m, d.T).T
                except np.linalg.LinAlgError:
                    pass
            arr[:] = info["orig"] + d[info["gid"]]
            info["moved"] = True
        pd.GetPoints().Modified()
        pd.Modified()
        a.GetMapper().Modified()

    def _part_boxes(self):
        """(lo, hi) of every part's box in world coordinates, as the model sits without any explode, and the units: one
        (actor index, group or None) per box - a whole part, or one group of pieces of a split part."""
        lo, hi, units = [], [], []
        split = self._explode_splitting()
        for i, a in enumerate(self.actors):
            info = self._split_info(a) if split else None
            if info is not None:
                w, gid = info["world"], info["gid"]
                order = np.argsort(gid, kind="stable")
                starts = np.searchsorted(gid[order], np.arange(info["n"]))
                wo = w[order]
                glo = np.minimum.reduceat(wo, starts, axis=0)
                ghi = np.maximum.reduceat(wo, starts, axis=0)
                for g in range(info["n"]):
                    lo.append(glo[g])
                    hi.append(ghi[g])
                    units.append((i, g))
                continue
            pos = a.GetPosition()
            a.SetPosition(0.0, 0.0, 0.0)
            b = a.GetBounds()
            a.SetPosition(*pos)
            lo.append((b[0], b[2], b[4]))
            hi.append((b[1], b[3], b[5]))
            units.append((i, None))
        return np.asarray(lo, float), np.asarray(hi, float), units

    def _explode_full(self):
        """(world offsets of every unit at 100 %, the units), cached for the model, style and settings."""
        style, avoid, split = self._explode_style(), self._explode_avoid(), self._explode_splitting()
        vis_only = self._explode_visible_only()
        key = (style, avoid, split, len(self.actors), id(self.actors[0]) if self.actors else 0,
               tuple(bool(a.GetVisibility()) for a in self.actors) if vis_only else None)
        cache = getattr(self, "_explode_cache", None)
        if cache is not None and cache[0] == key:
            return cache[1], cache[2]
        lo, hi, units = self._part_boxes()
        sel = None
        if vis_only:                                    # only the shown parts take part; the others stay where they are
            m = np.array([bool(self.actors[i].GetVisibility()) for i, _g in units], bool)
            if m.any() and not m.all():
                sel = m
                lo, hi = lo[m], hi[m]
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
        if sel is not None:
            whole = np.zeros((len(units), 3))
            whole[sel] = off
            off = whole
        self._explode_cache = (key, off, units, sel)
        return off, units

    def can_explode(self) -> bool:
        if len(self.actors) > 1:
            return True
        return len(self.actors) == 1 and self._explode_splitting() and self._split_info(self.actors[0]) is not None

    def explode_extents(self, scales) -> np.ndarray:
        """How wide the exploded model is in each of several moments: `scales` has one row per moment and one amount per unit (as
        set_explode takes them). Each answer is the diagonal of the box around the shown units at those amounts. Used to pace the
        camera of a zoom-out by the model's real size, so the camera stops pulling back when the model stops growing."""
        lo, hi, units = self._part_boxes()
        off, _u = self._explode_full()
        sc = np.asarray(scales, float)
        if sc.ndim != 2 or sc.shape[1] != len(lo) or len(off) != len(lo) or not len(lo):
            raise ValueError("one amount per unit is needed")
        sc = np.clip(sc, 0.0, 1.0)
        shown = np.array([bool(self.actors[i].GetVisibility()) for i, _g in units], bool)
        if not shown.any():
            shown[:] = True
        o = sc[:, :, None] * off[None, :, :]
        mn = (lo[None, :, :] + o)[:, shown].min(axis=1)
        mx = (hi[None, :, :] + o)[:, shown].max(axis=1)
        return np.linalg.norm(mx - mn, axis=1)

    def explode_unit_ranks(self, order: str = "outer") -> np.ndarray:
        """0..1 for each unit that moves in an explode (a part, or a piece of a part): 0 = moves first. 'outer' = the parts that
        travel furthest go first, 'inner' = the nearest go first. Used to stagger an animation."""
        full, units = self._explode_full()
        mag = np.linalg.norm(np.asarray(full, float).reshape(-1, 3), axis=1)
        sel = self._explode_cache[3] if getattr(self, "_explode_cache", None) else None
        if sel is not None:                             # shown parts only: the hidden ones do not take a place in the order
            out = np.zeros(len(mag))
            out[sel] = self._rank_units(mag[sel], order)
            return out
        return self._rank_units(mag, order)

    @staticmethod
    def _rank_units(mag, order: str) -> np.ndarray:
        n = len(mag)
        if n < 2:
            return np.zeros(n)
        key = mag if order == "inner" else -mag
        rank = np.empty(n)
        rank[np.argsort(key, kind="stable")] = np.arange(n)
        return rank / (n - 1)

    def set_explode(self, factor: float, render: bool = True, per_unit=None):
        """Move the parts apart (0 = together, 1 = fully apart). Works on every part, hidden ones included.
        `per_unit`: an amount for each unit (see explode_unit_ranks) instead of one for all, for an animation where the parts
        set off one after another. `factor` then still stands for the overall amount."""
        factor = max(0.0, min(1.0, float(factor)))
        if not self.can_explode():
            factor = 0.0
        if factor > 0 and getattr(self, "measure_on", False):
            self.set_measure_mode(False)              # distances would be measured between moved parts
            self.message.emit("Measure turned off: it measures the model as it is, not exploded")
        self.explode = factor
        if factor > 0 or per_unit is not None:
            full, units = self._explode_full()
        else:
            full, units = np.zeros((len(self.actors), 3)), [(i, None) for i in range(len(self.actors))]
        whole = {}                                      # actor index -> its offset, or the offsets of its groups
        groups = {}
        scale = factor
        if per_unit is not None and len(per_unit) == len(units):
            scale = np.clip(np.asarray(per_unit, float), 0.0, 1.0)[:, None]
        for (i, g), o in zip(units, full * scale):
            if g is None:
                whole[i] = o
            else:
                groups.setdefault(i, {})[g] = o
        for i, a in enumerate(self.actors):
            info = getattr(a, "_xg", None)
            if i in groups:
                info = self._split_info(a)
                self._split_apply(a, info, np.array([groups[i][g] for g in range(info["n"])]))
                a.SetPosition(0.0, 0.0, 0.0)
                continue
            if info is not None and info.get("moved"):
                self._split_apply(a, info, None)        # put the pieces back
            o = whole.get(i, np.zeros(3))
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
