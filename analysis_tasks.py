"""Gleek3Deek analysis, whole-model work: the background analyses of mesh and UVs, UV generation, colour baking and the audit shared by the panels and the command-line mode.
"""
from __future__ import annotations

import math
import numpy as np
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonCore import VTK_UNSIGNED_CHAR, vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkDataSetAttributes, vtkPolyData
from formats import UV_VDOWN_FIELD, mark_uv_v_down, _face_count, _mapper_data, uv_v_down
import uvgen
from cad_materials import CAD_NOTE, CAD_UNIT, combine_facts
from analysis_audit import MESH_TESTS, UNITS, mass_g, material_summary, measure_model, mesh_diagnose, unit_scale
from analysis_model import LOD_LEVELS, collect_model_info, collect_textures, lod_decimate, texture_facts, texture_fingerprint
from analysis_uv import Cancelled, UV_HEAT_DEFAULTS, UV_ISLAND_MAX_TRIS, UV_ISLAND_TESTS, UV_TESTS, _check, fan_triangulate, uv_diagnose, uv_island_tests, uv_metrics, weighted_median


# ---------------------------------------------------------------------------
# Whole-model audit: shared by the viewer panels and the command-line mode
# ---------------------------------------------------------------------------
def world_parts(actors: list) -> list:
    """[(world-space points, triangles)] for the visible parts."""
    return [(p, t) for _i, p, t in world_parts_indexed(actors)]


def world_parts_indexed(actors: list) -> list:
    """[(index in `actors`, world-space points, triangles)] for the visible parts that have polygons."""
    out = []
    for idx, a in enumerate(actors):
        if not a.GetVisibility():
            continue
        try:
            pd = _mapper_data(a.GetMapper())
            if pd is None or pd.GetNumberOfPolys() == 0:
                continue
            polys = pd.GetPolys()
            tris, _par = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                         numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
            if not len(tris):
                continue
            pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float64)[:, :3]
            try:
                a.ComputeMatrix()
            except Exception:
                pass
            m = a.GetMatrix()
            M = np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])
            out.append((idx, pts @ M[:3, :3].T + M[:3, 3], tris))
        except Exception:
            continue
    return out


def mesh_part_analysis(pd, cancel=None):
    """Integrity analysis of one part's polygons, or None when it has no polygon surface."""
    if pd is None or pd.GetNumberOfPolys() == 0:
        return None
    _check(cancel)
    polys = pd.GetPolys()
    tris, parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                   numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    if not len(tris):
        return None
    pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData())
    r = mesh_diagnose(pts, tris)
    return {"flags": r["flags"], "stats": r["stats"], "parent": parent, "npoly": polys.GetNumberOfCells(),
            "first": pd.GetNumberOfVerts() + pd.GetNumberOfLines()}


def mesh_totals(infos: list) -> dict:
    """Totals over the parts' mesh_part_analysis() results (empty dict when there are none)."""
    if not infos:
        return {}
    out = {"parts": 0, "watertight": True, "volume": 0.0,
           **{k: 0 for k in ("verts", "tris", "used", "loose", "unique_pos", "dup_verts", "pieces",
                             "boundary_edges", "nonman_edges", "winding_edges", "inverted_pieces")},
           **{"n_" + k: 0 for k, *_r in MESH_TESTS}}
    for d in infos:
        if d is None:
            continue
        out["parts"] += 1
        st = d["stats"]
        for k in ("verts", "tris", "used", "loose", "unique_pos", "dup_verts", "pieces",
                  "boundary_edges", "nonman_edges", "winding_edges"):
            out[k] += st[k]
        out["inverted_pieces"] += st.get("inverted_pieces", 0)
        out["watertight"] = out["watertight"] and st["watertight"]
        out["volume"] += st["volume"]
        for k, *_r in MESH_TESTS:
            out["n_" + k] += int(d["flags"][k].sum())
    return out


def uv_collect_part(pd, cancel=None):
    """UV analysis of one part (tests, islands, density and stretch), or None when it has no UVs."""
    tc = pd.GetPointData().GetTCoords() if pd is not None else None
    if tc is None or pd.GetNumberOfPolys() == 0:
        return None
    uv = numpy_support.vtk_to_numpy(tc).astype(np.float64)[:, :2]
    if uv_v_down(pd):                                   # glTF: V runs down the image; the UV view and OBJ run up
        uv[:, 1] = 1.0 - uv[:, 1]
    polys = pd.GetPolys()
    tris, parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                   numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    if not len(tris):
        return None
    diag = uv_diagnose(uv, tris)
    _check(cancel)
    pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData())
    flags = {"oob": diag["oob"], "flip": diag["flip"], "zero": diag["zero"],
             **{k: np.zeros(len(tris), bool) for k in UV_ISLAND_TESTS}}
    isl = None
    if len(tris) <= UV_ISLAND_MAX_TRIS:                 # island tests need real work: skip huge meshes
        try:
            isl = uv_island_tests(pts, uv, tris, diag["flip"], cancel=cancel)
            for k in UV_ISLAND_TESTS + ("flip",):
                flags[k] = isl[k]
        except Cancelled:
            raise
        except Exception:
            isl = None
    _check(cancel)
    return {"m": uv_metrics(pts, uv, tris), "uv": uv, "tris": tris, "parent": parent,
            "npoly": polys.GetNumberOfCells(), "first": pd.GetNumberOfVerts() + pd.GetNumberOfLines(),
            "flags": flags, "isl": isl, "ref": diag["ref"]}


def uv_report(infos: list, th: dict | None = None) -> dict:
    """Totals of uv_collect_part() results: failures per test, islands, and the share of triangles whose
    texel density or stretch is outside the thresholds (density is compared with the area-weighted median)."""
    th = {**UV_HEAT_DEFAULTS, **(th or {})}
    out = {"has_uv": False, "tris": 0, "islands": 0, "island_tests_ran": True,
           "tests": {k: 0 for k, *_r in UV_TESTS}, "islands_involved": {k: 0 for k in UV_ISLAND_TESTS},
           "density_ref": 0.0, "density_low": 0, "density_high": 0, "stretched": 0, "thresholds": th}
    dens, w = [], []
    for d in infos:
        if d is None:
            continue
        out["has_uv"] = True
        out["tris"] += len(d["tris"])
        for k, *_r in UV_TESTS:
            out["tests"][k] += int(d["flags"][k].sum())
        if d.get("isl") is None:
            out["island_tests_ran"] = False
        else:
            out["islands"] += d["isl"]["n"]
            for k in UV_ISLAND_TESTS:
                out["islands_involved"][k] += d["isl"]["involved"][k]
        ok = d["m"]["valid"]
        dens.append(d["m"]["dens"][ok])
        w.append(d["m"]["area3"][ok])
    if dens:
        ref = weighted_median(np.concatenate(dens), np.concatenate(w))
        out["density_ref"] = ref
        for d in infos:
            if d is None:
                continue
            m = d["m"]
            if ref > 0:
                r = m["dens"] / ref
                out["density_low"] += int(((r < th["dens_low"]) & m["valid"]).sum())
                out["density_high"] += int(((r > th["dens_high"]) & m["valid"]).sum())
            out["stretched"] += int((m["stretch"] > th["stretch"]).sum())
    return out


LOD_RISK_MIN_ISLANDS = 8          # fewer islands than this: not enough UV-seam fragmentation to worry about
LOD_RISK_TRIS_PER_ISLAND = 1500   # average triangles per island below this (with enough islands): a lot of seam
                                   # boundary relative to the mesh's own size


def lod_risk(mesh: dict, uv: dict) -> dict | None:
    """A heads-up, from the numbers the `mesh` and `uv` sections already have, for how evenly this model is likely
    to hold together under decimation or LOD reduction -- requested by asking for both sections together. Not a
    guarantee: a heuristic from two real mechanisms a decimator (Gleek3Deek's own LOD preview included) relies on.
    Most decimators protect non-manifold edges and UV-seam boundaries from collapsing, so the two sides of a seam
    or a bad edge can end up simplified at different rates -- visible as gaps or tears right at those edges once
    the reduction gets aggressive, even though the model looks perfectly fine unreduced. None if either section's
    data is missing."""
    if not mesh or uv is None:
        return None
    tests = mesh.get("tests") or {}
    nonman = int(mesh.get("nonman_edges") or 0)
    dupface = int(tests.get("dupface") or 0)
    watertight = mesh.get("watertight")
    tris = int(mesh.get("tris") or 0)
    islands = int(uv.get("islands") or 0)

    reasons, details = [], {"nonman_edges": nonman, "duplicate_faces": dupface, "watertight": watertight,
                             "uv_islands": islands, "triangles": tris}
    messy = bool(nonman or dupface or watertight is False)
    if messy:
        reasons.append(f"{nonman} non-manifold edge(s) and {dupface} duplicate/overlapping face(s) "
                       f"(watertight: {bool(watertight)})")
    seamy = bool(uv.get("has_uv")) and islands >= LOD_RISK_MIN_ISLANDS and tris and tris // islands < LOD_RISK_TRIS_PER_ISLAND
    if seamy:
        reasons.append(f"{islands} UV islands across {tris:,} triangles (about {tris // max(islands, 1):,} triangles "
                        "per island)")
    if not reasons:
        return {"level": "low", "message": "no sign of the mesh or UV-seam issues that commonly make decimation "
                "uneven.", "details": details}
    level = "high" if messy and seamy else "medium"
    message = ("likely to simplify unevenly under decimation/LOD reduction: " + "; ".join(reasons) + ". Clean up "
               "non-manifold/duplicate geometry first, keep UV seams few and deliberate, and where practical "
               "generate LOD levels from the mesh before its final UV unwrap rather than after.")
    return {"level": level, "message": message, "details": details}


def uv_part_triangles(pd):
    """(uv, tris) of a part for drawing on its texture: uv is V-up (0,0 at the bottom left, like the UV view) and tris
    are triangles indexing it. None when the part has no UVs. Cheap: no tests are run."""
    tc = pd.GetPointData().GetTCoords() if pd is not None else None
    if tc is None or pd.GetNumberOfPolys() == 0:
        return None
    uv = numpy_support.vtk_to_numpy(tc).astype(np.float64)[:, :2]
    if uv_v_down(pd):
        uv[:, 1] = 1.0 - uv[:, 1]
    polys = pd.GetPolys()
    tris, _parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                    numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    return (uv, tris) if len(tris) else None


def uvgen_part(pd, cancel=None, method: str = "auto", size: int = 2048, padding: int = 4, replace: bool = False):
    """Make UVs for one part. Returns None when the part is left alone (no faces, or it has UVs and replace is off),
    {"error": text} when it could not be done, or {"pd": new mesh, "res": uvgen result}. The new mesh is the old
    one with triangles only and vertices split along the new seams; per-vertex arrays (colours, normals ...) are
    carried over and per-face arrays follow their face. The input is never changed, so this suits a worker thread."""
    if pd is None or pd.GetNumberOfPolys() == 0:
        return None
    if pd.GetPointData().GetTCoords() is not None and not replace:
        return None
    polys = pd.GetPolys()
    tris, parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                   numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    if not len(tris):
        return None
    pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float64)
    try:
        res = uvgen.generate_uvs(pts, tris, method, size, padding, cancel)
    except uvgen.UVGenError as e:
        if str(e) == "cancelled":
            raise Cancelled()
        return {"error": str(e)}
    return {"pd": _uv_polydata(pd, pts, parent, res), "res": res}


def _uv_polydata(pd, pts, parent, res):
    """The mesh `pd` rebuilt with the UVs of a uvgen result (triangles only, vertices split along the seams)."""
    vmap, new_tris = res["vmap"], res["tris"]
    out = vtkPolyData()
    p = numpy_support.numpy_to_vtk(np.ascontiguousarray(pts[vmap].astype(np.float32)), deep=True)
    vp = vtkPoints()
    vp.SetData(p)
    out.SetPoints(vp)
    n = len(new_tris)
    cells = vtkCellArray()
    cells.SetData(numpy_support.numpy_to_vtkIdTypeArray(np.arange(0, 3 * (n + 1), 3, dtype=np.int64), deep=True),
                  numpy_support.numpy_to_vtkIdTypeArray(new_tris.reshape(-1).astype(np.int64), deep=True))
    out.SetPolys(cells)

    def carry(src, dst, index):
        old_tc = src.GetTCoords()
        old_name = old_tc.GetName() if old_tc is not None else None
        for i in range(src.GetNumberOfArrays()):
            arr = src.GetArray(i)
            if arr is None or (old_name is not None and arr.GetName() == old_name):
                continue                                      # the old UVs are replaced
            a = numpy_support.vtk_to_numpy(arr)[index]
            v = numpy_support.numpy_to_vtk(np.ascontiguousarray(a), deep=True)
            v.SetName(arr.GetName() or f"array{i}")
            dst.AddArray(v)
        for attr in range(vtkDataSetAttributes.NUM_ATTRIBUTES):
            if attr == vtkDataSetAttributes.TCOORDS:
                continue
            a = src.GetAttribute(attr)
            if a is not None and a.GetName():
                dst.SetActiveAttribute(a.GetName(), attr)

    carry(pd.GetPointData(), out.GetPointData(), vmap)
    carry(pd.GetCellData(), out.GetCellData(), parent)
    out.GetFieldData().ShallowCopy(pd.GetFieldData())
    out.GetFieldData().RemoveArray(UV_VDOWN_FIELD)
    uv = res["uv"].astype(np.float32)
    if uv_v_down(pd):                                         # a glTF part keeps the glTF convention (V runs down) and
        uv = uv.copy()                                        # its tag, so the viewer, the UV view and export treat the
        uv[:, 1] = 1.0 - uv[:, 1]                             # new UVs exactly like the ones a glTF file brings
        mark_uv_v_down(out)
    tc = numpy_support.numpy_to_vtk(np.ascontiguousarray(uv), deep=True)
    tc.SetName("TCoords")
    out.GetPointData().SetTCoords(tc)
    return out


def _world_points(pts, flat):
    """Points moved by a 4x4 matrix given as 16 numbers (row-major, VTK order)."""
    m = np.asarray(flat, np.float64).reshape(4, 4)
    return pts @ m[:3, :3].T + m[:3, 3]


def uvgen_atlas(data, cancel=None, method: str = "auto", size: int = 2048, padding: int = 4, replace: bool = False):
    """Make UVs for several parts that will share one texture. data is a list of (mesh, 16-number placement) or None.
    Parts that already have UVs are left alone unless replace is on. Returns {"parts": [None | {"pd", "res"}],
    "info": the shared summary} or {"error": text}."""
    prepared, inputs = [], []
    for item in data:
        if item is None or item[0] is None or item[0].GetNumberOfPolys() == 0:
            prepared.append(None)
            inputs.append(None)
            continue
        pd, flat = item
        if pd.GetPointData().GetTCoords() is not None and not replace:
            prepared.append(None)
            inputs.append(None)
            continue
        polys = pd.GetPolys()
        tris, parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                       numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
        if not len(tris):
            prepared.append(None)
            inputs.append(None)
            continue
        pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float64)
        prepared.append((pd, pts, parent))
        inputs.append((_world_points(pts, flat), tris))
    try:
        res = uvgen.generate_atlas(inputs, method, size, padding, cancel)
    except uvgen.UVGenError as e:
        if str(e) == "cancelled":
            raise Cancelled()
        return {"error": str(e)}
    parts = []
    for prep, r in zip(prepared, res["parts"]):
        parts.append(None if prep is None or r is None
                     else {"pd": _uv_polydata(prep[0], prep[1], prep[2], r), "res": r})
    return {"parts": parts, "info": {k: res[k] for k in ("method", "note", "charts", "coverage", "size", "padding")}}


def _colour_array_in(pd, mode: str):
    """The colour array of a mesh from one place: mode "vertex" or "face"; (array, "point"|"cell") or (None, None)."""
    data, kind = (pd.GetPointData(), "point") if mode == "vertex" else (pd.GetCellData(), "cell")
    for a in [data.GetScalars()] + [data.GetArray(i) for i in range(data.GetNumberOfArrays())]:
        if a is None or a.GetNumberOfComponents() not in (3, 4):
            continue
        name = (a.GetName() or "").lower()
        if a.GetDataType() == VTK_UNSIGNED_CHAR or any(k in name for k in ("color", "colour", "rgb")):
            return a, kind
    return None, None


BAKE_SOURCES = [("auto", "Automatic (vertex, then face, then part colour)"), ("vertex", "Vertex colours"),
                ("face", "Face (polygon) colours"), ("part", "Part colour (the material colour)")]


def _bake_inputs(data, source: str):
    """What bake_colors needs for one part: (uv, tris, {"vcol" or "tcol": colours}, source used), or None when the part
    has no UVs or the chosen colour source is missing. data is (mesh, (r, g, b) part colour 0..1)."""
    pd, part_rgb = data if isinstance(data, tuple) else (data, None)
    if pd is None or pd.GetNumberOfPolys() == 0 or pd.GetPointData().GetTCoords() is None:
        return None
    arr = kind = None
    if source in ("auto", "vertex"):
        arr, kind = _colour_array_in(pd, "vertex")
    if arr is None and source in ("auto", "face"):
        arr, kind = _colour_array_in(pd, "face")
    if arr is None:
        if part_rgb is None or source not in ("auto", "part"):
            return None
        kind = "part"
    uv = numpy_support.vtk_to_numpy(pd.GetPointData().GetTCoords()).astype(np.float64)[:, :2]
    if uv_v_down(pd):
        uv[:, 1] = 1.0 - uv[:, 1]
    polys = pd.GetPolys()
    tris, parent = fan_triangulate(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                                   numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    if not len(tris):
        return None
    if kind == "part":
        return uv, tris, {"tcol": np.tile(np.asarray(part_rgb, np.float32)[:3] * 255.0, (len(tris), 1))}, "part"
    col = numpy_support.vtk_to_numpy(arr).astype(np.float32)
    if arr.GetDataType() != VTK_UNSIGNED_CHAR and float(col.max()) <= 1.0:
        col = col * 255.0
    if kind == "point":
        return uv, tris, {"vcol": col}, "vertex"
    first = pd.GetNumberOfVerts() + pd.GetNumberOfLines()
    return uv, tris, {"tcol": col[first + parent]}, "face"


def bake_part(data, cancel=None, size: int = 2048, source: str = "auto"):
    """Paint one part's colours onto its UV layout. Returns None when the part cannot be baked, else
    {"img": (size, size, 3) uint8 with row 0 at v=0, "filled": share of the picture the islands cover, "source"}.
    If data is a LIST of parts, they are painted onto one shared picture (parts that share a UV layout)."""
    if isinstance(data, list):
        canvas, used = None, set()
        for d in data:
            b = _bake_inputs(d, source)
            if b is None:
                continue
            uv, tris, kw, src = b
            canvas = uvgen.bake_colors(uv, tris, size=size, cancel=cancel, canvas=canvas, finish=False, **kw)
            used.add(src)
        if canvas is None:
            return None
        img, filled = uvgen.finish_bake(*canvas)
        return {"img": img, "filled": float(filled.mean()), "source": "/".join(sorted(used))}
    b = _bake_inputs(data, source)
    if b is None:
        return None
    uv, tris, kw, src = b
    img, filled = uvgen.bake_colors(uv, tris, size=size, cancel=cancel, **kw)
    return {"img": img, "filled": float(filled.mean()), "source": src}

def texture_uv_stats(infos: list, parts: list, th: dict | None = None):
    """How a texture is used on the model, from the UV analysis (uv_collect_part results, one per part, None = no UVs):
    the share of its triangles whose texel density is below the 'too low' threshold (against the whole model's
    median) and the share stretched past the stretch threshold. None when there is nothing to say."""
    th = {**UV_HEAT_DEFAULTS, **(th or {})}
    dens = [d["m"]["dens"][d["m"]["valid"]] for d in infos if d is not None]
    wts = [d["m"]["area3"][d["m"]["valid"]] for d in infos if d is not None]
    if not dens or not sum(len(x) for x in dens):
        return None
    ref = weighted_median(np.concatenate(dens), np.concatenate(wts))
    tris = low = bad = 0
    for i in parts:
        if not (0 <= i < len(infos)) or infos[i] is None:
            continue
        m = infos[i]["m"]
        ok = m["valid"]
        tris += int(ok.sum())
        if ref > 0:
            low += int(((m["dens"] / ref < th["dens_low"]) & ok).sum())
        bad += int(((m["stretch"] > th["stretch"]) & ok).sum())
    if tris == 0:
        return None
    return {"tris": tris, "low_pct": 100.0 * low / tris, "stretched_pct": 100.0 * bad / tris, "density_ref": float(ref),
            "stretch_limit": th["stretch"]}


def to_plain(x):
    """numpy values to plain Python, so results can be written as JSON."""
    if isinstance(x, dict):
        return {str(k): to_plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [to_plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return to_plain(x.tolist())
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    return x


PART_VOLUMES_MAX = 200
AUDIT_SECTIONS = ("info", "textures", "mesh", "uv", "measure", "lod", "parts", "lint")


def audit_model(actors: list, path: str, want, units=("m", "m"), density=None) -> dict:
    """Everything the panels show, as plain data. `want` picks the sections (see AUDIT_SECTIONS); 'info' is
    always included. `units` = (what a model unit means, the unit to report in)."""
    want = set(want) | {"info"}
    cad = bool(actors) and all(getattr(a, "_cad", False) for a in actors)
    facts = combine_facts(getattr(a, "_cad_facts", None) for a in actors) if cad else None
    src, disp = units or ((CAD_UNIT, CAD_UNIT) if cad else ("m", "m"))        # units=None: CAD files are millimetres, others metres
    k = unit_scale(src, disp)
    res: dict = {"file": path, "units": {"model": src, "report": disp}}
    if cad:
        res["cad"] = {"note": CAD_NOTE + ((f" The file's loose surfaces were stitched together (gaps up to {facts['sew_tolerance']:g} mm closed) "
                                           "to make a solid, so the volume and the mesh are those of the stitched solid.")
                                          if facts and facts.get("sewn") else ""),
                      "exact_measures": facts is not None,
                      "skipped": sorted(want & {"textures", "uv"})}      # a CAD file has no UVs or textures to audit
        want -= {"textures", "uv"}
    info = collect_model_info(actors, path, "")
    info.pop("up", None)
    if info.get("dims"):
        info["dims"] = [d * k for d in info["dims"]]
    res["info"] = info
    res["materials"] = material_summary(actors)
    pds = [_mapper_data(a.GetMapper()) for a in actors]

    if "textures" in want:
        ents, seen, rows = collect_textures(actors), set(), []
        raw = comp = 0
        for e in ents:
            f = texture_facts(e["tex"], e["role"])
            if f is None:
                continue
            fp = texture_fingerprint(e["tex"])
            dup = fp in seen
            seen.add(fp)
            if not dup:
                raw += f["vram"]
                comp += f["vram_comp"]
            rows.append({"role": e["role"], "width": f["w"], "height": f["h"], "channels": f["channels"],
                         "bits": f["bits"], "colour_space_inferred": f["space"], "vram_bytes": f["vram"],
                         "vram_compressed_bytes": f["vram_comp"], "non_power_of_two": f["npot"],
                         "very_large": f["large"], "used_by_parts": len(e["parts"]), "repeat_of_earlier_entry": dup})
        res["textures"] = {"entries": rows, "unique_images": len(seen), "vram_bytes": raw,
                           "vram_compressed_bytes": comp,
                           "largest_side": max([max(r["width"], r["height"]) for r in rows], default=0)}

    if "mesh" in want:
        infos = []
        for pd in pds:
            try:
                infos.append(mesh_part_analysis(pd))
            except Exception:
                infos.append(None)
        t = mesh_totals(infos)
        res["mesh"] = ({} if not t else {
            **{k2: v for k2, v in t.items() if k2 != "volume" and not k2.startswith("n_")},
            "tests": {key: t.get("n_" + key, 0) for key, *_r in MESH_TESTS}})

    if "uv" in want:
        infos = []
        for pd in pds:
            try:
                infos.append(uv_collect_part(pd))
            except Exception:
                infos.append(None)
        res["uv"] = uv_report(infos)

    if "mesh" in want and "uv" in want:        # a heads-up only meaningful with both sections' numbers in hand
        r = lod_risk(res.get("mesh") or {}, res.get("uv"))
        if r is not None:
            res["lod_risk"] = r

    if "measure" in want:
        idx_parts = world_parts_indexed(actors)
        r = measure_model([(p, t) for _i, p, t in idx_parts])
        if r:
            f = {kk: ff for kk, _l, ff in UNITS}
            vol = r["volume"]
            res["measure"] = {
                "bounding_box_size": ((np.asarray(r["aabb_max"]) - np.asarray(r["aabb_min"])) * k),
                "oriented_box_size": np.asarray(r["obb"]) * k,
                "surface_area": r["area"] * k * k,
                "volume": None if vol is None else vol * k ** 3,
                "volume_litres": None if vol is None else vol * f.get(src, 1.0) ** 3 * 1000.0,
                "centre_of_mass": np.asarray(r["com"]) * k, "centre_of_mass_basis": r["com_kind"],
                "closed_parts": r["closed_parts"], "open_parts": r["open_parts"], "unit": disp}
            if len(idx_parts) > 1:           # each closed part's own volume (open parts have none)
                pv = []
                for j, v in enumerate(r["volumes"][:PART_VOLUMES_MAX]):
                    lit = None if v is None else v * f.get(src, 1.0) ** 3 * 1000.0
                    row = {"part": idx_parts[j][0] + 1, "volume": None if v is None else v * k ** 3, "volume_litres": lit}
                    if density and lit is not None:
                        row["mass_g"] = mass_g(lit, density)
                    pv.append(row)
                res["measure"]["part_volumes"] = pv
            if facts is not None:            # the solid's own area and volume (OpenCASCADE), not the generated mesh's
                f2 = f.get(src, 1.0)
                res["measure"]["exact"] = True
                res["measure"]["cad_solids"] = facts["solids"]
                res["measure"]["cad_faces"] = facts["faces"]
                res["measure"]["cad_sewn"] = facts["sewn"]
                res["measure"]["surface_area"] = facts["area"] * k * k
                res["measure"]["volume"] = None if facts["volume"] is None else facts["volume"] * k ** 3
                res["measure"]["volume_litres"] = None if facts["volume"] is None else facts["volume"] * f2 ** 3 * 1000.0
                if facts["volume"] is not None:
                    res["measure"]["closed_parts"], res["measure"]["open_parts"] = max(facts["solids"], 1), 0
            lit = res["measure"].get("volume_litres")
            if density and lit is not None:              # mass needs a closed volume and a density you gave
                res["measure"]["density_g_cm3"] = density
                res["measure"]["mass_g"] = mass_g(lit, density)
        else:
            res["measure"] = {}

    if "parts" in want:
        from partinfo import part_list
        res["part_list"] = part_list(actors, k)

    if "lint" in want:                       # delivery checks read the file itself (see asset_checks)
        from asset_checks import check_file
        res["lint"] = check_file(path)

    if "lod" in want:
        tri0 = sum(_face_count(pd) for pd in pds if pd is not None)
        levels = {}
        for lvl, red in LOD_LEVELS:
            n = 0
            for pd in pds:
                if pd is None:
                    continue
                try:
                    c = vtkPolyData()
                    c.ShallowCopy(pd)
                    o = lod_decimate(c, red)
                    n += _face_count(o) if o is not None else _face_count(pd)
                except Exception:
                    n += _face_count(pd)
            levels[str(lvl)] = n
        res["lod"] = {"original_triangles": tri0, "levels": levels}
    return to_plain(res)
