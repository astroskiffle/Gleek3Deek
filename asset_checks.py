"""Delivery checks on a glTF / GLB file: problems that are not wrong geometry but make a model look wrong somewhere.

Each came up for real on one model (a 3.5M-triangle scan reduced to 250k triangles in Blender):
- jpeg_chroma: a colour JPEG saved with its colour at half resolution (4:2:0). Every UV island smaller than a few texels loses
  its colour and turns greyish (a pale purple hatch on that model).
- uv_padding: the texture has nothing painted just outside the UV islands, so filtering and mipmaps pull in the empty colour at
  seams (dark or coloured lines along UV seams, worse when the model is small on screen).
- emissive_unused: one material with an emissive map shared by parts that only ever sample its black areas.
- node_scale: positions stored very large and scaled down by the node (or the other way round).
- uv_degenerate: triangles whose UVs have no area (one texel smeared over the whole triangle).

Also here: round-trip checks (check_roundtrip), for a model that went out to another tool (for example a Blender MCP
clean-up/regeneration pass -- see gleek_copy_models' move option) and came back. These compare two files instead of
reading one, for problems a visual diff alone would miss because they don't show up as a pixel difference in a
default render: a dropped skin or animation (only noticed once you preview it -- the exact shape of the embedded
animation bug this project hit once already), a texture channel no material has anymore, an unexpected material or
triangle count jump, a changed root-level orientation, or a flipped alpha/double-sided flag.

Pure: reads the file itself (json, struct, numpy, Pillow), no viewer, Qt or VTK, so it is easy to test. Only glTF and GLB for now:
other formats get a note saying the checks were skipped."""
from __future__ import annotations

import base64
import io
import json
import math
import os
import struct

import numpy as np

GLB_MAGIC = 0x46546C67
MAX_JSON = 64 * 1024 * 1024
RASTER = 1024                  # the padding check works on a picture of the UV layout at most this size
PAD_RING = 2                   # texels just outside each island that should carry the island's colour
PAD_EMPTY_SHARE = 0.4          # this share of the ring showing the texture's empty colour = no padding
EMISSIVE_LIT = 8               # an emissive texel above this (0-255) is a glow, below it JPEG noise
SCALE_LOW, SCALE_HIGH = 0.01, 100.0
DEGENERATE_SHARE = 0.005       # report UV-less triangles from half a percent of a mesh's triangles

_COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}
_WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


# ----------------------------------------------------------------------------------------------- reading the file

class Gltf:
    """The JSON of a glTF or GLB and a way to read its buffers and images."""

    def __init__(self, path: str):
        self.path = path
        self.folder = os.path.dirname(os.path.abspath(path))
        self.bin = None
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) == 12 and struct.unpack("<I", head[:4])[0] == GLB_MAGIC:
                n, kind = struct.unpack("<II", fh.read(8))
                if kind != 0x4E4F534A or n > MAX_JSON:
                    raise ValueError("not a readable GLB (no JSON chunk)")
                self.doc = json.loads(fh.read(n))
                more = fh.read(8)
                if len(more) == 8:
                    m, kind = struct.unpack("<II", more)
                    if kind == 0x004E4942:
                        self.bin = fh.read(m)
            else:
                fh.seek(0)
                data = fh.read(MAX_JSON + 1)
                if len(data) > MAX_JSON:
                    raise ValueError("the glTF file is too large to check")
                self.doc = json.loads(data.decode("utf-8-sig"))
        self._buffers = {}

    def buffer(self, i: int) -> bytes:
        if i not in self._buffers:
            b = self.doc["buffers"][i]
            uri = b.get("uri")
            if uri is None:
                data = self.bin or b""
            else:
                data = self._uri(uri)
            self._buffers[i] = data
        return self._buffers[i]

    def _uri(self, uri: str) -> bytes:
        if uri.startswith("data:"):
            return base64.b64decode(uri.split(",", 1)[1])
        from urllib.parse import unquote
        p = os.path.normpath(os.path.join(self.folder, unquote(uri)))
        with open(p, "rb") as fh:
            return fh.read()

    def view(self, i: int) -> bytes:
        bv = self.doc["bufferViews"][i]
        b = self.buffer(bv.get("buffer", 0))
        o = bv.get("byteOffset", 0)
        return b[o:o + bv["byteLength"]]

    def accessor(self, i: int) -> np.ndarray:
        """An accessor as float64 rows (normalised integers turned into 0..1)."""
        a = self.doc["accessors"][i]
        comp, k, n = a["componentType"], _WIDTH[a["type"]], a["count"]
        dt = np.dtype(_COMP[comp]).newbyteorder("<")
        if "bufferView" not in a:
            return np.zeros((n, k))
        bv = self.doc["bufferViews"][a["bufferView"]]
        raw = self.view(a["bufferView"])
        off = a.get("byteOffset", 0)
        stride = bv.get("byteStride") or dt.itemsize * k
        if stride == dt.itemsize * k:
            out = np.frombuffer(raw, dt, n * k, off).reshape(n, k).astype(np.float64)
        else:
            rows = np.frombuffer(raw, np.uint8, (n - 1) * stride + dt.itemsize * k, off)
            idx = (np.arange(n)[:, None] * stride + np.arange(dt.itemsize * k)[None, :])
            out = rows[idx].copy().view(dt).reshape(n, k).astype(np.float64)
        if a.get("normalized") and comp in _NORM:
            out = np.maximum(out / _NORM[comp], -1.0)
        return out

    def image_bytes(self, i: int) -> tuple:
        """(bytes, mime type) of image i."""
        im = self.doc["images"][i]
        if "bufferView" in im:
            return self.view(im["bufferView"]), im.get("mimeType", "")
        uri = im.get("uri", "")
        mime = im.get("mimeType") or ("image/jpeg" if uri.lower().split("?")[0].endswith((".jpg", ".jpeg")) else
                                      "image/png" if uri.lower().endswith(".png") else "")
        if uri.startswith("data:"):
            mime = uri[5:].split(";", 1)[0] or mime
        return self._uri(uri), mime

    def texture_image(self, texinfo) -> int | None:
        """The image number behind a material's texture slot, or None."""
        if not isinstance(texinfo, dict) or "index" not in texinfo:
            return None
        try:
            t = self.doc["textures"][texinfo["index"]]
        except (KeyError, IndexError, TypeError):
            return None
        src = t.get("source")
        if src is None:                                     # an image only in an extension (WebP, KTX2)
            for ext in (t.get("extensions") or {}).values():
                if isinstance(ext, dict) and "source" in ext:
                    return ext["source"]
        return src


def _primitives(g: Gltf):
    """(mesh number, mesh name, primitive) for every primitive."""
    for mi, m in enumerate(g.doc.get("meshes", [])):
        for pr in m.get("primitives", []):
            if pr.get("mode", 4) == 4:                      # triangles only
                yield mi, m.get("name") or f"mesh {mi}", pr


def _faces(g: Gltf, pr, n_verts: int) -> np.ndarray:
    if "indices" in pr:
        f = g.accessor(pr["indices"]).astype(np.int64).reshape(-1)
    else:
        f = np.arange(n_verts, dtype=np.int64)
    f = f[: len(f) // 3 * 3].reshape(-1, 3)
    return f[(f < n_verts).all(axis=1)]


def _uv(g: Gltf, pr, texinfo) -> np.ndarray | None:
    k = int((texinfo or {}).get("texCoord", 0))
    a = pr.get("attributes", {}).get(f"TEXCOORD_{k}")
    return None if a is None else g.accessor(a)[:, :2]


def _image_array(data: bytes, max_side: int | None = None) -> np.ndarray | None:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if max_side and im.format == "JPEG":
            im.draft("RGB", (max_side, max_side))           # decode a big JPEG at a smaller size straight away
        im = im.convert("RGB")
        if max_side and max(im.size) > max_side:
            s = max_side / max(im.size)
            im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.NEAREST)
        return np.asarray(im)
    except Exception:
        return None


# ----------------------------------------------------------------------------------------------- the checks

def jpeg_subsampling(data: bytes) -> str | None:
    """'4:2:0', '4:2:2' or '4:4:4' for a colour JPEG (from its frame header), None if not a colour JPEG or unreadable."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker == 0xFF:
            i += 1
            continue
        if i + 4 > len(data):
            return None
        seg = struct.unpack(">H", data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            p = i + 4
            if p + 6 > len(data):
                return None
            ncomp = data[p + 5]
            if ncomp != 3:
                return None
            samp = [data[p + 6 + 3 * c + 1] for c in range(3)]
            (yh, yv), (ch, cv) = (samp[0] >> 4, samp[0] & 15), (samp[1] >> 4, samp[1] & 15)
            if (yh, yv) == (ch, cv):
                return "4:4:4"
            if yh == 2 * ch and yv == 2 * cv:
                return "4:2:0"
            if yh == 2 * ch and yv == cv:
                return "4:2:2"
            return f"{yh}x{yv}:{ch}x{cv}"
        if marker == 0xDA:                                   # start of scan: the header is behind us
            return None
        i += 2 + seg
    return None


def _uses(g: Gltf):
    """{image number: set of roles} over every material slot."""
    out = {}
    for m in g.doc.get("materials", []):
        pb = m.get("pbrMetallicRoughness") or {}
        for role, ti in (("base colour", pb.get("baseColorTexture")), ("emissive", m.get("emissiveTexture")),
                         ("roughness/metal", pb.get("metallicRoughnessTexture")), ("normal", m.get("normalTexture")),
                         ("occlusion", m.get("occlusionTexture"))):
            im = g.texture_image(ti)
            if im is not None:
                out.setdefault(im, set()).add(role)
    return out


def check_jpeg_chroma(g: Gltf) -> list:
    found = []
    for im, roles in sorted(_uses(g).items()):
        colour = roles & {"base colour", "emissive"}
        if not colour:
            continue
        try:
            data, mime = g.image_bytes(im)
        except (OSError, KeyError, IndexError, ValueError):
            continue
        sub = jpeg_subsampling(data)
        if sub and sub != "4:4:4":
            name = g.doc["images"][im].get("name") or g.doc["images"][im].get("uri") or f"image {im}"
            found.append({"check": "jpeg_chroma", "level": "warn",
                          "message": f"{', '.join(sorted(colour))} texture '{name}' is a JPEG with its colour at reduced resolution "
                                     f"({sub}): small UV islands and thin details lose their colour and look greyish. Save it at "
                                     "full colour resolution (4:4:4), or as PNG.",
                          "details": {"image": im, "name": name, "subsampling": sub, "roles": sorted(roles)}})
    return found


def _rasterise(tris_uv: np.ndarray, w: int, h: int) -> np.ndarray:
    """A coverage picture (h x w bool) of UV triangles (N x 3 x 2, glTF UVs: v runs down the picture)."""
    from PIL import Image, ImageDraw
    mask = np.zeros((h, w), bool)
    if len(tris_uv) == 0:
        return mask
    shift = tris_uv.min(axis=1)                              # tiling UVs are folded into the picture, each triangle whole
    p = (tris_uv - np.floor(shift)[:, None, :]) * np.array([w, h])
    size = np.ptp(p, axis=1).max(axis=1)
    small = size <= 3.0
    # small triangles: their corners, edge middles and middle, as texels
    if small.any():
        q = p[small]
        pts = [q[:, 0], q[:, 1], q[:, 2], (q[:, 0] + q[:, 1]) / 2, (q[:, 1] + q[:, 2]) / 2, (q[:, 0] + q[:, 2]) / 2, q.mean(axis=1)]
        pts = np.concatenate(pts)
        x = np.floor(pts[:, 0]).astype(np.int64) % w
        y = np.floor(pts[:, 1]).astype(np.int64) % h
        mask[y, x] = True
    big = p[~small]
    if len(big):
        img = Image.new("1", (w, h), 0)
        d = ImageDraw.Draw(img)
        for t in big:
            for ox in (0.0, -w, w):                          # a triangle hanging over an edge is drawn wrapped too
                for oy in (0.0, -h, h):
                    tt = t + (ox, oy)
                    if tt[:, 0].max() < 0 or tt[:, 0].min() > w or tt[:, 1].max() < 0 or tt[:, 1].min() > h:
                        continue
                    d.polygon([tuple(v) for v in tt], fill=1)
        mask |= np.asarray(img, bool)
    return mask


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    for _ in range(r):
        o = out.copy()
        o[1:] |= out[:-1]
        o[:-1] |= out[1:]
        o[:, 1:] |= out[:, :-1]
        o[:, :-1] |= out[:, 1:]
        out = o
    return out


def check_uv_padding(g: Gltf) -> list:
    """For each base-colour image: do the texels just outside the UV islands carry colour, or the texture's empty colour?"""
    found = []
    by_image = {}
    for mat_i, m in enumerate(g.doc.get("materials", [])):
        ti = (m.get("pbrMetallicRoughness") or {}).get("baseColorTexture")
        im = g.texture_image(ti)
        if im is not None:
            by_image.setdefault(im, []).append((mat_i, ti))
    for im, mats in sorted(by_image.items()):
        try:
            data, _mime = g.image_bytes(im)
        except (OSError, KeyError, IndexError, ValueError):
            continue
        pic = _image_array(data, RASTER)
        if pic is None:
            continue
        h, w = pic.shape[:2]
        tris = []
        for _mi, _name, pr in _primitives(g):
            hit = [ti for mat_i, ti in mats if pr.get("material") == mat_i]
            if not hit:
                continue
            uv = _uv(g, pr, hit[0])
            if uv is None:
                continue
            f = _faces(g, pr, len(uv))
            tris.append(uv[f])
        if not tris:
            continue
        cover = _rasterise(np.concatenate(tris), w, h)
        far = ~_dilate(cover, 6)
        if far.mean() < 0.01:                                # the islands fill the picture: nothing to bleed in
            continue
        q = (pic.astype(np.int16) // 16)                     # the empty colour: the commonest colour well away from the islands
        keys = (q[..., 0] * 256 + q[..., 1] * 16 + q[..., 2])[far]
        empty = int(np.bincount(keys.ravel()).argmax())
        allk = q[..., 0] * 256 + q[..., 1] * 16 + q[..., 2]
        empty_share_far = float((keys == empty).mean())
        if empty_share_far < 0.5:                            # no single empty colour (the space was filled in): fine
            continue
        ring = _dilate(cover, PAD_RING) & ~cover
        if ring.sum() < 50:
            continue
        share = float((allk[ring] == empty).mean())
        if share >= PAD_EMPTY_SHARE:
            name = g.doc["images"][im].get("name") or g.doc["images"][im].get("uri") or f"image {im}"
            rgb = [int(x) * 16 + 8 for x in (empty // 256, (empty // 16) % 16, empty % 16)]
            found.append({"check": "uv_padding", "level": "warn",
                          "message": f"base colour texture '{name}': the UV islands have little or no padding ({round(share * 100)}% of "
                                     f"the texels just outside them show the empty colour, about rgb{tuple(rgb)}). Texture filtering "
                                     "and mipmaps pull that colour in along UV seams (thin lines, worse when the model is small on "
                                     "screen). Extend each island's colour a few texels outward (bake margin or dilation).",
                          "details": {"image": im, "name": name, "ring_empty_share": round(share, 3), "empty_rgb": rgb,
                                      "checked_at": [w, h]}})
    return found


def check_emissive(g: Gltf) -> list:
    """Meshes whose material has an emissive map that is black everywhere they sample it."""
    found = []
    cache = {}
    dark, lit, total = [], 0, 0
    for _mi, name, pr in _primitives(g):
        mats = g.doc.get("materials", [])
        mat_i = pr.get("material")
        if not isinstance(mat_i, int) or not 0 <= mat_i < len(mats):
            continue
        m = mats[mat_i]
        ti = m.get("emissiveTexture")
        im = g.texture_image(ti)
        if im is None or max([float(x) for x in (m.get("emissiveFactor") or [0, 0, 0])] or [0]) <= 0:
            continue
        if im not in cache:
            try:
                cache[im] = _image_array(g.image_bytes(im)[0], 2048)
            except (OSError, KeyError, IndexError, ValueError):
                cache[im] = None
        tex = cache[im]
        uv = _uv(g, pr, ti)
        if tex is None or uv is None:
            continue
        total += 1
        f = _faces(g, pr, len(uv))
        pts = np.concatenate([uv, uv[f].mean(axis=1)]) if len(f) else uv
        h, w = tex.shape[:2]
        x = np.clip(np.floor((pts[:, 0] % 1.0) * w).astype(np.int64), 0, w - 1)
        y = np.clip(np.floor((pts[:, 1] % 1.0) * h).astype(np.int64), 0, h - 1)
        best = 0
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                best = max(best, int(tex[np.clip(y + dy, 0, h - 1), np.clip(x + dx, 0, w - 1)].max()))
        if best > EMISSIVE_LIT:
            lit += 1
        else:
            dark.append(name)
    if dark:
        names = sorted(set(dark))
        found.append({"check": "emissive_unused", "level": "info",
                      "message": f"{len(dark)} of {total} meshes with an emissive map only sample its black areas ({', '.join(names[:8])}"
                                 f"{', ...' if len(names) > 8 else ''}). Harmless here, but some renderers treat every one of them as a "
                                 "light (slower), so a material without emission for those parts is tidier.",
                      "details": {"dark_meshes": names[:100], "lit_meshes": lit, "meshes_with_emissive_map": total}})
    return found


def check_node_scale(g: Gltf) -> list:
    found = []
    odd = []
    for i, n in enumerate(g.doc.get("nodes", [])):
        s = n.get("scale")
        if s and len(s) == 3:
            k = max(abs(float(x)) for x in s)
            if k and (k < SCALE_LOW or k > SCALE_HIGH):
                odd.append((n.get("name") or f"node {i}", k))
    if odd:
        k = odd[0][1]
        big = 0.0
        for _mi, _name, pr in _primitives(g):
            a = pr.get("attributes", {}).get("POSITION")
            if a is not None:
                acc = g.doc["accessors"][a]
                if "max" in acc and "min" in acc:
                    big = max(big, max(abs(float(x)) for x in acc["max"] + acc["min"]))
        found.append({"check": "node_scale", "level": "info",
                      "message": f"{len(odd)} node{'s' if len(odd) != 1 else ''} scale their mesh by {k:.3g} (e.g. '{odd[0][0]}'): the "
                                 f"positions are stored {1 / k:.3g} times {'larger' if k < 1 else 'smaller'} than they are shown"
                                 f"{f' (up to {big:.4g} units)' if big else ''}. Fine for Gleek3Deek, but some tools ignore node scale or "
                                 "lose precision; apply the scale in the modelling program before export to be safe.",
                      "details": {"nodes": [n for n, _k in odd[:50]], "scale": k, "largest_position": big or None}})
    return found


def check_uv_degenerate(g: Gltf) -> list:
    rows = []
    for _mi, name, pr in _primitives(g):
        uv = pr.get("attributes", {}).get("TEXCOORD_0")
        if uv is None:
            continue
        u = g.accessor(uv)[:, :2]
        f = _faces(g, pr, len(u))
        if not len(f):
            continue
        a = u[f[:, 1]] - u[f[:, 0]]
        b = u[f[:, 2]] - u[f[:, 0]]
        area = np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
        n = int((area < 1e-12).sum())
        if n and n >= DEGENERATE_SHARE * len(f):
            rows.append((name, n, len(f)))
    if not rows:
        return []
    rows.sort(key=lambda r: -r[1] / r[2])
    return [{"check": "uv_degenerate", "level": "info",
             "message": f"{len(rows)} mesh{'es' if len(rows) != 1 else ''} have triangles whose UVs have no area (one texel smeared "
                        f"over the triangle), most in '{rows[0][0]}' ({rows[0][1]} of {rows[0][2]}). Usually stretched or collapsed "
                        "UVs after simplifying; re-unwrap or relax those areas if they show.",
             "details": {"meshes": [{"mesh": r[0], "triangles": r[1], "of": r[2]} for r in rows[:50]]}}]


# ----------------------------------------------------------------------------------------------- the round-trip checks

_ROLE_SLOTS = {
    "base colour": lambda m: (m.get("pbrMetallicRoughness") or {}).get("baseColorTexture"),
    "roughness/metal": lambda m: (m.get("pbrMetallicRoughness") or {}).get("metallicRoughnessTexture"),
    "normal": lambda m: m.get("normalTexture"),
    "occlusion": lambda m: m.get("occlusionTexture"),
    "emissive": lambda m: m.get("emissiveTexture"),
}


def _material_roles(m: dict) -> set:
    """Which texture roles a material slot uses, straight from the material's own JSON -- no image needs to load."""
    return {role for role, get in _ROLE_SLOTS.items() if get(m)}


def _anim_summary(g: Gltf) -> dict:
    skins, anims = g.doc.get("skins", []), g.doc.get("animations", [])
    return {"skins": len(skins), "animations": len(anims),
            "channels": sum(len(a.get("channels", [])) for a in anims),
            "joints": sum(len(s.get("joints", [])) for s in skins)}


def check_roundtrip_animation(before: Gltf, after: Gltf) -> list:
    """A skin or animation present before and gone (or much smaller) after."""
    b, a = _anim_summary(before), _anim_summary(after)
    if (b["skins"] or b["animations"]) and not (a["skins"] or a["animations"]):
        return [{"check": "roundtrip_animation_dropped", "level": "warn",
                 "message": f"the original has {b['skins']} skin(s) and {b['animations']} animation(s) "
                            f"({b['channels']} channel(s) driving {b['joints']} joint(s)), but the regenerated file has "
                            "none at all. This often only shows up once you preview the clip, not in a still picture -- "
                            "check whether the round trip was meant to keep the rig/animation (a modifier applied, or "
                            "the exporter not told to include it).",
                 "details": {"before": b, "after": a}}]
    if b["channels"] and a["channels"] and a["channels"] < b["channels"] * 0.5:
        return [{"check": "roundtrip_animation_shrunk", "level": "info",
                 "message": f"the original had {b['channels']} animation channel(s) across {b['animations']} clip(s); "
                            f"the regenerated file only has {a['channels']}. Some clips or bones may have been lost -- "
                            "worth previewing the animation to confirm it still looks right.",
                 "details": {"before": b, "after": a}}]
    return []


def check_roundtrip_texture_channels(before: Gltf, after: Gltf) -> list:
    """A texture role (normal, occlusion, emissive, ...) used somewhere before, used nowhere after."""
    def roles(g):
        mats = g.doc.get("materials", [])
        return set().union(*(_material_roles(m) for m in mats)) if mats else set()
    before_roles, after_roles = roles(before), roles(after)
    lost = before_roles - after_roles
    if not lost:
        return []
    return [{"check": "roundtrip_texture_channel_dropped", "level": "warn",
             "message": f"the original used {', '.join(sorted(lost))} somewhere, but no material in the regenerated "
                        "file has it anymore. Confirm this wasn't dropped by the exporter's channel settings.",
             "details": {"before_roles": sorted(before_roles), "after_roles": sorted(after_roles), "lost": sorted(lost)}}]


def _counts(g: Gltf) -> dict:
    """Materials, meshes, primitives and an approximate triangle count, from accessor metadata alone (no buffer reads)."""
    meshes = g.doc.get("meshes", [])
    prims, tris = 0, 0
    for m in meshes:
        for pr in m.get("primitives", []):
            prims += 1
            if pr.get("mode", 4) != 4:
                continue
            idx = pr.get("indices")
            a = idx if idx is not None else pr.get("attributes", {}).get("POSITION")
            if a is not None:
                try:
                    tris += g.doc["accessors"][a]["count"] // 3
                except (KeyError, IndexError, TypeError):
                    pass
    return {"materials": len(g.doc.get("materials", [])), "meshes": len(meshes), "primitives": prims, "triangles": tris}


def check_roundtrip_counts(before: Gltf, after: Gltf) -> list:
    """An unexplained jump in material count (a duplicated 'Wood.001') or triangle count (too much/too little change)."""
    b, a = _counts(before), _counts(after)
    found = []
    if b["materials"] and a["materials"] > b["materials"] * 1.5:
        found.append({"check": "roundtrip_material_count_jump", "level": "info",
                      "message": f"material count went from {b['materials']} to {a['materials']}. Blender's join/boolean "
                                 "operations sometimes duplicate a material (e.g. 'Wood.001') instead of reusing the "
                                 "original; worth a quick look for unintended duplicates.",
                      "details": {"before": b["materials"], "after": a["materials"]}})
    if b["triangles"] and a["triangles"]:
        ratio = a["triangles"] / b["triangles"]
        if ratio < 0.05 or ratio > 20:
            found.append({"check": "roundtrip_triangle_count_outlier", "level": "info",
                          "message": f"triangle count went from {b['triangles']:,} to {a['triangles']:,} ({ratio:.2g}x). "
                                     "Confirm this was the intended amount of simplification or added detail.",
                          "details": {"before": b["triangles"], "after": a["triangles"], "ratio": round(ratio, 3)}})
    return found


def _root_rotation_degrees(g: Gltf) -> float | None:
    """The largest rotation (degrees from identity) on a node with no parent, or None if there are no nodes to check."""
    nodes = g.doc.get("nodes", [])
    if not nodes:
        return None
    is_child = set()
    for n in nodes:
        is_child.update(n.get("children", []))
    best = 0.0
    for i, n in enumerate(nodes):
        if i in is_child:
            continue
        q = n.get("rotation")
        if not q or len(q) != 4:
            continue
        w = max(-1.0, min(1.0, abs(float(q[3]))))
        best = max(best, math.degrees(2 * math.acos(w)))
    return best


def check_roundtrip_orientation(before: Gltf, after: Gltf) -> list:
    """A root-level rotation that changed a lot -- often how an exporter corrects Blender's Z-up scene for glTF's
    Y-up convention, but worth a sanity check that the model still faces the right way."""
    b, a = _root_rotation_degrees(before), _root_rotation_degrees(after)
    if b is None or a is None or abs(a - b) <= 30:
        return []
    return [{"check": "roundtrip_orientation_changed", "level": "info",
             "message": f"the root-level rotation changed from about {b:.0f}\u00b0 to {a:.0f}\u00b0 between the original "
                        "and the regenerated file. Often just how Blender's exporter corrects for its Z-up scene "
                        "against glTF's Y-up convention, but worth confirming the model still faces the right way.",
             "details": {"before_degrees": round(b, 1), "after_degrees": round(a, 1)}}]


def check_roundtrip_alpha_doublesided(before: Gltf, after: Gltf) -> list:
    """A material, matched by name, that changed alpha mode or double-sided rendering."""
    bm = {m.get("name"): m for m in before.doc.get("materials", []) if m.get("name")}
    am = {m.get("name"): m for m in after.doc.get("materials", []) if m.get("name")}
    found = []
    for name in sorted(set(bm) & set(am)):
        b, a = bm[name], am[name]
        b_alpha, a_alpha = b.get("alphaMode", "OPAQUE"), a.get("alphaMode", "OPAQUE")
        b_ds, a_ds = bool(b.get("doubleSided")), bool(a.get("doubleSided"))
        if b_alpha != a_alpha:
            found.append({"check": "roundtrip_alpha_mode_changed", "level": "info",
                          "message": f"material '{name}' changed alpha mode from {b_alpha} to {a_alpha}. Confirm "
                                     "transparency/cutout still looks right.",
                          "details": {"material": name, "before": b_alpha, "after": a_alpha}})
        if b_ds != a_ds:
            found.append({"check": "roundtrip_double_sided_changed", "level": "info",
                          "message": f"material '{name}' {'gained' if a_ds else 'lost'} double-sided rendering. Confirm "
                                     "thin or open geometry using it still renders correctly from both sides.",
                          "details": {"material": name, "before": b_ds, "after": a_ds}})
    return found


ROUNDTRIP_CHECKS = (check_roundtrip_animation, check_roundtrip_texture_channels, check_roundtrip_counts,
                     check_roundtrip_orientation, check_roundtrip_alpha_doublesided)


def check_roundtrip(before_path: str, after_path: str) -> dict:
    """Compare a model before and after a round trip through another tool (for example Blender), for problems that a
    visual/pixel comparison alone would miss: a dropped skin or animation, a texture channel that vanished, an
    unexpected material or triangle count jump, a changed root-level orientation, or a flipped alpha/double-sided
    flag. {'findings': [...], 'ran': [...]}, or {'skipped': reason} if either file isn't glTF/GLB."""
    for label, p in (("before", before_path), ("after", after_path)):
        if os.path.splitext(p)[1].lower() not in (".gltf", ".glb"):
            return {"skipped": f"these checks read glTF and GLB files only (for now); the '{label}' file is not one", "findings": []}
    try:
        before = Gltf(before_path)
    except (OSError, ValueError) as e:
        return {"skipped": f"could not read the 'before' file for the checks: {e}", "findings": []}
    try:
        after = Gltf(after_path)
    except (OSError, ValueError) as e:
        return {"skipped": f"could not read the 'after' file for the checks: {e}", "findings": []}
    found, ran, failed = [], [], []
    for fn in ROUNDTRIP_CHECKS:
        name = fn.__name__.replace("check_roundtrip_", "")
        try:
            found += fn(before, after)
            ran.append(name)
        except Exception as e:                      # one damaged part of a file must not stop the other checks
            failed.append(f"{name}: {type(e).__name__}")
    order = {"warn": 0, "info": 1}
    found.sort(key=lambda f: order.get(f["level"], 2))
    out = {"findings": found, "ran": ran}
    if failed:
        out["could_not_run"] = failed
    return out


CHECKS = (check_jpeg_chroma, check_uv_padding, check_emissive, check_node_scale, check_uv_degenerate)


def check_file(path: str) -> dict:
    """The delivery checks for one model file: {'findings': [...], 'ran': [...]} or {'skipped': reason}."""
    if os.path.splitext(path)[1].lower() not in (".gltf", ".glb"):
        return {"skipped": "these checks read glTF and GLB files only (for now)", "findings": []}
    try:
        g = Gltf(path)
    except (OSError, ValueError) as e:
        return {"skipped": f"could not read the file for the checks: {e}", "findings": []}
    found, ran, failed = [], [], []
    for fn in CHECKS:
        name = fn.__name__.replace("check_", "")
        try:
            found += fn(g)
            ran.append(name)
        except Exception as e:                      # one damaged part of a file must not stop the other checks
            failed.append(f"{name}: {type(e).__name__}")
    order = {"warn": 0, "info": 1}
    found.sort(key=lambda f: order.get(f["level"], 2))
    out = {"findings": found, "ran": ran}
    if failed:
        out["could_not_run"] = failed
    return out
