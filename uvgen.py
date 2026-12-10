"""Automatic UV generation for meshes that have none (numpy only, no windows).

Two methods give the same kind of answer:

* **xatlas** (optional, ``pip install xatlas``): charts are grown from the surface shape, unwrapped and packed
  into one atlas. Better quality: fewer, less stretched islands.
* **box** (built in): every triangle goes to the box side it faces most (six directions), touching triangles on
  the same side form a chart, each chart is projected flat and the charts are packed in rows. Always available,
  fast, and fine for hard-surface shapes; organic shapes get more seams and some stretching.

``generate_uvs`` works on plain arrays and returns a *vertex remap*: the new mesh is the old one with vertices
duplicated along the seams, so the triangles keep their order and every per-vertex array (colours, normals ...)
can be carried over with ``vmap``.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

METHODS = ("auto", "xatlas", "xatlas_fast", "box")      # xatlas_fast: xatlas without chart rotation (quicker packing, a little looser)


_FAST_ENV = {"env": {"GLEEK_XATLAS_FAST": "1"}}          # the worker then packs without rotating charts


class UVGenError(Exception):
    pass


def xatlas_missing_note() -> str:
    """Why xatlas cannot be used, naming the Python that is running (a different one than your terminal's is the usual cause)."""
    if getattr(sys, "frozen", False):
        return ("xatlas is not installed in this packaged build (rebuild with build_exe.bat after installing xatlas); "
                "the built-in box method was used instead.")
    return (f"xatlas is not installed for the Python that runs Gleek3Deek ({sys.executable}); install it with "
            f"\"{sys.executable}\" -m pip install xatlas. The built-in box method was used instead.")


def have_xatlas() -> bool:
    try:
        import xatlas  # noqa: F401
        return True
    except Exception:
        return False


def _check(cancel):
    if cancel is not None and cancel():
        raise UVGenError("cancelled")


# ---------------------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------------------
def weld_ids(points, tol_ratio: float = 1e-7):
    """Id per point, equal for points at the same place (so seams that were split for normals or colours join)."""
    p = np.asarray(points, np.float64)
    if not len(p):
        return np.empty(0, np.int64)
    diag = float(np.linalg.norm(p.max(0) - p.min(0))) or 1.0
    q = np.round((p - p.min(0)) / (diag * tol_ratio)).astype(np.int64)
    _u, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.reshape(-1).astype(np.int64)


def triangle_normals_areas(points, tris):
    p = np.asarray(points, np.float64)
    a, b, c = p[tris[:, 0]], p[tris[:, 1]], p[tris[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    return n, ln * 0.5


def _labels_from_edges(n: int, ea, eb):
    """Connected components of n nodes joined by edges (ea[i], eb[i])."""
    if n == 0:
        return np.empty(0, np.int64), 0
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        g = coo_matrix((np.ones(len(ea), np.int8), (ea, eb)), shape=(n, n))
        k, lab = connected_components(g, directed=False)
        return lab.astype(np.int64), int(k)
    except ImportError:
        pass
    parent = np.arange(n)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in zip(ea.tolist(), eb.tolist()):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    roots = np.array([find(i) for i in range(n)])
    _u, lab = np.unique(roots, return_inverse=True)
    return lab.astype(np.int64), int(len(_u))


def triangle_neighbours(tris, weld):
    """Pairs of triangles that share an edge (compared by welded position, so split vertices still join)."""
    w = weld[tris]                                           # (n, 3)
    e = np.concatenate([w[:, [0, 1]], w[:, [1, 2]], w[:, [2, 0]]])
    t = np.tile(np.arange(len(tris)), 3)
    lo, hi = e.min(1), e.max(1)
    keep = lo != hi
    lo, hi, t = lo[keep], hi[keep], t[keep]
    key = lo.astype(np.int64) * (int(weld.max()) + 1) + hi
    order = np.argsort(key, kind="stable")
    key, t = key[order], t[order]
    same = key[1:] == key[:-1]
    return t[:-1][same], t[1:][same]


# ---------------------------------------------------------------------------------------------------------
# packing
# ---------------------------------------------------------------------------------------------------------
def _shelf_pack(sizes, width: float, pad: float):
    """Place rectangles (w, h) on shelves in a strip of the given width. Returns (positions, height) or None."""
    order = np.argsort(-sizes[:, 1], kind="stable")
    pos = np.zeros((len(sizes), 2))
    x = y = shelf_h = 0.0
    for i in order:
        w, h = sizes[i]
        if w > width:
            return None
        if x + w > width and x > 0:
            y += shelf_h + pad
            x, shelf_h = 0.0, 0.0
        pos[i] = (x, y)
        x += w + pad
        shelf_h = max(shelf_h, h)
    return pos, y + shelf_h


def pack_charts(sizes, size: int = 2048, padding: int = 4):
    """Largest uniform scale (texels per model unit) at which the charts fit the square, and the position of each
    chart in texels. sizes is (n, 2) in model units."""
    sizes = np.asarray(sizes, np.float64)
    inner = float(size) - padding                                # half a gutter is kept along every border

    def fits(s):
        r = _shelf_pack(sizes * s, inner, padding)
        return r if (r is not None and r[1] <= inner) else None

    lo, hi = 0.0, inner / max(float(sizes.max()), 1e-12)
    for _ in range(32):
        mid = (lo + hi) / 2
        if fits(mid) is not None:
            lo = mid
        else:
            hi = mid
    if lo <= 0.0:
        lo = hi
    r = fits(lo)
    while r is None:                                             # rounding at the very edge: back off a little
        lo *= 0.98
        r = fits(lo)
    return lo, r[0] + padding / 2


# ---------------------------------------------------------------------------------------------------------
# method 1: box projection
# ---------------------------------------------------------------------------------------------------------
_AXES = {  # (dominant axis, sign) -> (u axis, v axis) so that u x v points along the surface normal
    (0, 1): (1, 2), (0, -1): (2, 1), (1, 1): (2, 0), (1, -1): (0, 2), (2, 1): (0, 1), (2, -1): (1, 0)}


def box_charts(points, tris, cancel=None):
    """Split a mesh into box-projected charts. -> (flat corner coordinates (n*3, 2) in model units, chart id per
    triangle (n,), chart count)."""
    p = np.asarray(points, np.float64)
    n = len(tris)
    nrm, area = triangle_normals_areas(p, tris)
    length = np.linalg.norm(nrm, axis=1)
    unit = np.divide(nrm, length[:, None], out=np.zeros_like(nrm), where=length[:, None] > 0)
    axis = np.abs(unit).argmax(1)
    sign = np.where(unit[np.arange(n), axis] >= 0, 1, -1)
    side = axis * 2 + (sign < 0)                                # 0..5
    _check(cancel)
    weld = weld_ids(p)
    ta, tb = triangle_neighbours(tris, weld)
    same = side[ta] == side[tb]
    chart, nchart = _labels_from_edges(n, ta[same], tb[same])
    _check(cancel)

    uv = np.zeros((n, 3, 2))                                    # per-corner coordinates in model units
    for (ax, sg), (iu, iv) in _AXES.items():
        sel = np.nonzero(side == ax * 2 + (sg < 0))[0]
        if len(sel):
            c = p[tris[sel]]
            uv[sel, :, 0] = c[:, :, iu]
            uv[sel, :, 1] = c[:, :, iv]
    return uv.reshape(-1, 2), chart, int(nchart)


def box_unwrap(points, tris, size: int = 2048, padding: int = 4, cancel=None):
    """-> (corner uv ids (n,3), uv table (k,2) in 0..1, V up, chart count)."""
    n = len(tris)
    flat, chart, nchart = box_charts(points, tris, cancel)
    cid = np.repeat(chart, 3)
    lo = np.full((nchart, 2), np.inf)
    hi = np.full((nchart, 2), -np.inf)
    np.minimum.at(lo, cid, flat)
    np.maximum.at(hi, cid, flat)
    sizes = np.maximum(hi - lo, 1e-9)
    scale, pos = pack_charts(sizes, size, padding)
    _check(cancel)
    tex = (flat - lo[cid]) * scale + pos[cid]                    # texels
    tex = tex.reshape(n, 3, 2)
    out = np.clip(tex / float(size), 0.0, 1.0)
    ids = np.arange(n * 3).reshape(n, 3)
    return ids, out.reshape(-1, 2), int(nchart)


# ---------------------------------------------------------------------------------------------------------
# method 2: xatlas
# ---------------------------------------------------------------------------------------------------------
def _orient_charts(new_idx, uvs):
    """xatlas can lay a chart out either way round. Mirror every chart whose triangles mostly run clockwise in UV
    space (about its own bounding box, so the packing is unchanged) so all islands read the same way as the box method."""
    n = len(uvs)
    if n == 0 or len(new_idx) == 0:
        return uvs
    lab, k = _labels_from_edges(n, np.concatenate([new_idx[:, 0], new_idx[:, 1]]),
                                np.concatenate([new_idx[:, 1], new_idx[:, 2]]))
    a, b, c = uvs[new_idx[:, 0]], uvs[new_idx[:, 1]], uvs[new_idx[:, 2]]
    area = 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
    net = np.bincount(lab[new_idx[:, 0]], weights=area, minlength=k)
    umin = np.full(k, np.inf)
    umax = np.full(k, -np.inf)
    np.minimum.at(umin, lab, uvs[:, 0])
    np.maximum.at(umax, lab, uvs[:, 0])
    flip = net[lab] < 0
    out = uvs.copy()
    out[flip, 0] = (umin + umax)[lab[flip]] - uvs[flip, 0]
    return out


def square_uvs(uvs, w: float, h: float):
    """UVs for a square texture from what xatlas returned for its w x h atlas. xatlas packs into a rectangle that is
    rarely square (a cube came back 2251 x 1525) and the Python package returns UVs divided by the width and the height
    separately, so using them as they are stretches every shape by w/h. Go back to pixels and divide both axes by the
    longer side: shapes stay true and the shorter side is left with an empty strip. UVs already in pixels (some builds)
    are only divided by the longer side."""
    uvs = np.asarray(uvs, np.float64)
    if not uvs.size or w <= 0 or h <= 0:
        return uvs
    if uvs.max() > 1.0001:
        return uvs / max(w, h)
    return uvs * np.array([w, h]) / max(w, h)


def xatlas_unwrap(points, tris, size: int = 2048, padding: int = 4, cancel=None, fast: bool = False):
    p = np.asarray(points, np.float64)
    weld = weld_ids(p)
    first = np.zeros(int(weld.max()) + 1, np.int64)
    first[weld[::-1]] = np.arange(len(weld))[::-1]               # one representative point per welded id
    pos = p[first].astype(np.float32)
    idx = weld[tris].astype(np.uint32)
    _check(cancel)
    res = run_xatlas([(pos, idx)], size, padding, cancel, **_FAST_ENV if fast else {})
    vmapping, new_idx, uvs = res["meshes"][0]
    uvs = np.asarray(uvs, np.float64)
    new_idx = np.asarray(new_idx, np.int64).reshape(-1, 3)
    if len(new_idx) != len(tris):
        raise UVGenError("xatlas changed the triangle count")
    w, h = res["width"], res["height"]
    uvs = square_uvs(uvs, w, h)
    if not np.array_equal(np.asarray(vmapping, np.int64)[new_idx], weld[tris]):
        raise UVGenError("xatlas reordered the triangles")
    uvs = _orient_charts(new_idx, uvs)
    return new_idx, uvs, res["charts"]


# ---------------------------------------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------------------------------------
def generate_uvs(points, tris, method: str = "auto", size: int = 2048, padding: int = 4, cancel=None) -> dict:
    """UVs for a triangle mesh. points (N,3), tris (M,3) indices into points.

    Returns a dict: method (what was used), note (why a fallback happened, or ""), vmap (orig vertex per new
    vertex), tris (M,3 into the new vertices, same order as the input), uv (new vertices, 2 floats, V up, 0..1),
    charts, coverage (share of the 0..1 square the triangles cover)."""
    p = np.asarray(points, np.float64)
    t = np.asarray(tris, np.int64)
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    if len(t) == 0 or len(p) < 3:
        raise UVGenError("The mesh has no triangles.")
    size = int(max(64, min(size, 16384)))
    padding = int(max(0, min(padding, size // 8)))
    good = triangle_normals_areas(p, t)[1] > 1e-14 * max(float(np.ptp(p, axis=0).max()) ** 2, 1e-30)
    if good.sum() == 0:
        raise UVGenError("Every triangle is degenerate (no area).")
    tg = t[good]
    note, used = "", method
    res = None
    if method in ("auto", "xatlas", "xatlas_fast"):
        if have_xatlas():
            try:
                res = xatlas_unwrap(p, tg, size, padding, cancel, fast=method == "xatlas_fast")
                used = "xatlas"
            except UVGenError as e:
                if str(e) == "cancelled":
                    raise
                note = f"xatlas could not be used ({e}); the built-in box method was used instead."
            except Exception as e:
                note = f"xatlas failed ({type(e).__name__}); the built-in box method was used instead."
        elif method in ("xatlas", "xatlas_fast"):
            note = xatlas_missing_note()
    if res is None:
        ids, table, charts = box_unwrap(p, tg, size, padding, cancel)
        res, used = (ids, table, charts), "box"
    ids, table, charts = res
    out = _assemble(t, good, ids, table)
    out.update({"method": used, "note": note, "charts": int(charts), "size": size, "padding": padding})
    return out


def _assemble(t, good, ids, table) -> dict:
    """Turn per-corner uv ids into a new vertex list: a vertex is split wherever its uv differs. Degenerate triangles
    (good == False) get a harmless point so every triangle has UVs."""
    full = np.full((len(t), 3), len(table), np.int64)
    full[good] = ids
    table = np.vstack([table, [0.0, 0.0]])
    key = t.reshape(-1) * (len(table) + 1) + full.reshape(-1)       # new vertex = (old vertex, uv vertex)
    uniq, inv = np.unique(key, return_inverse=True)
    vmap = uniq // (len(table) + 1)
    uvid = uniq % (len(table) + 1)
    uv = table[uvid].astype(np.float32)
    new_tris = inv.reshape(-1, 3).astype(np.int64)
    tri_uv = uv[new_tris[good]].astype(np.float64)
    a = tri_uv[:, 1] - tri_uv[:, 0]
    b = tri_uv[:, 2] - tri_uv[:, 0]
    coverage = float(np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() * 0.5)
    return {"vmap": vmap.astype(np.int64), "tris": new_tris, "uv": uv, "coverage": min(coverage, 1.0),
            "skipped": int((~good).sum())}


def _good_triangles(p, t):
    return triangle_normals_areas(p, t)[1] > 1e-14 * max(float(np.ptp(p, axis=0).max()) ** 2, 1e-30)


def generate_atlas(parts: list, method: str = "auto", size: int = 2048, padding: int = 4, cancel=None) -> dict:
    """UVs for several meshes that will share ONE texture. parts is a list of (points, tris) or None, where points
    are in a common space (world coordinates), so texel density is even across parts. Islands never join across
    parts. Returns {"parts": [per-part result like generate_uvs, or None], "method", "note", "charts", "coverage",
    "size", "padding"}; each part's coverage is its share of the shared square."""
    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}")
    size = int(max(64, min(size, 16384)))
    padding = int(max(0, min(padding, size // 8)))
    items = []                                                       # (part index, points, tris, good)
    for i, pt in enumerate(parts):
        if pt is None:
            continue
        p, t = np.asarray(pt[0], np.float64), np.asarray(pt[1], np.int64)
        if len(t) == 0 or len(p) < 3:
            continue
        good = _good_triangles(p, t)
        if good.sum():
            items.append((i, p, t, good))
    if not items:
        raise UVGenError("There are no triangles to unwrap.")
    note, used, per = "", method, None
    if method in ("auto", "xatlas", "xatlas_fast"):
        if have_xatlas():
            try:
                per = _xatlas_atlas(items, size, padding, cancel, fast=method == "xatlas_fast")
                used = "xatlas"
            except UVGenError as e:
                if str(e) == "cancelled":
                    raise
                note = f"xatlas could not be used ({e}); the built-in box method was used instead."
            except Exception as e:
                note = f"xatlas failed ({type(e).__name__}); the built-in box method was used instead."
        elif method in ("xatlas", "xatlas_fast"):
            note = xatlas_missing_note()
    if per is None:
        per = _box_atlas(items, size, padding, cancel)
        used = "box"
    out = [None] * len(parts)
    charts = 0
    total = 0.0
    for (i, p, t, good), (ids, table, nch) in zip(items, per):
        r = _assemble(t, good, ids, table)
        r.update({"method": used, "note": note, "charts": int(nch), "size": size, "padding": padding})
        out[i] = r
        charts += int(nch)
        total += r["coverage"]
    return {"parts": out, "method": used, "note": note, "charts": charts, "coverage": min(total, 1.0),
            "size": size, "padding": padding}


def _box_atlas(items, size, padding, cancel):
    charts = []
    for _i, p, t, good in items:
        _check(cancel)
        charts.append(box_charts(p, t[good], cancel))
    offs = np.cumsum([0] + [c[2] for c in charts])
    boxes_lo, boxes_hi = [], []
    for flat, chart, nchart in charts:
        cid = np.repeat(chart, 3)
        lo = np.full((nchart, 2), np.inf)
        hi = np.full((nchart, 2), -np.inf)
        np.minimum.at(lo, cid, flat)
        np.maximum.at(hi, cid, flat)
        boxes_lo.append(lo)
        boxes_hi.append(hi)
    lo, hi = np.vstack(boxes_lo), np.vstack(boxes_hi)
    scale, pos = pack_charts(np.maximum(hi - lo, 1e-9), size, padding)
    _check(cancel)
    per = []
    for k, (flat, chart, nchart) in enumerate(charts):
        cid = np.repeat(chart, 3) + offs[k]
        tex = (flat - lo[cid]) * scale + pos[cid]
        per.append((np.arange(len(flat)).reshape(-1, 3), np.clip(tex / float(size), 0.0, 1.0), nchart))
    return per


def _xatlas_atlas(items, size, padding, cancel, fast: bool = False):
    welds, meshes = [], []
    for _i, p, t, good in items:
        weld = weld_ids(p)
        first = np.zeros(int(weld.max()) + 1, np.int64)
        first[weld[::-1]] = np.arange(len(weld))[::-1]
        meshes.append((p[first].astype(np.float32), weld[t[good]].astype(np.uint32)))
        welds.append(weld)
    _check(cancel)
    res = run_xatlas(meshes, size, padding, cancel, **_FAST_ENV if fast else {})
    w, h = res["width"], res["height"]
    per = []
    for m, (_i, p, t, good) in enumerate(items):
        vmapping, new_idx, uvs = res["meshes"][m]
        uvs = np.asarray(uvs, np.float64)
        new_idx = np.asarray(new_idx, np.int64).reshape(-1, 3)
        tg = t[good]
        if len(new_idx) != len(tg):
            raise UVGenError("xatlas changed the triangle count")
        uvs = square_uvs(uvs, w, h)
        if not np.array_equal(np.asarray(vmapping, np.int64)[new_idx], welds[m][tg]):
            raise UVGenError("xatlas reordered the triangles")
        per.append((new_idx, _orient_charts(new_idx, uvs), 0))
    if per and res["charts"]:
        per[0] = (per[0][0], per[0][1], res["charts"])            # xatlas counts charts for the whole atlas
    return per


# ---------------------------------------------------------------------------------------------------------
# xatlas in its own process
# ---------------------------------------------------------------------------------------------------------
# xatlas (as wrapped for Python) prints only a short summary when it finishes, never percentages (see tools/diag_xatlas.bat), so
# this stays empty in normal use and the bar uses the time-based guess. The reader is kept for builds that do print progress
# (switch it on with the environment variable GLEEK_XATLAS_VERBOSE=1).
# What the running xatlas says about itself, for the UV tab: {"stage": text, "frac": 0..1 over the whole run or None}.
# It is written by the thread that watches the worker and read by the viewer's once-a-second timer.
PROGRESS = {"stage": "", "frac": None}
RAW_LOG = None            # set to a list to keep every line xatlas printed with its time (tools/diag_xatlas.py does this)

# xatlas's stages in order, with a rough share of the whole run (the charts take by far the longest). The shares are
# a guess, so the bar is only a guide; a stage not recognised leaves the bar to the time-based guess.
_STAGES = (("pack", 0.80, 0.97), ("output", 0.97, 1.0), ("build", 0.97, 1.0), ("chart", 0.03, 0.80), ("add", 0.0, 0.03))   # most specific first: "Packing charts" is a pack stage
_PCT = re.compile(r"(\d{1,3})\s*%")


def reset_progress():
    PROGRESS["stage"], PROGRESS["frac"] = "", None


def parse_progress(line: str):
    """(stage text, share of the whole run 0-0.99 or None) from one line of xatlas's verbose output; (text, None)
    when the line has no percentage or the stage is not one we know."""
    text = re.sub(r"[\[\]#=\-._|]+|\d{1,3}\s*%", " ", line)
    text = " ".join(text.split()).strip()
    m = _PCT.search(line)
    if not m:
        return text, None
    pct = min(100, int(m.group(1))) / 100.0
    low = text.lower()
    for key, lo, hi in _STAGES:
        if key in low:
            return text, min(0.99, lo + (hi - lo) * pct)
    return text, None


def _watch_output(stream):
    """Read the worker's output as it arrives; a carriage return and a newline both end a progress line."""
    buf = ""
    while True:
        chunk = stream.read1(256) if hasattr(stream, "read1") else stream.read(256)
        if not chunk:
            return
        buf += chunk.decode("utf-8", "replace")
        parts = re.split(r"[\r\n]+", buf)
        buf = parts.pop()
        for line in parts:
            line = line.strip()
            if not line or line.startswith("@stage"):
                continue
            if RAW_LOG is not None:
                RAW_LOG.append((time.monotonic(), line))
            stage, frac = parse_progress(line)
            if stage:
                PROGRESS["stage"] = stage
            if frac is not None:
                PROGRESS["frac"] = max(PROGRESS["frac"] or 0.0, frac)         # never goes backwards


def _worker_command(job: str, result: str) -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "xatlas-worker", job, result]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py"), "xatlas-worker", job, result]


def run_xatlas(meshes: list, size: int, padding: int, cancel=None, env: dict | None = None) -> dict:
    """Run xatlas on [(positions float32, indices uint32)] in a separate process and return its result dict
    ({"meshes": [(vmapping, indices, uvs)], "width", "height", "charts"}). The process is killed the moment `cancel()`
    says so (UVGenError "cancelled"). If it cannot be started at all, xatlas runs in this process instead (no progress
    and no early cancel). If the process dies without saying why (a crash inside xatlas), it is tried once more without
    xatlas's progress output, which is the part that can differ from a plain run; a worker that fails with a message
    raises UVGenError at once, so the caller falls back to the box method."""
    import xatlas_worker as xw
    try:
        return _run_worker(xw, meshes, size, padding, cancel, env or {})
    except _SilentCrash as first:
        quiet = dict(env or {}, GLEEK_XATLAS_VERBOSE="0", GLEEK_XATLAS_UNBUFFER="0")   # (already the default; this also overrides an env from the caller)
        try:
            res = _run_worker(xw, meshes, size, padding, cancel, quiet)
        except _SilentCrash:
            raise UVGenError(str(first))
        res["retried_quiet"] = True
        return res


class _SilentCrash(UVGenError):
    """The worker process died with no message (so not an error xatlas reported)."""


def _run_worker(xw, meshes, size, padding, cancel, env: dict) -> dict:
    reset_progress()
    tmp = tempfile.mkdtemp(prefix="gleek_xatlas_")
    job, out = os.path.join(tmp, "job.npz"), os.path.join(tmp, "result.npz")
    try:
        np.savez(job, **xw.pack_job(meshes, size, padding))
        kw = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "stdin": subprocess.DEVNULL}
        if env:
            kw["env"] = dict(os.environ, **env)
        if os.name == "nt":
            kw["creationflags"] = 0x08000000                      # CREATE_NO_WINDOW: no black console flash
        try:
            proc = subprocess.Popen(_worker_command(job, out), **kw)
        except OSError:
            if env.get("GLEEK_XATLAS_FAST") == "1":                # cannot start a process: do it here
                return xw.run_job(meshes, size, padding, fast=True)
            return xw.run_job(meshes, size, padding)
        err = []
        t1 = threading.Thread(target=_watch_output, args=(proc.stdout,), daemon=True)
        t2 = threading.Thread(target=lambda: err.append(proc.stderr.read().decode("utf-8", "replace")), daemon=True)
        t1.start()
        t2.start()
        while proc.poll() is None:
            if cancel is not None and cancel():
                proc.kill()
                proc.wait()
                raise UVGenError("cancelled")
            time.sleep(0.1)
        t1.join(2.0)
        t2.join(2.0)
        if proc.returncode != 0 or not os.path.exists(out):
            msg = (err[0].strip().splitlines() or [""])[-1] if err else ""
            if msg:
                raise UVGenError(msg)
            raise _SilentCrash(f"the xatlas process stopped unexpectedly (exit code {proc.returncode})")
        with np.load(out) as z:
            return xw.unpack_result(z)
    finally:
        reset_progress()
        try:
            for f in os.listdir(tmp):
                os.remove(os.path.join(tmp, f))
            os.rmdir(tmp)
        except OSError:
            pass


def summary(res: dict) -> str:
    name = "xatlas" if res["method"] == "xatlas" else "box projection"
    s = (f"UVs made with {name}: {res['charts']:,} islands, {res['coverage'] * 100:.0f}% of the square used, "
         f"{len(res['uv']):,} vertices.")
    if res.get("skipped"):
        s += f" {res['skipped']:,} zero-area triangles were left unwrapped."
    return (s + " " + res["note"]).strip()


# ---------------------------------------------------------------------------------------------------------
# baking vertex colours into an image
# ---------------------------------------------------------------------------------------------------------
def bake_colors(uv, tris, vcol=None, tcol=None, size: int = 2048, cancel=None, gutter: int | None = None,
                canvas=None, finish: bool = True):
    """Paint colours onto the UV layout.

    uv (V,2) is V-up (0..1), tris (M,3) index uv. Give either vcol (V,3|4 floats 0..255, blended across each
    triangle) or tcol (M,3 floats, one flat colour per triangle). Returns (image (size,size,3) uint8 with row 0 at
    v=0, the bottom of the picture as UV space has it; filled (size,size) bool of the pixels the islands cover).
    Pixels outside the islands next to them get a gutter of the island's own colour (so seams and mipmaps do not show
    a halo); the rest takes the average colour."""
    size = int(size)
    uv = np.asarray(uv, np.float64)
    tris = np.asarray(tris, np.int64)
    if (vcol is None) == (tcol is None):
        raise ValueError("give vertex colours or triangle colours")
    P = uv[tris] * size                                      # (M, 3, 2) in pixels
    if vcol is not None:
        C = np.asarray(vcol, np.float32)[:, :3][tris]        # (M, 3, 3)
    else:
        C = np.repeat(np.asarray(tcol, np.float32)[:, None, :3], 3, axis=1)
    if canvas is None:
        img = np.zeros((size, size, 3), np.float32)
        filled = np.zeros((size, size), bool)
    else:                                                    # several parts painted onto one picture
        img, filled = canvas
    x, y = P[:, :, 0], P[:, :, 1]
    den = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])
    ok = np.abs(den) > 1e-12
    x0 = np.floor(x.min(1) - 0.5).astype(np.int64)
    y0 = np.floor(y.min(1) - 0.5).astype(np.int64)
    ext = np.maximum(np.ceil(x.max(1) + 0.5) - x0, np.ceil(y.max(1) + 0.5) - y0).astype(np.int64) + 1
    classes = [4, 8, 16, 32, 64]
    lo = 0
    jobs = []
    for B in classes:
        jobs.append((B, np.nonzero(ok & (ext > lo) & (ext <= B))[0]))
        lo = B
    big = np.nonzero(ok & (ext > lo))[0]

    def paint(sel, B):
        gx = np.arange(B)
        ix = x0[sel][:, None, None] + gx[None, None, :]
        iy = y0[sel][:, None, None] + gx[None, :, None]
        ix, iy = np.broadcast_to(ix, (len(sel), B, B)), np.broadcast_to(iy, (len(sel), B, B))
        px, py = ix + 0.5, iy + 0.5
        X, Y, d = x[sel][:, :, None, None], y[sel][:, :, None, None], den[sel][:, None, None]
        w0 = ((Y[:, 1] - Y[:, 2]) * (px - X[:, 2]) + (X[:, 2] - X[:, 1]) * (py - Y[:, 2])) / d
        w1 = ((Y[:, 2] - Y[:, 0]) * (px - X[:, 2]) + (X[:, 0] - X[:, 2]) * (py - Y[:, 2])) / d
        w2 = 1.0 - w0 - w1
        eps = 1e-3
        inside = (w0 >= -eps) & (w1 >= -eps) & (w2 >= -eps) & (ix >= 0) & (ix < size) & (iy >= 0) & (iy < size)
        t, r, c = np.nonzero(inside)
        if not len(t):
            return
        a, b, g = w0[t, r, c], w1[t, r, c], w2[t, r, c]
        col = (a[:, None] * C[sel][t, 0] + b[:, None] * C[sel][t, 1] + g[:, None] * C[sel][t, 2])
        yy, xx = iy[t, r, c], ix[t, r, c]
        img[yy, xx] = np.clip(col, 0, 255)
        filled[yy, xx] = True

    for B, idx in jobs:
        step = max(1, 1_500_000 // (B * B))
        for s in range(0, len(idx), step):
            _check(cancel)
            paint(idx[s:s + step], B)
    for i in big:
        _check(cancel)
        paint(np.array([i]), int(ext[i]))
    if not finish:
        return img, filled
    return finish_bake(img, filled, gutter)


def finish_bake(img, filled, gutter: int | None = None):
    """Round a painted canvas to bytes, add the gutter and fill the empty rest with the average colour."""
    size = img.shape[0]
    out = np.clip(img + 0.5, 0, 255).astype(np.uint8)
    from comfy_actions import dilate_fill
    steps = gutter if gutter is not None else max(4, size // 256)
    out, grown = dilate_fill(out, filled, steps)
    if grown.any() and not grown.all():
        out[~grown] = out[grown].mean(0).astype(np.uint8)
    return out, filled
