"""Gleek3Deek analysis, UV maths: diagnostics, islands, overlaps, texel density and stretch, the texture-size estimate and the heat colours (pure numpy).
"""
from __future__ import annotations

import numpy as np
from vtkmodules.util import numpy_support


# ---------------------------------------------------------------------------
# UV diagnostics (pure numpy, so they are easy to test)
# ---------------------------------------------------------------------------
UV_TESTS = [
    ("oob", "Out-of-bounds UVs", "Triangles with a UV outside the 0 to 1 square (they sample a repeated or empty texture)",
     (255, 150, 30)),
    ("flip", "Flipped UVs", "Stray triangles whose UV winding is opposite to the rest of the model (they sample the texture mirrored). Whole mirrored islands are reported under Mirrored islands instead",
     (230, 40, 50)),
    ("zero", "Zero-area UVs", "Triangles squashed to a line or point in UV space (they have no texture of their own)",
     (240, 215, 40)),
    ("overlap", "Overlapping islands", "Islands that partly cover each other in UV space (they share texture pixels by accident)",
     (50, 200, 230)),
    ("stack", "Stacked islands", "Islands that sit (almost) exactly on top of each other (they share the same texture pixels on purpose or by mistake)",
     (150, 95, 235)),
    ("mirror", "Mirrored islands", "Whole islands laid out the opposite way round to the model (their texture reads mirrored)",
     (235, 115, 175)),
]


UV_ISLAND_TESTS = ("overlap", "stack", "mirror")      # need island detection, which is computed on demand


UV_COLOR_OK = (176, 184, 194)


UV_COLOR_MIX = (250, 250, 250)                     # more than one problem on the same triangle


def fan_triangulate(offsets, conn):
    """Polygon connectivity (VTK offsets + connectivity) -> (triangles Mx3, parent polygon index per triangle)."""
    offsets = np.asarray(offsets, np.int64)
    conn = np.asarray(conn, np.int64)
    sizes = np.diff(offsets)
    if len(sizes) == 0:
        return np.empty((0, 3), np.int64), np.empty(0, np.int64)
    if (sizes == 3).all():
        return conn[offsets[0]:offsets[0] + 3 * len(sizes)].reshape(-1, 3), np.arange(len(sizes))
    tris, parents = [], []
    for k in np.unique(sizes):
        if k < 3:
            continue
        idx = np.nonzero(sizes == k)[0]
        st = offsets[idx]
        for i in range(1, int(k) - 1):
            tris.append(np.stack([conn[st], conn[st + i], conn[st + i + 1]], 1))
            parents.append(idx)
    if not tris:
        return np.empty((0, 3), np.int64), np.empty(0, np.int64)
    return np.concatenate(tris), np.concatenate(parents)


def uv_diagnose(uv, tris, tol: float = 1e-4):
    """Per-triangle UV tests. Returns bool arrays oob / flip / zero plus the winding that counts as normal.
    'Flipped' means: opposite winding to the majority of the model (the majority sets the UV convention,
    which differs between exporters), so a mirrored half of a symmetrical model is reported too."""
    uv = np.asarray(uv, np.float64)[:, :2]
    tris = np.asarray(tris, np.int64)
    a, b, c = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
    area2 = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    tri_uv = np.stack([a, b, c], 1)
    oob = ((tri_uv < -tol) | (tri_uv > 1.0 + tol)).any(axis=(1, 2))
    zero = np.abs(area2) < 1e-12
    sign = np.sign(area2)
    pos, neg = int((sign > 0).sum()), int((sign < 0).sum())
    ref = 1.0 if pos >= neg else -1.0
    flip = (~zero) & (sign != ref)
    return {"oob": oob, "flip": flip, "zero": zero, "ref": ref, "area2": area2}


# ----- islands, overlaps, stacking, mirroring (UV Phase 3)
def _hash_rows(cols):
    """One 64-bit key per row from several int64 columns (collisions are astronomically unlikely)."""
    h = np.zeros(len(cols[0]), np.uint64)
    for k, c in enumerate(cols):
        h = (h * np.uint64(0x9E3779B97F4A7C15) + c.astype(np.uint64) + np.uint64(k + 1)) * np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(29)
    return h


def connected_components(n: int, a, b):
    """Component label per node for an undirected edge list (vectorised union-find with pointer jumping)."""
    parent = np.arange(n)
    a, b = np.asarray(a, np.int64), np.asarray(b, np.int64)
    while True:
        pa, pb = parent[a], parent[b]
        diff = pa != pb
        if not diff.any():
            break
        lo, hi = np.minimum(pa[diff], pb[diff]), np.maximum(pa[diff], pb[diff])
        np.minimum.at(parent, hi, lo)
        while True:
            pp = parent[parent]
            if (pp == parent).all():
                break
            parent = pp
    return parent


def uv_islands(points, uv, tris):
    """Island index per triangle. Vertices that share both their 3D position and their UV count as one (so
    vertices split only for normals do not break an island), and islands are what stays connected through
    shared vertices. Stacked copies of a part stay separate because they sit at different 3D positions."""
    P = np.asarray(points, np.float64)[:, :3]
    uv = np.asarray(uv, np.float64)[:, :2]
    tris = np.asarray(tris, np.int64)
    size = max(float(np.ptp(P, axis=0).max()) if len(P) else 1.0, 1e-12)
    q3 = np.round(P / (size * 1e-6)).astype(np.int64)
    q2 = np.round(uv * 1e6).astype(np.int64)
    key = _hash_rows([q3[:, 0], q3[:, 1], q3[:, 2], q2[:, 0], q2[:, 1]])
    _u, weld = np.unique(key, return_inverse=True)
    weld = weld.ravel()
    t = weld[tris]
    comp = connected_components(len(_u), np.concatenate([t[:, 0], t[:, 1], t[:, 2]]),
                                np.concatenate([t[:, 1], t[:, 2], t[:, 0]]))
    _c, island = np.unique(comp[t[:, 0]], return_inverse=True)
    return island.ravel(), len(_c)


def uv_raster_overlaps(uv, tris, island, n_islands: int, res: int = 512, max_candidates: int = 24_000_000):
    """Rasterise every triangle on a pixel grid (pixel centres, so the result does not depend on vertex order)
    and count: pixels covered per island, and pixels shared by each pair of islands.
    Returns (area[n_islands], {(a, b): shared pixels}) with a < b."""
    uv = np.clip(np.asarray(uv, np.float64)[:, :2], -16.0, 16.0)
    tris = np.asarray(tris, np.int64)
    lo = np.floor(uv.min(0))
    tri_uv = uv[tris]                                       # (M, 3, 2)
    d = (tri_uv[:, 1, 0] - tri_uv[:, 0, 0]) * (tri_uv[:, 2, 1] - tri_uv[:, 0, 1]) \
        - (tri_uv[:, 1, 1] - tri_uv[:, 0, 1]) * (tri_uv[:, 2, 0] - tri_uv[:, 0, 0])
    keep = np.abs(d) > 1e-14
    idx = np.nonzero(keep)[0]
    if not len(idx):
        return np.zeros(n_islands), {}
    R = float(res)
    for _ in range(6):                                      # lower the resolution if the work would explode
        X = (tri_uv[idx, :, 0] - lo[0]) * R
        Y = (tri_uv[idx, :, 1] - lo[1]) * R
        x0, x1 = np.floor(X.min(1)).astype(np.int64), np.floor(X.max(1)).astype(np.int64)
        y0, y1 = np.floor(Y.min(1)).astype(np.int64), np.floor(Y.max(1)).astype(np.int64)
        w, h = x1 - x0 + 1, y1 - y0 + 1
        cnt = w * h
        if cnt.sum() <= max_candidates:
            break
        R *= 0.6
    NI = np.int64(max(n_islands, 1))
    W = np.int64(1 << 20)
    found = []
    start, total = 0, len(idx)
    cum = np.cumsum(cnt)
    while start < total:
        base = cum[start - 1] if start else 0
        end = int(np.searchsorted(cum, base + 3_000_000, side="right"))
        end = min(max(end, start + 1), total)
        c, ww = cnt[start:end], w[start:end]
        rep_i = np.repeat(np.arange(start, end), c)
        k = np.arange(int(c.sum())) - np.repeat(np.cumsum(c) - c, c)
        wr = ww[rep_i - start]
        px = x0[rep_i] + (k % wr)
        py = y0[rep_i] + (k // wr)
        cx, cy = px + 0.5, py + 0.5
        ax, ay = X[rep_i, 0], Y[rep_i, 0]
        bx, by = X[rep_i, 1], Y[rep_i, 1]
        qx, qy = X[rep_i, 2], Y[rep_i, 2]
        dd = (bx - ax) * (qy - ay) - (by - ay) * (qx - ax)
        w0 = ((bx - cx) * (qy - cy) - (by - cy) * (qx - cx)) / dd
        w1 = ((qx - cx) * (ay - cy) - (qy - cy) * (ax - cx)) / dd
        w2 = 1.0 - w0 - w1
        ok = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        pix = (py[ok] + 4096) * W + (px[ok] + 4096)
        isl = island[idx[rep_i[ok]]].astype(np.int64)
        found.append(np.unique(pix * NI + isl))
        start = end
    keys = np.unique(np.concatenate(found)) if found else np.empty(0, np.int64)
    if not len(keys):
        return np.zeros(n_islands), {}
    pix, isl = keys // NI, keys % NI
    area = np.bincount(isl, minlength=n_islands).astype(float)
    # pixels shared by islands: keys are sorted by pixel, then island, so islands that share a pixel are
    # neighbours in the list. Distances 1..3 cover every pair in groups of up to four islands.
    pairs = {}
    for dist in (1, 2, 3):
        if len(keys) <= dist:
            break
        same = pix[dist:] == pix[:-dist]
        if not same.any():
            continue
        a, b = isl[:-dist][same], isl[dist:][same]
        pk, pc = np.unique(a * NI + b, return_counts=True)
        for k, c in zip(pk, pc):
            key2 = (int(k // NI), int(k % NI))
            pairs[key2] = pairs.get(key2, 0) + int(c)
    return area, pairs


UV_ISLAND_MAX_TRIS = 4_000_000      # about 1 s and 0.35 GB per million triangles; larger parts skip the island tests


class Cancelled(Exception):
    """Raised inside an analysis when the user pressed Cancel."""


def _check(cancel):
    if cancel is not None and cancel():
        raise Cancelled()


def run_parts(func, inputs: list, label: str, cancel=None, progress=None) -> list:
    """Run func(data, cancel) for every part, in order. A part that fails gives None (as it always did); Cancel
    raises Cancelled, checked before every part and, inside func, between its stages. Nothing here touches VTK
    objects of the live scene: inputs are read-only copies, so this can run on a worker thread."""
    out = []
    n = len(inputs)
    for i, data in enumerate(inputs):
        _check(cancel)
        if progress is not None:
            progress(f"{label}: part {i + 1} of {n} …" if n > 1 else f"{label} …")
        try:
            out.append(func(data, cancel))
        except Cancelled:
            raise
        except Exception:
            out.append(None)
    return out


def cavity_per_vertex(points, tris, cancel=None):
    """Cheap 'is this vertex in a crease?' value in 0..1 (0 flat or convex, 1 deep crease), used by the Fake AO
    option. For every edge, how far the neighbour lies in front of this vertex's tangent plane (area-weighted
    normal): neighbours above the plane mean a concave spot. Averaged per vertex and smoothed once. It sees local
    creases only (no distant occluders) and depends on mesh density, which is fine for a fake."""
    pts = np.asarray(points, np.float64)
    t = np.asarray(tris, np.int64)
    n = len(pts)
    out = np.zeros(n, np.float32)
    if n == 0 or len(t) == 0:
        return out
    p0, p1, p2 = pts[t[:, 0]], pts[t[:, 1]], pts[t[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)                     # length = 2 x area, so this is area weighting
    nrm = np.zeros((n, 3))
    for k in range(3):
        for c in range(3):
            nrm[:, c] += np.bincount(t[:, k], weights=fn[:, c], minlength=n)
    ln = np.linalg.norm(nrm, axis=1)
    nrm /= np.maximum(ln, 1e-30)[:, None]
    _check(cancel)
    a = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
    b = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
    a, b = np.concatenate([a, b]), np.concatenate([b, a])   # both directions
    e = pts[b] - pts[a]
    el = np.maximum(np.linalg.norm(e, axis=1), 1e-30)
    sv = np.einsum("ij,ij->i", nrm[a], e) / el           # > 0: the neighbour is in front of the surface
    cnt = np.maximum(np.bincount(a, minlength=n), 1)
    cav = np.bincount(a, weights=sv, minlength=n) / cnt
    _check(cancel)
    cav = 0.5 * cav + 0.5 * (np.bincount(a, weights=cav[b], minlength=n) / cnt)   # one smoothing pass
    return np.clip(cav * 2.0, 0.0, 1.0).astype(np.float32)


def cavity_part(pd, cancel=None):
    """cavity_per_vertex() for one part's polydata (None when it has no polygon surface)."""
    if pd is None or pd.GetNumberOfPolys() == 0:
        return None
    polys = pd.GetPolys()
    tris, _parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                    numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    if not len(tris):
        return None
    return cavity_per_vertex(numpy_support.vtk_to_numpy(pd.GetPoints().GetData()), tris, cancel)


def uv_island_tests(points, uv, tris, flip, stack_ratio: float = 0.8, min_ratio: float = 0.05, cancel=None):
    """Overlapping / stacked / mirrored islands. Returns per-triangle bool flags, the island count, the
    number of islands involved in each test, and the 'flip' flags with whole mirrored islands taken out
    (those are reported as mirrored islands instead of as thousands of single flipped triangles)."""
    island, n = uv_islands(points, uv, tris)
    flip = np.asarray(flip, bool)
    ntri = np.bincount(island, minlength=n).astype(float)
    nflip = np.bincount(island, weights=flip.astype(float), minlength=n)
    mirrored = nflip > 0.5 * np.maximum(ntri, 1)
    _check(cancel)
    area, pairs = uv_raster_overlaps(uv, tris, island, n)
    over = np.zeros(n, bool)
    stack = np.zeros(n, bool)
    for (a, b), px in pairs.items():
        r = px / max(min(area[a], area[b]), 1.0)
        if r >= stack_ratio:
            stack[a] = stack[b] = True
        elif r >= min_ratio:
            over[a] = over[b] = True
    return {"overlap": over[island], "stack": stack[island], "mirror": mirrored[island],
            "flip": flip & ~mirrored[island], "n": n,
            "involved": {"overlap": int(over.sum()), "stack": int(stack.sum()), "mirror": int(mirrored.sum())}}


# ----- texel density and stretch (UV Phase 2)
UV_HEAT_MODES = [("off", "Off"), ("density", "Texel density"), ("stretch", "Stretch (distortion)"), ("grid", "Test grid (squares)")]
UV_GRID_DEFAULT = 8                        # squares across one UV tile, as a texture artist's grid has


UV_HEAT_DEFAULTS = {"dens_low": 0.5, "dens_high": 2.0, "stretch": 2.0}


_HEAT_STOPS = [(0.0, (50, 110, 255)), (0.5, (60, 200, 100)), (1.0, (230, 50, 50))]      # blue, green, red


_STRETCH_STOPS = [(0.0, (60, 200, 100)), (0.5, (240, 215, 60)), (1.0, (230, 50, 50))]    # green, yellow, red


def uv_metrics(points, uv, tris):
    """Per-triangle texel density and stretch.
    dens   = sqrt(UV area / 3D area): UV units per model unit (0 when either area is degenerate)
    stretch = larger / smaller singular value of the 3D->UV mapping (1 = no distortion apart from uniform
              scale; independent of density; 1000 stands in for 'infinitely squashed')
    area3  = 3D area of the triangle (used to weight the reference density)."""
    P = np.asarray(points, np.float64)[:, :3]
    uv = np.asarray(uv, np.float64)[:, :2]
    tris = np.asarray(tris, np.int64)
    p0, p1, p2 = P[tris[:, 0]], P[tris[:, 1]], P[tris[:, 2]]
    q0, q1, q2 = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
    area3 = 0.5 * np.linalg.norm(np.cross(p1 - p0, p2 - p0), axis=1)
    a2 = (q1[:, 0] - q0[:, 0]) * (q2[:, 1] - q0[:, 1]) - (q1[:, 1] - q0[:, 1]) * (q2[:, 0] - q0[:, 0])
    auv = 0.5 * np.abs(a2)
    ok = (auv > 1e-12) & (area3 > 1e-18)
    dens = np.zeros(len(tris))
    dens[ok] = np.sqrt(auv[ok] / area3[ok])
    stretch = np.full(len(tris), 1000.0)
    if ok.any():
        d = np.where(ok, a2, 1.0)[:, None]                                  # 2A, avoiding 0/0
        ss = (p0 * (q1[:, 1] - q2[:, 1])[:, None] + p1 * (q2[:, 1] - q0[:, 1])[:, None]
              + p2 * (q0[:, 1] - q1[:, 1])[:, None]) / d
        st = (p0 * (q2[:, 0] - q1[:, 0])[:, None] + p1 * (q0[:, 0] - q2[:, 0])[:, None]
              + p2 * (q1[:, 0] - q0[:, 0])[:, None]) / d
        a, b, c = (ss * ss).sum(1), (ss * st).sum(1), (st * st).sum(1)
        root = np.sqrt(np.maximum((a - c) ** 2 + 4 * b * b, 0.0))
        big = np.sqrt(np.maximum((a + c + root) / 2, 0.0))
        small = np.sqrt(np.maximum((a + c - root) / 2, 0.0))
        good = ok & (small > 1e-12)
        stretch[good] = np.minimum(big[good] / small[good], 1000.0)
    return {"dens": dens, "stretch": stretch, "area3": area3, "valid": ok}


def weighted_median(values, weights):
    values, weights = np.asarray(values, float), np.asarray(weights, float)
    if not len(values):
        return 0.0
    order = np.argsort(values)
    cum = np.cumsum(weights[order])
    return float(values[order][min(np.searchsorted(cum, cum[-1] / 2.0), len(values) - 1)])


def weighted_percentile(values, weights, q: float):
    """The value below which a share q (0-1) of the total weight lies."""
    values, weights = np.asarray(values, float), np.asarray(weights, float)
    if not len(values):
        return 0.0
    order = np.argsort(values)
    cum = np.cumsum(weights[order])
    return float(values[order][min(np.searchsorted(cum, cum[-1] * q), len(values) - 1)])


def next_pow2(x: float, lo: int = 16) -> int:
    """The smallest power of two that is at least x (and at least lo)."""
    n = lo
    while n < x and n < 1 << 20:
        n *= 2
    return n


def view_pixels_per_cm(render_height: float, depth: float, fov_deg: float, cm_per_unit: float,
                       ortho_scale: float = 0.0, sharpness: float = 1.0) -> float:
    """Pixels per cm a surface covers in a render `render_height` pixels tall, times `sharpness` (texels wanted per
    pixel). depth is the distance along the view from the camera in model units; fov_deg is the vertical view
    angle. A parallel view (ortho_scale > 0, half the visible height in model units) has no distance effect.
    0 when the numbers cannot give one."""
    if render_height <= 0 or cm_per_unit <= 0 or sharpness <= 0:
        return 0.0
    if ortho_scale > 0:
        visible = 2.0 * ortho_scale
    else:
        if depth <= 0 or not 0.0 < fov_deg < 180.0:
            return 0.0
        visible = 2.0 * depth * float(np.tan(np.radians(fov_deg) / 2.0))
    return float(render_height) / (visible * cm_per_unit) * float(sharpness)


def nearest_depth(corners, cam_pos, view_dir) -> float:
    """Smallest distance along the view direction to any of the points (0 or less when all are behind the camera)."""
    d = (np.asarray(corners, float) - np.asarray(cam_pos, float)) @ np.asarray(view_dir, float)
    d = d[d > 0]
    return float(d.min()) if len(d) else 0.0


def uv_texture_need(metrics: list, target: float, worst_share: float = 0.9):
    """Texture size needed to give every part of the surface `target` pixels per model unit, from uv_metrics()
    results. A stretched triangle is only as sharp as its weaker direction, so that is what counts.
    Returns None when nothing usable. Sizes are pixels along one side of a square map:
      typical  - enough for half of the surface area            worst - enough for `worst_share` of it
      ideal    - the same typical figure if there were no stretch (the cost of distortion is typical / ideal)
    weak_typ / weak_low are the weaker-direction densities (UV units per model unit) at the median and at the
    low end, for reporting what an existing map delivers; coverage is the share of the 0-1 square the triangles
    fill (overlapping UVs count twice, so it can read high)."""
    ms = [m for m in metrics if m is not None]
    if not ms or target <= 0:
        return None
    n_all = sum(len(m["dens"]) for m in ms)
    ok = np.concatenate([m["valid"] for m in ms])
    if not ok.any():
        return None
    dens = np.concatenate([m["dens"] for m in ms])[ok]
    stretch = np.clip(np.concatenate([m["stretch"] for m in ms])[ok], 1.0, 1000.0)
    area = np.concatenate([m["area3"] for m in ms])[ok]
    weak = dens / np.sqrt(stretch)
    need = target / weak
    typical = weighted_percentile(need, area, 0.5)
    worst = weighted_percentile(need, area, worst_share)
    ideal = weighted_percentile(target / dens, area, 0.5)
    return {"typical": typical, "worst": worst, "ideal": ideal,
            "typical_px": next_pow2(typical), "worst_px": next_pow2(worst), "ideal_px": next_pow2(ideal),
            "weak_typ": weighted_percentile(weak, area, 0.5), "weak_low": weighted_percentile(weak, area, 1.0 - worst_share),
            "coverage": float((dens * dens * area).sum()), "valid_share": float(ok.sum()) / max(n_all, 1)}


def _ramp(u, stops):
    u = np.clip(np.asarray(u, float), 0.0, 1.0)
    xs = [x for x, _c in stops]
    return np.stack([np.interp(u, xs, [c[k] for _x, c in stops]) for k in range(3)], 1).astype(np.uint8)


def uv_heat_density(dens, valid, ref, low, high):
    """Colours for texel density relative to the reference: blue when below `low` x, green at 1 x, red above
    `high` x (all in log space). Invalid triangles are grey."""
    low = min(max(low, 0.01), 0.99)
    high = max(high, 1.01)
    lr = np.log2(np.maximum(np.asarray(dens, float), 1e-12) / max(ref, 1e-12))
    u = np.where(lr < 0, 0.5 * (1 - lr / np.log2(low)), 0.5 + 0.5 * lr / np.log2(high))
    out = _ramp(u, _HEAT_STOPS)
    out[~np.asarray(valid, bool)] = UV_COLOR_OK
    return out


def uv_heat_stretch(stretch, warn):
    """Colours for stretch: green at 1 (undistorted), yellow half way, red at `warn` and beyond."""
    warn = max(warn, 1.05)
    return _ramp((np.asarray(stretch, float) - 1.0) / (warn - 1.0), _STRETCH_STOPS)


def uv_grid_rgb(n: int, size: int = 1024):
    """The test grid as an (size, size, 3) uint8 image with row 0 at v = 0: n x n squares, hue running along u,
    alternating light and dark squares, dark lines between them, and a bright mark in the corner of each square so a
    mirrored or rotated island can be told apart (the labels are added by the viewer when Qt can draw them)."""
    n = int(min(max(n, 1), 64))
    size = int(max(size, n * 8))
    c = (np.arange(size) * n) // size                      # square index along an axis
    f = ((np.arange(size) * n) % size) / float(size)       # 0..1 inside a square
    cu, cv = np.meshgrid(c, c)
    fu, fv = np.meshgrid(f, f)
    hue = (cu / float(n)) * 0.83
    chk = ((cu + cv) % 2).astype(np.float64)
    val = 0.96 - 0.20 * chk
    sat = 0.30 + 0.55 * (cv / float(max(n - 1, 1)))        # grows with v: stretching along v is visible as a colour ramp
    h6 = hue * 6.0
    i = np.floor(h6).astype(int) % 6
    ff = h6 - np.floor(h6)
    p, q, t = val * (1 - sat), val * (1 - sat * ff), val * (1 - sat * (1 - ff))
    r = np.choose(i, [val, q, p, p, t, val])
    g = np.choose(i, [t, val, val, q, p, p])
    b = np.choose(i, [p, p, t, val, val, q])
    img = np.stack([r, g, b], axis=-1)
    px = max(1.5 / size * n, 0.02)
    line = (fu < px) | (fv < px)
    img[line] = img[line] * 0.35
    mark = (fu < 0.18) & (fv < 0.18) & ~line               # the corner nearest u = v = 0 of every square
    img[mark] = img[mark] * 0.55 + 0.45 * 0.0
    return np.ascontiguousarray((np.clip(img, 0, 1) * 255.0 + 0.5).astype(np.uint8))
