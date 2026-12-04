"""A glTF/GLB whose texture file is gone (a textures folder that was moved or deleted) must still open and get a thumbnail.
VTK's glTF loaders crash the whole process on such a file, so the model is repaired before VTK sees it (formats._repair_gltf_textures)."""
import json
import os
import struct
import subprocess
import sys
import textwrap

import pytest

import formats

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_glb(path, uri):
    pos = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    uv = struct.pack("<6f", 0, 0, 1, 0, 0, 1)
    binc = pos + uv
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "material": 0}]}],
           "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1], "baseColorTexture": {"index": 0}},
                          "normalTexture": {"index": 0}}],
           "textures": [{"source": 0}], "images": [{"uri": uri}],
           "buffers": [{"byteLength": len(binc)}],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 24}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
                         {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"}]}
    j = json.dumps(doc).encode()
    j += b" " * ((4 - len(j) % 4) % 4)
    b = binc + b"\0" * ((4 - len(binc) % 4) % 4)
    total = 12 + 8 + len(j) + 8 + len(b)
    with open(path, "wb") as f:
        f.write(b"glTF" + struct.pack("<II", 2, total) + struct.pack("<II", len(j), 0x4E4F534A) + j
                + struct.pack("<II", len(b), 0x004E4942) + b)


def test_missing_images_are_found_and_slots_dropped(tmp_path):
    (tmp_path / "there.png").write_bytes(b"x")
    doc = {"images": [{"uri": "there.png"}, {"uri": "gone%20x.png"}, {"uri": "data:image/png;base64,AAAA"}, {"bufferView": 0}]}
    assert formats.missing_gltf_images(doc, str(tmp_path)) == {1: "gone%20x.png"}
    mats = [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 1}, "metallicRoughnessTexture": {"index": 0}},
             "normalTexture": {"index": 1}, "extensions": {"KHR_materials_clearcoat": {"clearcoatTexture": {"index": 1}}}}]
    assert formats._drop_texture_slots(mats, {1}) == 3
    assert "baseColorTexture" not in mats[0]["pbrMetallicRoughness"]
    assert "metallicRoughnessTexture" in mats[0]["pbrMetallicRoughness"]      # another picture: kept
    assert "normalTexture" not in mats[0]


def test_repair_leaves_a_good_file_alone(tmp_path):
    make_glb(str(tmp_path / "ok.glb"), "data:image/png;base64,AAAA")
    out, tmp, missing = formats._repair_gltf_textures(str(tmp_path / "ok.glb"), str(tmp_path / "ok.glb"))
    assert tmp is None and missing == [] and out == str(tmp_path / "ok.glb")


def test_repair_replaces_a_missing_picture(tmp_path):
    make_glb(str(tmp_path / "lamp.glb"), "../textures/lamp.png")
    out, tmp, missing = formats._repair_gltf_textures(str(tmp_path / "lamp.glb"), str(tmp_path / "lamp.glb"))
    try:
        assert missing == ["../textures/lamp.png"]
        doc = json.load(open(out))
        assert os.path.isfile(os.path.join(tmp, doc["images"][0]["uri"]))     # a stand-in picture, not the missing name
        assert "baseColorTexture" not in doc["materials"][0]["pbrMetallicRoughness"]
        assert doc["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"] == [1, 0, 0, 1]
        assert os.path.isfile(os.path.join(tmp, "scene.bin"))
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def test_vtk_no_longer_crashes_on_a_missing_texture(tmp_path):
    """Run in a separate process: before the repair, VTK ended the whole program with a segmentation fault here."""
    probe = subprocess.run([sys.executable, "-c", "import vtkmodules.vtkIOImport, numpy"], capture_output=True)
    if probe.returncode:
        pytest.skip("needs the real VTK")
    make_glb(str(tmp_path / "lamp.glb"), "../textures/lamp.png")
    code = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {HERE!r})
        import formats
        a = formats.load_scene({str(tmp_path / 'lamp.glb')!r})
        assert a and a[0].missing_textures == ["../textures/lamp.png"], a
        assert formats.load_any({str(tmp_path / 'lamp.glb')!r}).GetNumberOfPoints() == 3
        print("OK")
    """)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "OK" in r.stdout, (r.returncode, r.stdout[-300:], r.stderr[-500:])


def test_pictures_beside_a_temporary_copy_are_not_reported_missing(tmp_path):
    """WebP / compressed GLBs are loaded from a temporary scene.gltf whose pictures (img_0.png ...) sit beside it, not
    beside the model the person chose. Treating them as missing made SheenWoodLeatherSofa.glb unopenable."""
    work, origin = tmp_path / "work", tmp_path / "models"
    work.mkdir()
    origin.mkdir()
    make_glb(str(work / "tmp.glb"), "img_0.png")
    (work / "img_0.png").write_bytes(b"png")
    out, tmp, missing = formats._repair_gltf_textures(str(work / "tmp.glb"), str(origin / "sofa.glb"))
    assert missing == [] and tmp is None and out == str(work / "tmp.glb")
    make_glb(str(origin / "sofa.glb"), "tex/real.png")
    (origin / "tex").mkdir()
    (origin / "tex" / "real.png").write_bytes(b"png")
    assert formats._repair_gltf_textures(str(origin / "sofa.glb"), str(origin / "sofa.glb"))[2] == []
