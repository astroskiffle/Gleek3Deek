"""Texture a model that already has UVs with TRELLIS.2 through ComfyUI.

The model's mesh (positions, UVs, triangles) is written to a small .glb, a reference image is uploaded, and the
"Mesh Texturing" workflow of the ComfyUI-Trellis2 node pack paints a base colour map and a metallic / roughness map on
that mesh. TRELLIS.2 keeps the UVs it is given, so the two maps fit the original model unchanged.

No Qt or VTK in here: the dialog (texture_ai.py) gathers the mesh and applies the result; this file builds the files and
the workflow and talks to ComfyUI.
"""
from __future__ import annotations

import json
import os
import struct
import urllib.parse
import zlib
import uuid

import numpy as np

import comfy_client as cc

REQUIRED_NODES = ("Trellis2LoadModel", "Trellis2LoadMesh", "Trellis2LoadImageWithTransparency", "Trellis2MeshTexturing")
DEFAULT_MODEL = "visualbruno/TRELLIS.2-4B-FP8"
RESOLUTIONS = (512, 1024, 1536)
TEXTURE_SIZES = (1024, 2048, 4096)
DEFAULTS = {"model": DEFAULT_MODEL, "backend": "sdpa", "steps": 12, "guidance": 1.0, "resolution": 1024,
            "texture_size": 2048, "max_views": 4}

BASE_NODE, MR_NODE = "5", "6"                    # the two preview nodes whose images are the result


class TrellisError(cc.ComfyError):
    pass


def is_local(url: str) -> bool:
    """ComfyUI reads the mesh from a file path, so it has to run on this computer."""
    try:
        host = (urllib.parse.urlparse(cc.normalize_url(url)).hostname or "").lower()
    except cc.ComfyError:
        return False
    return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def check_nodes(base: str) -> str:
    """"" when the Trellis2 nodes are installed on the server, otherwise a sentence that says what is missing."""
    missing = []
    for n in REQUIRED_NODES:
        try:
            info = cc.get_json(base, f"/object_info/{n}")
        except cc.ComfyError:
            info = {}
        if n not in info:
            missing.append(n)
    if missing:
        return ("This ComfyUI does not have the ComfyUI-Trellis2 nodes (missing: " + ", ".join(missing) +
                "). Install visualbruno/ComfyUI-Trellis2 in it first.")
    return ""


def model_choices(base: str) -> list:
    """The model names the Trellis2 loader offers on this server (empty if it can't be read)."""
    try:
        spec = cc.get_json(base, "/object_info/Trellis2LoadModel")["Trellis2LoadModel"]["input"]["required"]["modelname"]
        return cc.combo_options(spec)
    except (KeyError, IndexError, TypeError, cc.ComfyError):
        return []


# ---- the mesh file -------------------------------------------------------------------------------------------------

def to_y_up(points: np.ndarray, up_axis: str) -> np.ndarray:
    """glTF is Y-up. A Z-up model is turned so its top points along +Y."""
    p = np.asarray(points, np.float32)
    if str(up_axis).upper() == "Z":
        return np.ascontiguousarray(np.stack([p[:, 0], p[:, 2], -p[:, 1]], axis=1))
    return np.ascontiguousarray(p)


def merge_meshes(parts) -> tuple:
    """Join several (points, uv, triangles) parts into one mesh: (points, uv, triangles) with the indices moved along."""
    pts, uvs, tris, base = [], [], [], 0
    for p, uv, t in parts:
        p = np.asarray(p, np.float64).reshape(-1, 3)
        pts.append(p)
        uvs.append(np.asarray(uv, np.float64).reshape(-1, 2))
        tris.append(np.asarray(t, np.int64).reshape(-1, 3) + base)
        base += len(p)
    if not pts:
        raise TrellisError("There is nothing to texture")
    return np.concatenate(pts), np.concatenate(uvs), np.concatenate(tris)


def uv_overlap(parts, grid: int = 512) -> float:
    """How much of the UV space the parts share, 0..1. Each part marks the texture cells its triangles cover (corners,
    edge middles and the centre are enough at this grid size); the result is the share of marked cells marked by more
    than one part. Parts that share one texture should be near 0; parts that each use the whole 0..1 square are near 1."""
    seen = np.zeros(grid * grid, np.int32)
    for uv, t in parts:
        uv = np.asarray(uv, np.float64).reshape(-1, 2)
        t = np.asarray(t, np.int64).reshape(-1, 3)
        if not len(t):
            continue
        c = uv[t]                                                    # (n, 3, 2)
        pts = [c[:, 0], c[:, 1], c[:, 2], c.mean(1), (c[:, 0] + c[:, 1]) / 2, (c[:, 1] + c[:, 2]) / 2,
               (c[:, 2] + c[:, 0]) / 2]
        p = np.concatenate(pts)
        ok = (p[:, 0] >= 0) & (p[:, 0] < 1) & (p[:, 1] >= 0) & (p[:, 1] < 1)
        p = p[ok]
        cells = np.unique((p[:, 1] * grid).astype(np.int64) * grid + (p[:, 0] * grid).astype(np.int64))
        seen[cells] += 1
    used = int((seen > 0).sum())
    return float((seen > 1).sum()) / used if used else 0.0


def _tiny_png() -> bytes:
    """A 2x2 white PNG, so the .glb carries a real texture slot (see write_glb)."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * 2 for _ in range(2))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def write_glb(path: str, points, uv_vup, tris) -> dict:
    """A bare .glb (one mesh: positions, UVs, triangle indices; no material) for ComfyUI to load.
    uv_vup uses V up (0,0 at the bottom left, as the viewer's UV layout does); glTF V runs down, so it is flipped here."""
    p = np.ascontiguousarray(points, np.float32).reshape(-1, 3)
    uv = np.asarray(uv_vup, np.float64).reshape(-1, 2)
    t = np.ascontiguousarray(tris, np.uint32).reshape(-1, 3)
    if len(p) != len(uv):
        raise TrellisError("The mesh has a different number of points and UVs")
    if len(t) == 0:
        raise TrellisError("The part has no triangles")
    tc = np.ascontiguousarray(np.stack([uv[:, 0], 1.0 - uv[:, 1]], axis=1), np.float32)
    png = _tiny_png()
    parts = [("pos", p.tobytes()), ("uv", tc.tobytes()), ("idx", t.tobytes()), ("png", png)]
    offs, blob = {}, b""
    for k, b in parts:
        offs[k] = len(blob)
        blob += b + b"\x00" * (-len(b) % 4)
    doc = {
        "asset": {"version": "2.0", "generator": "Gleek3Deek"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "mode": 4, "material": 0}]}],
        # a material with a (white) texture: without one, the loader inside ComfyUI-Trellis2 can drop the UVs and
        # unwrap the mesh again, and the maps it returns would then belong to a different layout
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0,
                                                "roughnessFactor": 1.0}, "doubleSided": True}],
        "textures": [{"source": 0, "sampler": 0}], "images": [{"bufferView": 3, "mimeType": "image/png"}],
        "samplers": [{"magFilter": 9729, "minFilter": 9729}],
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": [{"buffer": 0, "byteOffset": offs["pos"], "byteLength": len(p) * 12, "target": 34962},
                        {"buffer": 0, "byteOffset": offs["uv"], "byteLength": len(tc) * 8, "target": 34962},
                        {"buffer": 0, "byteOffset": offs["idx"], "byteLength": t.size * 4, "target": 34963},
                        {"buffer": 0, "byteOffset": offs["png"], "byteLength": len(png)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(p), "type": "VEC3",
                       "min": [float(x) for x in p.min(0)], "max": [float(x) for x in p.max(0)]},
                      {"bufferView": 1, "componentType": 5126, "count": len(tc), "type": "VEC2"},
                      {"bufferView": 2, "componentType": 5125, "count": int(t.size), "type": "SCALAR"}]}
    js = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    js += b" " * (-len(js) % 4)
    total = 12 + 8 + len(js) + 8 + len(blob)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON") + js)
        fh.write(struct.pack("<I4s", len(blob), b"BIN\x00") + blob)
    return {"points": len(p), "triangles": len(t), "bytes": total}


# ---- the workflow --------------------------------------------------------------------------------------------------

def build_workflow(glb_path: str, image_name: str, opt: dict | None = None) -> dict:
    """The ComfyUI graph (API format) of the "Mesh Texturing" example workflow of ComfyUI-Trellis2, ending in two preview
    nodes (base colour, metallic / roughness) instead of a mesh export, because only the two pictures are needed."""
    o = {**DEFAULTS, **(opt or {})}
    seed = int(o["seed"]) if o.get("seed") is not None else cc.random_seed()
    return {
        "1": {"class_type": "Trellis2LoadImageWithTransparency", "inputs": {"image": image_name}},
        "2": {"class_type": "Trellis2LoadModel", "inputs": {
            "modelname": o["model"], "backend": o["backend"], "device": "cuda", "low_vram": True,
            "keep_models_loaded": True, "conv_backend": "flex_gemm", "sparse_backend": "flash_attn",
            "use_reconviagen": False, "pixal3d_multiview": False}},
        "3": {"class_type": "Trellis2LoadMesh", "inputs": {"glb_path": glb_path, "only_vertices_and_faces": False}},
        "4": {"class_type": "Trellis2MeshTexturing", "inputs": {
            "pipeline": ["2", 0], "image": ["1", 2], "trimesh": ["3", 0],
            "seed": seed, "texture_steps": int(o["steps"]), "texture_guidance_strength": float(o["guidance"]),
            "texture_guidance_rescale": 0.0, "texture_rescale_t": 3.0, "resolution": int(o["resolution"]),
            "texture_size": int(o["texture_size"]), "texture_alpha_mode": "OPAQUE", "double_side_material": True,
            "texture_guidance_interval_start": 0.0, "texture_guidance_interval_end": 0.9,
            "max_views": int(o["max_views"]), "bake_on_vertices": False, "use_custom_normals": False,
            "mesh_cluster_threshold_cone_half_angle_rad": 60.0, "sampler": "euler", "inpainting": "telea",
            "verbose": False, "dino_lock": 0.0, "dino_substeps": 4, "dino_foundation_cap": 1.0}},
        BASE_NODE: {"class_type": "PreviewImage", "inputs": {"images": ["4", 1]}},
        MR_NODE: {"class_type": "PreviewImage", "inputs": {"images": ["4", 2]}},
    }


def run(base: str, glb_path: str, reference_png: bytes, opt: dict | None = None, progress=None, cancelled=None,
        steps=None) -> tuple:
    """Upload the reference image, run the workflow and return (base colour PNG bytes, metallic/roughness PNG bytes)."""
    base = cc.normalize_url(base)
    say = progress or (lambda _t: None)
    if not is_local(base):
        raise TrellisError("ComfyUI has to run on this computer: it reads the model from a file on this machine.")
    problem = check_nodes(base)
    if problem:
        raise TrellisError(problem)
    say("Uploading the reference image…")
    name = cc.upload_image(base, reference_png, f"gleek3deek_ref_{uuid.uuid4().hex[:8]}.png")
    wf = build_workflow(os.path.abspath(glb_path), name, opt)
    say("Sending to ComfyUI…")
    watcher = cc.ProgressWatcher(base)
    watcher.start()
    try:
        pid = cc.queue_prompt(base, wf)
        watcher.prompt_id = pid
        got = cc.wait_for_result(base, pid, say, cancelled, timeout=3600.0, steps=steps,
                                 watcher=watcher if steps else None, by_node=True)
    finally:
        watcher.stop()
    if BASE_NODE not in got or MR_NODE not in got:
        raise TrellisError("ComfyUI finished but did not return both texture maps")
    say("Downloading the maps…")
    return cc.fetch_image(base, got[BASE_NODE][0]), cc.fetch_image(base, got[MR_NODE][0])


def orm_from_metallic_roughness(arr: np.ndarray) -> np.ndarray:
    """The viewer keeps occlusion / roughness / metallic in one map (R, G, B). TRELLIS.2 gives a glTF-style map (roughness
    in G, metallic in B, nothing useful in R), so R is set to 1 (no occlusion) and the rest is kept."""
    a = np.array(arr[:, :, :3], np.uint8, copy=True)
    a[:, :, 0] = 255
    return a
