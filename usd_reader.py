"""USD / USDA / USDC / USDZ reader (Pixar's Universal Scene Description), for Gleek3Deek.

Needs the optional `usd-core` package (`pip install usd-core`, imported as `pxr`). Assimp, which reads most other formats here,
has no USD reader. Reads every visible mesh prim as one part: its polygons (cut into triangles), the transform that places it
in the scene, texture coordinates, normals and display colours when the file has them, and the colour, opacity and colour map
of its UsdPreviewSurface material. Skipped: subdivision (the control cage is shown), point instancers, curves and points,
skeletons and animation, and MaterialX or other renderer-specific materials. A Z-up stage is turned to Y-up.

`read(path, tmpdir)` returns a list of part dicts (see _part); texture files inside a .usdz package are written into tmpdir."""
from __future__ import annotations

import os

import numpy as np


class UsdError(Exception):
    pass


def available() -> bool:
    try:
        import pxr  # noqa: F401
        return True
    except ImportError:
        return False


def _tri_fan(counts, n_corners):
    """Triangle corner indices (m, 3) that cut every polygon into a fan, plus the polygon each triangle came from."""
    counts = np.asarray(counts, np.int64)
    ok = counts >= 3
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
    per = np.where(ok, counts - 2, 0)
    total = int(per.sum())
    if total == 0:
        return np.zeros((0, 3), np.int64), np.zeros(0, np.int64)
    face = np.repeat(np.arange(len(counts)), per)
    first = np.repeat(starts, per)
    k = np.arange(total) - np.repeat(np.cumsum(per) - per, per)           # 0 .. count-3 within each polygon
    tris = np.stack([first, first + k + 1, first + k + 2], axis=1)
    return tris, face


def _per_corner(values, interp, indices, counts, n_corners, n_points):
    """Spread a primvar to one value per face corner, whatever its interpolation."""
    values = np.asarray(values)
    if interp in ("faceVarying",) and len(values) == n_corners:
        return values
    if interp == "vertex" and len(values) == n_points:
        return values[indices]
    if interp == "uniform" and len(values) == len(counts):
        return np.repeat(values, counts, axis=0)
    if len(values) == 1:                                                  # constant
        return np.repeat(values, n_corners, axis=0)
    if len(values) == n_points:
        return values[indices]
    if len(values) == n_corners:
        return values
    return None


def _primvar(mesh, names):
    from pxr import UsdGeom
    api = UsdGeom.PrimvarsAPI(mesh.GetPrim())
    for n in names:
        pv = api.GetPrimvar(n)
        if pv and pv.HasValue():
            vals = pv.ComputeFlattened() if pv.IsIndexed() else pv.Get()
            if vals is not None and len(vals):
                return np.asarray(vals, float), pv.GetInterpolation()
    return None, None


def _asset_file(attr, tmpdir, cache):
    """A local file for an asset-valued shader input: the file itself, or a copy taken out of a .usdz package."""
    from pxr import Ar
    val = attr.Get()
    if val is None:
        return None
    resolved = getattr(val, "resolvedPath", "") or ""
    if not resolved:
        return None
    if resolved in cache:
        return cache[resolved]
    out = None
    if os.path.isfile(resolved):
        out = resolved
    else:
        try:
            asset = Ar.GetResolver().OpenAsset(Ar.ResolvedPath(resolved))
            data = bytes(asset.GetBuffer()) if asset else b""
            if data:
                name = "usd_tex_%d%s" % (len(cache), os.path.splitext(resolved.rstrip("]"))[1] or ".png")
                out = os.path.join(tmpdir, name)
                with open(out, "wb") as fh:
                    fh.write(data)
        except Exception:
            out = None
    cache[resolved] = out
    return out


def _surface_inputs(prim, tmpdir, cache):
    """Colour, opacity and colour map of the material bound to a prim (UsdPreviewSurface only)."""
    from pxr import UsdShade
    res = {"color": None, "opacity": 1.0, "texture": None}
    try:
        mat = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
        if not mat:
            return res
        surf = mat.ComputeSurfaceSource()[0]
    except Exception:
        return res
    if not surf:
        return res
    ident = surf.GetIdAttr().Get() if surf.GetIdAttr() else None
    if ident and str(ident) != "UsdPreviewSurface":
        return res
    di = surf.GetInput("diffuseColor")
    if di:
        if di.HasConnectedSource():
            src = di.GetConnectedSource()[0]
            tex = UsdShade.Shader(src.GetPrim()) if src else None
            f = tex.GetInput("file") if tex else None
            if f:
                res["texture"] = _asset_file(f, tmpdir, cache)
            fb = tex.GetInput("fallback") if tex else None
            if fb and fb.Get() is not None:
                res["color"] = tuple(float(x) for x in fb.Get())[:3]
        elif di.Get() is not None:
            res["color"] = tuple(float(x) for x in di.Get())[:3]
    op = surf.GetInput("opacity")
    if op and not op.HasConnectedSource() and op.Get() is not None:
        res["opacity"] = float(op.Get())
    return res


def _part(prim, mesh, world, tmpdir, cache, upfix):
    from pxr import Usd
    time = Usd.TimeCode.Default()
    pts = mesh.GetPointsAttr().Get(time)
    counts = mesh.GetFaceVertexCountsAttr().Get(time)
    idx = mesh.GetFaceVertexIndicesAttr().Get(time)
    if pts is None or counts is None or idx is None or not len(pts) or not len(counts):
        return None
    pts = np.asarray(pts, float)
    counts = np.asarray(counts, np.int64)
    idx = np.asarray(idx, np.int64)
    n_corners = int(counts.sum())
    if n_corners != len(idx) or (len(idx) and (idx.min() < 0 or idx.max() >= len(pts))):
        return None
    tris, face = _tri_fan(counts, n_corners)
    if not len(tris):
        return None
    pos = pts[idx]                                                          # one point per face corner
    uv = nrm = col = None
    v, interp = _primvar(mesh, ("st", "UVMap", "uv", "st0"))
    if v is not None and v.shape[1] >= 2:
        uv = _per_corner(v[:, :2], interp, idx, counts, n_corners, len(pts))
    nv = mesh.GetNormalsAttr().Get(time)
    if nv is not None and len(nv):
        nrm = _per_corner(np.asarray(nv, float), str(mesh.GetNormalsInterpolation()), idx, counts, n_corners, len(pts))
    else:
        v, interp = _primvar(mesh, ("normals",))
        if v is not None:
            nrm = _per_corner(v, interp, idx, counts, n_corners, len(pts))
    v, interp = _primvar(mesh, ("displayColor",))
    if v is not None and v.shape[1] >= 3:
        col = _per_corner(v[:, :3], interp, idx, counts, n_corners, len(pts))
    mat = _surface_inputs(prim, tmpdir, cache)
    if col is not None and mat["texture"] is None and mat["color"] is not None:
        col = None                                                          # a material colour wins over displayColor
    left = str(mesh.GetOrientationAttr().Get(time) or "rightHanded") == "leftHanded"
    if left:
        tris = tris[:, [0, 2, 1]]
    # place in the scene (USD matrices act on row vectors), then turn Z-up to Y-up
    m = np.array(world, float).reshape(4, 4)
    pos = pos @ m[:3, :3] + m[3, :3]
    if nrm is not None:
        try:
            nrm = nrm @ np.linalg.inv(m[:3, :3])
        except np.linalg.LinAlgError:
            nrm = nrm @ m[:3, :3]
        if left:
            nrm = -nrm
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = nrm / np.where(ln > 1e-12, ln, 1.0)
    if upfix is not None:
        pos = pos @ upfix.T
        if nrm is not None:
            nrm = nrm @ upfix.T
    # weld corners that are identical in every respect (position, uv, colour, normal): seams stay, smooth surfaces join up
    cols = [pos.astype(np.float32)]
    if uv is not None:
        cols.append(uv.astype(np.float32))
    if col is not None:
        cols.append(np.clip(col, 0, 1).astype(np.float32))
    if nrm is not None:
        cols.append(nrm.astype(np.float32))
    key = np.concatenate(cols, axis=1)
    _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    name = prim.GetName()
    if name.lower() in ("mesh", "geom", "geo", "shape", "mesh0", "geometry") and prim.GetParent():
        name = prim.GetParent().GetName() or name                           # /Door/Mesh is the part called Door
    return {
        "name": name,
        "path": [p for p in str(prim.GetPath()).split("/")[1:-1] if p],
        "points": pos[first],
        "tris": inv[tris],
        "uv": uv[first] if uv is not None else None,
        "colors": (np.clip(col[first], 0, 1) * 255 + 0.5).astype(np.uint8) if col is not None else None,
        "normals": nrm[first] if nrm is not None else None,
        "color": mat["color"],
        "opacity": mat["opacity"],
        "texture": mat["texture"],
        "faces": int((counts >= 3).sum()),
    }


def read(path: str, tmpdir: str) -> list:
    try:
        from pxr import Usd, UsdGeom
    except ImportError:
        raise UsdError("USD files need the optional usd-core package.\n\nInstall it with:  pip install usd-core")
    try:
        stage = Usd.Stage.Open(path)
    except Exception as e:
        raise UsdError(f"The USD file could not be opened: {e}")
    if stage is None:
        raise UsdError("The USD file could not be opened.")
    upfix = None
    if str(UsdGeom.GetStageUpAxis(stage)) == "Z":
        upfix = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)         # (x, y, z) -> (x, z, -y)
    xc = UsdGeom.XformCache(Usd.TimeCode.Default())
    cache, out = {}, []
    rng = Usd.PrimRange(stage.GetPseudoRoot(), Usd.TraverseInstanceProxies())
    for prim in rng:
        if not prim.IsA(UsdGeom.Mesh):
            continue
        img = UsdGeom.Imageable(prim)
        if img.ComputeVisibility() == UsdGeom.Tokens.invisible or str(img.ComputePurpose()) in ("guide", "proxy"):
            continue
        try:
            part = _part(prim, UsdGeom.Mesh(prim), xc.GetLocalToWorldTransform(prim), tmpdir, cache, upfix)
        except Exception:
            part = None
        if part is not None:
            out.append(part)
    if not out:
        raise UsdError("The USD file holds no meshes Gleek3Deek can draw (it reads UsdGeomMesh prims).")
    return out
