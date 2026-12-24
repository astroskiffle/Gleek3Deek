"""Gleek3Deek file loading: format registry, importers, GLB fixes and scene building.

No windows or widgets in here (Qt is only used to decode WebP images), so it works without a display.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import struct
import sys
import tempfile
import threading
import traceback
from contextlib import contextmanager
from pathlib import Path
import numpy as np
import scene_nodes
from cad_materials import CAD_FACTS_NAME, SEW_MAX_FACES, pack_facts, sew_ladder, unpack_facts
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonCore import VTK_UNSIGNED_CHAR, reference, vtkDoubleArray, vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkCompositeDataSet, vtkImageData, vtkPolyData
from vtkmodules.vtkFiltersCore import vtkAppendPolyData, vtkCleanPolyData, vtkPolyDataNormals, vtkTriangleFilter
from vtkmodules.vtkCommonTransforms import vtkTransform
from vtkmodules.vtkFiltersGeneral import vtkTransformPolyDataFilter
from vtkmodules.vtkFiltersGeometry import vtkCompositeDataGeometryFilter
from vtkmodules.vtkIOGeometry import vtkGLTFReader, vtkOBJReader, vtkSTLReader
from vtkmodules.vtkIOPLY import vtkPLYReader
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkTexture
from vtkmodules.vtkIOImage import vtkImageReader2Factory
try:
    # Registers VTK's OpenGL classes. The glTF importer needs them even though nothing is ever rendered (no GL
    # context is created). The window imports this itself; the command line does not, and crashed without it.
    import vtkmodules.vtkRenderingOpenGL2  # noqa: F401
except Exception:  # pragma: no cover
    pass
try:
    from vtkmodules.vtkIOImport import vtkGLTFImporter, vtkOBJImporter
except Exception:  # pragma: no cover
    vtkGLTFImporter = vtkOBJImporter = None
try:
    from vtkmodules.vtkIOOCCT import vtkOCCTReader
except Exception:  # pragma: no cover
    vtkOCCTReader = None


# --- VTK messages: never pop up a window; log to a file and surface the useful part in our UI
_tls = threading.local()


_VTK_LOG_PATH = os.path.join(tempfile.gettempdir(), "gleek3deek_vtk.log")


try:
    if os.path.exists(_VTK_LOG_PATH):               # keep the last session's log: a start-up wipes the evidence of a shader problem
        try:
            os.replace(_VTK_LOG_PATH, _VTK_LOG_PATH[:-4] + ".prev.log")
        except OSError:
            pass
    from vtkmodules.vtkCommonCore import vtkFileOutputWindow, vtkOutputWindow
    _vtk_win = vtkFileOutputWindow()
    _vtk_win.SetFileName(_VTK_LOG_PATH)
    _vtk_win.SetFlush(1)
    vtkOutputWindow.SetInstance(_vtk_win)
except Exception:  # pragma: no cover
    pass


def log_note(text: str):
    """Write one line of our own into the VTK log (which graphics card is in use, and so on)."""
    try:
        from vtkmodules.vtkCommonCore import vtkOutputWindow
        vtkOutputWindow.GetInstance().DisplayText("Gleek3Deek: " + text + "\n")
    except Exception:
        pass


def _log_size() -> int:
    try:
        return os.path.getsize(_VTK_LOG_PATH)
    except OSError:
        return 0


def _vtk_hint() -> str:
    """Pull the human-readable part of VTK errors raised during the current load."""
    try:
        with open(_VTK_LOG_PATH, "rb") as f:
            f.seek(getattr(_tls, "log_pos", 0))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    msgs = []
    for k, ln in enumerate(lines[:-1]):
        if ln.startswith("ERROR: In") and k + 1 < len(lines):
            m = lines[k + 1].split("): ", 1)[-1].strip()
            if m and m not in msgs:
                msgs.append(m)
    return ("\n\nDetails: " + " | ".join(msgs[:2])) if msgs else ""


def _shader_error_since(pos: int) -> str:
    """Text VTK logged after `pos` if a shader failed to compile/link, else ''."""
    try:
        with open(_VTK_LOG_PATH, "rb") as f:
            f.seek(pos)
            txt = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    low = txt.lower()
    return txt if ("error" in low and ("shader" in low or "glsl" in low or "compile" in low)) else ""


# ---------------------------------------------------------------------------
# glTF compatibility (GLB only). VTK's loader rejects two things that modern exporters (Tripo,
# Meshy, gltfpack ...) produce, so a temp copy is made in which they are converted away:
#   * EXT_texture_webp        -> WebP textures are re-encoded as PNG
#   * KHR_mesh_quantization   -> 8/16-bit (often normalised) vertex data is expanded to float32
# VTK is then handed an equivalent .gltf + .bin + .png set.
# ---------------------------------------------------------------------------
_GLTF_COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}


_GLTF_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


_GLTF_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}


def _dequantize_gltf(doc: dict, binc: bytes) -> bytes:
    """Expand every non-float vertex attribute accessor (positions, normals, UVs, colours, tangents,
    morph targets) to float32. Returns the (possibly longer) binary buffer and edits `doc` in place.
    Node transforms are left alone: they already carry the de-quantisation scale/offset."""
    accessors, views = doc.get("accessors", []), doc.get("bufferViews", [])
    wanted = set()
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            groups = [prim.get("attributes", {})] + list(prim.get("targets", []))
            for g in groups:
                for idx in g.values():
                    wanted.add(int(idx))
    extra = bytearray()
    pad = (-len(binc)) % 4                            # appended data starts on a 4-byte boundary
    base = len(binc) + pad
    for ai in sorted(wanted):
        if ai >= len(accessors):
            continue
        acc = accessors[ai]
        ct = acc.get("componentType")
        if ct == 5126 or ct not in _GLTF_COMP or acc.get("sparse") or "bufferView" not in acc:
            continue
        ncomp = _GLTF_NCOMP.get(acc.get("type"))
        if ncomp is None:
            continue
        view = views[acc["bufferView"]]
        dt = np.dtype(_GLTF_COMP[ct]).newbyteorder("<")
        count = int(acc["count"])
        stride = int(view.get("byteStride") or ncomp * dt.itemsize)
        off = int(view.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
        raw = np.ndarray(shape=(count, ncomp), dtype=dt, buffer=binc, offset=off, strides=(stride, dt.itemsize))
        vals = raw.astype(np.float32)
        if acc.get("normalized") and ct in _GLTF_NORM:
            vals = vals / np.float32(_GLTF_NORM[ct])
            if ct in (5120, 5122):
                vals = np.maximum(vals, -1.0)
        data = np.ascontiguousarray(vals, dtype="<f4").tobytes()
        while len(extra) % 4:
            extra.append(0)
        views.append({"buffer": view.get("buffer", 0), "byteOffset": base + len(extra), "byteLength": len(data)})
        extra += data
        acc["bufferView"] = len(views) - 1
        acc["byteOffset"] = 0
        acc["componentType"] = 5126
        acc.pop("normalized", None)
        if count:
            acc["min"] = [float(x) for x in vals.min(0)]
            acc["max"] = [float(x) for x in vals.max(0)]
    if not extra:
        return binc
    return bytes(binc) + b"\0" * pad + bytes(extra)


# ---------------------------------------------------------------------------
# Compressed geometry (GLB only): KHR_draco_mesh_compression and EXT_meshopt_compression.
# The compressed data is decoded into ordinary float / integer buffers in the same temp copy, so VTK
# only ever sees plain glTF. The decoders are optional packages (like Assimp):
#     pip install DracoPy meshoptimizer
# ---------------------------------------------------------------------------
_DRACO, _MESHOPT = "KHR_draco_mesh_compression", "EXT_meshopt_compression"


def _draco_decode(data: bytes):
    """Decode one Draco blob with DracoPy. Returns the DracoPy mesh object."""
    try:
        import DracoPy
    except ImportError as e:
        raise LoadError("This model uses Draco compression. Install the decoder with:  pip install DracoPy"
                        f"  (python: {sys.executable}; import error: {e})")
    try:
        return DracoPy.decode(bytes(data))
    except Exception as e:
        raise LoadError(f"Draco decoding failed: {e}")


def _draco_attribute(mesh, name: str, uid):
    """The data of one glTF attribute from a decoded Draco mesh, as a 2-D numpy array (or None)."""
    arr = None
    getter = getattr(mesh, "get_attribute_by_unique_id", None)
    if getter is not None and uid is not None:
        try:
            att = getter(int(uid))
            arr = att.get("data") if isinstance(att, dict) else getattr(att, "data", None)
        except Exception:
            arr = None
    if arr is None:
        prop = {"POSITION": "points", "NORMAL": "normals", "COLOR_0": "colors"}.get(name)
        if prop is None and name.startswith("TEXCOORD_") and name.endswith("0"):
            prop = "tex_coord"
        arr = getattr(mesh, prop, None) if prop else None
    if arr is None:
        return None
    arr = np.asarray(arr)
    if arr.size == 0:
        return None
    return arr.reshape(arr.shape[0], -1) if arr.ndim > 1 else arr.reshape(-1, {"POSITION": 3, "NORMAL": 3}.get(name, 2))


def _meshopt_decode(mode: str, count: int, stride: int, data: bytes) -> bytes:
    """Raw meshopt decode (no filter) with the `meshoptimizer` package. Returns count * stride bytes."""
    try:
        import meshoptimizer as mo
    except ImportError as e:
        raise LoadError("This model uses Meshopt compression. Install the decoder with:  pip install meshoptimizer"
                        f"  (python: {sys.executable}; import error: {e})")
    fn = {"ATTRIBUTES": "decode_vertex_buffer", "TRIANGLES": "decode_index_buffer",
          "INDICES": "decode_index_sequence"}.get(mode)
    if fn is None or not hasattr(mo, fn):
        raise LoadError(f"Meshopt mode {mode!r} is not supported.")
    f = getattr(mo, fn)
    src = bytes(data)
    # Indices are always decoded at 32 bits and narrowed here: the package's 16-bit path returns a mis-sized buffer.
    size = stride if mode == "ATTRIBUTES" else 4
    try:
        try:
            res = f(count, size, src)
        except TypeError:
            res = f(np.zeros(count * size, np.uint8), count, size, src)
            if res is None:
                raise TypeError("decoder returned nothing")
        arr = np.ascontiguousarray(res)
    except LoadError:
        raise
    except Exception as e:
        raise LoadError(f"Meshopt decoding failed: {e}")
    if mode != "ATTRIBUTES":
        if arr.dtype.kind not in "ui" or arr.size < count:
            raise LoadError(f"Meshopt decoding gave unexpected index data (dtype {arr.dtype}, size {arr.size}, "
                            f"expected {count})")
        arr = arr.reshape(-1)[:count].astype("<u2" if stride == 2 else "<u4")
    out = arr.tobytes()
    if len(out) != count * stride:
        raise LoadError(f"Meshopt decoding gave an unexpected amount of data (mode {mode}, count {count}, "
                        f"stride {stride}; expected {count * stride} bytes, got {len(out)}; "
                        f"array dtype {arr.dtype}, shape {arr.shape})")
    return out


def _meshopt_filter(kind: str, raw: bytes, count: int, stride: int) -> bytes:
    """Undo a meshopt filter (OCTAHEDRAL normals, EXPONENTIAL floats)."""
    if kind in ("", "NONE"):
        return raw
    if kind == "EXPONENTIAL":
        v = np.frombuffer(raw, dtype="<i4").reshape(count, stride // 4)
        exp = (v >> 24).astype(np.int32)                         # signed top byte
        man = (v << 8) >> 8                                      # signed 24-bit mantissa
        return np.ldexp(man.astype(np.float32), exp).astype("<f4").tobytes()
    if kind == "OCTAHEDRAL" and stride in (4, 8):
        dt, mx = (np.int8, 127.0) if stride == 4 else (np.int16, 32767.0)
        v = np.frombuffer(raw, dtype=np.dtype(dt).newbyteorder("<")).reshape(count, 4)
        one = np.maximum(np.abs(v[:, 2].astype(np.float64)), 1.0)
        x, y = v[:, 0] / one, v[:, 1] / one
        z = 1.0 - np.abs(x) - np.abs(y)
        t = np.maximum(-z, 0.0)
        x = x + np.where(x >= 0, -t, t)
        y = y + np.where(y >= 0, -t, t)
        n = np.sqrt(x * x + y * y + z * z)
        n[n == 0] = 1.0
        out = v.copy()
        out[:, 0] = np.round(x / n * mx)
        out[:, 1] = np.round(y / n * mx)
        out[:, 2] = np.round(z / n * mx)
        return out.astype(np.dtype(dt).newbyteorder("<")).tobytes()
    raise LoadError(f"Meshopt filter {kind!r} is not supported.")


def _append_view(doc: dict, extra: bytearray, base: int, data: bytes, stride=None) -> int:
    """Add `data` to the binary buffer as a new bufferView; returns the view index."""
    while len(extra) % 4:
        extra.append(0)
    view = {"buffer": 0, "byteOffset": base + len(extra), "byteLength": len(data)}
    if stride:
        view["byteStride"] = stride
    extra += data
    doc.setdefault("bufferViews", []).append(view)
    return len(doc["bufferViews"]) - 1


def _add_accessor(doc: dict, view: int, ctype: int, count: int, typ: str, arr=None) -> int:
    acc = {"bufferView": view, "byteOffset": 0, "componentType": ctype, "count": count, "type": typ}
    if arr is not None and arr.size and typ != "SCALAR":
        acc["min"] = [float(x) for x in arr.min(0)]
        acc["max"] = [float(x) for x in arr.max(0)]
    doc.setdefault("accessors", []).append(acc)
    return len(doc["accessors"]) - 1


def _decompress_gltf(doc: dict, binc: bytes) -> bytes:
    """Decode Draco primitives and Meshopt buffer views in place. Returns the (longer) binary buffer."""
    views = doc.get("bufferViews", [])
    extra = bytearray()
    pad = (-len(binc)) % 4
    base = len(binc) + pad
    undecoded = False

    # --- Meshopt: each compressed view becomes a plain view
    for v in views:
        ext = v.get("extensions", {}).get(_MESHOPT)
        if ext is None:
            continue
        if ext.get("buffer", 0) != 0:
            undecoded = True
            continue
        off, ln = int(ext.get("byteOffset", 0)), int(ext["byteLength"])
        count, stride = int(ext["count"]), int(ext["byteStride"])
        try:
            raw = _meshopt_decode(ext.get("mode", "ATTRIBUTES"), count, stride, binc[off:off + ln])
            raw = _meshopt_filter(ext.get("filter", "NONE"), raw, count, stride)
        except LoadError as e:
            if "filter" in str(e):                         # e.g. a QUATERNION filter (animation data): skip it
                undecoded = True
                continue
            raise
        while len(extra) % 4:
            extra.append(0)
        v["buffer"] = 0
        v["byteOffset"] = base + len(extra)
        v["byteLength"] = len(raw)
        if ext.get("mode", "ATTRIBUTES") == "ATTRIBUTES":
            v["byteStride"] = stride
        else:
            v.pop("byteStride", None)
        extra += raw
        ext_all = v.get("extensions", {})
        ext_all.pop(_MESHOPT, None)
        if not ext_all:
            v.pop("extensions", None)

    # --- Draco: each compressed primitive gets fresh accessors
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            d = prim.get("extensions", {}).get(_DRACO)
            if d is None:
                continue
            v = views[int(d["bufferView"])]
            off = int(v.get("byteOffset", 0))
            blob = binc[off:off + int(v["byteLength"])]
            dm = _draco_decode(blob)
            attrs = {}
            for name, uid in d.get("attributes", {}).items():
                arr = _draco_attribute(dm, name, uid)
                if arr is None:
                    continue
                if name.startswith("JOINTS"):
                    arr, ct = arr.astype("<u2"), 5123
                else:
                    if arr.dtype.kind in "ui":
                        arr = arr.astype(np.float32) / float(np.iinfo(arr.dtype).max) if name.startswith("COLOR") \
                            else arr.astype(np.float32)
                    arr, ct = arr.astype("<f4"), 5126
                typ = {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4"}.get(arr.shape[1])
                if typ is None:
                    continue
                arr = np.ascontiguousarray(arr)
                attrs[name] = _add_accessor(doc, _append_view(doc, extra, base, arr.tobytes()), ct,
                                            arr.shape[0], typ, arr if ct == 5126 else None)
            faces = getattr(dm, "faces", None)
            faces = np.asarray(faces) if faces is not None else np.zeros(0)
            if faces.size:
                idx = np.ascontiguousarray(faces.reshape(-1), dtype="<u4")
                prim["indices"] = _add_accessor(doc, _append_view(doc, extra, base, idx.tobytes()), 5125,
                                                idx.size, "SCALAR")
            else:
                prim.pop("indices", None)
            prim["attributes"] = attrs
            prim.pop("targets", None)
            ext_all = prim["extensions"]
            ext_all.pop(_DRACO, None)
            if not ext_all:
                prim.pop("extensions", None)

    if undecoded:
        doc.pop("animations", None)                           # their data could not be decoded; the viewer does not play them
        doc.pop("skins", None)
    # buffers that only held the uncompressed fallback of a Meshopt view are no longer needed
    bufs = doc.get("buffers", [])
    used = {int(x.get("buffer", 0)) for x in views}
    while len(bufs) > 1 and (len(bufs) - 1) not in used and \
            bufs[-1].get("extensions", {}).get(_MESHOPT, {}).get("fallback"):
        bufs.pop()
    for key in ("extensionsUsed", "extensionsRequired"):
        if key in doc:
            doc[key] = [e for e in doc[key] if e not in (_DRACO, _MESHOPT)]
            if not doc[key]:
                del doc[key]
    if not extra:
        return binc
    return bytes(binc) + b"\0" * pad + bytes(extra)


def _fix_glb_webp(path: str):
    with open(path, "rb") as f:
        if f.read(4) != b"glTF":
            return path, None
        f.seek(12)
        ln, _typ = struct.unpack("<II", f.read(8))
        raw = f.read(ln)                           # first chunk is always the JSON
        if not any(k in raw for k in (b"EXT_texture_webp", b"KHR_mesh_quantization",
                                      b"KHR_draco_mesh_compression", b"EXT_meshopt_compression")):
            return path, None
        doc = json.loads(raw.decode("utf-8"))
        binc = None
        while True:
            ch = f.read(8)
            if len(ch) < 8:
                break
            ln, typ = struct.unpack("<II", ch)
            if typ == 0x004E4942:                  # BIN
                binc = f.read(ln)
                break
            f.seek(ln, 1)
    tmp = tempfile.mkdtemp(prefix="gleek_glb_")
    try:
        used = doc.get("extensionsUsed", []) + doc.get("extensionsRequired", [])
        if binc is not None and (_DRACO in used or _MESHOPT in used):
            binc = _decompress_gltf(doc, binc)
            if doc.get("buffers"):
                doc["buffers"][0]["byteLength"] = len(binc)
        if binc is not None and "KHR_mesh_quantization" in used:
            binc = _dequantize_gltf(doc, binc)
            if doc.get("buffers"):
                doc["buffers"][0]["byteLength"] = len(binc)
        for key in ("extensionsUsed", "extensionsRequired"):
            if key in doc:
                doc[key] = [e for e in doc[key] if e not in ("EXT_texture_webp", "KHR_mesh_quantization")]
                if not doc[key]:
                    del doc[key]
        for t in doc.get("textures", []):
            ext = t.get("extensions", {})
            w = ext.pop("EXT_texture_webp", None)
            if w is not None:
                t["source"] = w.get("source", t.get("source"))
            if not ext:
                t.pop("extensions", None)
        views = doc.get("bufferViews", [])
        for i, im in enumerate(doc.get("images", [])):
            if "bufferView" not in im or binc is None:
                continue
            v = views[im["bufferView"]]
            off = v.get("byteOffset", 0)
            data = binc[off:off + v["byteLength"]]
            if data[8:12] != b"WEBP":
                continue
            from PySide6.QtGui import QImage    # only needed to decode WebP textures
            qi = QImage.fromData(data)
            if qi.isNull():
                raise LoadError("This model uses WebP textures and Qt's WebP decoder is unavailable.")
            name = f"img_{i}.png"
            qi.save(os.path.join(tmp, name), "PNG")
            im.pop("bufferView")
            im["uri"] = name
            im["mimeType"] = "image/png"
        if binc is not None and doc.get("buffers"):
            with open(os.path.join(tmp, "scene.bin"), "wb") as bf:
                bf.write(binc)
            doc["buffers"][0]["uri"] = "scene.bin"
        out = os.path.join(tmp, "scene.gltf")
        with open(out, "w", encoding="utf-8") as jf:
            json.dump(doc, jf)
        return out, tmp
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _tiny_png(path: str):
    """A valid 1x1 PNG, written where a missing texture file was (VTK's glTF loaders crash on a file that is not there)."""
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff\xff")) + chunk(b"IEND", b""))


def _external_path(uri: str, base: str) -> str:
    from urllib.parse import unquote
    return os.path.normpath(os.path.join(base, unquote(uri)))


def _find_external(uri: str, bases) -> str:
    """The existing file a glTF uri names, looked for in each folder of `bases` in turn ("" when it is nowhere)."""
    for b in bases:
        p = _external_path(uri, b)
        if os.path.isfile(p):
            return p
    return ""


def missing_gltf_images(doc: dict, base) -> dict:
    """{image index: uri} of the glTF images that are separate files (not embedded, not data: uris) that do not exist
    in `base` (a folder, or several to try in turn)."""
    bases = [base] if isinstance(base, str) else list(base)
    out = {}
    for i, im in enumerate(doc.get("images", [])):
        uri = im.get("uri")
        if uri and not uri.startswith("data:") and not _find_external(uri, bases):
            out[i] = uri
    return out


def _drop_texture_slots(node, dead_textures: set) -> int:
    """Remove every material slot (baseColorTexture, normalTexture, an extension's ...Texture) that uses a texture in
    `dead_textures`. Returns how many were removed."""
    n = 0
    if isinstance(node, dict):
        for key in list(node):
            val = node[key]
            if (key.lower().endswith("texture") and isinstance(val, dict)
                    and isinstance(val.get("index"), int) and val["index"] in dead_textures):
                del node[key]
                n += 1
            else:
                n += _drop_texture_slots(val, dead_textures)
    elif isinstance(node, list):
        for v in node:
            n += _drop_texture_slots(v, dead_textures)
    return n


def _repair_gltf_textures(path: str, origin: str):
    """(file to load, temp folder or None, [names of the missing pictures]) for a glTF/GLB.

    VTK's glTF reader and importer log "Failed to open file" for a texture that is a separate file which has gone (a
    textures folder that was moved or deleted) and then crash the whole program. Assimp, which reads FBX, simply skips
    such a picture. So the file is read here first: the material slots that use a missing picture are removed (the model
    then shows its plain material colour), the missing picture is replaced by a 1x1 stand-in so VTK has nothing to
    fail on, and the picture files that do exist are pointed at by their full path. `origin` is the file the person
    chose (`path` may already be a temporary copy made for WebP / compressed files)."""
    doc, bin_at = _gltf_document(path)
    # `path` can be a temporary copy (WebP / compressed models) whose own pictures sit beside it, while the model's
    # separate picture files are beside the file the person chose: look in both
    bases = [os.path.dirname(path), os.path.dirname(origin)]
    base = bases[-1]
    missing = missing_gltf_images(doc, bases)
    if not missing:
        return path, None, []
    tmp = tempfile.mkdtemp(prefix="gleek_gltf_")
    try:
        _tiny_png(os.path.join(tmp, "missing.png"))
        for i, im in enumerate(doc.get("images", [])):
            uri = im.get("uri")
            if i in missing:
                im["uri"] = "missing.png"
                im.pop("mimeType", None)
            elif uri and not uri.startswith("data:"):
                im["uri"] = _find_external(uri, bases)
        dead = {t_i for t_i, t in enumerate(doc.get("textures", []))
                if t.get("source") in missing or any(isinstance(e, dict) and e.get("source") in missing
                                                     for e in (t.get("extensions") or {}).values())}
        _drop_texture_slots(doc.get("materials", []), dead)
        if bin_at is not None:                                    # a GLB: its binary chunk becomes scene.bin
            with open(path, "rb") as f:
                f.seek(bin_at - 8)
                ln, _t = struct.unpack("<II", f.read(8))
                with open(os.path.join(tmp, "scene.bin"), "wb") as bf:
                    bf.write(f.read(ln))
            if doc.get("buffers"):
                doc["buffers"][0]["uri"] = "scene.bin"
        for k, b in enumerate(doc.get("buffers", [])):
            u = b.get("uri")
            if u and not u.startswith("data:") and not os.path.isabs(u) and not (k == 0 and bin_at is not None):
                b["uri"] = _external_path(u, base)
        out = os.path.join(tmp, "scene.gltf")
        with open(out, "w", encoding="utf-8") as jf:
            json.dump(doc, jf)
        return out, tmp, sorted(set(missing.values()))
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


@contextmanager
def _glb_compat(path: str):
    tmps = []
    out = path
    try:
        low = path.lower()
        if low.endswith(".glb"):
            try:
                out, tmp = _fix_glb_webp(path)
                if tmp:
                    tmps.append(tmp)
            except LoadError:
                raise
            except Exception:
                out = path
        if low.endswith((".glb", ".gltf")):
            try:
                out2, tmp2, missing = _repair_gltf_textures(out, path)
                if tmp2:
                    tmps.append(tmp2)
                    out = out2
                if missing:
                    _tls.missing_textures = missing
            except Exception:
                pass                                  # the plain file is still tried as it is
        yield out
    finally:
        for t in tmps:
            shutil.rmtree(t, ignore_errors=True)


# ---------------------------------------------------------------------------
# Format registry
# ---------------------------------------------------------------------------
NATIVE = {".stl", ".ply", ".obj", ".gltf", ".glb", ".wrl", ".vrml"}
VRML = {".wrl", ".vrml"}
USD = {".usd", ".usda", ".usdc", ".usdz"}        # read by usd_reader.py (needs pip install usd-core); Assimp has no USD reader


CAD = {".step", ".stp", ".iges", ".igs", ".brep", ".brp"}


# Everything below is routed through Assimp (assimp-py, or the assimp CLI as a fallback).
# Which of these actually open depends on the Assimp build inside your assimp-py wheel;
# anything it can't read simply shows the error box and keeps the generic cube icon.
ASSIMP = {
    # modern interchange
    ".fbx", ".dae", ".usd", ".usda", ".usdc", ".usdz", ".3mf", ".amf", ".x3d", ".x3db",
    # CAD / BIM / 3D printing
    ".dxf", ".ifc",
    # DCC and legacy modellers
    ".3ds", ".ase", ".lwo", ".lws", ".lxo", ".ac", ".ac3d", ".acc", ".b3d", ".cob", ".scn",
    ".ms3d", ".ndo", ".nff", ".off", ".sib", ".x", ".xgl", ".zgl", ".m3d", ".q3o", ".q3d",
    ".irr", ".irrmesh", ".ogex", ".pmx", ".mesh.xml",
    # game engines
    ".md2", ".md3", ".md5mesh", ".mdc", ".mdl", ".bsp", ".smd", ".vta", ".hmp", ".ter",
}


# Skeleton / motion data only: recognised, but there is no surface to draw.
NO_MESH = {".bvh": "BVH motion capture", ".csm": "Character Studio motion"}


BLENDER = {".blend"}


UNSUPPORTED_PROPRIETARY = {
    ".c4d": "Cinema 4D", ".mb": "Maya (binary)", ".ma": "Maya (ASCII)",
    ".max": "3ds Max",
}


ALL_EXTS = NATIVE | CAD | ASSIMP | BLENDER | set(UNSUPPORTED_PROPRIETARY) | set(NO_MESH)


def asset_ext(name: str) -> str:
    """Lower-case extension, treating the double extension .mesh.xml (Ogre) as one."""
    n = os.path.basename(name).lower()
    return ".mesh.xml" if n.endswith(".mesh.xml") else os.path.splitext(n)[1]


EXT_COLORS = {
    **{e: "#4FC3F7" for e in NATIVE},
    **{e: "#FFB74D" for e in CAD},
    **{e: "#81C784" for e in ASSIMP},
    **{e: "#BA68C8" for e in BLENDER},
    **{e: "#E57373" for e in UNSUPPORTED_PROPRIETARY},
    **{e: "#90A4AE" for e in NO_MESH},
}


class LoadError(Exception):
    """User-presentable load failure."""


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
def arrays_to_polydata(verts: np.ndarray, faces: np.ndarray) -> vtkPolyData:
    verts = np.ascontiguousarray(verts, dtype=np.float32).reshape(-1, 3)
    faces = np.ascontiguousarray(faces, dtype=np.int64)
    n, k = faces.shape
    pts = vtkPoints()
    pts.SetData(numpy_support.numpy_to_vtk(verts, deep=True))
    offsets = np.arange(0, (n + 1) * k, k, dtype=np.int64)
    cells = vtkCellArray()
    cells.SetData(numpy_support.numpy_to_vtkIdTypeArray(offsets, deep=True),
                  numpy_support.numpy_to_vtkIdTypeArray(faces.ravel(), deep=True))
    pd = vtkPolyData()
    pd.SetPoints(pts)
    pd.SetPolys(cells)
    return pd


def flatten_to_polydata(data_obj) -> vtkPolyData:
    """Collapse any VTK dataset (multiblock assemblies included) into polydata."""
    if isinstance(data_obj, vtkPolyData):
        return data_obj
    geo = vtkCompositeDataGeometryFilter()
    geo.SetInputData(data_obj)
    geo.Update()
    return geo.GetOutput()


def finalize(pd: vtkPolyData) -> vtkPolyData:
    if pd is None or pd.GetNumberOfPoints() == 0:
        raise LoadError("File parsed but contains no renderable geometry." + _vtk_hint())
    orig_points = pd.GetNumberOfPoints()          # before normals may split vertices
    if pd.GetPointData().GetNormals() is None and pd.GetNumberOfPolys() > 0 \
            and pd.GetNumberOfPolys() < 3_000_000:
        nrm = vtkPolyDataNormals()
        nrm.SetInputData(pd)
        nrm.SetFeatureAngle(60.0)
        nrm.SplittingOn()
        nrm.ConsistencyOff()
        nrm.AutoOrientNormalsOff()
        nrm.Update()
        pd = nrm.GetOutput()
    pd._orig_points = orig_points
    return pd


# ---------------------------------------------------------------------------
# Loaders (all run on worker threads; they never touch Qt or the render window)
# ---------------------------------------------------------------------------
def _simple_reader(reader, path: str) -> vtkPolyData:
    reader.SetFileName(path)
    reader.Update()
    return reader.GetOutput()


def _load_gltf(path: str) -> vtkPolyData:
    with _glb_compat(path) as p:                  # (a missing texture file would crash VTK's reader)
        r = vtkGLTFReader()
        r.SetFileName(p)
        r.Update()
        return flatten_to_polydata(r.GetOutput())


def _cq_polydata(shape) -> vtkPolyData:
    """Tessellate a cadquery/OpenCASCADE shape into polydata."""
    bb = shape.BoundingBox()
    diag = max(float(bb.DiagonalLength), 1e-6)
    shape, sewn_tol = _sew_into_solids(shape, diag)
    verts, tris = shape.tessellate(min(0.05, diag * 0.0004), 0.15)         # fine enough that curved faces look round
    v = np.array([(p.x, p.y, p.z) for p in verts], dtype=np.float32)
    pd = smooth_cad_mesh(arrays_to_polydata(v, np.array(tris, dtype=np.int64)))
    facts = _cq_facts(shape, sewn_tol)
    if facts is not None:
        from vtkmodules.vtkCommonCore import vtkDoubleArray
        arr = vtkDoubleArray()
        arr.SetName(CAD_FACTS_NAME)
        arr.SetNumberOfComponents(1)
        for x in facts:
            arr.InsertNextValue(x)
        pd.GetFieldData().AddArray(arr)
    return pd


def _sew_once(cq, faces, tol: float):
    """Stitch the faces at one tolerance: (solids made from the closed shells, the shells that stayed open), or None if the result lost
    a surface."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing  # type: ignore
    sw = BRepBuilderAPI_Sewing(tol)
    for f in faces:
        sw.Add(f.wrapped)
    sw.Perform()
    sewn = cq.Shape.cast(sw.SewedShape())
    if len(list(sewn.Faces())) < len(faces):
        return None
    solids, rest = [], []
    for sh in sewn.Shells():
        closed = False
        try:
            from OCP.BRep import BRep_Tool  # type: ignore
            closed = bool(BRep_Tool.IsClosed_s(sh.wrapped))
        except Exception:
            closed = bool(sh.Closed())
        if closed:
            try:
                solids.append(cq.Solid.makeSolid(sh))
                continue
            except Exception:
                pass
        rest.append(sh)
    return solids, rest


def _sew_into_solids(shape, diag: float):
    """(shape, tolerance): a file of loose surfaces (IGES usually is) has no solid and no shared edges, so it has no volume, and each
    surface is cut into triangles on its own, leaving hairline gaps between them. When the shape has no solid, stitch its faces together
    (OpenCASCADE sewing) at the tightest tolerance of cad_materials.sew_ladder that closes every shell, and make a solid of each closed
    shell. The tolerance is 0.0 when nothing was stitched: the shape already had a solid, is too big to stitch, no tolerance closed a shell,
    or stitching did not work (then it stays as it was)."""
    try:
        if list(shape.Solids()):
            return shape, 0.0
        faces = list(shape.Faces())
        if not faces or len(faces) > SEW_MAX_FACES:
            return shape, 0.0
        import cadquery as cq  # type: ignore
        best = None
        for tol in sew_ladder(diag):
            got = _sew_once(cq, faces, tol)
            if got is None:
                continue
            solids, rest = got
            if solids and not rest:
                return cq.Compound.makeCompound(solids), tol
            if solids and (best is None or len(rest) < len(best[1])):
                best = (solids, rest, tol)
        if best is not None:                                   # some shells closed, some did not, at any tolerance: keep the best try
            return cq.Compound.makeCompound(best[0] + best[1]), best[2]
        return shape, 0.0
    except Exception:
        return shape, 0.0


def _cq_facts(shape, sewn_tol: float = 0.0):
    """The exact area and volume of the shape itself, from OpenCASCADE (see cad_materials.pack_facts), or None if it cannot say.
    The volume is the sum over the closed solids; a shape made only of surfaces has none."""
    try:
        solids = list(shape.Solids())
        faces = list(shape.Faces())
        vol = sum(abs(float(s.Volume())) for s in solids) if solids else None
        return pack_facts(float(shape.Area()), vol, len(solids), len(faces), sewn_tol > 0.0, sewn_tol)
    except Exception:
        return None


def cad_facts_of(pd):
    """The exact facts stored with a converted CAD mesh (cad_materials.unpack_facts), or None."""
    try:
        arr = pd.GetFieldData().GetArray(CAD_FACTS_NAME)
        if arr is None:
            return None
        return unpack_facts([arr.GetValue(i) for i in range(arr.GetNumberOfTuples())])
    except Exception:
        return None


def smooth_cad_mesh(pd: vtkPolyData) -> vtkPolyData:
    """Weld the per-face copies of each edge point and add normals that are smooth across gentle curves and split at sharp
    edges, so a tessellated cylinder shades round instead of as a ring of flat strips."""
    cl = vtkCleanPolyData()
    cl.SetInputData(pd)
    cl.ConvertLinesToPointsOff()
    cl.Update()
    nf = vtkPolyDataNormals()
    nf.SetInputData(cl.GetOutput())
    nf.SetFeatureAngle(40.0)
    nf.SplittingOn()
    nf.ConsistencyOn()
    nf.AutoOrientNormalsOff()
    nf.Update()
    out = vtkPolyData()
    out.ShallowCopy(nf.GetOutput())
    return out


def _cq_iges(path: str):
    """The shape inside an IGES file, read with OpenCASCADE's own IGES reader (cadquery ships it as OCP)."""
    import cadquery as cq  # type: ignore
    from OCP.IFSelect import IFSelect_RetDone  # type: ignore
    from OCP.IGESControl import IGESControl_Reader  # type: ignore
    r = IGESControl_Reader()
    if r.ReadFile(path) != IFSelect_RetDone:
        raise LoadError("The IGES reader could not read this file.")
    r.TransferRoots()
    return cq.Shape.cast(r.OneShape())


def _cq_brep(path: str):
    import cadquery as cq  # type: ignore
    wp = cq.importers.importBrep(path)
    return cq.Compound.makeCompound(list(wp.vals()))


def _load_step_inprocess(path: str) -> vtkPolyData:
    """STEP, IGES and BREP (OpenCASCADE) files: the VTK OpenCASCADE reader for STEP and IGES when this VTK has it, otherwise
    cadquery (which also reads BREP)."""
    ext = asset_ext(path)
    kind = "STEP" if ext in (".step", ".stp") else "IGES" if ext in (".iges", ".igs") else "BREP"
    errors = []
    if vtkOCCTReader is not None and kind in ("STEP", "IGES"):
        try:
            r = vtkOCCTReader()
            r.SetFileName(path)
            if kind == "STEP":
                r.SetFileFormatToSTEP()
            else:
                r.SetFileFormatToIGES()
            r.SetLinearDeflection(0.1)
            r.SetAngularDeflection(0.5)
            r.Update()
            return flatten_to_polydata(r.GetOutput())
        except Exception as e:
            errors.append(f"vtkOCCTReader: {e}")
    try:
        import cadquery as cq  # type: ignore
        if kind == "STEP":
            wp = cq.importers.importStep(path)
            return _cq_polydata(cq.Compound.makeCompound(list(wp.vals())))
        if kind == "IGES":
            return _cq_polydata(_cq_iges(path))
        return _cq_polydata(_cq_brep(path))
    except ImportError:
        errors.append("cadquery not installed")
    except LoadError:
        raise
    except Exception as e:
        errors.append(f"cadquery: {e}")
    if getattr(sys, "frozen", False):
        raise LoadError(f"{kind} ({ext}) needs an OpenCASCADE backend.\n"
                        "Run install_formats_exe.bat cad in the program's folder (it needs Python from python.org), then start "
                        "Gleek3Deek again.\n\n" + "\n".join(errors))
    raise LoadError(f"{kind} ({ext}) needs an OpenCASCADE backend.\n"
                    "In the program's folder run:  .venv\\Scripts\\python -m pip install --upgrade --target extras cadquery\n"
                    "(cadquery needs its own VTK version, so it goes in the 'extras' folder, not the main environment.)\n"
                    + ("(Or use a VTK build that has the IOOCCT module.)\n" if kind != "BREP" else "") + "\n"
                    + "\n".join(errors))


def cad_worker(path: str, out: str) -> int:
    """Child-process entry: read the CAD file, write the mesh to `out` (.vtp). Errors go to out + '.err'."""
    from vtkmodules.vtkIOXML import vtkXMLPolyDataWriter
    try:
        pd = _load_step_inprocess(path)
        w = vtkXMLPolyDataWriter()
        w.SetFileName(out)
        w.SetInputData(pd)
        w.SetDataModeToBinary()
        if not w.Write():
            raise LoadError("The mesh could not be passed back from the CAD reader.")
        return 0
    except LoadError as e:
        msg, code = str(e), 2
    except BaseException:
        msg, code = "The CAD reader failed:\n" + traceback.format_exc(limit=3), 3
    try:
        with open(out + ".err", "w", encoding="utf-8") as fh:
            fh.write(msg)
    except OSError:
        pass
    return code


def _cad_cmd(path: str, out: str) -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "cad-worker", path, out]
    return [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py"), "cad-worker", path, out]


CAD_TIMEOUT_S = 30 * 60
CAD_CACHE_DIR: "Path | None" = None          # set by the app; None = a folder in the system temp directory
CAD_CACHE_MAX_BYTES = 2 * 1024 ** 3          # the converted meshes never take more than 2 GB together
_CAD_CACHE_TAG = "cad3"                      # bump when the conversion changes, so old meshes are not reused


def cad_cache_dir() -> Path:
    return Path(CAD_CACHE_DIR) if CAD_CACHE_DIR else Path(tempfile.gettempdir()) / "gleek3deek_cad"


def _cad_cache_file(path: str):
    """Where the converted mesh of this file lives. The key holds the name, size and modified time, so an edited file misses."""
    import hashlib
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = f"{_CAD_CACHE_TAG}|{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}"
    return cad_cache_dir() / (hashlib.sha1(key.encode("utf-8", "replace")).hexdigest() + ".vtp")


def cad_cache_size() -> int:
    try:
        return sum(f.stat().st_size for f in cad_cache_dir().glob("*.vtp"))
    except OSError:
        return 0


def clear_cad_cache() -> int:
    """Delete every cached mesh; returns the bytes freed."""
    freed = 0
    for f in list(cad_cache_dir().glob("*.vtp")):
        try:
            n = f.stat().st_size
            f.unlink()
            freed += n
        except OSError:
            pass
    return freed


def _prune_cad_cache(keep=None):
    """Oldest-used meshes go first until the folder fits in the limit (the one just written always stays)."""
    try:
        files = [(f.stat().st_mtime, f.stat().st_size, f) for f in cad_cache_dir().glob("*.vtp")]
    except OSError:
        return
    total = sum(sz for _m, sz, _f in files)
    for _m, sz, f in sorted(files, key=lambda t: t[0]):
        if total <= CAD_CACHE_MAX_BYTES:
            break
        if keep is not None and f == keep:
            continue
        try:
            f.unlink()
            total -= sz
        except OSError:
            pass


def _read_vtp(path) -> vtkPolyData:
    from vtkmodules.vtkIOXML import vtkXMLPolyDataReader
    rd = vtkXMLPolyDataReader()
    rd.SetFileName(str(path))
    rd.Update()
    pd = vtkPolyData()
    pd.DeepCopy(rd.GetOutput())
    return pd


def _load_step(path: str) -> vtkPolyData:
    """STEP / IGES / BREP files. OpenCASCADE reads and meshes in a child process: a big file (100 MB of IGES takes minutes)
    holds Python's lock the whole time inside this process, which froze the window, and a bad file can crash it outright.
    The finished mesh is kept in a size-capped cache, so opening the same file again takes seconds."""
    import time
    cf = _cad_cache_file(path)
    if cf is not None and cf.exists():
        pd = _read_vtp(cf)
        if pd.GetNumberOfPoints():
            try:
                os.utime(cf)                       # most recently used
            except OSError:
                pass
            return pd
        try:
            cf.unlink()                            # unreadable: convert again
        except OSError:
            pass
    td = tempfile.mkdtemp(prefix="gleek_cad_")
    try:
        out = os.path.join(td, "mesh.vtp")
        try:
            proc = subprocess.Popen(_cad_cmd(path, out), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as e:
            raise LoadError(f"Could not start the CAD reader: {e}")
        t0 = time.time()
        while proc.poll() is None:
            if time.time() - t0 > CAD_TIMEOUT_S:
                proc.kill()
                raise LoadError("Reading this CAD file took more than 30 minutes and was stopped.")
            time.sleep(0.1)
        err = out + ".err"
        if os.path.exists(err):
            with open(err, encoding="utf-8", errors="replace") as fh:
                raise LoadError(fh.read())
        if proc.returncode != 0 or not os.path.exists(out):
            raise LoadError("The CAD reader stopped unexpectedly (the file may be damaged, or too large for this PC's memory).")
        pd = _read_vtp(out)
        if pd.GetNumberOfPoints() == 0:
            raise LoadError("The CAD file holds no surfaces.")
        if cf is not None and os.path.getsize(out) <= CAD_CACHE_MAX_BYTES:
            try:
                cf.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(out, str(cf))
                _prune_cad_cache(keep=cf)
            except OSError:
                pass                               # no cache this time; the model still opens
        return pd
    finally:
        shutil.rmtree(td, ignore_errors=True)


def _vrml_version_problem(path: str) -> str:
    """'' for a VRML 2.0 (VRML97) file; otherwise why VTK's reader cannot open it."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64).decode("latin-1", "replace").lstrip("\ufeff").lower()
    except OSError:
        return ""
    if head.startswith("#vrml v1"):
        return ("This is a VRML 1.0 file; only VRML 2.0 (VRML97) can be read.\n"
                "Convert it with a tool such as Blender or MeshLab (File > Export > glTF or OBJ) and open that.")
    return ""


def _vrml_polydata(sh: dict) -> vtkPolyData:
    """One parsed VRML shape (see vrml_parser) as triangles with normals, lines or points, and per-point colours."""
    pts = np.ascontiguousarray(sh["points"], dtype=np.float32)
    pd = vtkPolyData()
    vp = vtkPoints()
    vp.SetData(numpy_support.numpy_to_vtk(pts, deep=True))
    pd.SetPoints(vp)

    def cells(rows):
        ca = vtkCellArray()
        for r in rows:
            ca.InsertNextCell(len(r), [int(i) for i in r])
        return ca

    if sh["polys"]:
        pd.SetPolys(cells(sh["polys"]))
    if sh["lines"]:
        rows = sh["lines"]
        if all(len(r) == 1 for r in rows):
            pd.SetVerts(cells(rows))
        else:
            pd.SetLines(cells(rows))
    if sh.get("colors") is not None and len(sh["colors"]) == len(pts):
        rgb = numpy_support.numpy_to_vtk(np.ascontiguousarray(sh["colors"], dtype=np.uint8), deep=True)
        rgb.SetName("Colors")
        pd.GetPointData().SetScalars(rgb)
    if sh["polys"]:
        tri = vtkTriangleFilter()                        # plain triangles with smooth-where-gentle normals draw the same everywhere
        tri.SetInputData(pd)
        tri.PassLinesOn()
        tri.PassVertsOn()
        tri.Update()
        nf = vtkPolyDataNormals()
        nf.SetInputData(tri.GetOutput())
        nf.SetFeatureAngle(40.0)
        nf.SplittingOn()
        nf.ConsistencyOff()
        nf.AutoOrientNormalsOff()
        nf.Update()
        out = vtkPolyData()
        out.ShallowCopy(nf.GetOutput())
        return out
    return pd


def _vrml_actors(path: str) -> list:
    """The shapes of a VRML 2.0 file as actors (one per shape, with the file's colours, transparency and placement).
    Read by Gleek3Deek's own parser (vrml_parser.py): VTK's VRML importer can crash and misreads many files."""
    import vrml_parser
    problem = _vrml_version_problem(path)
    if problem:
        raise LoadError(problem)
    try:
        shapes = vrml_parser.parse(path)
    except vrml_parser.VrmlError as e:
        raise LoadError(str(e))
    except (OSError, ValueError, IndexError, KeyError, RecursionError) as e:
        raise LoadError(f"The VRML file could not be read: {e}")
    out = []
    for sh in shapes:
        ds = _vrml_polydata(sh)
        if ds.GetNumberOfPoints() == 0:
            continue
        m = vtkPolyDataMapper()
        m.SetInputData(ds)
        a = vtkActor()
        a.SetMapper(m)
        p = a.GetProperty()
        col = sh["color"]
        if not ds.GetNumberOfPolys() and any(sh["emissive"]):
            col = sh["emissive"]                          # line sets are drawn in their emissive colour
        p.SetColor(*col)
        p.SetSpecular(0.25)
        p.SetSpecularPower(30)
        p.SetOpacity(sh["opacity"])
        m.ScalarVisibilityOff()
        _apply_color_mode(m, ds)
        a._faces = len(sh["polys"])                          # the file's own faces, not the triangles they were cut into
        a._verts = ds.GetNumberOfPoints()
        if not mark_unlit(a, ds):
            _phongify(a)
        out.append(a)
    if not out:
        raise LoadError("The VRML file holds no shapes Gleek3Deek can draw (it reads IndexedFaceSet, IndexedLineSet, PointSet, "
                        "Box, Sphere, Cylinder and Cone).")
    return out


def _usd_polydata(part) -> vtkPolyData:
    """One part from usd_reader as triangles with normals (the file's own, else smooth where gentle), texture coordinates and colours."""
    from vtkmodules.util import numpy_support as ns
    pts = np.ascontiguousarray(part["points"], dtype=np.float32)
    tris = np.ascontiguousarray(part["tris"], dtype=np.int64)
    pd = vtkPolyData()
    vp = vtkPoints()
    vp.SetData(ns.numpy_to_vtk(pts, deep=True))
    pd.SetPoints(vp)
    ca = vtkCellArray()
    ca.SetData(ns.numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(tris) + 1, 3, dtype=np.int64), deep=True),
               ns.numpy_to_vtkIdTypeArray(tris.reshape(-1), deep=True))
    pd.SetPolys(ca)
    if part["uv"] is not None:
        tc = ns.numpy_to_vtk(np.ascontiguousarray(part["uv"], dtype=np.float32), deep=True)
        tc.SetName("TCoords")
        pd.GetPointData().SetTCoords(tc)
    if part["colors"] is not None:
        rgb = ns.numpy_to_vtk(np.ascontiguousarray(part["colors"], dtype=np.uint8), deep=True)
        rgb.SetName("Colors")
        pd.GetPointData().SetScalars(rgb)
    if part["normals"] is not None:
        nn = ns.numpy_to_vtk(np.ascontiguousarray(part["normals"], dtype=np.float32), deep=True)
        nn.SetName("Normals")
        pd.GetPointData().SetNormals(nn)
        return pd
    nf = vtkPolyDataNormals()
    nf.SetInputData(pd)
    nf.SetFeatureAngle(40.0)
    nf.SplittingOn()
    nf.ConsistencyOff()
    nf.AutoOrientNormalsOff()
    nf.Update()
    out = vtkPolyData()
    out.ShallowCopy(nf.GetOutput())
    return out


def _usd_actors(path: str) -> list:
    """The meshes of a USD / USDA / USDC / USDZ file as actors, placed as the file places them (see usd_reader.py)."""
    import usd_reader
    td = tempfile.mkdtemp(prefix="gleek_usd_")
    try:
        try:
            parts = usd_reader.read(path, td)
        except usd_reader.UsdError as e:
            raise LoadError(str(e))
        out, tex_cache = [], {}
        for part in parts:
            ds = _usd_polydata(part)
            if ds.GetNumberOfPoints() == 0:
                continue
            m = vtkPolyDataMapper()
            m.SetInputData(ds)
            a = vtkActor()
            a.SetMapper(m)
            p = a.GetProperty()
            p.SetColor(*(part["color"] or (0.78, 0.82, 0.88)))
            p.SetSpecular(0.25)
            p.SetSpecularPower(30)
            p.SetOpacity(part["opacity"])
            tf = part["texture"]
            if tf and part["uv"] is not None:
                if tf not in tex_cache:
                    try:
                        tex_cache[tf] = _make_texture(tf)
                    except Exception:
                        tex_cache[tf] = None
                if tex_cache[tf] is not None:
                    a.SetTexture(tex_cache[tf])
                    p.SetColor(*(part["color"] or (1.0, 1.0, 1.0)))             # VTK multiplies the map by this colour: the tint
                    m.ScalarVisibilityOff()
            if a.GetTexture() is None and not _apply_color_mode(m, ds):
                m.ScalarVisibilityOff()
            a._name = part["name"]
            a._path = part["path"]
            a._faces = part["faces"]
            a._verts = ds.GetNumberOfPoints()
            _phongify(a)
            out.append(a)
        if not out:
            raise LoadError("The USD file holds no meshes Gleek3Deek can draw.")
        return out
    finally:
        shutil.rmtree(td, ignore_errors=True)


def _load_usd_mesh(path: str) -> vtkPolyData:
    """All the meshes of a USD file merged into one."""
    app = vtkAppendPolyData()
    for a in _usd_actors(path):
        ds = _mapper_data(a.GetMapper())
        if isinstance(ds, vtkPolyData):
            app.AddInputData(ds)
    app.Update()
    return app.GetOutput()


def _load_vrml_mesh(path: str) -> vtkPolyData:
    """All the shapes of a VRML file merged into one mesh, each placed where the file puts it."""
    acts = _vrml_actors(path)
    app = vtkAppendPolyData()
    for a in acts:
        ds = _mapper_data(a.GetMapper())
        if not isinstance(ds, vtkPolyData):
            continue
        tf = vtkTransformPolyDataFilter()
        tr = vtkTransform()
        tr.SetMatrix(a.GetMatrix())
        tf.SetTransform(tr)
        tf.SetInputData(ds)
        tf.Update()
        app.AddInputData(tf.GetOutput())
    app.Update()
    return app.GetOutput()


def _run(cmd: list[str], timeout: int = 600):
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=flags)


def _faces_array(idx) -> np.ndarray:
    """assimp-py index layouts vary (nested, flat, ragged with line/point prims): normalise to Nx3."""
    try:
        a = np.asarray(idx)
        if a.dtype != object:
            if a.ndim == 2 and a.shape[1] == 3:
                return a.astype(np.int64)
            if a.ndim == 1 and a.size and a.size % 3 == 0 and not hasattr(idx[0], "__len__"):
                return a.reshape(-1, 3).astype(np.int64)
    except Exception:
        pass
    tris = []
    for f in idx:
        f = list(f) if hasattr(f, "__len__") else []
        for i in range(1, len(f) - 1):          # fan-triangulate polygons, drop lines/points
            tris.append((f[0], f[i], f[i + 1]))
    return np.array(tris, dtype=np.int64).reshape(-1, 3)


ASSIMP_ROUGH_TYPES = (7, 16)                  # aiTextureType_SHININESS (FBX ShininessExponent), DIFFUSE_ROUGHNESS
ASSIMP_METAL_TYPES = (15,)                    # aiTextureType_METALNESS
_MR_SUFFIX = re.compile(r"[_\- ](roughness|rough|metallic|metalness|metal)$", re.I)


def _texture_names(mat, kinds) -> list:
    tex = mat.get("TEXTURES") if hasattr(mat, "get") else None
    out = []
    if isinstance(tex, dict):
        for k in tuple(kinds) + tuple(str(x) for x in kinds):
            lst = tex.get(k)
            for name in (lst if isinstance(lst, (list, tuple)) else ([lst] if lst else [])):
                if isinstance(name, str) and not name.startswith("*"):
                    out.append(name)
    return out


def pbr_map_sources(mat, mdir: str) -> dict:
    """Where a material's roughness and metallic data is: separate files ('rough', 'metal') when they exist, otherwise the
    packed map of the same name without the _roughness / _metallic ending ('mr': green roughness, blue metallic, as in
    glTF), which is what an exporter leaves next to a model whose FBX still names the separate files."""
    rough = _material_texture(mat, mdir, ASSIMP_ROUGH_TYPES)
    metal = _material_texture(mat, mdir, ASSIMP_METAL_TYPES)
    packed = None
    if not rough and not metal:
        for name in _texture_names(mat, ASSIMP_ROUGH_TYPES + ASSIMP_METAL_TYPES):
            base = name.replace("\\", "/")
            folder, stem = os.path.split(os.path.splitext(base)[0])
            stem = _MR_SUFFIX.sub("", stem)
            for ext in (".jpg", ".jpeg", ".png", ".tga", ".tif", ".tiff"):
                cand = os.path.join(mdir, folder, stem + ext)
                if os.path.isfile(cand):
                    packed = cand
                    break
            if packed:
                break
    return {"rough": rough, "metal": metal, "mr": packed}


def roughness_from_shininess(shininess) -> float:
    """A Phong/Blinn exponent (FBX 'Shininess') as a GGX roughness: 0 is fully rough, large exponents are smooth."""
    try:
        n = max(float(shininess), 0.0)
    except Exception:
        return 1.0
    return float(min(max((2.0 / (n + 2.0)) ** 0.5, 0.0), 1.0))


def _orm_from_sources(src: dict, cache: dict):
    """The packed occlusion/roughness/metallic image (H, W, 3 uint8) for pbr_map_sources(), or None."""
    def load(p):
        if ("rows", p) not in cache:
            cache[("rows", p)] = _read_image_rows(p)
        return cache[("rows", p)]
    if src.get("mr"):
        arr = load(src["mr"])
        if arr is not None and arr.shape[2] >= 3:
            return np.ascontiguousarray(arr[:, :, :3])
        return None
    rough = load(src["rough"]) if src.get("rough") else None
    metal = load(src["metal"]) if src.get("metal") else None
    if rough is None and metal is None:
        return None
    h = max(x.shape[0] for x in (rough, metal) if x is not None)
    w = max(x.shape[1] for x in (rough, metal) if x is not None)
    orm = np.empty((h, w, 3), np.uint8)
    orm[:, :, 0] = 255
    orm[:, :, 1] = 255 if rough is None else _resize_nn(_channel(rough, 0), h, w)
    orm[:, :, 2] = 0 if metal is None else _resize_nn(_channel(metal, 0), h, w)
    return orm


def _material_reflectivity(mat):
    """FBX ReflectionFactor (Assimp REFLECTIVITY): an exporter writes the glTF metallicFactor here, or None when absent."""
    try:
        v = float(mat.get("REFLECTIVITY"))
        return min(max(v, 0.0), 1.0) if v == v else None
    except Exception:
        return None


def _material_emissive_color(mat):
    """The material's emissive colour when it is not black, else None."""
    try:
        v = np.asarray(mat.get("COLOR_EMISSIVE"), dtype=np.float32).ravel()
        if v.size >= 3 and float(v[:3].max()) > 0.0:
            return tuple(float(x) for x in np.clip(v[:3], 0.0, 1.0))
    except Exception:
        pass
    return None


def _material_opacity(mat) -> float:
    """The material's overall opacity (Assimp OPACITY, 1 when absent or unreadable)."""
    try:
        v = float(mat.get("OPACITY"))
        return min(max(v, 0.0), 1.0) if v == v else 1.0
    except Exception:
        return 1.0


def _material_color(mat):
    if not hasattr(mat, "items"):
        return None
    for k, v in mat.items():
        ku = str(k).upper()
        if ("DIFFUSE" in ku or "BASE_COLOR" in ku) and "TEXTURE" not in ku:
            try:
                a = np.asarray(v, dtype=np.float32).ravel()
            except Exception:
                continue
            if a.size in (3, 4):
                return tuple(float(x) for x in np.clip(a[:3], 0, 1))
    return None


ASSIMP_AO_TYPES = (17, 10)                    # aiTextureType_AMBIENT_OCCLUSION, aiTextureType_LIGHTMAP
ASSIMP_NORMAL_TYPES = (6,)                    # aiTextureType_NORMALS (a real tangent-space normal map; HEIGHT is a bump map and is left alone)
ASSIMP_EMISSIVE_TYPES = (4, 14)               # aiTextureType_EMISSIVE, aiTextureType_EMISSION_COLOR


def _material_texture(mat, mdir: str, kinds=(1, 12)):
    """The file of a material's texture of the given Assimp texture types (default: colour map), or None."""
    tex = mat.get("TEXTURES") if hasattr(mat, "get") else None
    if not isinstance(tex, dict):
        return None
    for k in tuple(kinds) + tuple(str(x) for x in kinds):    # aiTextureType DIFFUSE / BASE_COLOR
        lst = tex.get(k)
        if not lst:
            continue
        name = lst[0] if isinstance(lst, (list, tuple)) else lst
        if isinstance(name, str) and not name.startswith("*"):
            for cand in (os.path.join(mdir, name),
                         os.path.join(mdir, os.path.basename(name.replace("\\", "/")))):
                if os.path.isfile(cand):
                    return cand
    return None


def _assimp_node_paths(scene) -> dict:
    """Scene mesh number -> the names of the nodes above (and including) the node that holds it; the file's own root is left
    out. A mesh used by several nodes keeps its first place. Empty when the importer gives no node tree."""
    out = {}
    try:
        stack = [(c, ()) for c in reversed(list(scene.root_node.children))]
        while stack:
            n, above = stack.pop()
            here = above + (str(n.name),)
            for mi in n.mesh_indices:
                out.setdefault(int(mi), here)
            stack += [(c, here) for c in reversed(list(n.children))]
    except Exception:
        return {}
    return out


def _assimp_py_meshes(path: str) -> list:
    import assimp_py  # type: ignore
    flags = assimp_py.Process_Triangulate | assimp_py.Process_JoinIdenticalVertices
    scene = assimp_py.import_file(path, flags)
    mats = list(getattr(scene, "materials", None) or [])
    mdir = os.path.dirname(path)
    out = []
    node_paths = _assimp_node_paths(scene)
    instances = scene_nodes.assimp_instances(scene)
    for mesh_no, m in enumerate(scene.meshes):
        v0 = np.asarray(m.vertices, dtype=np.float32).reshape(-1, 3)
        n = len(v0)
        faces0 = _faces_array(m.indices) if n else np.empty((0, 3), np.int64)
        if len(faces0):
            faces0 = faces0[(faces0 >= 0).all(1) & (faces0 < n).all(1)]
        if len(faces0) == 0:
            continue
        nr0 = None
        try:                                      # normals
            nr0 = np.asarray(m.normals, dtype=np.float32)
            nr0 = nr0.reshape(n, 3) if nr0.size == n * 3 else None
        except Exception:
            nr0 = None
        for where, rel in (instances.get(mesh_no) or [(node_paths.get(mesh_no), None)]):
            v, nr, faces = (v0, nr0, faces0) if rel is None else scene_nodes.place(v0, nr0, faces0, rel)
            pd = arrays_to_polydata(v, faces)
            if nr is not None:
                pd.GetPointData().SetNormals(numpy_support.numpy_to_vtk(np.ascontiguousarray(nr), deep=True))
            _assimp_mesh_info(out, pd, m, mesh_no, n, where, mats, mdir)
    if not out:
        raise LoadError("Assimp loaded the file but found no triangle meshes.")
    return out


def _assimp_mesh_info(out: list, pd, m, mesh_no: int, n: int, where, mats: list, mdir: str) -> None:
    """Colours, texture coordinates and the material of one placed mesh, added to `out`."""
    try:                                      # vertex colours (ignore all-white defaults)
        cols = getattr(m, "colors", None)
        if cols is not None and len(cols):
            c = np.asarray(cols, dtype=np.float32)
            c = c[0] if c.ndim == 3 else c
            if c.ndim == 2 and c.shape[0] == n and c.shape[1] in (3, 4) \
                    and not (c[:, :3].min() > 0.99):
                arr = numpy_support.numpy_to_vtk(np.ascontiguousarray(
                    (np.clip(c, 0, 1) * 255).astype(np.uint8)), deep=True)
                arr.SetName("Colors")
                pd.GetPointData().SetScalars(arr)
    except Exception:
        pass
    has_uv = False
    try:                                      # texture coordinates
        tc = getattr(m, "texcoords", None)
        if tc is not None and len(tc):
            t = np.asarray(tc[0], dtype=np.float32)
            if t.ndim == 1 and n and t.size % n == 0 and t.size >= 2 * n:
                t = t.reshape(n, -1)              # a flat list of u, v[, w] per vertex
            if t.ndim == 2 and t.shape[0] == n and t.shape[1] >= 2:
                uv = numpy_support.numpy_to_vtk(np.ascontiguousarray(t[:, :2]), deep=True)
                uv.SetName("TCoords")
                pd.GetPointData().SetTCoords(uv)
                has_uv = True
    except Exception:
        pass
    try:
        pd = finalize(pd)
    except LoadError:
        return
    mi = getattr(m, "material_index", -1)
    mat = mats[mi] if isinstance(mi, int) and 0 <= mi < len(mats) else None
    out.append({"pd": pd, "path": where,
                "color": _material_color(mat) if mat is not None else None,
                "opacity": _material_opacity(mat) if mat is not None else 1.0,
                "shininess": (mat.get("SHININESS") if mat is not None and hasattr(mat, "get") else None),
                "pbr_src": pbr_map_sources(mat, mdir) if mat is not None else None,
                "reflectivity": _material_reflectivity(mat) if mat is not None else None,
                "texture": _material_texture(mat, mdir) if (mat is not None and has_uv) else None,
                "emissive_color": _material_emissive_color(mat) if mat is not None else None,
                "ao": (_material_texture(mat, mdir, ASSIMP_AO_TYPES) if (mat is not None and has_uv) else None),
                "emissive": (_material_texture(mat, mdir, ASSIMP_EMISSIVE_TYPES)
                             if (mat is not None and has_uv) else None),
                "normal_map": (_material_texture(mat, mdir, ASSIMP_NORMAL_TYPES) if (mat is not None and has_uv) else None),
                "mat": mi if mat is not None else -1,
                "name": str(getattr(m, "name", "") or "")})


def _make_texture(p: str):
    r = vtkImageReader2Factory.CreateImageReader2(p)
    if r is None:
        return None
    r.SetFileName(p)
    r.Update()
    t = vtkTexture()
    t.SetInputConnection(r.GetOutputPort())
    t.InterpolateOn()
    t.MipmapOn()
    return t


def set_prop_texture(prop, name: str, tex):
    """Put a texture back on a material under its glTF name. VTK only accepts a colour map ('albedoTex', 'emissiveTex')
    that is flagged sRGB at that moment, while the viewer keeps those maps flagged as plain colour; so the flag is
    switched on for the call and put back as it was (without this a map taken off and put back is silently dropped)."""
    flag = None
    if name in ("albedoTex", "emissiveTex"):          # data maps (normal, material, occlusion) must stay linear
        try:
            flag = bool(tex.GetUseSRGBColorSpace())
            tex.UseSRGBColorSpaceOn()
        except Exception:
            pass
    try:
        prop.SetTexture(name, tex)
    finally:
        try:
            if flag is not None and not flag:
                tex.UseSRGBColorSpaceOff()
        except Exception:
            pass


def attach_emissive_map(a, tex) -> bool:
    """Give an actor an emissive map under the name a glTF import uses ('emissiveTex'), so the glow, the Emissive view and
    the Textures panel treat every format alike. VTK only accepts an emissive map flagged sRGB when it is set, and the
    viewer reads it as plain colour (like _phongify does for glTF), so the flag is switched off straight after."""
    try:
        p = a.GetProperty()
        tex.UseSRGBColorSpaceOn()
        p.SetTexture("emissiveTex", tex)
        tex.UseSRGBColorSpaceOff()
        try:
            p.SetEmissiveFactor(1.0, 1.0, 1.0)
        except Exception:
            pass
        return p.GetTexture("emissiveTex") is not None
    except Exception:
        return False


def _assimp_transparency(a, info, shared_alpha):
    """Record the material's opacity and texture alpha so 'Respect transparency' (T) works as it does for glTF: the part
    starts solid and shows its real transparency when asked."""
    try:
        a.GetProperty().SetOpacity(float(info.get("opacity", 1.0)))
        _prepare_transparency(a, _mapper_data(a.GetMapper()), shared_alpha)
    except Exception:
        pass


def _assimp_pbr(a, info, cache):
    """Give an FBX part the roughness and metallic values a glTF part has: from its maps (separate files, or the packed
    map beside them) or, with none, from its shininess, so a plain floor is rough and does not mirror the sky."""
    try:
        src = info.get("pbr_src") or {}
        orm = _orm_from_sources(src, cache) if any(src.values()) else None
        refl = info.get("reflectivity")
        if orm is not None and refl is not None and refl < 1.0 and (src.get("metal") or src.get("mr")):
            orm = orm.copy()                       # glTF: metallicFactor multiplies the map's metallic channel
            orm[:, :, 2] = np.rint(orm[:, :, 2].astype(np.float32) * refl).astype(np.uint8)
        if orm is not None:
            key = ("orm", src.get("mr") or (src.get("rough"), src.get("metal")), refl)
            if key not in cache:
                cache[key] = _rows_to_texture(orm)
            a.GetProperty().SetTexture("materialTex", cache[key])
            samp = orm.reshape(-1, 3)[::max(1, orm.shape[0] * orm.shape[1] // 65536)].astype(np.float32) / 255.0
            a._pbr = (float(samp[:, 2].mean()), float(samp[:, 1].mean()))
            a._pbr_map = (1.0, 1.0)                # the factors are already inside the map
        else:
            a._pbr = (0.0, roughness_from_shininess(info.get("shininess")))
    except Exception:
        pass


def _assimp_actors(path: str) -> list:
    cache, actors, shared_alpha = {}, [], {}
    tint = asset_ext(path) == ".fbx"             # an FBX diffuse colour multiplies its colour map (a dark glass over a white mask)
    for info in _assimp_py_meshes(path):
        a = make_actor(info["pd"])
        pr = a.GetProperty()
        pr.SetAmbient(max(pr.GetAmbient(), 0.15))       # as a glTF part gets (_phongify): without it the shaded side of an FBX is darker than the same model as a GLB
        if info.get("mat", -1) >= 0:
            a._mat = ("assimp", info["mat"])
        a._name = info.get("name", "")
        a._path = info.get("path")
        m = a.GetMapper()
        if tint and info.get("ao"):
            key = ("ao", info["ao"])
            if key not in cache:
                cache[key] = _ao_rows_from(info["ao"])
            if cache[key] is not None:
                attach_ao_map(a, cache[key], 1.0)
        if tint:
            _assimp_pbr(a, info, cache)
            if info.get("emissive_color") and not info.get("emissive"):
                a._emis_flat = info["emissive_color"]        # FBX EmissiveColor with no map
        npth = info.get("normal_map")
        if npth and info.get("texture"):          # the normal map, as a glTF part carries it: the surface detail and the smooth shading
            try:
                key = (npth, "normal")
                if key not in cache:
                    cache[key] = _make_texture(npth)
                if cache[key] is not None:
                    a.GetProperty().SetTexture("normalTex", cache[key])
                    ensure_tangents(a)
            except Exception:
                pass
        ep = info.get("emissive")
        if ep:                                    # the glow map (FBX 'EmissiveColor', Collada/3DS 'emission' maps)
            try:
                key = (ep, "emissive")
                if key not in cache:
                    cache[key] = _make_texture(ep)
                if cache[key] is not None:
                    attach_emissive_map(a, cache[key])
            except Exception:
                pass
        tp = info["texture"]
        if tp:
            if tp not in cache:
                try:
                    cache[tp] = _make_texture(tp)
                except Exception:
                    cache[tp] = None
            if cache[tp] is not None:
                a.SetTexture(cache[tp])
                m.ScalarVisibilityOff()
                a.GetProperty().SetColor(*(info["color"] if (tint and info["color"]) else (1, 1, 1)))
                _assimp_transparency(a, info, shared_alpha)
                actors.append(a)
                continue
        if not m.GetScalarVisibility() and info["color"]:
            a.GetProperty().SetColor(*info["color"])
        _assimp_transparency(a, info, shared_alpha)
        actors.append(a)
    return actors


def _load_assimp(path: str) -> vtkPolyData:
    errors = []
    # 1) in-process via assimp-py
    try:
        parts = vtkAppendPolyData()
        for info in _assimp_py_meshes(path):
            parts.AddInputData(info["pd"])
        parts.Update()
        return parts.GetOutput()
    except ImportError:
        errors.append("assimp-py not installed (pip install assimp-py)")
    except Exception as e:
        tb = traceback.extract_tb(e.__traceback__)[-1]
        errors.append(f"assimp-py: {type(e).__name__}: {e} (main.py line {tb.lineno})")
    # 2) assimp CLI -> OBJ
    exe = shutil.which("assimp")
    if exe:
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "out.obj")
            res = _run([exe, "export", path, out])
            if os.path.exists(out):
                return _simple_reader(vtkOBJReader(), out)
            errors.append(f"assimp CLI: {res.stderr.strip() or 'export failed'}")
    raise LoadError(f"Could not read {asset_ext(path).upper()} via Assimp.\n\n"
                    + "\n".join(errors))


def _find_blender() -> str | None:
    env = os.environ.get("BLENDER_PATH")
    if env and os.path.exists(env):
        return env
    exe = shutil.which("blender")
    if exe:
        return exe
    for p in (r"C:\Program Files\Blender Foundation",):
        if os.path.isdir(p):
            for d in sorted(os.listdir(p), reverse=True):
                c = os.path.join(p, d, "blender.exe")
                if os.path.exists(c):
                    return c
    mac = "/Applications/Blender.app/Contents/MacOS/Blender"
    return mac if os.path.exists(mac) else None


def _load_blend(path: str) -> vtkPolyData:
    exe = _find_blender()
    if not exe:
        try:
            return _load_assimp(path)             # Assimp's legacy .blend reader (older files only)
        except LoadError as e:
            raise LoadError(".blend files are converted through Blender's CLI.\n"
                            "Install Blender and add it to PATH, or set BLENDER_PATH.\n\n"
                            "Assimp's built-in fallback also failed:\n" + str(e))
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "out.glb")
        expr = f"import bpy; bpy.ops.export_scene.gltf(filepath=r'{out}', export_format='GLB')"
        res = _run([exe, "-b", path, "--python-expr", expr])
        if not os.path.exists(out):
            raise LoadError("Blender failed to convert the file.\n\n"
                            + (res.stderr or res.stdout)[-600:])
        return _load_gltf(out)


def load_any(path: str) -> vtkPolyData:
    ext = asset_ext(path)
    if ext == ".stl":
        pd = _simple_reader(vtkSTLReader(), path)
    elif ext == ".ply":
        pd = _simple_reader(vtkPLYReader(), path)
    elif ext == ".obj":
        pd = _simple_reader(vtkOBJReader(), path)
        _obj_vertex_colors(path, pd)
    elif ext in (".gltf", ".glb"):
        pd = _load_gltf(path)
    elif ext in CAD:
        pd = _load_step(path)
    elif ext in VRML:
        pd = _load_vrml_mesh(path)
    elif ext in USD:
        pd = _load_usd_mesh(path)
    elif ext in ASSIMP:
        pd = _load_assimp(path)
    elif ext in BLENDER:
        pd = _load_blend(path)
    elif ext in UNSUPPORTED_PROPRIETARY:
        raise LoadError(f"{UNSUPPORTED_PROPRIETARY[ext]} ({ext}) is a closed, proprietary "
                        "format with no licensed open reader.\n\n"
                        "Export it from the source application as glTF/GLB, FBX or OBJ "
                        "and open that instead.")
    elif ext in NO_MESH:
        raise LoadError(f"{NO_MESH[ext]} ({ext}) files contain skeleton animation only, "
                        "so there is no surface to display.")
    else:
        raise LoadError(f"Unsupported file type: {ext or '(none)'}")
    return finalize(pd)


# ---------------------------------------------------------------------------
# Scene loading: textured actors via importers, plain mesh as fallback
# ---------------------------------------------------------------------------
def _color_array(ds):
    """Find per-vertex or per-face colours: uchar RGB(A), or any 3/4-comp array named like a colour."""
    for data, mode in ((ds.GetPointData(), "point"), (ds.GetCellData(), "cell")):
        cands = [data.GetScalars()] + [data.GetArray(i) for i in range(data.GetNumberOfArrays())]
        for a in cands:
            if a is None or a.GetNumberOfComponents() not in (3, 4):
                continue
            name = (a.GetName() or "").lower()
            if a.GetDataType() == VTK_UNSIGNED_CHAR or any(k in name for k in ("color", "colour", "rgb")):
                if not a.GetName():
                    a.SetName("Colors")
                return a, mode
    return None, None


def colours_all_black(values) -> bool:
    """True when per-vertex colours are all black in red, green and blue (whatever the alpha): a stray colour set, such as the
    one Blender writes for an unpainted colour attribute. glTF would multiply it into the colour map and turn the part black."""
    try:
        v = np.asarray(values)
        return v.size > 0 and v.ndim == 2 and v.shape[1] >= 3 and int(v[:, :3].max()) == 0
    except Exception:
        return False


def _drop_black_colours(mapper, ds) -> bool:
    """Remove an all-black vertex colour set from a textured part (and stop the mapper using it). Returns True when removed."""
    try:
        arr, mode = _color_array(ds)
        if arr is None or not colours_all_black(numpy_support.vtk_to_numpy(arr)):
            return False
        data = ds.GetPointData() if mode == "point" else ds.GetCellData()
        data.RemoveArray(arr.GetName())
        mapper.ScalarVisibilityOff()
        return True
    except Exception:
        return False


def _apply_color_mode(mapper, ds) -> bool:
    arr, mode = _color_array(ds)
    if arr is None:
        return False
    if mode == "point":
        ds.GetPointData().SetActiveScalars(arr.GetName())
        mapper.SetScalarModeToUsePointData()
    else:
        ds.GetCellData().SetActiveScalars(arr.GetName())
        mapper.SetScalarModeToUseCellData()
    mapper.SetColorModeToDirectScalars()
    mapper.ScalarVisibilityOn()
    return True


def _obj_vertex_colors(path: str, pd: vtkPolyData):
    """vtkOBJReader ignores the common 'v x y z r g b' extension; read it ourselves."""
    try:
        with open(path, "rb") as f:
            rows = [ln[2:].split()[:6] for ln in f if ln.startswith(b"v ")]
        if not rows or len(rows) != pd.GetNumberOfPoints() or len(rows[0]) < 6:
            return
        c = np.array(rows, dtype=np.float32)[:, 3:6]
        if c.max() <= 1.0:
            c *= 255.0
        arr = numpy_support.numpy_to_vtk(np.ascontiguousarray(np.clip(c, 0, 255).astype(np.uint8)), deep=True)
        arr.SetName("Colors")
        pd.GetPointData().SetScalars(arr)
    except Exception:
        pass


def mark_unlit(a: vtkActor, ds) -> bool:
    """A part made only of lines or points (a VRML line set, a point cloud) has no surface normals, so the lighting and view
    shaders cannot be built for it (the graphics driver rejects them, and some drivers crash). Draw it flat in its own
    colour instead and flag it, so nothing installs a shader on it."""
    try:
        if ds is not None and ds.GetNumberOfPolys() == 0 and ds.GetNumberOfStrips() == 0 \
                and (ds.GetNumberOfLines() > 0 or ds.GetNumberOfVerts() > 0):
            a._unlit = True
            a.GetProperty().LightingOff()
            a.GetProperty().SetLineWidth(1.5)
            return True
    except Exception:
        pass
    return False


def make_actor(pd: vtkPolyData) -> vtkActor:
    m = vtkPolyDataMapper()
    m.SetInputData(pd)
    if not _apply_color_mode(m, pd):
        m.ScalarVisibilityOff()
    a = vtkActor()
    a.SetMapper(m)
    a._faces = _face_count(pd)
    a._verts = getattr(pd, "_orig_points", None) or pd.GetNumberOfPoints()
    p = a.GetProperty()
    p.SetColor(0.78, 0.82, 0.88)
    p.SetSpecular(0.25)
    p.SetSpecularPower(30)
    return a


def _mapper_data(m):
    """The dataset feeding a mapper. Tries GetInput() first, then GetInputAsDataSet()."""
    for name in ("GetInput", "GetInputAsDataSet"):
        fn = getattr(m, name, None)
        if fn is None:
            continue
        try:
            ds = fn()
        except Exception:
            continue
        if ds is not None:
            return ds
    return None


def _face_count(ds) -> int:
    """Polygon count (triangle strips included); other dataset types fall back to cell count."""
    if ds is None:
        return 0
    if hasattr(ds, "GetNumberOfPolys"):
        return ds.GetNumberOfPolys() + ds.GetNumberOfStrips()
    return ds.GetNumberOfCells()


def _cells(a: vtkActor) -> int:
    n = getattr(a, "_faces", None)                # recorded when the actor was built
    if n:
        return n
    try:
        return _face_count(_mapper_data(a.GetMapper()))
    except Exception:
        return 0


def pbr_factors(p):
    """(metallic, roughness) for a glTF material, as numbers the viewer's own PBR look can use.
    The factors are multiplied by the average of the metallic-roughness map (green = roughness, blue = metallic),
    because the viewer does not sample that map per pixel. None if the property has no such values."""
    try:
        metal, rough = float(p.GetMetallic()), float(p.GetRoughness())
    except Exception:
        return None
    tex = p.GetTexture("materialTex")
    if tex is not None:
        try:
            img = tex.GetInput()
            arr = numpy_support.vtk_to_numpy(img.GetPointData().GetScalars())
            if arr.ndim != 2 or arr.shape[1] < 3 or arr.dtype != np.uint8 or len(arr) == 0:
                raise ValueError("unsupported map")
            sample = arr[::max(1, len(arr) // 65536), :3].astype(np.float32) / 255.0
            rough *= float(sample[:, 1].mean())
            metal *= float(sample[:, 2].mean())
        except Exception:
            metal, rough = 0.0, 0.6                  # a map we cannot read: a plain, fairly matte look
    return (min(max(metal, 0.0), 1.0), min(max(rough, 0.0), 1.0))


def has_base_texture(a) -> bool:
    """True if VTK multiplies this actor's colour by a texture it names actortexture: the actor has a texture and the mesh has texture
    coordinates (the same rule takes_reflection_map's comment describes)."""
    try:
        if a.GetTexture() is None:
            return False
        pd = _mapper_data(a.GetMapper())
        return pd is not None and pd.GetPointData().GetTCoords() is not None
    except Exception:
        return False


def takes_reflection_map(a) -> bool:
    """True if the viewer may attach its panorama reflection map to this actor as a named texture.
    VTK multiplies the colour by an actor's first texture when the mesh has texture coordinates; with no colour texture
    of its own that would be the reflection map, painting the panorama across the surface by UV (a plain OBJ or a glTF
    material with only a colour factor). Such actors keep the soft sky reflection instead."""
    try:
        if a.GetTexture() is not None:
            return True
        pd = _mapper_data(a.GetMapper())
        return pd is None or pd.GetPointData().GetTCoords() is None
    except Exception:
        return False


def _phongify(a: vtkActor):
    """PBR needs image-based lighting to look right; use Phong but keep the albedo texture.
    The metallic and roughness values are kept on the actor (a._pbr) for the viewer's PBR option."""
    p = a.GetProperty()
    if p.GetInterpolation() == 3:                 # VTK_PBR
        a._double_sided = not getattr(p, "GetBackfaceCulling", lambda: 1)()      # glTF 'doubleSided' (VTK's importer turns culling off for it): the path tracer lights the back too
        a._pbr = pbr_factors(p)
        if p.GetTexture("materialTex") is not None:           # the viewer can read this map per pixel
            try:
                a._pbr_map = (float(p.GetMetallic()), float(p.GetRoughness()))
            except Exception:
                pass
        etex = p.GetTexture("emissiveTex")
        if etex is not None:
            try:                                      # read as plain colour, like the albedo below (the viewer adds it as it is)
                etex.UseSRGBColorSpaceOff()
            except Exception:
                pass
        tex = p.GetTexture("albedoTex")
        if tex is not None:
            try:                                      # glTF colour maps are flagged sRGB for VTK's own PBR, which converts
                tex.UseSRGBColorSpaceOff()            # back for the screen; plain Phong does not, so the image came out dark
            except Exception:
                pass
            a.SetTexture(tex)
        p.SetInterpolationToPhong()
        p.SetSpecular(0.2)
    p.SetAmbient(max(p.GetAmbient(), 0.15))


def tame_obj_lighting(a: vtkActor):
    """Give an OBJ part the same lighting strengths a glTF part gets. vtkOBJImporter leaves ambient and specular at full
    strength and takes the shininess from the .mtl 'Ns', which is often 0: a specular power of 0 means the highlight
    never falls off, so a constant grey veil (Ks x strength) lay over everything the light touched and the model looked
    washed out beside the same model as a GLB. The .mtl's own colours (Ka, Kd, Ks) are kept; a real shininess is kept."""
    p = a.GetProperty()
    p.SetAmbient(0.15)
    p.SetSpecular(0.2)
    if p.GetSpecularPower() < 1.0:
        p.SetSpecularPower(1.0)


CUTOUT_THRESHOLD = 0.5                       # glTF's default alpha cut-off for 'MASK' materials
ALPHA_SIGNIFICANT = 0.01                # share of texels below alpha 250 before a texture counts as transparent
CUTOUT_SLOT = "//VTK::Picking::Impl"      # after VTK has multiplied in the texture, so fragOutput0.a is the texture's alpha
UNTINT_SLOT = "//VTK::DepthPeeling::Impl"    # also after the texture, but before VTK scales the colour of a see-through part by its alpha


def detect_cutout(alpha) -> bool:
    """True when a texture's alpha channel is a cut-out mask (leaves, fences, decals): almost every texel fully opaque
    or fully clear, with a real share of clear ones. Such a texture should be drawn with a hard edge (clear texels
    discarded), not blended: blending sorts badly where the leaves overlap and lets the dark colour behind the clear
    texels show at the edges."""
    a = np.asarray(alpha)
    if a.size == 0:
        return False
    binary = float(np.mean((a <= 16) | (a >= 239)))
    clear = float(np.mean(a < 128))
    return binary >= 0.85 and 0.01 <= clear <= 0.95


def emissive_expr(a):
    """GLSL for one actor's emissive colour (its emissive map times the emissive factor), or None when it has none.
    glTF's factor is zero unless the material sets it, so a map with factor 0 does not glow. Only a map is used: a flat
    emissive colour without a map cannot be told apart from VTK's default of white, so a flat colour counts only when the
    loader found it in the file and recorded it on the actor as `_emis_flat` (glTF emissiveFactor, FBX EmissiveColor)."""
    try:
        p = a.GetProperty()
        flat = getattr(a, "_emis_flat", None)
        if p.GetTexture("emissiveTex") is None:
            if flat and max(flat) > 0.0:                   # a plain emissive colour: the whole part glows in it
                return f"vec3({flat[0]:.4f}, {flat[1]:.4f}, {flat[2]:.4f})"
            return None
        pd = _mapper_data(a.GetMapper())
        if pd is None or pd.GetPointData().GetTCoords() is None:
            return None
        try:
            f = [float(v) for v in p.GetEmissiveFactor()]
        except Exception:
            f = [1.0, 1.0, 1.0]
        if max(f) <= 0.0:
            return None
        return f"(texture(emissiveTex, tcoordVCVSOutput).rgb * vec3({f[0]:.4f}, {f[1]:.4f}, {f[2]:.4f}))"
    except Exception:
        return None


GLASS_EDGE_CODE = """  {
    fragOutput0.a *= %(op).4f;
    vec3 geN = normalize(normalVCVSOutput);
    vec3 geV = (cameraParallel == 1) ? vec3(0.0, 0.0, 1.0) : normalize(-vertexVCVSOutput.xyz);
    float geF = pow(1.0 - clamp(abs(dot(geN, geV)), 0.0, 1.0), 4.0);
    geF *= smoothstep(0.03, 0.30, dot(fragOutput0.rgb, vec3(0.299, 0.587, 0.114)));
    fragOutput0.a = max(fragOutput0.a, geF * 0.6);
    fragOutput0.rgb = mix(fragOutput0.rgb, vec3(0.85, 0.93, 1.0), geF * 0.45);
  }
"""
# The part's own opacity moves into the shader (the actor itself is then drawn at opacity 1): an actor at opacity 0 is
# not drawn at all, and a very low one renders as white, so neither could show an edge.
# Three guards keep the rim to clear glass seen at a grazing angle. (1) It uses |N.V|, so a face whose normal points
# away from the viewer (a double-sided card, the far inside faces of a glass box) is judged by how edge-on it is, never as
# if it were always edge-on: before, such faces came out as an opaque pale sheet. (2) It fades out as the glass colour
# gets dark, so soot-black glass stays black at its edges instead of turning milky. (3) The part is left out when it
# glows (see _glass_sync): a flame card does not need a rim to be seen.


def cutout_attach(a) -> None:
    """Set the actor's tests and additions that come after VTK has applied its texture, from its flags: `_cutout` (drop
    clear texels, see detect_cutout), `_emis_k` (add the emissive map times this strength: the glow of lamps, screens, eyes)
    and `_emis_only` (show only the emissive map). They share one shader slot, so they are composed together. The code
    reads the finished fragment, needs no texture name of its own, keeps VTK's own code for the slot and leaves every other
    shader replacement alone, so it works with the lighting, MatCap and view shaders alike."""
    try:
        sp = a.GetShaderProperty()
        # A MatCap on: drop the colour map's tint, keep its alpha. Not in the shared slot below: there it put back the full colour of
        # see-through parts, which the blending of the layers then added up to near white.
        if getattr(a, "_mc_untint", False):
            sp.AddFragmentShaderReplacement(UNTINT_SLOT, True, "  if (gkMcOn) fragOutput0.rgb = gkMc;\n" + UNTINT_SLOT + "\n", False)
        else:
            sp.ClearFragmentShaderReplacement(UNTINT_SLOT, True)
        parts = []
        if getattr(a, "_glass", False):                # a faint Fresnel rim on see-through surfaces, so glass can be seen
            parts.append(GLASS_EDGE_CODE % {"op": float(getattr(a, "_glass_op", 1.0))})
        if getattr(a, "_cutout", False):
            parts.append(f"  if (fragOutput0.a < {CUTOUT_THRESHOLD:.3f}) discard;\n")
        k = float(getattr(a, "_emis_k", 0.0) or 0.0)
        only = bool(getattr(a, "_emis_only", False))
        if k > 0.0 or only:
            expr = emissive_expr(a)
            if only:
                parts.append(f"  fragOutput0.rgb = clamp({expr or 'vec3(0.0)'}, 0.0, 1.0);\n")
            elif expr:
                parts.append(f"  fragOutput0.rgb = clamp(fragOutput0.rgb + {expr} * {k:.4f}, 0.0, 1.0);\n")
        if parts:
            sp.AddFragmentShaderReplacement(CUTOUT_SLOT, True, "".join(parts) + CUTOUT_SLOT + "\n", False)
        else:
            sp.ClearFragmentShaderReplacement(CUTOUT_SLOT, True)
    except Exception:
        pass


class _Transp:
    """An imported actor's original transparency, so 'solid' can be switched off again.

    Imported glTF/OBJ materials often arrive translucent (alpha in the texture or vertex
    colours, or an unneeded BLEND mode), which shows the mesh see-through. We start every
    model solid and keep what is needed to restore the real material on demand."""

    def __init__(self, a: vtkActor, ds, shared=None, opaque_material: bool = False):
        self._shared = shared if shared is not None else {}      # original alpha per texture, for parts that share one
        self.opacity = a.GetProperty().GetOpacity()
        self.force_opaque = bool(a.GetForceOpaque())
        self.force_translucent = bool(a.GetForceTranslucent())
        try:
            was_translucent = bool(a.HasTranslucentPolygonalGeometry())
        except Exception:
            was_translucent = False
        self.layers = []                        # (vtk array, owners, numpy view, original alpha)
        self.cutout = False                     # the base texture's alpha is a cut-out mask
        tex = a.GetTexture()
        if tex is not None:
            img = tex.GetInput()
            if img is not None:
                self._add(img.GetPointData().GetScalars(), (tex, img))
                if self.layers:
                    self.cutout = detect_cutout(self.layers[0][3])
        arr, _mode = _color_array(ds)
        self._add(arr, (ds,))
        # A texture whose alpha dips below 255 in a handful of texels (compression noise, a stray brush mark) is not
        # transparent: blending the whole mesh for it makes solid wood and metal look see-through (Lantern.glb).
        # The alpha only counts when a real share of texels is affected; otherwise it is ignored, as glTF's OPAQUE mode does.
        self.stray_alpha = bool(self.layers) and not any(
            o.size and float(np.mean(o < 250)) >= ALPHA_SIGNIFICANT for _a, _w, _v, o in self.layers)
        if self.stray_alpha and self.opacity >= 0.99:
            was_translucent = False                   # a 'blend' material whose alpha is all 1 needs no blending, and blending
            self.force_translucent = False            # it only drops depth writes (the parts show through each other)
        self.has_effect = (self.opacity < 0.99 or self.force_translucent or was_translucent
                           or any(o.size and float(np.mean(o < 250)) >= ALPHA_SIGNIFICANT
                                  for _a, _w, _v, o in self.layers))
        # A glTF material in OPAQUE mode (the default) ignores the alpha of its texture, whatever the picture holds: Blender
        # and others often leave a stray alpha channel in a baked colour map (Shortland.glb loaded see-through). A cut-out
        # texture or a part with a real opacity below 1 keeps what it has.
        self.opaque_material = bool(opaque_material and self.layers and not self.cutout and self.opacity >= 0.99)
        if self.opaque_material:
            self.stray_alpha, self.has_effect = True, False
            self.force_translucent = False

    def _add(self, arr, owners):
        try:
            if arr is None or arr.GetNumberOfComponents() not in (2, 4):
                return
            view = numpy_support.vtk_to_numpy(arr)
            if view.dtype == np.uint8:
                key = (view.__array_interface__["data"][0], view.shape)
                orig = self._shared.get(key)
                if orig is None:                # the first part to use a texture records its alpha, before that part
                    orig = self._shared[key] = view[:, -1].copy()    # makes it solid; the others reuse the true values
                self.layers.append((arr, owners, view, orig))
        except Exception:
            pass

    def apply(self, a: vtkActor, solid: bool):
        prop = a.GetProperty()
        a._cutout = bool(self.cutout and not solid)         # drawn with hard edges (see cutout_attach), not blended
        if solid:
            prop.SetOpacity(1.0)
            a.SetForceTranslucent(False)
            a.SetForceOpaque(True)
        elif getattr(self, "stray_alpha", False) and not self.has_effect:
            prop.SetOpacity(self.opacity)
            a.SetForceTranslucent(False)
            a.SetForceOpaque(True)                           # opaque: the stray alpha is ignored
        elif self.cutout:
            prop.SetOpacity(self.opacity)
            a.SetForceTranslucent(False)
            a.SetForceOpaque(True)                           # opaque pass: it writes depth, so overlapping leaves sort right
        else:
            prop.SetOpacity(self.opacity)
            a.SetForceTranslucent(self.force_translucent)
            a.SetForceOpaque(self.force_opaque)
        for arr, owners, view, orig in self.layers:
            view[:, -1] = 255 if (solid or (getattr(self, "stray_alpha", False) and not self.has_effect)) else orig
            arr.Modified()
            for o in owners:
                o.Modified()
        m = a.GetMapper()
        if m is not None:
            m.Modified()


def _prepare_transparency(a: vtkActor, ds, shared=None, opaque_material: bool = False):
    """Remember the original material, then make the actor solid (the default). `shared` is one dict for all the parts of
    a model: parts that use the same texture (leaves and wings share an atlas) would otherwise find its alpha already
    made solid by the part before them, and lose their transparency."""
    try:
        info = _Transp(a, ds, shared, opaque_material)
        a._tr = info
        info.apply(a, solid=True)
    except Exception:                           # last resort: plain opaque, not reversible
        a.GetProperty().SetOpacity(1.0)
        try:
            a.ForceOpaqueOn()
        except Exception:
            pass


UV_VDOWN_FIELD = "gleek_uv_v_down"


def mark_uv_v_down(ds):
    """glTF texture coordinates start at the top-left of the image (V grows downwards); OBJ, the UV view and
    Blender start at the bottom-left. VTK's glTF importer keeps the glTF values, so the mesh is tagged and
    everything that shows or writes UVs converts with v -> 1 - v."""
    arr = numpy_support.numpy_to_vtk(np.array([1], dtype=np.int32), deep=True)
    arr.SetName(UV_VDOWN_FIELD)
    ds.GetFieldData().AddArray(arr)


def uv_v_down(ds) -> bool:
    try:
        return ds is not None and ds.GetFieldData().GetArray(UV_VDOWN_FIELD) is not None
    except Exception:
        return False


# ---------------------------------------------------------------------------
# OBJ / MTL material maps
# ---------------------------------------------------------------------------
# VTK's OBJ importer only reads the colour map (map_Kd). The rest of the .mtl is read here and the maps are attached
# to the actors under the same names a glTF import uses (materialTex, normalTex, emissiveTex), so the Textures
# panel, the audit, the per-pixel metallic-roughness look and re-export all see them.
_MTL_OPT_ARGS = {"-blendu": 1, "-blendv": 1, "-cc": 1, "-clamp": 1, "-mm": 2, "-o": 3, "-s": 3, "-t": 3,
                 "-texres": 1, "-imfchan": 1, "-type": 1, "-bm": 1}
_MTL_MAPS = {"map_kd": "base", "map_pr": "roughness", "map_pm": "metallic", "map_ke": "emissive",
             "map_bump": "normal", "bump": "normal", "norm": "normal", "map_ka": "occlusion", "map_ao": "occlusion"}


def _mtl_file_name(rest: str) -> str:
    """The file name from the text after a map_ keyword: skips options such as '-bm 1.0'; names may hold spaces."""
    toks, i = rest.split(), 0
    while i < len(toks) and toks[i].startswith("-"):
        i += 1 + _MTL_OPT_ARGS.get(toks[i].lower(), 0)
    return " ".join(toks[i:]).strip().strip('"')


def parse_mtl(path: str) -> dict:
    """material name -> {"kd": (r,g,b) or None, "pr", "pm": float or None, "maps": {role: absolute file path}}."""
    mats, cur = {}, None
    base = os.path.dirname(path)
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return mats
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        key, _, rest = ln.partition(" ")
        k = key.lower()
        if k == "newmtl":
            cur = mats.setdefault(rest.strip(), {"kd": None, "pr": None, "pm": None, "maps": {}})
        elif cur is None:
            continue
        elif k in ("kd", "pr", "pm"):
            try:
                v = [float(x) for x in rest.split()]
            except ValueError:
                continue
            if k == "kd" and len(v) >= 3:
                cur["kd"] = tuple(v[:3])
            elif k != "kd" and v:
                cur[k] = v[0]
        elif k in _MTL_MAPS:
            name = _mtl_file_name(rest)
            if not name:
                continue
            for cand in (os.path.join(base, name.replace("\\", "/")),
                         os.path.join(base, os.path.basename(name.replace("\\", "/")))):
                if os.path.isfile(cand):
                    cur["maps"].setdefault(_MTL_MAPS[k], cand)
                    break
    return mats


def obj_material_sequence(path: str) -> list:
    """Material names in the order the OBJ file switches to them (one entry per 'usemtl' line)."""
    seq = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if ln.startswith("usemtl"):
                    seq.append(ln[6:].strip())
    except OSError:
        pass
    return seq


def _read_image_rows(path: str):
    """Image file -> uint8 array (H, W, C) in VTK row order (row 0 = bottom), or None."""
    try:
        r = vtkImageReader2Factory.CreateImageReader2(path)
        if r is None:
            return None
        r.SetFileName(path)
        r.Update()
        img = r.GetOutput()
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        if sc is None or w == 0 or h == 0:
            return None
        arr = numpy_support.vtk_to_numpy(sc).reshape(h, w, sc.GetNumberOfComponents())
        if arr.dtype == np.uint16:
            arr = (arr >> 8).astype(np.uint8)
        return np.ascontiguousarray(arr.astype(np.uint8, copy=False))
    except Exception:
        return None


def _rows_to_texture(arr, srgb: bool = False):
    h, w, c = arr.shape
    img = vtkImageData()
    img.SetDimensions(w, h, 1)
    img.GetPointData().SetScalars(numpy_support.numpy_to_vtk(np.ascontiguousarray(arr).reshape(-1, c), deep=True))
    t = vtkTexture()
    t.SetInputData(img)
    t.InterpolateOn()
    t.MipmapOn()
    t.SetColorModeToDirectScalars()
    try:
        t.UseSRGBColorSpaceOff()
    except Exception:
        pass
    return t


def _resize_nn(arr, h: int, w: int):
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    yi = (np.arange(h) * arr.shape[0] // h).clip(0, arr.shape[0] - 1)
    xi = (np.arange(w) * arr.shape[1] // w).clip(0, arr.shape[1] - 1)
    return arr[yi][:, xi]


def _channel(arr, ch: int):
    return arr[:, :, min(ch, arr.shape[2] - 1)]


def fan_triangles(offsets, conn):
    """Triangles (K, 3) of point ids from polygon cells given as VTK offsets and connectivity: each polygon with three or
    more points is fanned from its first point; points, lines and degenerate cells are left out."""
    offsets = np.asarray(offsets, np.int64)
    conn = np.asarray(conn, np.int64)
    sizes = np.diff(offsets)
    ok = sizes >= 3
    if not ok.any():
        return np.zeros((0, 3), np.int64)
    cid = np.repeat(np.nonzero(ok)[0], sizes[ok] - 2)
    first = np.cumsum(np.concatenate([[0], sizes[ok] - 2]))[:-1]
    j = np.arange(len(cid)) - np.repeat(first, sizes[ok] - 2) + 1
    start = offsets[cid]
    return np.stack([conn[start], conn[start + j], conn[start + j + 1]], 1)


def numpy_tangents(points, uv, tris, normals=None):
    """Per-vertex tangents (N, 3) from the texture coordinates: the direction the u axis runs over the surface, added up
    over each vertex's triangles, made perpendicular to the normal when there is one, and of length 1. Used when VTK's
    own tangent filter refuses a mesh."""
    P = np.asarray(points, np.float64)[:, :3]
    uv = np.asarray(uv, np.float64)[:, :2]
    t = np.asarray(tris, np.int64)
    e1, e2 = P[t[:, 1]] - P[t[:, 0]], P[t[:, 2]] - P[t[:, 0]]
    d1, d2 = uv[t[:, 1]] - uv[t[:, 0]], uv[t[:, 2]] - uv[t[:, 0]]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    ok = np.abs(det) > 1e-18
    f = np.zeros(len(t))
    f[ok] = 1.0 / det[ok]
    tan = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * f[:, None]
    acc = np.zeros_like(P)
    for k in range(3):
        np.add.at(acc, t[:, k], tan)
    if normals is not None:
        n = np.asarray(normals, np.float64)[:, :3]
        acc = acc - n * (acc * n).sum(1, keepdims=True)
    ln = np.linalg.norm(acc, axis=1, keepdims=True)
    acc = np.where(ln > 1e-12, acc / np.maximum(ln, 1e-12), np.array([1.0, 0.0, 0.0]))
    return acc.astype(np.float32)


def _triangle_mesh(ds) -> vtkPolyData:
    """The mesh as triangles only (polygons fanned, strips, lines and points dropped) with the same points and point data,
    so a quad OBJ can go through the tangent filter, which accepts nothing else."""
    polys = ds.GetPolys()
    tris = fan_triangles(numpy_support.vtk_to_numpy(polys.GetOffsetsArray()),
                         numpy_support.vtk_to_numpy(polys.GetConnectivityArray()))
    cells = vtkCellArray()
    cells.SetData(numpy_support.numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(tris) + 1, 3, dtype=np.int64), deep=True),
                  numpy_support.numpy_to_vtkIdTypeArray(np.ascontiguousarray(tris.reshape(-1), dtype=np.int64), deep=True))   # copies: shallow ones pointed at freed memory
    out = vtkPolyData()
    out.SetPoints(ds.GetPoints())
    out.SetPolys(cells)
    out.GetPointData().ShallowCopy(ds.GetPointData())
    return out


def ensure_tangents(a, use_filter: bool = True) -> bool:
    """Give an actor's mesh per-vertex tangents when it has a normal map.

    VTK builds the tangent-space basis for normal mapping from a point 'Tangents' array and does NOT fall back to
    screen-space derivatives. vtkGLTFImporter generates that array itself (vtkPolyDataTangents), vtkOBJImporter does
    not, so a normal map re-imported from an .obj/.mtl rendered perfectly smooth. VTK's filter takes triangles only and
    logged "only supports triangles, triangulate first" on a quad OBJ even after vtkTriangleFilter, so the mesh is first
    turned into plain triangles here and, if the filter still fails, the tangents are worked out from the UVs directly.
    Returns True when tangents were added."""
    try:
        from vtkmodules.vtkFiltersCore import vtkPolyDataNormals, vtkPolyDataTangents
        m = a.GetMapper()
        ds = _mapper_data(m)
        if ds is None or not isinstance(ds, vtkPolyData) or ds.GetNumberOfPoints() == 0:
            return False
        pd = ds.GetPointData()
        if pd.GetTangents() is not None or pd.GetTCoords() is None:
            return False
        mesh = _triangle_mesh(ds)
        if mesh.GetNumberOfCells() == 0:
            return False
        if pd.GetNormals() is None:
            nrm = vtkPolyDataNormals()
            nrm.SetInputData(mesh)
            nrm.SplittingOff()
            nrm.Update()
            mesh = nrm.GetOutput()
        out = vtkPolyData()
        try:
            if not use_filter:
                raise RuntimeError("tangents are worked out from the UVs")     # VTK's filter can crash on some meshes
            tan = vtkPolyDataTangents()
            tan.SetInputData(mesh)
            tan.Update()
            out.ShallowCopy(tan.GetOutput())
        except Exception:
            out = vtkPolyData()
        if out.GetNumberOfPoints() != ds.GetNumberOfPoints() or out.GetPointData().GetTangents() is None:
            out = vtkPolyData()                                   # the filter refused: work them out from the UVs
            out.ShallowCopy(mesh)
            cells = out.GetPolys()
            tris = np.asarray(numpy_support.vtk_to_numpy(cells.GetConnectivityArray()), np.int64).reshape(-1, 3)
            nm = out.GetPointData().GetNormals()
            arr = numpy_tangents(numpy_support.vtk_to_numpy(out.GetPoints().GetData()),
                                 numpy_support.vtk_to_numpy(out.GetPointData().GetTCoords()), tris,
                                 numpy_support.vtk_to_numpy(nm) if nm is not None else None)
            vt = numpy_support.numpy_to_vtk(arr, deep=True)
            vt.SetName("Tangents")
            out.GetPointData().SetTangents(vt)
            a._tangents_numpy = True
        if out.GetNumberOfPoints() != ds.GetNumberOfPoints():
            return False
        m.SetInputData(out)
        a._tangents_made = True
        return True
    except Exception:
        return False


def attach_mtl_material(a, mat: dict, cache: dict) -> list:
    """Attach the non-colour maps of one .mtl material to an actor. Returns what was attached (for tests / logs)."""
    prop, done = a.GetProperty(), []
    maps = mat.get("maps", {})

    def load(p):
        if p not in cache:
            cache[p] = _read_image_rows(p)
        return cache[p]

    if "base" in maps and a.GetTexture() is None:
        # vtkOBJImporter splits the map_Kd line at spaces, so a texture path such as "My Model_textures/a.png" is cut
        # off and the colour map is lost. The .mtl was read properly here, so attach the colour map ourselves.
        arr = load(maps["base"])
        if arr is not None and arr.shape[2] in (1, 2, 3, 4):
            key = (maps["base"], "base")
            if key not in cache:
                cache[key] = _rows_to_texture(arr)
            a.SetTexture(cache[key])
            try:
                a.GetMapper().ScalarVisibilityOff()
            except Exception:
                pass
            a.GetProperty().SetColor(1, 1, 1)
            done.append("base")
    for role, name in (("normal", "normalTex"), ("emissive", "emissiveTex")):
        arr = load(maps[role]) if role in maps else None
        if arr is not None:
            key = (maps[role], "tex")
            if key not in cache:
                cache[key] = _rows_to_texture(arr)
            if role == "emissive":
                attach_emissive_map(a, cache[key])      # VTK takes an emissive map only while it is flagged sRGB
            else:
                prop.SetTexture(name, cache[key])
            done.append(role)
            if role == "normal":
                ensure_tangents(a)
    rough = load(maps["roughness"]) if "roughness" in maps else None
    metal = load(maps["metallic"]) if "metallic" in maps else None
    occ = load(maps["occlusion"]) if "occlusion" in maps else None
    if occ is not None and attach_ao_map(a, occ, 1.0):
        done.append("ambient occlusion")
    if rough is not None or metal is not None or occ is not None:
        h = max(x.shape[0] for x in (rough, metal, occ) if x is not None)
        w = max(x.shape[1] for x in (rough, metal, occ) if x is not None)
        pr = 255 * (1.0 if mat.get("pr") is None else mat["pr"])
        pm = 255 * (0.0 if mat.get("pm") is None else mat["pm"])
        orm = np.empty((h, w, 3), np.uint8)
        orm[:, :, 0] = 255 if occ is None else _resize_nn(_channel(occ, 0), h, w)
        orm[:, :, 1] = int(round(pr)) if rough is None else _resize_nn(_channel(rough, 0), h, w)
        orm[:, :, 2] = int(round(pm)) if metal is None else _resize_nn(_channel(metal, 0), h, w)
        prop.SetTexture("materialTex", _rows_to_texture(orm))
        a._pbr = (float(orm[:, :, 2].mean()) / 255.0, float(orm[:, :, 1].mean()) / 255.0)
        a._pbr_map = (1.0, 1.0)                    # the factors are already inside the map
        done += [r for r, x in (("roughness", rough), ("metallic", metal), ("occlusion", occ)) if x is not None]
    elif mat.get("pr") is not None or mat.get("pm") is not None:
        a._pbr = (min(max(mat.get("pm") or 0.0, 0.0), 1.0), min(max(1.0 if mat.get("pr") is None else mat["pr"], 0.0), 1.0))
        done.append("factors")
    return done


def importer_material_names(imp) -> dict:
    """importer output index -> material name, from vtkOBJImporter's own description of its outputs."""
    try:
        text = imp.GetOutputsDescription()
    except Exception:
        return {}
    return {int(m.group(1)): m.group(2).strip()
            for m in re.finditer(r"data output (\d+) with material named (.*?) texture file", str(text))}


def pick_mtl_materials(actors: list, seq: list, mats: dict, names: dict | None = None) -> list:
    """The .mtl material for each actor (or None). Best source: the importer's own list of which material each of its
    outputs uses. Failing that the order of 'usemtl' lines in the file (when the counts agree), and last a match by
    colour and by whether the actor has a colour map."""
    if names and all(getattr(a, "_obj_out", None) in names for a in actors):
        return [mats.get(names[a._obj_out]) for a in actors]
    if len(seq) == len(actors):
        return [mats.get(n) for n in seq]
    out = []
    for a in actors:
        has_tex = a.GetTexture() is not None
        col = a.GetProperty().GetColor()
        best, best_d = None, 1e9
        for m in mats.values():
            if ("base" in m["maps"]) != has_tex:
                continue
            kd = m["kd"] or (0.8, 0.8, 0.8)
            d = sum((kd[i] - col[i]) ** 2 for i in range(3)) if not has_tex else 0.0
            if d < best_d:
                best, best_d = m, d
        out.append(best if (best is not None and (has_tex or best_d < 0.01)) else None)
    if len(mats) == 1:
        only = next(iter(mats.values()))
        out = [m or only for m in out]
    return out


def attach_obj_material_maps(actors: list, obj_path: str, imp=None):
    mtl = str(Path(obj_path).with_suffix(".mtl"))
    mats = parse_mtl(mtl) if os.path.isfile(mtl) else {}
    if not mats or not any(m["maps"] or m["pr"] is not None or m["pm"] is not None for m in mats.values()):
        return
    names = importer_material_names(imp) if imp is not None else {}
    known = bool(names) and all(getattr(a, "_obj_out", None) in names for a in actors)
    chosen, cache = pick_mtl_materials(actors, [] if known else obj_material_sequence(obj_path), mats, names), {}
    for a, m in zip(actors, chosen):
        if m is not None:
            try:
                attach_mtl_material(a, m, cache)
            except Exception:
                pass                                  # a bad map never stops the model from opening


_OBJ_FACE_SPLIT = re.compile(rb"\s+")
_OBJ_ODD_FACE = re.compile(rb"\nf (?![ \t]*\d+/\d+(?:/\d*)?(?:[ \t]+\d+/\d+(?:/\d*)?)*[ \t\r]*(?:\n|\Z))")      # a face with a corner that has no 'vt'


def _obj_faces_all_have_uv(data: bytes) -> bool:
    """True when every face line is plain 'v/vt' or 'v/vt/vn' corners, so there is nothing to patch. In pieces of about 1 MB, so that
    the window can go on drawing while a big file is looked through."""
    if data.startswith(b"f "):
        return False
    pos = 0
    while pos >= 0:
        end = data.find(b"\n", pos + (1 << 20))
        if _OBJ_ODD_FACE.search(data, pos, end if end >= 0 else len(data)):
            return False
        pos = end
    return True


def patch_obj_missing_uv(data: bytes):
    """vtkOBJImporter silently drops every face that has no texture coordinate ('f 1 2 3' or 'f 1//1 2//2 3//3').
    Returns a copy of the .obj bytes in which such faces point at one dummy 'vt 0 0' line, or None when nothing needs
    patching (or the file uses relative indices, which a patch could shift)."""
    if _obj_faces_all_have_uv(data):
        return None
    lines = data.split(b"\n")
    n_vt, first_f, need = 0, None, False
    for i, ln in enumerate(lines):
        if ln.startswith(b"vt "):
            n_vt += 1
        elif ln.startswith(b"f "):
            if first_f is None:
                first_f = i
            for tok in _OBJ_FACE_SPLIT.split(ln.strip())[1:]:
                if tok.startswith(b"-") or b"/-" in tok:
                    return None
                parts = tok.split(b"/")
                if len(parts) < 2 or not parts[1]:
                    need = True
    if not need or first_f is None:
        return None
    dummy = str(n_vt + 1).encode()
    for i, ln in enumerate(lines):
        if not ln.startswith(b"f "):
            continue
        toks = _OBJ_FACE_SPLIT.split(ln.strip())
        fixed = [toks[0]]
        for tok in toks[1:]:
            parts = tok.split(b"/")
            if len(parts) < 2 or not parts[1]:
                parts = [parts[0], dummy] + parts[2:]
            fixed.append(b"/".join(parts))
        lines[i] = b" ".join(fixed)
    lines.insert(first_f, b"vt 0 0")
    return b"\n".join(lines)


# An OBJ may switch material thousands of times, for instance a terrain written tile by tile, and vtkOBJImporter makes a new part at
# every 'usemtl' line. Above this many parts, pieces of one object with the same material are joined, as Blender does.
OBJ_JOIN_ABOVE = 200


def obj_part_switches(data: bytes) -> list:
    """(object number, material name) for every 'usemtl' line. Objects are the 'o' lines, or the 'g' lines in a file without any 'o'."""
    word = rb"o" if data.startswith(b"o ") or b"\no " in data else rb"g"
    out, obj = [], 0
    for m in re.finditer(rb"\n(?:usemtl[ \t]+([^\r\n]*)|" + word + rb"[ \t])", b"\n" + data):
        if m.group(1) is None:
            obj += 1
        else:
            out.append((obj, m.group(1).decode("utf-8", "replace").strip()))
    return out


_CELL_KINDS = ("Verts", "Lines", "Polys", "Strips")


def _own_points(parts: list, extra=None) -> vtkPolyData:
    """One mesh with the cells of `parts`, which all use the same points, and only the points those cells use (and `extra`)."""
    cells = {}
    for kind in _CELL_KINDS:
        arrays = [c for c in (getattr(p, "Get" + kind)() for p in parts) if c is not None and c.GetNumberOfCells()]
        if arrays:
            sizes = np.concatenate([np.diff(numpy_support.vtk_to_numpy(c.GetOffsetsArray())) for c in arrays])
            conn = np.concatenate([numpy_support.vtk_to_numpy(c.GetConnectivityArray()) for c in arrays])
            cells[kind] = np.concatenate([[0], np.cumsum(sizes)]).astype(np.int64), conn.astype(np.int64)
    src = parts[0]
    ids = [conn for _off, conn in cells.values()] + ([extra] if extra is not None else [])
    ids = np.concatenate(ids) if ids else np.zeros(0, np.int64)
    n_all = src.GetNumberOfPoints()
    if len(ids) * 8 < n_all:                               # a small piece of a big file: sort its few points
        ids = np.unique(ids)
        new = None
    else:                                                  # much quicker for a big piece
        used = np.zeros(n_all, bool)
        used[ids] = True
        ids, new = np.nonzero(used)[0], np.cumsum(used) - 1
    out = vtkPolyData()
    pts = vtkPoints()
    pts.SetData(numpy_support.numpy_to_vtk(numpy_support.vtk_to_numpy(src.GetPoints().GetData())[ids], deep=True))
    out.SetPoints(pts)
    for kind, (off, conn) in cells.items():
        ca = vtkCellArray()
        ca.SetData(numpy_support.numpy_to_vtkIdTypeArray(off, deep=True),
                   numpy_support.numpy_to_vtkIdTypeArray((np.searchsorted(ids, conn) if new is None else new[conn]).astype(np.int64), deep=True))
        getattr(out, "Set" + kind)(ca)
    pd_in, pd_out = src.GetPointData(), out.GetPointData()
    for i in range(pd_in.GetNumberOfArrays()):
        a = pd_in.GetArray(i)
        if a is None:
            continue
        b = numpy_support.numpy_to_vtk(numpy_support.vtk_to_numpy(a)[ids], deep=True, array_type=a.GetDataType())
        b.SetName(a.GetName())
        role = pd_in.IsArrayAnAttribute(i)
        pd_out.AddArray(b)
        if role >= 0:
            pd_out.SetActiveAttribute(pd_out.GetNumberOfArrays() - 1, role)
    return out


def tidy_obj_parts(actors: list, switches: list | None = None, names: dict | None = None) -> list:
    """The importer's parts with only their own points, and joined when a file switches material very often.

    When positions and texture coordinates share their numbers in the file, vtkOBJImporter gives every part the points of the whole
    file: a terrain of 6,400 tiles then counted 11.8 billion vertices and froze the window. `switches` (see obj_part_switches) joins
    the parts of one object that have the same material; None leaves them apart. Each actor's `_obj_out` is kept."""
    meshes = {}
    for a in actors:
        ds = _mapper_data(a.GetMapper()) if a.GetMapper() is not None else None
        if ds is not None and ds.GetNumberOfPoints() and ds.GetNumberOfCells():
            meshes[a] = ds
    groups = {a: [a] for a in meshes}
    if switches is not None and names:
        # output k belongs to the k-th 'usemtl' line; there is one more output (the first) for what comes before any 'usemtl'
        shift = max(names) + 1 - len(switches)
        if shift in (0, 1) and all(names.get(k + shift) == n for k, (_o, n) in enumerate(switches)):
            joined = {}
            for a in meshes:
                k = a._obj_out - shift
                joined.setdefault(switches[k] if k >= 0 else None, []).append(a)
            groups = {g[0]: g for g in joined.values()}
    owners = {}                                            # points object -> the groups that use it
    for first, g in groups.items():
        for a in g:
            owners.setdefault(meshes[a].GetPoints(), {})[first] = True
    loose = {}                                             # points no cell uses stay with the first part, so the mesh checks still find them
    for pts, firsts in owners.items():
        if len(firsts) > 1:
            free = np.ones(pts.GetNumberOfPoints(), bool)
            for first in firsts:
                for a in groups[first]:
                    if meshes[a].GetPoints() is pts:
                        for kind in _CELL_KINDS:
                            c = getattr(meshes[a], "Get" + kind)()
                            if c is not None and c.GetNumberOfCells():
                                free[numpy_support.vtk_to_numpy(c.GetConnectivityArray())] = False
            loose[pts] = np.nonzero(free)[0]
    for first, g in groups.items():
        by_points = {}
        for a in g:
            by_points.setdefault(meshes[a].GetPoints(), []).append(meshes[a])
        if len(g) == 1 and len(owners[meshes[first].GetPoints()]) == 1:
            continue                                       # has its points to itself already
        made = [_own_points(p, loose.pop(pts, None)) for pts, p in by_points.items()]
        if len(made) > 1:
            app = vtkAppendPolyData()
            for m in made:
                app.AddInputData(m)
            app.Update()
            made = [app.GetOutput()]
        first.GetMapper().SetInputData(made[0])
    kept = set(groups)
    return [a for a in actors if a in kept or a not in meshes]


def _drop_dummy_uvs(ds) -> None:
    """Remove texture coordinates that are all (0, 0): the placeholder patch_obj_missing_uv gave a UV-less part."""
    try:
        tc = ds.GetPointData().GetTCoords()
        if tc is not None and tc.GetNumberOfTuples() and not numpy_support.vtk_to_numpy(tc).any():
            ds.GetPointData().SetTCoords(None)
    except Exception:
        pass


def _gltf_document(path: str):
    """(json document, offset of the GLB binary chunk's data or None) of a glTF/GLB file."""
    with open(path, "rb") as f:
        head = f.read(4)
        f.seek(0)
        if head != b"glTF":
            return json.load(f), None
        f.seek(12)
        ln, _typ = struct.unpack("<II", f.read(8))
        doc = json.loads(f.read(ln).decode("utf-8"))
        pos = 20 + ln
        f.seek(pos)
        while True:
            ch = f.read(8)
            if len(ch) < 8:
                return doc, None
            cl, typ = struct.unpack("<II", ch)
            if typ == 0x004E4942:                  # BIN
                return doc, pos + 8
            f.seek(cl, 1)
            pos += 8 + cl


def gltf_image_file(path: str, doc: dict, bin_at, image: int):
    """The picture of glTF image number `image` as a file path (an external uri) or bytes (embedded or a data: uri), or None."""
    try:
        im = doc["images"][image]
        uri = im.get("uri")
        if uri:
            if uri.startswith("data:"):
                import base64
                return base64.b64decode(uri.split(",", 1)[1])
            from urllib.parse import unquote
            cand = os.path.join(os.path.dirname(path), unquote(uri))
            return cand if os.path.isfile(cand) else None
        bv = doc["bufferViews"][im["bufferView"]]
        if bin_at is None:
            return None
        with open(path, "rb") as f:
            f.seek(bin_at + int(bv.get("byteOffset", 0)))
            return f.read(int(bv["byteLength"]))
    except Exception:
        return None


def _uv_matrix(info):
    """The 3x3 matrix of a glTF textureInfo's KHR_texture_transform (identity when it has none)."""
    m = np.eye(3)
    t = ((info or {}).get("extensions") or {}).get("KHR_texture_transform")
    if t:
        ox, oy = (list(t.get("offset", [0, 0])) + [0, 0])[:2]
        sx, sy = (list(t.get("scale", [1, 1])) + [1, 1])[:2]
        r = float(t.get("rotation", 0.0))
        T = np.array([[1, 0, ox], [0, 1, oy], [0, 0, 1]], float)
        R = np.array([[np.cos(r), np.sin(r), 0], [-np.sin(r), np.cos(r), 0], [0, 0, 1]], float)
        S = np.array([[sx, 0, 0], [0, sy, 0], [0, 0, 1]], float)
        m = T @ R @ S
    return m


def _fabric_without_metal(m: dict) -> bool:
    """True for a glTF fabric (a material with the sheen extension) that never says how metallic it is: no metallicFactor and no
    metallic-roughness map. The glTF default would make it fully metal (a dark mirror of the room); a fabric is not meant to be."""
    pbr = m.get("pbrMetallicRoughness", {})
    return bool("KHR_materials_sheen" in (m.get("extensions") or {}) and "metallicFactor" not in pbr
                and pbr.get("metallicRoughnessTexture") is None)


def uv_transforms(material: dict) -> dict | None:
    """The KHR_texture_transform of each map of a glTF material, as 3x3 matrices (nested tuples) for the maps that have one:
    {'base', 'normal', 'mr', 'emissive'}. None when no map is transformed. The mesh keeps the file's plain texture
    coordinates, so a renderer that reads them itself has to apply these (SheenWoodLeatherSofa.glb tiles its fabric 5 to 30 times)."""
    try:
        pbr = material.get("pbrMetallicRoughness", {})
        infos = {"base": pbr.get("baseColorTexture"), "normal": material.get("normalTexture"),
                 "mr": pbr.get("metallicRoughnessTexture") or material.get("occlusionTexture"),
                 "emissive": material.get("emissiveTexture")}
        out = {}
        for k, info in infos.items():
            m = _uv_matrix(info)
            if not np.allclose(m, np.eye(3), atol=1e-9):
                out[k] = tuple(tuple(float(x) for x in row) for row in m)
        return out or None
    except Exception:
        return None


def uv_wraps(material: dict, doc: dict) -> dict | None:
    """How each map of a glTF material treats texture coordinates outside 0..1, for the maps whose sampler does not repeat:
    {'base', 'normal', 'mr', 'emissive'} -> 'clamp' or 'mirror' (a glTF sampler's wrapS 33071 / 33648; 10497 or no sampler = repeat,
    which is the default and is left out). A renderer that tiles by default needs this: the watch back plate (ChronographWatchAlpha0286.glb)
    scales its logo by 2 x 8 and relies on clamping so it appears once."""
    try:
        pbr = material.get("pbrMetallicRoughness", {})
        infos = {"base": pbr.get("baseColorTexture"), "normal": material.get("normalTexture"),
                 "mr": pbr.get("metallicRoughnessTexture") or material.get("occlusionTexture"),
                 "emissive": material.get("emissiveTexture")}
        textures, samplers = doc.get("textures", []), doc.get("samplers", [])
        names = {33071: "clamp", 33648: "mirror"}
        out = {}
        for k, info in infos.items():
            if not info:
                continue
            s = textures[info["index"]].get("sampler")
            sm = samplers[s] if isinstance(s, int) and 0 <= s < len(samplers) else {}
            ws, wt = names.get(sm.get("wrapS", 10497)), names.get(sm.get("wrapT", 10497))
            if ws or wt:
                out[k] = ws if ws == wt else "clamp"         # a renderer has one mode per map; mixed is rare, clamp is the safer one
        return out or None
    except Exception:
        return None


def uv_correction(material: dict, which: str):
    """Six numbers (a, b, c, d, e, f) giving the texture coordinates a map needs, from the ones the mesh carries, or None.
    VTK's importer applies the colour map's KHR_texture_transform (SheenWoodLeatherSofa.glb tiles it 5 to 30 times) to the
    mesh's texture coordinates themselves, so a map that has no such transform of its own (the packed occlusion/roughness/
    metallic picture) has to be given the original coordinates back: uv = own transform( inverse(colour transform) (mesh uv) )."""
    try:
        pbr = material.get("pbrMetallicRoughness", {})
        base = _uv_matrix(pbr.get("baseColorTexture") or material.get("normalTexture"))
        own = _uv_matrix(material.get("occlusionTexture") if which == "ao" else pbr.get("metallicRoughnessTexture"))
        m = own @ np.linalg.inv(base)
        if np.allclose(m, np.eye(3), atol=1e-6):
            return None
        return tuple(float(x) for x in (m[0, 0], m[0, 1], m[0, 2], m[1, 0], m[1, 1], m[1, 2]))
    except Exception:
        return None


def _primitive_faces(doc: dict, pr: dict):
    """Triangle count of a glTF primitive (from its index or position accessor), or None."""
    try:
        if int(pr.get("mode", 4)) != 4:
            return None
        acc = doc["accessors"]
        n = acc[pr["indices"]]["count"] if "indices" in pr else acc[pr["attributes"]["POSITION"]]["count"]
        return int(n) // 3
    except Exception:
        return None


def gltf_primitive_materials(path: str) -> list:
    """One entry per mesh primitive of a glTF/GLB, in scene order: {'color': base colour rgb, 'emissive': flat emissive rgb
    or None, 'occlusion': (image number, strength) or None}. 'emissive' is set only for a material whose emissive colour is
    not black and has no emissive map: VTK's importer drops that colour (it only keeps the factor together with a map), so it
    is read here. VTK's importer also drops an occlusion map that is a picture of its own. Empty on any problem."""
    try:
        doc, _bin = _gltf_document(path)
        mats, meshes, nodes = doc.get("materials", []), doc.get("meshes", []), doc.get("nodes", [])
        textures = doc.get("textures", [])
        scenes = doc.get("scenes") or []
        roots = (scenes[doc.get("scene", 0)].get("nodes", []) if scenes else
                 [i for i in range(len(nodes)) if not any(i in n.get("children", []) for n in nodes)])
        order, stack = [], [(r, ()) for r in reversed(roots)]
        while stack:
            i, above = stack.pop()
            n = nodes[i]
            here = above + (str(n.get("name") or f"Node {i}"),)
            if "mesh" in n:
                order += [(pr.get("material"), _primitive_faces(doc, pr), here)
                          for pr in meshes[n["mesh"]].get("primitives", [])]
            stack += [(c, here) for c in reversed(n.get("children", []))]
        out = []
        for mi, faces, node_path in order:
            m = mats[mi] if isinstance(mi, int) and 0 <= mi < len(mats) else {}
            col = [float(x) for x in (m.get("pbrMetallicRoughness", {}).get("baseColorFactor") or [1, 1, 1, 1])[:3]]
            em = None
            f = m.get("emissiveFactor")
            if f and m.get("emissiveTexture") is None and max(float(x) for x in f) > 0.0:
                k = float((m.get("extensions", {}).get("KHR_materials_emissive_strength") or {}).get("emissiveStrength", 1.0))
                em = tuple(min(max(float(x) * k, 0.0), 1.0) for x in f[:3])
            occ = None
            ot = m.get("occlusionTexture")
            if ot and int(ot.get("texCoord", 0)) == 0:       # the importer keeps only the first set of texture coordinates
                try:
                    occ = (int(textures[ot["index"]]["source"]), min(max(float(ot.get("strength", 1.0)), 0.0), 1.0))
                except Exception:
                    occ = None
            out.append({"color": tuple(col), "emissive": em, "occlusion": occ,
                        "alpha_mode": str(m.get("alphaMode", "OPAQUE")).upper(), "faces": faces, "path": node_path,
                        "ao_xf": uv_correction(m, "ao"), "mr_xf": uv_correction(m, "mr"), "uv_xf": uv_transforms(m), "uv_wrap": uv_wraps(m, doc),
                        "unmetal": _fabric_without_metal(m),
                        "specular": float((m.get("extensions", {}).get("KHR_materials_specular") or {}).get("specularFactor", 1.0))})
        return out
    except Exception:
        return []


def match_primitive(color, prims: list, index: int, faces=None):
    """The glTF primitive (see gltf_primitive_materials) for the importer's actor number `index` whose base colour is `color`:
    by base colour when that is enough to tell the materials apart, then by the number of triangles, and by position only
    when the primitives carry no triangle counts. VTK's importer does not return the parts in the file's order (the sofa's
    come back reversed), so a position alone must not be trusted when the colours tie."""
    if not prims:
        return None
    sig = tuple(round(float(c), 3) for c in color)

    def what(p):
        return (p["emissive"], p.get("occlusion"), p.get("alpha_mode"), repr(p.get("uv_xf")), repr(p.get("uv_wrap")))
    same = [p for p in prims if tuple(round(c, 3) for c in p["color"]) == sig]
    if faces is not None and len({p.get("path") for p in same}) > 1:
        # parts that share one material but sit in different nodes (a model split into named parts): the material alone
        # would give every part the first one's name and folder, so the triangle count decides
        hit = [p for p in same if p.get("faces") == faces]
        if len(hit) == 1:
            return hit[0]
        if hit and all(what(p) == what(hit[0]) for p in hit):
            return prims[index] if 0 <= index < len(prims) and prims[index] in hit else hit[0]
    if same and all(what(p) == what(same[0]) for p in same):
        return same[0]
    if faces is not None:
        hit = [p for p in same if p.get("faces") == faces]
        if hit and all(what(p) == what(hit[0]) for p in hit):
            return hit[0]
        if any(p.get("faces") for p in same):
            return None
    if 0 <= index < len(prims) and tuple(round(c, 3) for c in prims[index]["color"]) == sig:
        return prims[index]
    return None


def match_flat_emissive(color, prims: list, index: int, faces=None):
    """The flat emissive colour for the importer's actor number `index` whose base colour is `color` (see match_primitive)."""
    p = match_primitive(color, prims, index, faces)
    return p["emissive"] if p else None


def attach_ao_map(a, rows, strength: float = 1.0) -> bool:
    """Give an actor an ambient occlusion map as the property texture 'aoTex' (one channel, white = open, black = occluded).
    The environment shader multiplies the ambient light by it (see env_shader_code); VTK declares the sampler by name."""
    try:
        arr = np.ascontiguousarray(np.asarray(rows)[:, :, :1])
        tex = _rows_to_texture(arr)
        a.GetProperty().SetTexture("aoTex", tex)
        a._ao_k = float(strength)
        return True
    except Exception:
        return False


def _ao_rows_from(src):
    """One-channel rows (H, W, 1) from a picture given as a file path or as encoded bytes, or None."""
    try:
        if isinstance(src, (bytes, bytearray)):
            ext = ".png" if bytes(src[:4]) == b"\x89PNG" else ".jpg"
            fd, tmp = tempfile.mkstemp(suffix=ext)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(src)
                rows = _read_image_rows(tmp)
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        else:
            rows = _read_image_rows(src)
        return None if rows is None else np.ascontiguousarray(rows[:, :, :1])
    except Exception:
        return None


def _import_actors(path: str, ext: str) -> list:
    rw = vtkRenderWindow()                        # never rendered: no GL context is created
    ren = vtkRenderer()
    rw.AddRenderer(ren)
    tmp_obj, patched_obj, switches = None, False, None
    if ext in (".gltf", ".glb"):
        imp = vtkGLTFImporter()
        imp.SetFileName(path)
    else:
        imp = vtkOBJImporter()
        imp.SetFileName(path)
        imp.SetFileNameMTL(str(Path(path).with_suffix(".mtl")))
        imp.SetTexturePath(os.path.dirname(path))
        try:                                      # faces without a 'vt' would be dropped: read a patched copy instead
            with open(path, "rb") as fh:
                data = fh.read()
            fixed = patch_obj_missing_uv(data)
            if data.count(b"\nusemtl") > OBJ_JOIN_ABOVE:
                switches = obj_part_switches(data)
            del data
            if fixed is not None:
                fd, tmp_obj = tempfile.mkstemp(suffix=".obj")
                with os.fdopen(fd, "wb") as fh:
                    fh.write(fixed)
                imp.SetFileName(tmp_obj)
                patched_obj = True
        except Exception:
            pass
    imp.SetRenderWindow(rw)
    try:
        imp.Update()
    finally:
        if tmp_obj:
            try:
                os.remove(tmp_obj)
            except OSError:
                pass
    col = ren.GetActors()
    col.InitTraversal()
    found = [col.GetNextActor() for _ in range(col.GetNumberOfItems())]
    for fi, a in enumerate(found):
        a._obj_out = fi                           # which importer output this actor came from
    if ext == ".obj":
        try:
            found = tidy_obj_parts(found, switches, importer_material_names(imp) if switches else None)
        except Exception:
            pass                                  # the parts as the importer made them
    out, seen, shared_alpha = [], [], {}
    gprims = gltf_primitive_materials(path) if ext in (".gltf", ".glb") else []
    gdoc, ao_cache = None, {}
    for fi, a in enumerate(found):
        ren.RemoveActor(a)
        m = a.GetMapper()
        if m is None:
            continue
        m.Update()
        ds = _mapper_data(m)
        if ds is not None and ds.GetNumberOfPoints() > 0 and ds.GetNumberOfCells() == 0:
            continue                              # vtkOBJImporter opens an empty group before the first 'usemtl': it shows nothing
        if ds is not None and ds.GetNumberOfPoints() > 0:
            if patched_obj:
                _drop_dummy_uvs(ds)
            a._faces = _face_count(ds)
            a._verts = ds.GetNumberOfPoints()
            if ext in (".gltf", ".glb"):
                mark_uv_v_down(ds)
            _phongify(a)
            if ext == ".obj":
                tame_obj_lighting(a)
            prim = match_primitive(a.GetProperty().GetColor(), gprims, fi, a._faces) if gprims else None
            if prim is not None:
                a._path = prim.get("path")                # the node names above this part (the Parts tree)
                a._ao_xf, a._mr_xf = prim.get("ao_xf"), prim.get("mr_xf")       # see uv_correction
                a._specular = prim.get("specular", 1.0)                         # KHR_materials_specular strength (the path tracer scales its highlights by it)
                a._pt_unmetal = bool(prim.get("unmetal"))                       # see _fabric_without_metal (only the path tracer acts on it)
                a._alpha_mode = prim.get("alpha_mode")                          # OPAQUE, MASK or BLEND
                a._uv_xf = prim.get("uv_xf")                                    # see uv_transforms (the path tracer uses it)
                a._uv_wrap = prim.get("uv_wrap")                                # see uv_wraps (the path tracer uses it)
                if prim["emissive"] and a.GetProperty().GetTexture("emissiveTex") is None:
                    a._emis_flat = prim["emissive"]       # a plain emissive colour (a flame, an LED) with no map
                if prim.get("occlusion"):
                    image, k = prim["occlusion"]
                    if ("ao", image) not in ao_cache:
                        if gdoc is None:
                            gdoc = _gltf_document(path)
                        ao_cache[("ao", image)] = _ao_rows_from(gltf_image_file(path, gdoc[0], gdoc[1], image))
                    if ao_cache[("ao", image)] is not None:
                        attach_ao_map(a, ao_cache[("ao", image)], k)
            tex = a.GetTexture()
            if tex is not None:
                seen.append(tex)                  # keep the wrapper alive so id() stays unique
            a._mat = (tuple(round(c, 3) for c in a.GetProperty().GetColor()),
                      id(tex) if tex is not None else 0)
            if a.GetTexture() is None:
                _apply_color_mode(m, ds)
            elif m.GetScalarVisibility() and _color_array(ds)[0] is not None and _drop_black_colours(m, ds):
                pass                              # an all-black COLOR_0 on a textured part: stray, gone (see _drop_black_colours)
            elif m.GetScalarVisibility() and _color_array(ds)[0] is not None:
                a._vcol = True                    # glTF multiplies COLOR_0 into the colour map; often stray or baked shading
                m.ScalarVisibilityOff()           # off by default (the viewer's Look menu can turn it on)
            _prepare_transparency(a, ds, shared_alpha, bool(prim is not None and prim.get("alpha_mode") == "OPAQUE"))
            out.append(a)
    if ext == ".obj":
        try:
            attach_obj_material_maps(out, path, imp)
        except Exception:
            pass
    if ext in (".gltf", ".glb") and out:
        _attach_gltf_animation(out, imp, rw, ren, path)
    return out


def _gltf_skinned_animation_indices(path: str) -> set:
    """Indices (in glTF document order) of animations that move a skin's joints rather than a plain node. VTK's
    importer updates the joints' own transforms on playback but doesn't re-skin the mesh to follow them (a
    documented limitation: vtkGLTFImporter does skinning once, at load, not per animated frame) -- so a clip that
    only drives joints would play with nothing visibly moving. Used to flag those clips rather than silently
    offering a preview that does nothing."""
    try:
        doc, _ = _gltf_document(path)
    except Exception:
        return set()
    joints = set()
    for skin in doc.get("skins") or []:
        joints.update(int(j) for j in (skin.get("joints") or []))
    if not joints:
        return set()
    out = set()
    for i, anim in enumerate(doc.get("animations") or []):
        for ch in anim.get("channels") or []:
            node = (ch.get("target") or {}).get("node")
            if node is not None and int(node) in joints:
                out.add(i)
                break
    return out


def _gltf_animation_clips(imp, path: str = None) -> list:
    """The embedded animations a glTF/GLB importer found: [{"name", "duration", "skinned"}, ...] (possibly empty).
    "skinned" marks a clip that drives a skeleton -- see `_gltf_skinned_animation_indices`."""
    clips = []
    try:
        n = int(imp.GetNumberOfAnimations())
    except Exception:
        return clips
    skinned = _gltf_skinned_animation_indices(path) if path else set()
    for i in range(n):
        try:
            name = str(imp.GetAnimationName(i) or "") or f"Animation {i + 1}"
            time_range = [0.0, 0.0]
            time_steps = vtkDoubleArray()
            ok = imp.GetTemporalInformation(i, time_range, reference(0), time_steps)
            duration = max(0.0, float(time_range[1]) - float(time_range[0])) if ok else 0.0
            clips.append({"name": name, "start": float(time_range[0]) if ok else 0.0, "duration": duration,
                          "skinned": i in skinned})
        except Exception:
            continue
    return clips


def _attach_gltf_animation(out: list, imp, rw, ren, path: str) -> None:
    """If the file carries embedded animations, keep the importer alive (on the first actor, like `missing_textures`)
    so the Animation tab can scrub and play them later with vtkImporter.UpdateAtTimeValue(). Static geometry (the
    normal case) costs nothing extra: this only runs, and only keeps anything, when clips are actually found."""
    try:
        clips = _gltf_animation_clips(imp, path)
    except Exception:
        clips = []
    if not clips:
        return
    out[0]._gltf_anim_clips = clips
    out[0]._gltf_anim_rig = (imp, rw, ren)             # kept alive only as long as these actors are (prevents GC)
    out[0]._gltf_anim_actors = list(out)               # every actor this importer owns: StaticOn/Off must cover them all
    if any(c.get("skinned") for c in clips):
        out[0]._gltf_skin_bridge = _build_gltf_skin_bridge(path, out)


# ---------------------------------------------------------------------------
# Skinned glTF animation preview -- EXPERIMENTAL, unverified against a real rigged file (see MCP_REVIEW... or ask).
#
# vtkGLTFImporter (what the rest of this file, and the plain node-animation path in viewer_gltfanim.py, loads
# everything through) moves a skeleton's joint *nodes* on playback but never re-skins the mesh to follow them --
# a documented VTK limitation, not a bug in this codebase. vtkGLTFReader is a different, lower-level VTK class
# that *does* compute skin/morph deformation (in C++, on the CPU) when asked, via SetApplyDeformationsToGeometry
# -- it just doesn't know about materials, textures, cameras or lights, so it can't replace the importer outright.
#
# The bridge below runs both over the same file: the importer's actors stay exactly as they are (materials and
# all), and for a skinned clip only, the reader supplies the deformed point/normal positions for the parts that
# move, each preview frame, by swapping them onto the importer-made actors' existing polydata in place.
#
# What's genuinely unverified here (no real VTK install in this sandbox -- see the project's usual caveat for any
# VTK/USD-specific code): whether the reader's per-node block order/count lines up with the importer's per-actor
# order the way _match_gltf_skin_blocks assumes, whether EnableAnimation/UpdateTimeStep behave as documented on
# the pinned vtk>=9.7.2,<9.8, and whether swapped-in normals look right without a full vtkPolyDataNormals re-run.
# _build_gltf_skin_bridge is deliberately conservative: anything it can't match with confidence, it leaves out
# rather than guessing, so a bad match shows as "that part doesn't move" rather than the wrong part moving.
# ---------------------------------------------------------------------------
def _iter_polydata_blocks(data_obj):
    """Yield (name_or_None, vtkPolyData) for every polydata leaf of a (possibly nested) composite dataset, such as
    the vtkMultiBlockDataSet a vtkGLTFReader produces -- one leaf per glTF node/primitive, in the reader's own
    traversal order. Composite-vs-leaf is told apart by duck type (GetNumberOfBlocks/GetBlock), the same way
    `_mapper_data` ducks its way to a mapper's input elsewhere in this file, rather than isinstance(..., vtkPolyData)
    -- vtkPolyData itself has no GetNumberOfBlocks, so this is also what real VTK's own classes look like."""
    if data_obj is None:
        return
    get_n = getattr(data_obj, "GetNumberOfBlocks", None)
    get_block = getattr(data_obj, "GetBlock", None)
    if get_n is None or get_block is None:
        yield None, data_obj                      # already a leaf (vtkPolyData or equivalent)
        return
    try:
        n = int(get_n())
    except Exception:
        return
    for i in range(n):
        try:
            blk = get_block(i)
        except Exception:
            continue
        if blk is None:
            continue
        name = None
        try:
            meta = data_obj.GetMetaData(i)
            if meta is not None and meta.Has(vtkCompositeDataSet.NAME()):
                name = meta.Get(vtkCompositeDataSet.NAME())
        except Exception:
            pass
        if getattr(blk, "GetNumberOfBlocks", None) is None:
            yield name, blk
        else:
            for sub_name, sub_pd in _iter_polydata_blocks(blk):
                yield (sub_name or name), sub_pd


def _match_gltf_skin_blocks(actors: list, blocks: list) -> dict:
    """{actor_index: block_index}, matching each importer-made actor to the reader block holding the same mesh.

    VTK gives no direct node-id back from either side, so this goes by the one signal that's cheap and almost
    always discriminating: a primitive's point count, which is fixed by the glTF accessors both the importer and
    the reader parse from the same file, so it's identical on both sides for the same primitive. An actor is only
    matched when exactly one unclaimed block shares its point count -- a tie (two parts with the same vertex
    count) is left unmatched rather than guessed, since showing the wrong part deform would be worse than showing
    neither."""
    by_count: dict = {}
    for bi, (_name, pd) in enumerate(blocks):
        try:
            n = int(pd.GetNumberOfPoints())
        except Exception:
            continue
        if n > 0:
            by_count.setdefault(n, []).append(bi)
    out = {}
    used = set()
    for ai, a in enumerate(actors):
        m = a.GetMapper() if hasattr(a, "GetMapper") else None
        pd = _mapper_data(m) if m is not None else None
        if pd is None:
            continue
        try:
            n = int(pd.GetNumberOfPoints())
        except Exception:
            continue
        candidates = [bi for bi in by_count.get(n, []) if bi not in used]
        if len(candidates) == 1:
            out[ai] = candidates[0]
            used.add(candidates[0])
    return out


def _rigid_align(src: np.ndarray, dst: np.ndarray):
    """The least-squares rotation+translation (no scale/reflection) that best maps `src` onto `dst`, point i to
    point i (Kabsch algorithm). Returns (R (3x3), t (3,)) with dst[i] ~= src[i] @ R.T + t, or None if there aren't
    enough points to determine one.

    This exists because vtkGLTFReader's deformed output and vtkGLTFImporter's static rest-pose actors turned out
    (confirmed against real rigged files -- see the commit this landed in) to disagree about the mesh's base
    orientation by a fixed rotation per file/mesh, even though both parse the same accessors in the same order --
    almost certainly a root/armature transform one of the two VTK classes composes into its output and the other
    doesn't. Rather than guess which, and where, this computes the actual discrepancy directly: at build time
    (before any animation is enabled) the reader's own rest-pose points are compared, index-for-index, against the
    already-correct rest-pose points the importer produced for the same actor, and the one-time rotation that
    reconciles them is kept and applied to every later posed frame. A real coordinate-convention mismatch is
    exactly rigid (no stretch), so this fit is exact, not approximate, whatever the underlying cause turns out to
    be -- and it self-corrects if a future VTK version changes which one applies the extra transform."""
    if src.shape[0] < 3 or src.shape != dst.shape:
        return None
    src_c, dst_c = src.mean(axis=0), dst.mean(axis=0)
    h = (src - src_c).T @ (dst - dst_c)
    try:
        u, _s, vt = np.linalg.svd(h)
    except np.linalg.LinAlgError:
        return None
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    t = dst_c - r @ src_c
    return r, t


def _build_gltf_skin_bridge(path: str, actors: list):
    """Build the reader side of the skin bridge for a file with at least one skinned clip. Returns None (meaning:
    stay disabled, exactly like before this feature existed) if the reader can't be built or nothing can be
    matched with confidence."""
    try:
        reader = vtkGLTFReader()
        reader.SetFileName(path)
        reader.ApplyDeformationsToGeometryOn()
        reader.SetFrameRate(60)
        reader.Update()
    except Exception:
        return None
    try:
        blocks = list(_iter_polydata_blocks(reader.GetOutputDataObject(0)))        # the reader's own rest pose:
    except Exception:                                                            # nothing has been enabled yet
        return None
    if not blocks:
        return None
    mapping = _match_gltf_skin_blocks(actors, blocks)
    if not mapping:
        return None
    rest, align = {}, {}
    for ai, bi in mapping.items():
        pd = _mapper_data(actors[ai].GetMapper())
        if pd is None:
            continue
        pts = pd.GetPoints()
        # The whole rest-pose dataset is captured here, not just points/normals -- posing only ever touches
        # points and normals (see pose_gltf_skin_bridge), but restoring the *entire* polydata (TCoords, any vertex
        # colours, field data, everything) guarantees the part is bit-for-bit back to how it was, rather than
        # relying on an assumption about exactly which arrays posing could have disturbed.
        try:
            rest_pd = pd.NewInstance()
            rest_pd.DeepCopy(pd)
        except Exception:
            continue                            # can't safely capture this part's rest pose: leave it out, don't guess
        rest[ai] = rest_pd
        try:
            if pts is not None:
                actor_np = numpy_support.vtk_to_numpy(pts.GetData())
                reader_np = numpy_support.vtk_to_numpy(blocks[bi][1].GetPoints().GetData())
                fit = _rigid_align(np.asarray(reader_np, dtype=np.float64), np.asarray(actor_np, dtype=np.float64))
                if fit is not None:
                    align[ai] = fit
        except Exception:
            pass
    return {"reader": reader, "mapping": mapping, "actors": actors, "rest": rest, "align": align, "enabled": set()}


def pose_gltf_skin_bridge(bridge: dict, clip_index: int, t: float) -> bool:
    """Deform the bridged actors to time `t` (seconds from the clip's own start) of animation `clip_index`. Returns
    whether anything was actually posed, so a caller can fall back cleanly if not."""
    if not bridge:
        return False
    reader = bridge["reader"]
    try:
        if clip_index not in bridge["enabled"]:
            for i in bridge["enabled"]:
                reader.DisableAnimation(i)       # one clip at a time, same reasoning as the node-animation path
            reader.EnableAnimation(clip_index)
            bridge["enabled"] = {clip_index}
        reader.UpdateTimeStep(float(t))
        blocks = list(_iter_polydata_blocks(reader.GetOutputDataObject(0)))
    except Exception:
        return False
    posed_any = False
    align = bridge.get("align") or {}
    for ai, bi in bridge["mapping"].items():
        if bi >= len(blocks):
            continue
        _name, src = blocks[bi]
        dst = _mapper_data(bridge["actors"][ai].GetMapper())
        if dst is None:
            continue
        src_pts = src.GetPoints()
        dst_pts = dst.GetPoints()
        if src_pts is None or dst_pts is None or src_pts.GetNumberOfPoints() != dst_pts.GetNumberOfPoints():
            continue                             # a deformed point count must equal the rest-pose count; if not, skip this part
        fit = align.get(ai)
        if fit is not None:
            r, tr = fit
            try:
                pos = numpy_support.vtk_to_numpy(src_pts.GetData())
                pos = np.asarray(pos, dtype=np.float64) @ r.T + tr
                dst_pts.SetData(numpy_support.numpy_to_vtk(pos.astype(np.float32), deep=True))
            except Exception:
                dst_pts.DeepCopy(src_pts)         # fall back to the raw (possibly mis-oriented) points rather than drop the frame
        else:
            dst_pts.DeepCopy(src_pts)             # no alignment could be fit for this part: use the reader's points as-is
        dst_pts.Modified()
        src_norm = src.GetPointData().GetNormals()
        dst_norm = dst.GetPointData().GetNormals()
        if src_norm is not None and dst_norm is not None and src_norm.GetNumberOfTuples() == dst_norm.GetNumberOfTuples():
            if fit is not None:
                try:
                    nrm = numpy_support.vtk_to_numpy(src_norm)
                    nrm = np.asarray(nrm, dtype=np.float64) @ fit[0].T      # rotation only -- normals don't translate
                    dst_norm.DeepCopy(numpy_support.numpy_to_vtk(nrm.astype(np.float32), deep=True))
                except Exception:
                    dst_norm.DeepCopy(src_norm)
            else:
                dst_norm.DeepCopy(src_norm)
            dst_norm.Modified()
        dst.Modified()
        posed_any = True
    return posed_any


def restore_gltf_skin_bridge(bridge: dict) -> None:
    """Put every bridged actor back to its rest pose (called when the preview stops or the model changes)."""
    if not bridge:
        return
    for ai, rest_pd in bridge.get("rest", {}).items():
        dst = _mapper_data(bridge["actors"][ai].GetMapper())
        if dst is None or rest_pd is None:
            continue
        dst.DeepCopy(rest_pd)                   # the whole dataset, not just points/normals -- see _build_gltf_skin_bridge
        dst.Modified()
    try:
        for i in bridge.get("enabled", ()):
            bridge["reader"].DisableAnimation(i)
    except Exception:
        pass
    bridge["enabled"] = set()


def load_scene(path: str) -> list:
    """The actors of a model. When it names picture files that are not there, the model is still shown without those
    pictures, and the first actor carries `missing_textures` (their names) so the window can say so."""
    _tls.log_pos = _log_size()
    _tls.missing_textures = []
    actors = _load_scene(path)
    missing = list(getattr(_tls, "missing_textures", []))
    if actors and missing:
        try:
            actors[0].missing_textures = missing
        except Exception:
            pass
    return actors


def _load_scene(path: str) -> list:
    with _glb_compat(path) as p:
        ext = asset_ext(p)
        can_import = vtkGLTFImporter is not None and (
            ext in (".gltf", ".glb")
            or (ext == ".obj" and Path(p).with_suffix(".mtl").exists()))
        if can_import:
            try:
                actors = _import_actors(p, ext)
                if actors:
                    return actors
            except Exception:
                pass                              # fall back to untextured mesh
        if ext in VRML:
            try:
                actors = _vrml_actors(p)
                if actors:
                    return actors
            except Exception:
                pass                              # load_any reports the detailed error
        if ext in USD:
            try:
                actors = _usd_actors(p)
                if actors:
                    return actors
            except Exception:
                pass                              # load_any reports the detailed error
        elif ext in ASSIMP:
            try:
                actors = _assimp_actors(p)
                if actors:
                    return actors
            except Exception:
                pass                              # load_any reports the detailed error
        pd = load_any(p)
        a = make_actor(pd)
        a._plain = True                              # no material came with the file: the Parts panel's default material can be applied
        a._cad = ext in CAD
        a._cad_facts = cad_facts_of(pd) if a._cad else None       # exact area and volume of the CAD solid, when the reader gave them
        return [a]


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------
def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
