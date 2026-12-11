"""Gleek3Deek analysis, audits: mesh diagnostics, material summary, measurements, and the problem flags that colour triangles in the 3D view (pure numpy, so they are easy to test).
"""
from __future__ import annotations

import numpy as np
from analysis_model import OTHER_TEXTURE_SLOTS
from analysis_uv import UV_COLOR_MIX, UV_COLOR_OK, UV_TESTS, _hash_rows, connected_components


MESH_TESTS = [
    ("boundary", "Open (boundary) edges", "Triangles with an edge that only one triangle uses: a hole, a gap or an open border. Vertices at the same position count as joined, so UV and normal seams are not reported",
     (40, 120, 255)),
    ("nonman", "Non-manifold edges", "Triangles with an edge shared by three or more triangles (fins, internal faces, T-junction geometry)",
     (150, 235, 40)),
    ("degen", "Zero-area triangles", "Triangles squashed to a line or point (they render nothing and upset normals and bakes)",
     (150, 100, 50)),
    ("winding", "Inconsistent winding", "Triangles wound the opposite way round to the surface they are joined to (flipped normals and black patches). Where two sides of a seam disagree, the smaller side is marked, so a flipped patch is marked whole",
     (0, 190, 150)),
    ("inverted", "Inside-out pieces", "Closed pieces whose volume comes out negative: the whole piece faces inwards",
     (255, 0, 110)),
    ("dupface", "Duplicate faces", "Triangles that sit exactly on top of another triangle (z-fighting, double cost)",
     (255, 110, 0)),
]




def _flipped_regions(K: int, owner, einv, cnt, sign, border):
    """Triangles that are wound the opposite way round to the surface they belong to. Triangles that meet along a
    manifold edge must agree on winding; each seam where they do not is a 'parity' link. Every connected surface
    then splits into two groups (agree / disagree with a chosen start), and the smaller group is the flipped one.
    Done with a doubled graph (a triangle and its mirror image) so the existing vectorised union-find does it.
    Where a surface cannot be oriented at all (a Moebius strip) the old border marking is kept."""
    m2 = np.nonzero(cnt == 2)[0]
    srt = m2[np.argsort(einv[m2], kind="stable")]
    f, g = srt[0::2], srt[1::2]                              # the two edge uses of each manifold edge
    t1, t2 = owner[f], owner[g]
    bad = sign[f] == sign[g]                                 # both walk the edge the same way: inconsistent
    ka, kb = np.where(bad, t2 + K, t2), np.where(bad, t2, t2 + K)
    comp = connected_components(2 * K, np.concatenate([t1, t1 + K]), np.concatenate([ka, kb]))
    c0, c1 = comp[:K], comp[K:]
    size = np.bincount(c0, minlength=2 * K)
    mine, twin = size[c0], size[c1]
    out = (mine < twin) | ((mine == twin) & (c0 > c1))
    return np.where(c0 == c1, border, out)


def mesh_diagnose(points, tris) -> dict:
    """Topology checks on a triangle mesh. Vertices at the same position (to a tolerance of one millionth of
    the model size) are treated as one, because exporters split vertices for UV and normal seams.
    Returns per-triangle bool flags (keys of MESH_TESTS) plus counts."""
    P = np.asarray(points, np.float64)[:, :3]
    T = np.asarray(tris, np.int64).reshape(-1, 3)
    M = len(T)
    nv = len(P)
    flags = {k: np.zeros(M, bool) for k, *_r in MESH_TESTS}
    st = {"verts": nv, "tris": M, "used": 0, "loose": nv, "unique_pos": 0, "dup_verts": 0, "pieces": 0,
          "boundary_edges": 0, "nonman_edges": 0, "winding_edges": 0, "watertight": False, "volume": 0.0}
    if M == 0 or nv == 0:
        return {"flags": flags, "stats": st}
    lo, hi = P.min(0), P.max(0)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    tol = max(diag * 1e-6, 1e-12)
    q = np.round((P - lo) / tol).astype(np.int64)
    _u, weld = np.unique(_hash_rows([q[:, 0], q[:, 1], q[:, 2]]), return_inverse=True)
    weld = weld.astype(np.int64)
    nw = int(weld.max()) + 1
    used = np.unique(T)
    st["used"], st["loose"] = int(len(used)), int(nv - len(used))
    st["unique_pos"] = int(len(np.unique(weld[used])))
    st["dup_verts"] = st["used"] - st["unique_pos"]

    W = weld[T]
    a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
    cross = np.cross(b - a, c - a)
    area2 = np.linalg.norm(cross, axis=1)
    degen = (W[:, 0] == W[:, 1]) | (W[:, 1] == W[:, 2]) | (W[:, 0] == W[:, 2]) | (area2 < 1e-12 * diag * diag)
    flags["degen"] = degen
    ok = np.nonzero(~degen)[0]
    if len(ok) == 0:
        return {"flags": flags, "stats": st}
    Wo = W[ok]

    # duplicate faces: same three joined vertices, any order
    srt = np.sort(Wo, axis=1)
    keys = _hash_rows([srt[:, 0], srt[:, 1], srt[:, 2]])
    _k, kinv, kcnt = np.unique(keys, return_inverse=True, return_counts=True)
    flags["dupface"][ok] = kcnt[kinv] > 1

    # edges: undirected key, direction sign, owner triangle
    ea = np.concatenate([Wo[:, 0], Wo[:, 1], Wo[:, 2]])
    eb = np.concatenate([Wo[:, 1], Wo[:, 2], Wo[:, 0]])
    owner = np.tile(np.arange(len(ok)), 3)
    ekey = np.minimum(ea, eb) * nw + np.maximum(ea, eb)
    sign = np.where(ea < eb, 1.0, -1.0)
    _e, einv, ecnt = np.unique(ekey, return_inverse=True, return_counts=True)
    cnt = ecnt[einv]
    sdir = np.bincount(einv, weights=sign, minlength=len(ecnt))
    bnd = cnt == 1
    non = cnt > 2
    wind = (cnt == 2) & (np.abs(sdir[einv]) == 2)
    fb = np.zeros(len(ok), bool); fb[owner[bnd]] = True
    fn = np.zeros(len(ok), bool); fn[owner[non]] = True
    fw = np.zeros(len(ok), bool); fw[owner[wind]] = True
    flags["boundary"][ok] = fb
    flags["nonman"][ok] = fn
    flags["winding"][ok] = _flipped_regions(len(ok), owner, einv, cnt, sign, fw) if wind.any() else fw
    st["boundary_edges"] = int((ecnt == 1).sum())
    st["nonman_edges"] = int((ecnt > 2).sum())
    st["winding_edges"] = int(((ecnt == 2) & (np.abs(sdir) == 2)).sum())

    # pieces (connected through joined vertices) and inside-out detection
    comp = connected_components(nw, np.concatenate([Wo[:, 0], Wo[:, 1]]), np.concatenate([Wo[:, 1], Wo[:, 2]]))
    piece_of = comp[Wo[:, 0]]
    _p, pidx = np.unique(piece_of, return_inverse=True)
    npieces = len(_p)
    st["pieces"] = int(npieces)
    bad = (fb | fn | fw).astype(np.float64)
    piece_bad = np.bincount(pidx, weights=bad, minlength=npieces) > 0
    cen = P.mean(0)
    vol = np.einsum("ij,ij->i", a[ok] - cen, np.cross(b[ok] - cen, c[ok] - cen)) / 6.0
    pvol = np.bincount(pidx, weights=vol, minlength=npieces)
    inv_piece = (~piece_bad) & (pvol < -1e-12 * diag ** 3)
    flags["inverted"][ok] = inv_piece[pidx]
    st["inverted_pieces"] = int(inv_piece.sum())
    st["watertight"] = bool(not piece_bad.any())
    st["volume"] = float(abs(pvol[~piece_bad].sum())) if (~piece_bad).any() else 0.0
    return {"flags": flags, "stats": st}


def material_summary(actors: list) -> dict:
    """Parts versus distinct materials. Each part is one draw call in this viewer; a game engine needs at
    least one draw call per distinct material, and parts that share one can be merged."""
    keys = set()
    for a in actors:
        try:
            prop = a.GetProperty()
            tex = [id(a.GetTexture())] if a.GetTexture() is not None else []
            for name, _l in OTHER_TEXTURE_SLOTS:
                try:
                    t = prop.GetTexture(name)
                except Exception:
                    t = None
                if t is not None:
                    tex.append(id(t))
            col = tuple(round(float(x), 3) for x in prop.GetColor())
            keys.add((tuple(tex), col if not tex else (), round(float(prop.GetOpacity()), 2)))
        except Exception:
            keys.add((id(a),))
    vis = [a for a in actors if a.GetVisibility()]
    return {"parts": len(actors), "visible": len(vis), "materials": len(keys)}


# ----- measurements (Phase B)
UNITS = [("mm", "Millimetres", 0.001), ("cm", "Centimetres", 0.01), ("m", "Metres", 1.0),
         ("in", "Inches", 0.0254), ("ft", "Feet", 0.3048)]


# Typical densities in g/cm³ (a part's real density depends on the alloy, the print settings or the infill: these are a starting point).
DENSITIES = [("PLA", 1.24), ("PETG", 1.27), ("ABS", 1.04), ("Nylon", 1.14), ("Resin", 1.10), ("Wood (oak)", 0.75),
             ("Aluminium", 2.70), ("Steel", 7.85), ("Stainless steel", 8.00), ("Brass", 8.50), ("Copper", 8.96), ("Titanium", 4.51),
             ("Water", 1.00)]
DENSITY_MIN, DENSITY_MAX = 0.001, 30.0


def density_from_text(text):
    """g/cm³ for a preset name (any case) or a number, or None for nothing. Raises ValueError for anything else."""
    if text is None or str(text).strip() == "":
        return None
    t = str(text).strip()
    for name, d in DENSITIES:
        if t.lower() == name.lower():
            return d
    try:
        d = float(t)
    except ValueError:
        raise ValueError(f"density must be a number in g/cm3 or one of: {', '.join(n for n, _d in DENSITIES)} (not '{t}')") from None
    if not DENSITY_MIN <= d <= DENSITY_MAX:                 # also refuses nan
        raise ValueError(f"density must be between {DENSITY_MIN:g} and {DENSITY_MAX:g} g/cm3")
    return d


def mass_g(volume_litres, density):
    """Grams for a volume in litres at a density in g/cm³ (a litre is 1000 cm³), or None when either is missing."""
    if volume_litres is None or not density:
        return None
    return float(volume_litres) * 1000.0 * float(density)


def unit_scale(src: str, dst: str) -> float:
    """Factor that turns a length in `src` units into `dst` units."""
    f = {k: v for k, _l, v in UNITS}
    return f.get(src, 1.0) / f.get(dst, 1.0)


def fmt_num(v: float) -> str:
    v = float(v)
    a = abs(v)
    if a >= 1000:
        return f"{v:,.1f}"
    if a >= 100:
        return f"{v:.2f}"
    if a >= 1:
        return f"{v:.3f}"
    return f"{v:.4f}"


def angle_at(a, b, c) -> float:
    """Angle in degrees at b between the lines b-a and b-c (0 when a point repeats)."""
    u, w = np.asarray(a, float) - np.asarray(b, float), np.asarray(c, float) - np.asarray(b, float)
    nu, nw = np.linalg.norm(u), np.linalg.norm(w)
    if nu < 1e-15 or nw < 1e-15:
        return 0.0
    return float(np.degrees(np.arccos(np.clip(np.dot(u, w) / (nu * nw), -1.0, 1.0))))


def _rot_about(axis, deg):
    k = np.asarray(axis, float)
    k = k / np.linalg.norm(k)
    t = np.radians(deg)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * (K @ K)


def obb_fit(points, ndir: int = 96):
    """Oriented bounding box: (axes as columns, extents along them), largest extent first. Starts from the
    principal axes of the extreme points, then turns the box about each axis to make its volume smallest."""
    V = np.asarray(points, np.float64)[:, :3]
    rng = np.random.default_rng(0)
    D = rng.normal(size=(ndir, 3))
    D /= np.linalg.norm(D, axis=1, keepdims=True)
    D32 = D.astype(np.float32)
    best = np.full(ndir, -np.inf)
    worst = np.full(ndir, np.inf)
    ib = np.zeros(ndir, np.int64)
    iw = np.zeros(ndir, np.int64)
    for s0 in range(0, len(V), 40000):                 # chunked so a huge mesh needs no giant matrix
        pr = V[s0:s0 + 40000].astype(np.float32) @ D32.T
        j = pr.argmax(0)
        v = pr[j, np.arange(ndir)]
        m = v > best
        best[m], ib[m] = v[m], j[m] + s0
        j = pr.argmin(0)
        v = pr[j, np.arange(ndir)]
        m = v < worst
        worst[m], iw[m] = v[m], j[m] + s0
    C = V[np.unique(np.concatenate([ib, iw]))]
    if len(C) < 4:
        C = V
    X = C - C.mean(0)
    _ev, R = np.linalg.eigh(X.T @ X / len(C))
    R = R[:, ::-1].copy()

    def vol(M):
        q = C @ M
        return float(np.prod(q.max(0) - q.min(0)))

    cur = vol(R)
    for step, span in ((5.0, 45.0), (1.0, 5.0), (0.2, 1.0), (0.04, 0.2), (0.008, 0.04)):
        for _pass in range(2):
            for i in range(3):
                for ang in np.arange(-span, span + step * 0.5, step):
                    if ang == 0:
                        continue
                    M = _rot_about(R[:, i], ang) @ R
                    v = vol(M)
                    if v < cur * (1 - 1e-12):
                        R, cur = M, v
    q = V @ R
    ext = q.max(0) - q.min(0)
    order = np.argsort(-ext)
    return R[:, order], ext[order]


def mesh_measure(points, tris) -> dict:
    """Surface area, signed volume and centroids of one triangle mesh (points already in world space).
    The signed volume is only a real volume for a closed, consistently wound mesh."""
    P = np.asarray(points, np.float64)[:, :3]
    T = np.asarray(tris, np.int64).reshape(-1, 3)
    if len(T) == 0:
        z = np.zeros(3)
        return {"area": 0.0, "vol": 0.0, "com_vol": z, "com_surf": z, "tri_c": np.zeros((0, 3)), "tri_a": np.zeros(0)}
    o = P[np.unique(T)].mean(0)                        # work near the model: keeps the sums accurate
    a, b, c = P[T[:, 0]] - o, P[T[:, 1]] - o, P[T[:, 2]] - o
    cr = np.cross(b - a, c - a)
    ta = 0.5 * np.linalg.norm(cr, axis=1)
    sv = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    cen = (a + b + c) / 3.0
    vol = float(sv.sum())
    area = float(ta.sum())
    com_vol = (sv[:, None] * (a + b + c) / 4.0).sum(0) / vol if abs(vol) > 1e-300 else cen.mean(0)
    com_surf = (ta[:, None] * cen).sum(0) / area if area > 0 else cen.mean(0)
    return {"area": area, "vol": vol, "com_vol": com_vol + o, "com_surf": com_surf + o,
            "tri_c": cen + o, "tri_a": ta}


def measure_model(parts: list) -> dict:
    """Size and volume of a model from [(world points, triangles), ...].
    Volume and the volume-based centre of mass count closed parts only; open parts are reported."""
    used = []
    area = vol = 0.0
    com_w = np.zeros(3)
    surf_w = np.zeros(3)
    closed_parts = open_parts = 0
    volumes = []                                       # one per input part, in order: its volume if it is closed, else None
    for pts, tris in parts:
        T = np.asarray(tris, np.int64).reshape(-1, 3)
        if len(T) == 0:
            volumes.append(None)
            continue
        P = np.asarray(pts, np.float64)[:, :3]
        m = mesh_measure(P, T)
        d = mesh_diagnose(P, T)
        area += m["area"]
        surf_w += m["com_surf"] * m["area"]
        u = P[np.unique(T)]
        used.append(u)
        if d["stats"]["watertight"]:
            v = abs(m["vol"])
            vol += v
            com_w += m["com_vol"] * v
            closed_parts += 1
            volumes.append(v)
        else:
            open_parts += 1
            volumes.append(None)
    if not used:
        return {}
    allv = np.vstack(used)
    lo, hi = allv.min(0), allv.max(0)
    axes, ext = obb_fit(allv)
    if closed_parts and vol > 0:
        com, kind = com_w / vol, "volume"
    else:
        com, kind = surf_w / max(area, 1e-300), "surface"
    return {"aabb_min": lo, "aabb_max": hi, "obb": ext, "obb_axes": axes, "area": area,
            "volume": vol if closed_parts else None, "com": com, "com_kind": kind,
            "closed_parts": closed_parts, "open_parts": open_parts, "volumes": volumes}


FLAG_TESTS = UV_TESTS + MESH_TESTS                  # everything that can colour triangles in the 3D view


def uv_poly_colors(npoly: int, parent, flags: dict, active: list, base=None):
    """RGB (uint8, npoly x 3) per polygon for the 3D heatmap: grey (or the density / stretch colour given in
    `base`, one per triangle) when fine, a test colour when it fails one of the active tests, magenta when it
    fails several."""
    colors = np.tile(np.array(UV_COLOR_OK, np.uint8), (npoly, 1))
    if base is not None:
        colors[np.asarray(parent)] = base
    hits = np.zeros(npoly, np.int32)
    last = np.zeros(npoly, np.int32)
    for n, (key, _l, _t, col) in enumerate(FLAG_TESTS):
        if key not in active or key not in flags:
            continue
        poly = np.zeros(npoly, bool)
        poly[np.asarray(parent)[flags[key]]] = True
        hits += poly
        last[poly] = n
    for n, (_k, _l, _t, col) in enumerate(FLAG_TESTS):
        colors[(hits == 1) & (last == n)] = col
    colors[hits > 1] = UV_COLOR_MIX
    return colors, hits > 0
