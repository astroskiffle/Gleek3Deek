"""Ambient occlusion maps: reading them from glTF/OBJ/FBX, handing them to the shader, and what the shader darkens."""
import json
import os
import struct
from unittest.mock import MagicMock

import numpy as np

import formats
from environment import ENV_DEFAULTS, clean_env, env_shader_code

ENV = clean_env({**ENV_DEFAULTS, "enabled": True, "pbr": True})


# ---- the shader -------------------------------------------------------------------------------------------------------------
def test_no_occlusion_map_leaves_the_shader_unchanged():
    code = env_shader_code(ENV, (0, 0, 1), pbr=(0.0, 0.5))
    assert "aoTex" not in code and "envAOmap" not in code


def test_the_map_darkens_the_ambient_light_and_the_ambient_reflection_only():
    code = env_shader_code(ENV, (0, 0, 1), pbr=(0.0, 0.5), ao_map=1.0)
    assert "texture(aoTex, tcoordVCVSOutput)" in code
    assert "envAmb *= envAOmap;" in code and "envSpecAO *= envAOmap;" in code
    final = code[code.index("vec3 envCol"):]
    assert "envAOmap" not in final                       # the sun and its highlight are not occluded


def test_the_plain_look_uses_the_map_for_its_ambient_light_too():
    code = env_shader_code(clean_env({**ENV_DEFAULTS, "enabled": True, "pbr": False}), (0, 0, 1), ao_map=0.5)
    assert "envAmb *= envAOmap;" in code and "0.5000)" in code


def test_the_strength_is_kept_between_zero_and_one():
    assert "mix(1.0, clamp(texture(aoTex, tcoordVCVSOutput).r, 0.0, 1.0), 1.0000)" in env_shader_code(ENV, (0, 0, 1), ao_map=7.0)


# ---- reading glTF ------------------------------------------------------------------------------------------------------------
DOC = {
    "scene": 0, "scenes": [{"nodes": [0, 1]}], "nodes": [{"mesh": 0}, {"mesh": 1}],
    "meshes": [{"primitives": [{"material": 0}]}, {"primitives": [{"material": 1}]}],
    "textures": [{"source": 0}, {"source": 1}],
    "materials": [
        {"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}, "occlusionTexture": {"index": 1, "strength": 0.5}},
        {"pbrMetallicRoughness": {"baseColorFactor": [0.2, 0.2, 0.2, 1]}}],
    "images": [{"uri": "a.png"}, {"uri": "textures/ao%20map.png"}],
}


def _gltf(tmp_path, doc=DOC):
    p = tmp_path / "m.gltf"
    p.write_text(json.dumps(doc))
    return str(p)


def test_the_occlusion_map_and_its_strength_are_read_per_primitive(tmp_path):
    prims = formats.gltf_primitive_materials(_gltf(tmp_path))
    assert prims[0]["occlusion"] == (1, 0.5) and prims[1]["occlusion"] is None


def test_a_second_texture_coordinate_set_is_not_used(tmp_path):
    doc = json.loads(json.dumps(DOC))
    doc["materials"][0]["occlusionTexture"]["texCoord"] = 1
    assert formats.gltf_primitive_materials(_gltf(tmp_path, doc))[0]["occlusion"] is None


def test_an_external_picture_is_found_with_its_escaped_name(tmp_path):
    (tmp_path / "textures").mkdir()
    (tmp_path / "textures" / "ao map.png").write_bytes(b"x")
    path = _gltf(tmp_path)
    doc, bin_at = formats._gltf_document(path)
    assert formats.gltf_image_file(path, doc, bin_at, 1) == str(tmp_path / "textures" / "ao map.png")
    assert formats.gltf_image_file(path, doc, bin_at, 0) is None          # a.png is not there


def test_a_picture_inside_a_glb_is_read_from_the_binary_chunk(tmp_path):
    doc = {"asset": {"version": "2.0"}, "images": [{"bufferView": 0, "mimeType": "image/png"}],
           "bufferViews": [{"buffer": 0, "byteOffset": 4, "byteLength": 5}], "buffers": [{"byteLength": 12}]}
    j = json.dumps(doc).encode()
    j += b" " * (-len(j) % 4)
    binary = b"....PNGDT..."
    glb = (b"glTF" + struct.pack("<II", 2, 12 + 8 + len(j) + 8 + len(binary)) + struct.pack("<I", len(j)) + b"JSON" + j
           + struct.pack("<I", len(binary)) + b"BIN\x00" + binary)
    p = tmp_path / "m.glb"
    p.write_bytes(glb)
    d, bin_at = formats._gltf_document(str(p))
    assert formats.gltf_image_file(str(p), d, bin_at, 0) == b"PNGDT"


def test_actors_are_matched_to_their_own_occlusion_map(tmp_path):
    prims = formats.gltf_primitive_materials(_gltf(tmp_path))
    assert formats.match_primitive((1.0, 1.0, 1.0), prims, 0)["occlusion"] == (1, 0.5)
    assert formats.match_primitive((0.2, 0.2, 0.2), prims, 1)["occlusion"] is None


def test_two_materials_of_one_colour_with_different_maps_fall_back_to_position():
    prims = [{"color": (0.5, 0.5, 0.5), "emissive": None, "occlusion": None},
             {"color": (0.5, 0.5, 0.5), "emissive": None, "occlusion": (3, 1.0)}]
    assert formats.match_primitive((0.5, 0.5, 0.5), prims, 1)["occlusion"] == (3, 1.0)
    assert formats.match_primitive((0.5, 0.5, 0.5), prims, 0)["occlusion"] is None


# ---- attaching ---------------------------------------------------------------------------------------------------------------
def test_attaching_sets_the_named_texture_and_the_strength(monkeypatch):
    monkeypatch.setattr(formats, "_rows_to_texture", lambda arr: ("tex", arr.shape))
    a = MagicMock()
    rows = np.full((4, 4, 3), 200, np.uint8)
    assert formats.attach_ao_map(a, rows, 0.4) is True
    a.GetProperty().SetTexture.assert_called_with("aoTex", ("tex", (4, 4, 1)))     # one channel is kept
    assert a._ao_k == 0.4


def test_the_alpha_mode_is_read_and_defaults_to_opaque(tmp_path):
    doc = json.loads(json.dumps(DOC))
    doc["materials"][0]["alphaMode"] = "blend"
    prims = formats.gltf_primitive_materials(_gltf(tmp_path, doc))
    assert prims[0]["alpha_mode"] == "BLEND" and prims[1]["alpha_mode"] == "OPAQUE"


def test_the_lantern_pair_case_is_listed_and_its_fixture_script_compiles():
    import py_compile
    import gpucheck
    assert "lantern_pair" in [c[0] for c in gpucheck.CASES]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py_compile.compile(os.path.join(root, "tools", "make_lantern_fixture.py"), doraise=True)



def _prim(faces, alpha, occ):
    return {"color": (1.0, 1.0, 1.0), "emissive": None, "occlusion": occ, "alpha_mode": alpha, "faces": faces}


def test_parts_with_the_same_colour_are_told_apart_by_their_triangle_count():
    """SheenWoodLeatherSofa.glb: every material is white, and VTK returns the parts in the reverse of the file's order,
    so matching by position gave the fringe (BLEND) another part's OPAQUE mode and occlusion map."""
    prims = [_prim(17920, "BLEND", None), _prim(16432, "OPAQUE", (12, 1.0)), _prim(3108, "OPAQUE", (2, 1.0))]
    white = (1.0, 1.0, 1.0)
    assert formats.match_primitive(white, prims, 0, 17920)["alpha_mode"] == "BLEND"
    assert formats.match_primitive(white, prims, 2, 17920)["alpha_mode"] == "BLEND"          # whatever position it came in
    assert formats.match_primitive(white, prims, 0, 3108)["occlusion"] == (2, 1.0)
    assert formats.match_primitive(white, prims, 0, 999) is None                              # no primitive has that many: no guess
    assert formats.match_primitive(white, prims, 1) is prims[1]                               # no count given: by position, as before


def test_the_triangle_count_comes_from_the_index_or_position_accessor():
    doc = {"accessors": [{"count": 300}, {"count": 90}]}
    assert formats._primitive_faces(doc, {"indices": 0, "attributes": {"POSITION": 1}}) == 100
    assert formats._primitive_faces(doc, {"attributes": {"POSITION": 1}}) == 30
    assert formats._primitive_faces(doc, {"mode": 1, "attributes": {"POSITION": 1}}) is None


SOFA_MATERIAL = {"normalTexture": {"index": 1, "extensions": {"KHR_texture_transform": {"scale": [5, 6]}}},
                 "occlusionTexture": {"index": 2},
                 "pbrMetallicRoughness": {"baseColorTexture": {"index": 0, "extensions": {"KHR_texture_transform": {"scale": [5, 6]}}},
                                          "metallicRoughnessTexture": {"index": 2}}}


def test_a_map_without_a_transform_gets_the_original_coordinates_back():
    """SheenWoodLeatherSofa.glb: VTK applies the colour map's 5 x 6 tiling to the mesh's UVs, but the packed occlusion map has
    none, so it must be sampled at uv / (5, 6)."""
    a, b, c, d, e, f = formats.uv_correction(SOFA_MATERIAL, "ao")
    assert (round(a, 4), round(b, 4), round(c, 4)) == (0.2, 0.0, 0.0)
    assert (round(d, 4), round(e, 4), round(f, 4)) == (0.0, round(1 / 6, 4), 0.0)
    assert formats.uv_correction(SOFA_MATERIAL, "mr") == formats.uv_correction(SOFA_MATERIAL, "ao")


def test_no_correction_when_nothing_is_transformed_or_the_maps_share_a_transform():
    assert formats.uv_correction({"occlusionTexture": {"index": 0}, "pbrMetallicRoughness": {}}, "ao") is None
    same = json.loads(json.dumps(SOFA_MATERIAL))
    same["occlusionTexture"]["extensions"] = SOFA_MATERIAL["normalTexture"]["extensions"]
    assert formats.uv_correction(same, "ao") is None


def test_the_shader_uses_the_corrected_coordinates_only_when_given_them():
    plain = env_shader_code(clean_env({"enabled": True}), None, ao_map=1.0)
    fixed = env_shader_code(clean_env({"enabled": True}), None, ao_map=1.0, ao_xf=(0.2, 0, 0, 0, 0.5, 0))
    assert "texture(aoTex, tcoordVCVSOutput)" in plain
    assert "texture(aoTex, vec2(0.200000 * tcoordVCVSOutput.x" in fixed


def test_parts_that_share_one_material_keep_their_own_names_by_triangle_count():
    white = (1.0, 1.0, 1.0)
    base = {"color": white, "emissive": None, "occlusion": None, "alpha_mode": "OPAQUE", "uv_xf": None, "uv_wrap": None}
    prims = [dict(base, faces=19458, path=("Alley", "back_wall")), dict(base, faces=3981, path=("Street", "payphone")),
             dict(base, faces=2415, path=("Street", "manhole"))]
    assert formats.match_primitive(white, prims, 0, 3981)["path"] == ("Street", "payphone")
    assert formats.match_primitive(white, prims, 2, 19458)["path"] == ("Alley", "back_wall")
    assert formats.match_primitive(white, prims, 1, 2415)["path"] == ("Street", "manhole")
    assert formats.match_primitive(white, prims, 1, 7)["path"] == ("Alley", "back_wall")       # no count matches: the material as before
