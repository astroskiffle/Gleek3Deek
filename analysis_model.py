"""Gleek3Deek analysis, model side: the info panel facts, export and mesh simplification (LOD), collecting a model's textures and the texture audit.

No Qt in here, so it works without a window (command-line use, tests).
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import numpy as np
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonCore import VTK_UNSIGNED_CHAR
from vtkmodules.vtkCommonDataModel import vtkPolyData
from vtkmodules.vtkFiltersCore import vtkAppendPolyData, vtkCleanPolyData, vtkPolyDataNormals, vtkQuadricDecimation, vtkTriangleFilter
try:                                          # exporters: optional so the viewer never depends on them
    from vtkmodules.vtkIOGeometry import vtkOBJWriter, vtkSTLWriter
except Exception:  # pragma: no cover
    vtkOBJWriter = vtkSTLWriter = None
try:
    from vtkmodules.vtkIOPLY import vtkPLYWriter
except Exception:  # pragma: no cover
    vtkPLYWriter = None
from vtkmodules.vtkCommonTransforms import vtkTransform
from vtkmodules.vtkFiltersGeneral import vtkTransformPolyDataFilter
from formats import _cells, _color_array, _face_count, _mapper_data, asset_ext, human_size, uv_v_down


# ---------------------------------------------------------------------------
# Model info panel
# ---------------------------------------------------------------------------
def _fmt_len(v: float) -> str:
    v = abs(v)
    if v >= 1000:
        return f"{v:,.1f}"
    if v >= 100:
        return f"{v:.1f}"
    if v >= 1:
        return f"{v:.3f}"
    return f"{v:.4f}"


def _triangles(ds) -> int:
    """Triangles needed to draw the polygons (an n-gon is n-2); falls back to the face count."""
    try:
        total = 0
        for cells in (ds.GetPolys(), ds.GetStrips()):
            if cells.GetNumberOfCells():
                sizes = np.diff(numpy_support.vtk_to_numpy(cells.GetOffsetsArray()))
                total += int(np.maximum(sizes - 2, 0).sum())
        return total
    except Exception:
        return _face_count(ds)


def collect_model_info(actors: list, path: str, up: str) -> dict:
    nv = nf = nt = 0
    lo, hi = [float("inf")] * 3, [float("-inf")] * 3
    mats, texs, alive = set(), set(), []
    has_color = has_uv = False
    for a in actors:
        ds = _mapper_data(a.GetMapper())
        nv += getattr(a, "_verts", None) or (ds.GetNumberOfPoints() if ds is not None else 0)
        nf += _cells(a)
        if ds is not None:
            nt += _triangles(ds)
            has_color = has_color or _color_array(ds)[0] is not None
            has_uv = has_uv or ds.GetPointData().GetTCoords() is not None
        b = a.GetBounds()
        if b is not None and b[0] <= b[1]:
            for i in range(3):
                lo[i], hi[i] = min(lo[i], b[2 * i]), max(hi[i], b[2 * i + 1])
        key = getattr(a, "_mat", None)
        if key is not None:
            mats.add(key)
        tex = a.GetTexture()
        if tex is not None:
            alive.append(tex)                     # keep wrappers alive so id() is unique
            texs.add(id(tex))
    try:
        size = human_size(os.path.getsize(path))
    except OSError:
        size = "unknown"
    return {"name": os.path.basename(path), "format": asset_ext(path).lstrip(".").upper() or "?",
            "size": size, "parts": len(actors), "hidden": sum(1 for a in actors if not a.GetVisibility()), "verts": nv, "faces": nf, "tris": nt,
            "dims": [hi[i] - lo[i] for i in range(3)] if lo[0] <= hi[0] else None, "up": up,
            "mats": len(mats) if mats else None, "texs": len(texs),
            "colors": has_color, "uvs": has_uv}


# ---------------------------------------------------------------------------
# Export / convert (with optional mesh simplification)
# ---------------------------------------------------------------------------
# (label, extension, kind, binary)
EXPORT_FORMATS = [
    ("STL (binary)", ".stl", "stl", True), ("STL (ASCII)", ".stl", "stl", False),
    ("OBJ", ".obj", "obj", True), ("glTF binary (GLB)", ".glb", "glb", True),
    ("PLY (binary)", ".ply", "ply", True), ("PLY (ASCII)", ".ply", "ply", False),
]


IDENTITY16 = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def export_default_name(src_path: str, fmt_index: int, simplified: bool) -> str:
    stem = Path(src_path).stem if src_path else "model"
    return stem + ("_simplified" if simplified else "") + EXPORT_FORMATS[fmt_index][1]


def snapshot_export_parts(actors: list, only=None, origin: str = "keep", up: int = 1, indices_out=None) -> list:
    """Private, thread-safe copies of each actor's mesh plus its world matrix, so the worker
    thread never touches objects the render loop is using. `only`: the indices to take (hidden or not) instead of
    every visible actor; `origin`: 'centre' or 'base' moves each part so that point is at the origin."""
    parts = []
    for ai, a in enumerate(actors):
        if only is not None:
            if ai not in only:
                continue
        elif not a.GetVisibility():
            continue                                   # hidden parts are left out of exports
        ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())    # never export a LOD preview
        if ds is None or not isinstance(ds, vtkPolyData):
            continue
        pd = vtkPolyData()
        pd.ShallowCopy(ds)                           # arrays are shared, read-only
        m = a.GetMatrix()
        flat = [m.GetElement(i, j) for i in range(4) for j in range(4)]
        if origin != "keep":
            from exporters import origin_shift
            mat = np.asarray(flat, dtype=np.float64).reshape(4, 4)
            b = pd.GetBounds()
            corners = np.array([[x, y, z] for x in b[0:2] for y in b[2:4] for z in b[4:6]], dtype=np.float64)
            world = corners @ mat[:3, :3].T + mat[:3, 3]
            sh = origin_shift(world.min(axis=0), world.max(axis=0), origin, up)
            for k in range(3):
                flat[4 * k + 3] -= float(sh[k])
        parts.append((pd, flat))
        if indices_out is not None:
            indices_out.append(ai)
    return parts


def build_export_polydata(parts: list, keep=None, normals: bool = False, keep_layout: bool = False):
    """Merge -> weld -> triangulate -> (optional) quadric decimation. Returns (mesh, n_in, n_out).
    keep_layout=True (PLY without simplifying) skips the weld and the triangulation, so UV and colour seams
    stay split and quads / n-gons are written as they are."""
    app = vtkAppendPolyData()
    for pd, flat in parts:
        if uv_v_down(pd) and pd.GetPointData().GetTCoords() is not None:      # glTF V runs down; OBJ/PLY run up
            cp = vtkPolyData()
            cp.ShallowCopy(pd)
            tc = numpy_support.vtk_to_numpy(pd.GetPointData().GetTCoords()).astype(np.float32)
            tc[:, 1] = 1.0 - tc[:, 1]
            arr = numpy_support.numpy_to_vtk(np.ascontiguousarray(tc), deep=True)
            arr.SetName("TCoords")
            cp.GetPointData().SetTCoords(arr)
            pd = cp
        if flat != IDENTITY16:                       # bake the actor's placement into the points
            t = vtkTransform()
            t.SetMatrix(flat)
            f = vtkTransformPolyDataFilter()
            f.SetTransform(t)
            f.SetInputData(pd)
            f.Update()
            app.AddInputData(f.GetOutput())
        else:
            app.AddInputData(pd)
    app.Update()

    def weld(poly):
        c = vtkCleanPolyData()
        c.SetInputData(poly)
        c.ConvertPolysToLinesOff()
        c.ConvertLinesToPointsOff()
        c.Update()
        return c.GetOutput()

    if keep_layout and (keep is None or keep >= 0.999):
        out = app.GetOutput()
    else:
        tri = vtkTriangleFilter()
        tri.SetInputData(weld(app.GetOutput()))
        tri.PassVertsOff()
        tri.PassLinesOff()
        tri.Update()
        out = tri.GetOutput()
    n_in = out.GetNumberOfPolys()
    if n_in == 0:
        raise ValueError("This model has no surface to export.")
    if keep is not None and keep < 0.999:
        dec = vtkQuadricDecimation()
        dec.SetInputData(out)
        dec.SetTargetReduction(1.0 - float(keep))
        dec.Update()
        out = weld(dec.GetOutput())
        if out.GetNumberOfPolys() == 0:
            raise ValueError("Simplification removed the whole mesh; try keeping more faces.")
    if normals:
        nrm = vtkPolyDataNormals()
        nrm.SetInputData(out)
        nrm.SetFeatureAngle(60.0)
        nrm.SplittingOn()
        nrm.ConsistencyOff()
        nrm.Update()
        out = nrm.GetOutput()
    return out, n_in, out.GetNumberOfPolys()


def write_mesh(pd, path: str, kind: str, binary: bool):
    if kind == "stl":
        w = vtkSTLWriter() if vtkSTLWriter is not None else None
    elif kind == "obj":
        w = vtkOBJWriter() if vtkOBJWriter is not None else None
    else:
        w = vtkPLYWriter() if vtkPLYWriter is not None else None
    if w is None:
        raise ValueError(f"This VTK build has no {kind.upper()} writer.")
    if kind in ("stl", "ply"):
        (w.SetFileTypeToBinary if binary else w.SetFileTypeToASCII)()
    if kind == "ply":
        arr, mode = _color_array(pd)
        if arr is not None and mode == "point" and arr.GetDataType() == VTK_UNSIGNED_CHAR:
            w.SetArrayName(arr.GetName())
            w.SetColorModeToDefault()
        else:
            w.SetColorModeToOff()
    w.SetFileName(path)
    w.SetInputData(pd)
    w.Write()
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise ValueError("The file could not be written (check the folder is writable).")


LOD_LEVELS = [(50, 0.5), (25, 0.75), (10, 0.9)]       # (label: % of triangles kept, reduction asked of the decimator)


def lod_decimate(pd, reduction: float, ignore_uv: bool = False):
    """Quadric-decimated copy of one part, keeping UVs and normals where the filter allows. A UV seam splits a
    vertex into one copy per side, at the same position but with a different texture coordinate -- that split is
    real mesh topology (each side is a genuine one-triangle-wide boundary edge), and the decimator protects
    boundaries from collapsing, so a model with a lot of small UV islands has a lot of protected edges and can
    come apart unevenly at an aggressive reduction. ignore_uv=True welds those split copies back together by
    position first (ignoring the mismatched UVs that caused the split), so the seam stops being a boundary and the
    decimator can collapse straight through it, then drops the UV coordinates outright rather than keep a now-
    arbitrary, meaningless value per merged point -- for a model whose texture alignment does not matter here (a
    collision mesh, a distant LOD, a silhouette level), or to see how much of a model's LOD trouble is the seams
    versus its topology (see gleek_inspect's lod_risk). None on failure."""
    if pd is None:
        return None
    tf = vtkTriangleFilter()
    tf.SetInputData(pd)
    tf.PassLinesOff()
    tf.PassVertsOff()
    tf.Update()
    tri = tf.GetOutput()
    if ignore_uv:
        weld = vtkCleanPolyData()
        weld.SetInputData(tri)
        weld.ConvertPolysToLinesOff()
        weld.ConvertLinesToPointsOff()
        weld.Update()
        tri = weld.GetOutput()
        tri.GetPointData().SetTCoords(None)        # whatever single value survived the merge, it is not trustworthy
    if tri.GetNumberOfPolys() < 100:
        out = vtkPolyData()
        out.ShallowCopy(tri)
        return out
    had_normals = tri.GetPointData().GetNormals() is not None
    dec = vtkQuadricDecimation()
    dec.SetInputData(tri)
    dec.SetTargetReduction(float(reduction))
    attrs = ("AttributeErrorMetricOn", "NormalsAttributeOn") if ignore_uv else \
        ("AttributeErrorMetricOn", "TCoordsAttributeOn", "NormalsAttributeOn")
    for name in attrs:
        try:
            getattr(dec, name)()
        except Exception:
            pass
    dec.Update()
    out = dec.GetOutput()
    if out.GetNumberOfPolys() == 0:
        return None
    if had_normals and out.GetPointData().GetNormals() is None:
        nf = vtkPolyDataNormals()
        nf.SetInputData(out)
        nf.SplittingOff()
        nf.ConsistencyOff()
        nf.AutoOrientNormalsOff()
        nf.Update()
        out = nf.GetOutput()
    res = vtkPolyData()
    res.ShallowCopy(out)
    return res


OTHER_TEXTURE_SLOTS = [("materialTex", "Occlusion / roughness / metallic"),
                       ("normalTex", "Normal map"), ("emissiveTex", "Emissive")]


def collect_textures(actors: list, base_override: dict | None = None) -> list:
    """Distinct (texture, role) pairs and the parts that use them. Base colour is always looked
    for; the other roles show up when the importer attached them to the material.
    base_override maps id(actor) to the base colour texture to use for it: the UV heatmap takes the texture off the
    actor while it is showing, and keeps it aside, so the list must look there."""
    order = {"Base colour": 0, **{label: i + 1 for i, (_n, label) in enumerate(OTHER_TEXTURE_SLOTS)}}
    found = {}
    for idx, a in enumerate(actors):
        cands = [("Base colour", (base_override or {}).get(id(a), a.GetTexture()))]
        prop = a.GetProperty()
        for name, label in OTHER_TEXTURE_SLOTS:
            try:
                cands.append((label, prop.GetTexture(name)))
            except Exception:
                pass
        for label, tex in cands:
            if tex is None:
                continue
            e = found.setdefault((id(tex), label), {"role": label, "tex": tex, "parts": []})
            e["parts"].append(idx)               # e["tex"] keeps the wrapper alive, so id() is unique
    for e in found.values():
        img = e["tex"].GetInput()
        e["size"] = tuple(img.GetDimensions()[:2]) if img is not None else None
    return sorted(found.values(), key=lambda e: (order[e["role"]], e["parts"][0]))


def texture_to_array(tex, max_side: int = 1024):
    """Texture pixels as a top-down uint8 array (H, W, C), thinned to roughly max_side. None if unreadable."""
    try:
        img = tex.GetInput()
        if img is None:
            return None
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        if sc is None or w == 0 or h == 0:
            return None
        arr = numpy_support.vtk_to_numpy(sc).reshape(h, w, sc.GetNumberOfComponents())[::-1]
        k = max(1, max(w, h) // max_side)
        arr = arr[::k, ::k]
        if arr.dtype == np.uint16:
            arr = (arr >> 8).astype(np.uint8)
        elif arr.dtype != np.uint8:
            arr = arr.astype(np.float32)
            arr = np.clip(arr * (255.0 if float(arr.max()) <= 1.0001 else 1.0), 0, 255).astype(np.uint8)
        return np.ascontiguousarray(arr)
    except Exception:
        return None


def texture_fingerprint(tex):
    """Identity of a texture's pixels, so the same image used by several materials (or loaded twice by an
    importer) is recognised as one. Cached on the texture object."""
    fp = getattr(tex, "_gk_fp", None)
    if fp is not None:
        return fp
    try:
        img = tex.GetInput()
        sc = img.GetPointData().GetScalars()
        arr = np.ascontiguousarray(numpy_support.vtk_to_numpy(sc))
        h = hashlib.blake2b(arr.view(np.uint8).ravel(), digest_size=16).hexdigest()
        fp = (tuple(img.GetDimensions()), sc.GetNumberOfComponents(), h)
    except Exception:
        fp = ("id", id(tex))
    try:
        tex._gk_fp = fp
    except Exception:
        pass
    return fp


def texture_facts(tex, role: str):
    """texture_audit() for a VTK texture (bit depth and channel count read from the stored pixels)."""
    try:
        img = tex.GetInput()
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        nc = sc.GetNumberOfComponents()
        bits = numpy_support.vtk_to_numpy(sc).dtype.itemsize * 8
        return texture_audit(w, h, nc, bits, role)
    except Exception:
        return None


def texture_channel_rgb(arr: np.ndarray, channel: str = "rgb") -> np.ndarray:
    """RGB view of a texture: full colour, or a single channel shown as grey."""
    arr = np.asarray(arr)
    if arr.ndim == 2:
        arr = arr[..., None]
    nc = arr.shape[2]
    if channel == "rgb":
        if nc >= 3:
            return arr[..., :3]
        return np.dstack([arr[..., 0]] * 3)
    if channel == "a":
        plane = arr[..., 3] if nc == 4 else arr[..., 1] if nc == 2 else np.full(arr.shape[:2], 255, np.uint8)
    else:
        i = {"r": 0, "g": 1, "b": 2}[channel]
        plane = arr[..., i] if nc >= 3 else arr[..., 0]
    return np.dstack([plane] * 3)


# ---------------------------------------------------------------------------
# Texture audit and mesh diagnostics (pure numpy, so they are easy to test)
# ---------------------------------------------------------------------------
def texture_audit(width: int, height: int, channels: int, bits: int, role: str) -> dict:
    """Memory and format facts about one texture. VRAM is an estimate: GPUs store 3-channel images as 4,
    and a full mipmap chain adds a third. 'Compressed' assumes a typical block format (BC7 / BC5, BC4 for
    one channel). Colour space cannot be read from pixels, so it is inferred from the texture's role
    (glTF convention: colour and emissive are sRGB; normal and occlusion/roughness/metallic are linear)."""
    w, h = max(int(width), 0), max(int(height), 0)
    ch = max(int(channels), 1)
    stored = 4 if ch == 3 else ch
    raw = w * h * stored * (max(int(bits), 8) // 8)
    comp = w * h * (0.5 if ch == 1 else 1.0)
    npot = bool(w and h and ((w & (w - 1)) or (h & (h - 1))))
    return {"w": w, "h": h, "channels": ch, "bits": int(bits),
            "space": "sRGB" if role in ("Base colour", "Emissive") else "Linear",
            "vram": int(raw * 4 / 3), "vram_comp": int(comp * 4 / 3), "npot": npot,
            "large": max(w, h) >= 4096}
