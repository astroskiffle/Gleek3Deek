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


_UV_NAMES = ("st", "UVMap", "uv", "st0", "map1", "UVChannel_1", "texcoord", "texCoord")


def _primvar(mesh, names, types=None):
    """First primvar of the given names that has a value (and, when `types` is given, one of those type names)."""
    from pxr import UsdGeom
    api = UsdGeom.PrimvarsAPI(mesh.GetPrim())
    for n in names:
        if not n:
            continue
        pv = api.GetPrimvar(n)
        if pv and pv.HasValue():
            if types and str(pv.GetTypeName().aliasesAsStrings[0] if pv.GetTypeName().aliasesAsStrings else pv.GetTypeName()) not in types \
                    and str(pv.GetTypeName()) not in types:
                continue
            vals = pv.ComputeFlattened() if pv.IsIndexed() else pv.Get()
            if vals is not None and len(vals):
                return np.asarray(vals, float), pv.GetInterpolation()
    return None, None


def _any_uv(mesh):
    """The first texture-coordinate primvar of the mesh, whatever it is called."""
    from pxr import UsdGeom
    for pv in UsdGeom.PrimvarsAPI(mesh.GetPrim()).GetPrimvars():
        t = str(pv.GetTypeName())
        if ("texCoord2f" in t or t in ("float2[]", "half2[]", "double2[]")) and pv.HasValue():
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
        path = getattr(val, "path", "") or ""
        resolved = path if os.path.isfile(path) else ""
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


def _value(inp):
    """The value of a shader input, following connections back to the attribute that holds it."""
    if not inp:
        return None
    try:
        for a in inp.GetValueProducingAttributes()[0]:
            v = a.Get()
            if v is not None:
                return v
    except Exception:
        pass
    try:
        return inp.Get()
    except Exception:
        return None


def _source_shader(inp):
    """The shader an input is connected to (None when it holds a plain value)."""
    from pxr import UsdShade
    if not inp or not inp.HasConnectedSource():
        return None
    try:
        src = inp.GetConnectedSource()[0]
        return UsdShade.Shader(src.GetPrim()) if src else None
    except Exception:
        return None


def _shader_id(sh):
    try:
        a = sh.GetIdAttr()
        return str(a.Get()) if a and a.Get() is not None else ""
    except Exception:
        return ""


def _rgb(v, n=3):
    try:
        return tuple(float(x) for x in v)[:n]
    except Exception:
        return None


def _texture_chain(tex, res, tmpdir, cache):
    """Fill `res` from a UsdUVTexture shader: its file, tint (scale), the texture-coordinate name and any UsdTransform2d."""
    f = tex.GetInput("file")
    if f:
        res["texture"] = _asset_file(f.GetAttr() if hasattr(f, "GetAttr") else f, tmpdir, cache)
        if res["texture"] is None and f.HasConnectedSource():
            for a in f.GetValueProducingAttributes()[0]:
                res["texture"] = _asset_file(a, tmpdir, cache)
                if res["texture"]:
                    break
    sc = _rgb(_value(tex.GetInput("scale")), 3)
    if sc and any(abs(x - 1.0) > 1e-6 for x in sc):
        res["tint"] = sc
    st = _source_shader(tex.GetInput("st"))
    xform = None
    while st is not None and _shader_id(st) == "UsdTransform2d":
        rot = float(_value(st.GetInput("rotation")) or 0.0)
        scl = _rgb(_value(st.GetInput("scale")), 2) or (1.0, 1.0)
        trn = _rgb(_value(st.GetInput("translation")), 2) or (0.0, 0.0)
        xform = (rot, scl, trn) if xform is None else xform           # only the outermost transform is kept
        st = _source_shader(st.GetInput("in"))
    if st is not None and "PrimvarReader" in _shader_id(st):
        v = _value(st.GetInput("varname"))
        res["uv_name"] = str(v) if v else None
    res["uv_xform"] = xform


def _surface_inputs(prim, tmpdir, cache):
    """Colour, opacity, colour map and its tint of the material bound to a prim: UsdPreviewSurface (colour, vertex colours,
    colour map, emissive map) and the OmniPBR MDL material that Omniverse writes."""
    from pxr import UsdShade
    res = {"color": None, "opacity": 1.0, "texture": None, "tint": None, "uv_name": None, "uv_xform": None, "color_primvar": None}
    try:
        mat = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
        if not mat:
            return res
        surf = None
        for ctx in ([""], ["mdl"], ["", "mdl"]):
            try:
                surf = mat.ComputeSurfaceSource(ctx)[0]
            except Exception:
                try:
                    surf = mat.ComputeSurfaceSource(ctx[0])[0]
                except Exception:
                    surf = None
            if surf:
                break
    except Exception:
        return res
    if not surf:
        return res
    ident = _shader_id(surf)
    sub = ""
    try:
        sa = surf.GetPrim().GetAttribute("info:mdl:sourceAsset:subIdentifier")
        sub = str(sa.Get() or "") if sa else ""
    except Exception:
        pass
    if ident == "UsdPreviewSurface":
        di = surf.GetInput("diffuseColor")
        src = _source_shader(di)
        if src is not None:
            sid = _shader_id(src)
            if sid == "UsdUVTexture":
                _texture_chain(src, res, tmpdir, cache)
                fb = _rgb(_value(src.GetInput("fallback")), 3)
                if fb:
                    res["color"] = fb
            elif "PrimvarReader" in sid:
                nm = _value(src.GetInput("varname"))
                res["color_primvar"] = str(nm) if nm else None
                res["color"] = _rgb(_value(src.GetInput("fallback")), 3)
        elif di and _value(di) is not None:
            res["color"] = _rgb(_value(di), 3)
        if res["texture"] is None and (res["color"] is None or max(res["color"]) < 1e-4):
            em = _source_shader(surf.GetInput("emissiveColor"))                    # a glowing map with a black base colour
            if em is not None and _shader_id(em) == "UsdUVTexture":
                _texture_chain(em, res, tmpdir, cache)
        op = surf.GetInput("opacity")
        if op and not op.HasConnectedSource() and _value(op) is not None:
            res["opacity"] = float(_value(op))
    elif sub == "OmniPBR" or surf.GetInput("diffuse_texture") or surf.GetInput("diffuse_color_constant"):
        dt = surf.GetInput("diffuse_texture")
        if dt:
            res["texture"] = _asset_file(dt.GetAttr(), tmpdir, cache)
        res["uv_name"] = None
        dc = _rgb(_value(surf.GetInput("diffuse_color_constant")), 3)
        tint = _rgb(_value(surf.GetInput("diffuse_tint")), 3)
        if res["texture"] is not None:
            res["tint"] = tint
        else:
            base = dc if dc is not None else (0.2, 0.2, 0.2)
            res["color"] = tuple(b * t for b, t in zip(base, tint)) if tint else base
        ts = _rgb(_value(surf.GetInput("texture_scale")), 2)
        tt = _rgb(_value(surf.GetInput("texture_translate")), 2)
        if ts or tt:
            res["uv_xform"] = (0.0, ts or (1.0, 1.0), tt or (0.0, 0.0))
        oc = _value(surf.GetInput("opacity_constant"))
        en = _value(surf.GetInput("enable_opacity"))
        if oc is not None and (en is None or bool(en)):
            res["opacity"] = float(oc)
    return res


def _uv_transform(uv, xf):
    """UsdTransform2d: scale, then rotate (degrees, about the origin), then translate."""
    rot, scl, trn = xf
    uv = uv * np.array(scl, float)
    if abs(rot) > 1e-9:
        c, s = np.cos(np.radians(rot)), np.sin(np.radians(rot))
        uv = np.stack([uv[:, 0] * c - uv[:, 1] * s, uv[:, 0] * s + uv[:, 1] * c], axis=1)
    return uv + np.array(trn, float)


def _subsets(mesh):
    """[(prim, face index array)] for the GeomSubsets that bind materials, plus the faces no subset covers (None when no subsets)."""
    from pxr import UsdGeom
    try:
        subs = UsdGeom.Subset.GetAllGeomSubsets(mesh)
    except Exception:
        subs = []
    out = []
    for sb in subs:
        try:
            if str(sb.GetElementTypeAttr().Get()) != "face":
                continue
            fam = str(sb.GetFamilyNameAttr().Get() or "")
            idx = sb.GetIndicesAttr().Get()
        except Exception:
            continue
        if fam not in ("materialBind", "") or idx is None or not len(idx):
            continue
        out.append((sb.GetPrim(), np.asarray(idx, np.int64)))
    return out


def _part(prim, mesh, world, tmpdir, cache, upfix):
    """The mesh as a list of parts: one, or one per material when GeomSubsets give faces their own materials."""
    from pxr import Usd
    time = Usd.TimeCode.Default()
    pts = mesh.GetPointsAttr().Get(time)
    counts = mesh.GetFaceVertexCountsAttr().Get(time)
    idx = mesh.GetFaceVertexIndicesAttr().Get(time)
    if pts is None or counts is None or idx is None or not len(pts) or not len(counts):
        return []
    pts = np.asarray(pts, float)
    counts = np.asarray(counts, np.int64)
    idx = np.asarray(idx, np.int64)
    n_corners = int(counts.sum())
    if n_corners != len(idx) or (len(idx) and (idx.min() < 0 or idx.max() >= len(pts))):
        return []
    tris, face = _tri_fan(counts, n_corners)
    if not len(tris):
        return []
    groups = []                                                              # (material prim, mask over the triangles)
    covered = np.zeros(len(counts), bool)
    for sp, fi in _subsets(mesh):
        fi = fi[(fi >= 0) & (fi < len(counts))]
        m = np.zeros(len(counts), bool)
        m[fi] = True
        m &= ~covered
        covered |= m
        if m.any():
            groups.append((sp, m[face]))
    rest = ~covered
    if rest.any():
        groups.append((prim, rest[face]))
    if not groups:
        return []
    left = str(mesh.GetOrientationAttr().Get(time) or "rightHanded") == "leftHanded"
    m4 = np.array(world, float).reshape(4, 4)
    pos = pts[idx] @ m4[:3, :3] + m4[3, :3]                                  # one point per face corner, placed in the scene
    nrm_raw = None
    nv = mesh.GetNormalsAttr().Get(time)
    if nv is not None and len(nv):
        nrm_raw = _per_corner(np.asarray(nv, float), str(mesh.GetNormalsInterpolation()), idx, counts, n_corners, len(pts))
    else:
        v, interp = _primvar(mesh, ("normals",))
        if v is not None:
            nrm_raw = _per_corner(v, interp, idx, counts, n_corners, len(pts))
    nrm = None
    if nrm_raw is not None:
        try:
            nrm = nrm_raw @ np.linalg.inv(m4[:3, :3])
        except np.linalg.LinAlgError:
            nrm = nrm_raw @ m4[:3, :3]
        if left:
            nrm = -nrm
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = nrm / np.where(ln > 1e-12, ln, 1.0)
    if upfix is not None:
        pos = pos @ upfix.T
        if nrm is not None:
            nrm = nrm @ upfix.T
    dcol = None
    v, interp = _primvar(mesh, ("displayColor",))
    if v is not None and v.shape[1] >= 3:
        dcol = _per_corner(v[:, :3], interp, idx, counts, n_corners, len(pts))
    base_name = prim.GetName()
    if base_name.lower() in ("mesh", "geom", "geo", "shape", "mesh0", "geometry") and prim.GetParent():
        base_name = prim.GetParent().GetName() or base_name                  # /Door/Mesh is the part called Door
    out = []
    for gi, (mprim, mask) in enumerate(groups):
        mat = _surface_inputs(mprim, tmpdir, cache)
        uv = None
        v, interp = _primvar(mesh, (mat["uv_name"],) + _UV_NAMES)
        if v is None:
            v, interp = _any_uv(mesh)
        if v is not None and v.shape[1] >= 2:
            uv = _per_corner(v[:, :2], interp, idx, counts, n_corners, len(pts))
            if uv is not None and mat["uv_xform"] is not None:
                uv = _uv_transform(uv, mat["uv_xform"])
        col = dcol
        if mat["color_primvar"]:
            v, interp = _primvar(mesh, (mat["color_primvar"], "displayColor"))
            if v is not None and v.shape[1] >= 3:
                c2 = _per_corner(v[:, :3], interp, idx, counts, n_corners, len(pts))
                col = c2 if c2 is not None else col
                mat["color"] = None
        elif col is not None and mat["texture"] is None and mat["color"] is not None:
            col = None                                                       # a material colour wins over displayColor
        if mat["texture"] is not None and uv is None:
            mat["texture"] = None                                            # nowhere to put it
        if mat["texture"] is not None:
            col = None
        tris_g = tris[mask]
        if left:
            tris_g = tris_g[:, [0, 2, 1]]
        used = np.unique(tris_g.reshape(-1))                                 # corners this group touches
        # weld corners that are identical in every respect (position, uv, colour, normal): seams stay, smooth surfaces join up
        cols = [pos[used].astype(np.float32)]
        if uv is not None:
            cols.append(uv[used].astype(np.float32))
        if col is not None:
            cols.append(np.clip(col[used], 0, 1).astype(np.float32))
        if nrm is not None:
            cols.append(nrm[used].astype(np.float32))
        key = np.concatenate(cols, axis=1)
        _u, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.reshape(-1)
        remap = np.zeros(n_corners, np.int64)
        remap[used] = inv
        fs = first                                                           # index into `used`
        name = base_name
        if len(groups) > 1 and mprim is not prim:
            name = "%s %s" % (base_name, mprim.GetName())
        out.append({
            "name": name,
            "path": [p for p in str(prim.GetPath()).split("/")[1:-1] if p],
            "points": pos[used][fs],
            "tris": remap[tris_g],
            "uv": uv[used][fs] if uv is not None else None,
            "colors": (np.clip(col[used][fs], 0, 1) * 255 + 0.5).astype(np.uint8) if col is not None else None,
            "normals": nrm[used][fs] if nrm is not None else None,
            "color": mat["tint"] if mat["texture"] is not None else mat["color"],          # with a colour map the colour is its tint
            "opacity": mat["opacity"],
            "texture": mat["texture"],
            "faces": int(counts[np.unique(face[mask])].size) if mask.any() else 0,
        })
    return out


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
            parts = _part(prim, UsdGeom.Mesh(prim), xc.GetLocalToWorldTransform(prim), tmpdir, cache, upfix)
        except Exception:
            parts = []
        out.extend(parts)
    if not out:
        raise UsdError("The USD file holds no meshes Gleek3Deek can draw (it reads UsdGeomMesh prims).")
    return out
