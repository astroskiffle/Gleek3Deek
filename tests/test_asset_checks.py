import io
import json
import struct

import numpy as np
from PIL import Image

import asset_checks as A


def _glb(path, positions, uvs, faces, images, material, node=None):
    """A small GLB: one mesh, one material; `images` = list of (bytes, mime)."""
    blob = bytearray()
    views, accs = [], []

    def add(arr, comp, typ, target=None):
        while len(blob) % 4:
            blob.append(0)
        b = np.ascontiguousarray(arr).tobytes()
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(b)})
        blob.extend(b)
        a = {"bufferView": len(views) - 1, "componentType": comp, "count": len(arr), "type": typ}
        if typ == "VEC3":
            a["min"], a["max"] = np.asarray(arr).min(0).tolist(), np.asarray(arr).max(0).tolist()
        accs.append(a)
        return len(accs) - 1
    ip = add(np.asarray(faces, np.uint32).reshape(-1), 5125, "SCALAR")
    pp = add(np.asarray(positions, np.float32), 5126, "VEC3")
    up = add(np.asarray(uvs, np.float32), 5126, "VEC2")
    ims = []
    for data, mime in images:
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)})
        blob.extend(data)
        ims.append({"bufferView": len(views) - 1, "mimeType": mime})
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [dict({"mesh": 0, "name": "thing"}, **(node or {}))],
           "meshes": [{"name": "thing", "primitives": [{"attributes": {"POSITION": pp, "TEXCOORD_0": up}, "indices": ip, "material": 0}]}],
           "materials": [material], "accessors": accs, "bufferViews": views, "buffers": [{"byteLength": len(blob)}],
           "images": ims, "textures": [{"source": i} for i in range(len(ims))]}
    while len(blob) % 4:
        blob.append(0)
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(js) + len(blob)) + struct.pack("<II", len(js), 0x4E4F534A) + js +
                     struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    return str(path)


def _png(arr):
    b = io.BytesIO()
    Image.fromarray(arr).save(b, "PNG")
    return b.getvalue()


def _jpeg(arr, subsampling):
    b = io.BytesIO()
    Image.fromarray(arr).save(b, "JPEG", quality=95, subsampling=subsampling)
    return b.getvalue()


QUAD = ([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], [[0, 1, 2], [1, 3, 2]])


def _island(uv0=0.25, uv1=0.75):
    return [[uv0, uv1], [uv1, uv1], [uv0, uv0], [uv1, uv0]]


def test_a_colour_jpeg_at_half_colour_resolution_is_flagged(tmp_path):
    pic = np.full((64, 64, 3), 128, np.uint8)
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
    bad = _glb(tmp_path / "a.glb", QUAD[0], _island(0, 1), QUAD[1], [(_jpeg(pic, 2), "image/jpeg")], mat)
    good = _glb(tmp_path / "b.glb", QUAD[0], _island(0, 1), QUAD[1], [(_jpeg(pic, 0), "image/jpeg")], mat)
    assert [f["check"] for f in A.check_file(bad)["findings"]] == ["jpeg_chroma"]
    assert A.check_file(bad)["findings"][0]["details"]["subsampling"] == "4:2:0"
    assert A.check_file(good)["findings"] == []
    assert A.jpeg_subsampling(_png(pic)) is None


def test_islands_without_padding_are_flagged_and_padded_ones_are_not(tmp_path):
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
    bare = np.zeros((64, 64, 3), np.uint8)
    bare[16:48, 16:48] = (200, 40, 40)                    # the island painted exactly to its edge, black around it
    padded = np.zeros((64, 64, 3), np.uint8)
    padded[12:52, 12:52] = (200, 40, 40)                  # the same island with four texels of its colour around it
    f1 = A.check_file(_glb(tmp_path / "a.glb", QUAD[0], _island(), QUAD[1], [(_png(bare), "image/png")], mat))["findings"]
    f2 = A.check_file(_glb(tmp_path / "b.glb", QUAD[0], _island(), QUAD[1], [(_png(padded), "image/png")], mat))["findings"]
    assert [f["check"] for f in f1] == ["uv_padding"] and f1[0]["details"]["empty_rgb"][0] < 20
    assert f2 == []


def test_meshes_that_sample_only_black_emission_and_odd_node_scales_are_reported(tmp_path):
    em = np.zeros((32, 32, 3), np.uint8)
    em[0:4, 0:4] = 255                                    # only the top-left corner glows
    mat = {"emissiveFactor": [1, 1, 1], "emissiveTexture": {"index": 0}}
    dark = _glb(tmp_path / "a.glb", QUAD[0], _island(0.5, 0.9), QUAD[1], [(_png(em), "image/png")], mat, {"scale": [0.0001] * 3})
    found = {f["check"]: f for f in A.check_file(dark)["findings"]}
    assert found["emissive_unused"]["details"]["dark_meshes"] == ["thing"]
    assert found["node_scale"]["details"]["scale"] == 0.0001
    lit = _glb(tmp_path / "b.glb", QUAD[0], _island(0.0, 0.1), QUAD[1], [(_png(em), "image/png")], mat)
    assert A.check_file(lit)["findings"] == []


def test_triangles_with_collapsed_uvs_are_counted(tmp_path):
    mat = {"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}}
    uv = [[0.5, 0.5]] * 4                                 # every corner at one point
    f = A.check_file(_glb(tmp_path / "a.glb", QUAD[0], uv, QUAD[1], [], mat))["findings"]
    assert [x["check"] for x in f] == ["uv_degenerate"] and f[0]["details"]["meshes"][0]["triangles"] == 2


def test_other_formats_and_damaged_files_are_skipped_with_a_reason(tmp_path):
    assert "skipped" in A.check_file(str(tmp_path / "model.obj"))
    broken = tmp_path / "broken.glb"
    broken.write_bytes(b"glTF" + b"\0" * 20)
    assert "skipped" in A.check_file(str(broken))


def test_delivery_findings_reach_the_ranked_issues_list():
    import mcp_insight
    d = mcp_insight.issues_digest({"info": {"tris": 10}, "lint": {"findings": [
        {"check": "node_scale", "level": "info", "message": "stored large"},
        {"check": "jpeg_chroma", "level": "warn", "message": "half colour"}]}})
    assert "delivery checks" in d["checked"]
    whats = [f["what"] for f in d["issues"]] if "issues" in d else [f["what"] for f in d["findings"]]
    assert whats[0] == "Colour JPEG at half colour resolution"
