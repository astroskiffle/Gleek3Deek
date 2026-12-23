"""Emissive glow: when a part has an emissive map, and the shader code that adds it or shows it alone."""
import numpy as np

import formats
from formats import CUTOUT_SLOT, cutout_attach, emissive_expr


class Prop:
    def __init__(self, tex=True, factor=(1.0, 1.0, 1.0)):
        self.tex, self.factor = tex, factor

    def GetTexture(self, name):
        return object() if (self.tex and name == "emissiveTex") else None

    def GetEmissiveFactor(self):
        if self.factor is None:
            raise AttributeError("older VTK")
        return self.factor


class Shader:
    def __init__(self):
        self.added, self.cleared = [], []

    def AddFragmentShaderReplacement(self, name, first, value, every):
        self.added.append(value)

    def ClearFragmentShaderReplacement(self, name, first):
        self.cleared.append(name)


class Actor:
    def __init__(self, **kw):
        self.prop, self.sp = Prop(**kw), Shader()

    def GetProperty(self):
        return self.prop

    def GetMapper(self):
        return None

    def GetShaderProperty(self):
        return self.sp


class Pd:
    def __init__(self, tc=True):
        self.tc = tc

    def GetPointData(self):
        return self

    def GetTCoords(self):
        return object() if self.tc else None


def _with_coords(monkeypatch, tc=True):
    monkeypatch.setattr(formats, "_mapper_data", lambda m: Pd(tc))


def test_a_map_with_a_factor_glows(monkeypatch):
    _with_coords(monkeypatch)
    e = emissive_expr(Actor())
    assert e and "emissiveTex" in e and "tcoordVCVSOutput" in e


def test_the_factor_scales_the_map(monkeypatch):
    _with_coords(monkeypatch)
    assert "vec3(0.5000, 0.2500, 0.0000)" in emissive_expr(Actor(factor=(0.5, 0.25, 0.0)))


def test_a_zero_factor_means_no_glow_even_with_a_map(monkeypatch):
    _with_coords(monkeypatch)
    assert emissive_expr(Actor(factor=(0.0, 0.0, 0.0))) is None


def test_no_map_means_no_glow(monkeypatch):
    _with_coords(monkeypatch)
    assert emissive_expr(Actor(tex=False)) is None          # VTK's default factor of white must not make everything glow


def test_no_texture_coordinates_means_no_glow(monkeypatch):
    _with_coords(monkeypatch, tc=False)
    assert emissive_expr(Actor()) is None


def test_an_older_vtk_without_a_factor_assumes_white(monkeypatch):
    _with_coords(monkeypatch)
    assert "vec3(1.0000, 1.0000, 1.0000)" in emissive_expr(Actor(factor=None))


def _attached(actor, **flags):
    for k, v in flags.items():
        setattr(actor, k, v)
    cutout_attach(actor)
    return actor.sp


def test_the_glow_is_added_after_the_texture_with_the_chosen_strength(monkeypatch):
    _with_coords(monkeypatch)
    sp = _attached(Actor(), _emis_k=2.0)
    code = sp.added[-1]
    assert "fragOutput0.rgb + " in code and "* 2.0000" in code and code.rstrip().endswith(CUTOUT_SLOT)


def test_emissive_only_replaces_the_colour_with_the_map(monkeypatch):
    _with_coords(monkeypatch)
    code = _attached(Actor(), _emis_only=True).added[-1]
    assert "fragOutput0.rgb = clamp(" in code and "emissiveTex" in code


def test_emissive_only_on_a_part_without_a_map_is_black(monkeypatch):
    _with_coords(monkeypatch)
    code = _attached(Actor(tex=False), _emis_only=True).added[-1]
    assert "vec3(0.0)" in code and "emissiveTex" not in code


def test_a_part_without_a_map_gets_nothing_added_in_the_shaded_look(monkeypatch):
    _with_coords(monkeypatch)
    sp = _attached(Actor(tex=False), _emis_k=1.0)
    assert sp.added == [] and sp.cleared


def test_cutout_and_glow_share_the_slot_and_the_cutout_comes_first(monkeypatch):
    _with_coords(monkeypatch)
    code = _attached(Actor(), _cutout=True, _emis_k=1.0).added[-1]
    assert code.index("discard") < code.index("emissiveTex") and code.count(CUTOUT_SLOT) == 1


def test_no_flags_removes_the_replacement(monkeypatch):
    _with_coords(monkeypatch)
    sp = _attached(Actor(), _cutout=False, _emis_k=0.0, _emis_only=False)
    assert sp.added == [] and sp.cleared == [formats.UNTINT_SLOT, CUTOUT_SLOT]


# ---- other formats (FBX, Collada, 3DS ... through Assimp) -------------------------------------------------------------------
def test_assimp_emissive_map_is_found_by_either_emission_slot(tmp_path):
    (tmp_path / "glass_illum.png").write_bytes(b"x")
    for kind in formats.ASSIMP_EMISSIVE_TYPES:
        mat = {"TEXTURES": {kind: ["textures/../glass_illum.png"]}}
        assert formats._material_texture(mat, str(tmp_path), formats.ASSIMP_EMISSIVE_TYPES) == str(tmp_path / "glass_illum.png")


def test_the_colour_lookup_does_not_pick_up_the_emissive_map(tmp_path):
    (tmp_path / "glass_illum.png").write_bytes(b"x")
    mat = {"TEXTURES": {4: ["glass_illum.png"]}}
    assert formats._material_texture(mat, str(tmp_path)) is None


class _Tex:
    def __init__(self):
        self.srgb = None

    def UseSRGBColorSpaceOn(self):
        self.srgb = True

    def UseSRGBColorSpaceOff(self):
        self.srgb = False


class _P:
    def __init__(self):
        self.t, self.factor, self.srgb_when_set = {}, None, None

    def SetTexture(self, name, tex):
        self.srgb_when_set = tex.srgb                 # VTK refuses a non-sRGB emissive map at this moment
        if tex.srgb:
            self.t[name] = tex

    def GetTexture(self, name):
        return self.t.get(name)

    def SetEmissiveFactor(self, r, g, b):
        self.factor = (r, g, b)


class _A:
    def __init__(self):
        self.p = _P()

    def GetProperty(self):
        return self.p


def test_attach_emissive_map_sets_the_map_while_srgb_then_reads_it_as_plain_colour():
    a, t = _A(), _Tex()
    assert formats.attach_emissive_map(a, t) is True
    assert a.p.srgb_when_set is True and t.srgb is False
    assert a.p.GetTexture("emissiveTex") is t and a.p.factor == (1.0, 1.0, 1.0)


def test_assimp_opacity_is_read_and_clamped():
    assert formats._material_opacity({"OPACITY": 0.0}) == 0.0
    assert formats._material_opacity({"OPACITY": 0.4}) == 0.4
    assert formats._material_opacity({"OPACITY": 7}) == 1.0
    assert formats._material_opacity({}) == 1.0


# ---- FBX roughness / metallic ------------------------------------------------------------------------------------------------
def test_missing_separate_roughness_and_metal_files_fall_back_to_the_packed_map(tmp_path):
    (tmp_path / "textures").mkdir()
    (tmp_path / "textures" / "glass_Glass_0_MR.jpg").write_bytes(b"x")
    mat = {"TEXTURES": {7: ["textures/glass_Glass_0_MR_roughness.png"], 15: ["textures/glass_Glass_0_MR_metallic.png"]}}
    src = formats.pbr_map_sources(mat, str(tmp_path))
    assert src["mr"] == str(tmp_path / "textures" / "glass_Glass_0_MR.jpg") and not src["rough"] and not src["metal"]


def test_existing_separate_files_are_used_as_they_are(tmp_path):
    (tmp_path / "r.png").write_bytes(b"x")
    (tmp_path / "m.png").write_bytes(b"x")
    src = formats.pbr_map_sources({"TEXTURES": {7: ["r.png"], 15: ["m.png"]}}, str(tmp_path))
    assert src["rough"] == str(tmp_path / "r.png") and src["metal"] == str(tmp_path / "m.png") and src["mr"] is None


def test_no_maps_means_no_sources(tmp_path):
    assert formats.pbr_map_sources({}, str(tmp_path)) == {"rough": None, "metal": None, "mr": None}


def test_shininess_zero_is_fully_rough_and_high_shininess_is_smooth():
    assert formats.roughness_from_shininess(0) == 1.0
    assert formats.roughness_from_shininess(None) == 1.0
    assert formats.roughness_from_shininess(1000) < 0.1
    assert formats.roughness_from_shininess(50) < formats.roughness_from_shininess(5)


def test_packed_map_gives_green_roughness_and_blue_metal(monkeypatch):
    img = np.zeros((2, 2, 3), np.uint8)
    img[..., 1], img[..., 2] = 200, 50
    monkeypatch.setattr(formats, "_read_image_rows", lambda p: img)
    orm = formats._orm_from_sources({"mr": "x.jpg"}, {})
    assert orm.shape == (2, 2, 3) and orm[0, 0, 1] == 200 and orm[0, 0, 2] == 50


def test_separate_maps_are_packed_with_defaults_for_a_missing_one(monkeypatch):
    rough = np.full((2, 2, 1), 90, np.uint8)
    monkeypatch.setattr(formats, "_read_image_rows", lambda p: rough)
    orm = formats._orm_from_sources({"rough": "r.png", "metal": None, "mr": None}, {})
    assert orm[0, 0, 1] == 90 and orm[0, 0, 2] == 0 and orm[0, 0, 0] == 255


def test_the_compare_pane_notices_a_change_of_emissive_glow_or_strength():
    import types
    from viewer_compare import CompareMixin

    class Cam:
        def GetParallelProjection(self):
            return 0

    def src(on, k):
        return types.SimpleNamespace(
            renderer=types.SimpleNamespace(GetActiveCamera=lambda: Cam()), custom={}, mode="surface", matcap_idx=0, env={},
            bg_idx=0, settings=types.SimpleNamespace(value=lambda *a: ""), grid_on=False, edges_on=False, axes_on=False,
            transparent=True, fov=30.0, info_on=False, emissive_on=on, emissive_strength=k, vertex_tint=False, ao_map_on=True,
            bloom_on=False, bloom_strength=1.5, bloom_size=0.04, fxaa_on=True, line_smooth_on=True)

    base = CompareMixin._look_key(src(True, 1.0))
    assert CompareMixin._look_key(src(False, 1.0)) != base
    assert CompareMixin._look_key(src(True, 2.0)) != base
    assert CompareMixin._look_key(src(True, 1.0)) == base


# ---- a plain emissive colour with no map (a flame, an LED) -------------------------------------------------------------------
def test_a_flat_emissive_colour_glows_only_when_the_loader_recorded_it():
    a = Actor(tex=False)
    assert emissive_expr(a) is None                       # VTK's default white is not a real colour
    a._emis_flat = (1.0, 1.0, 0.35)
    assert "vec3(1.0000, 1.0000, 0.3500)" in emissive_expr(a)
    a._emis_flat = (0.0, 0.0, 0.0)
    assert emissive_expr(a) is None


def _write_gltf(tmp_path, doc):
    import json
    p = tmp_path / "m.gltf"
    p.write_text(json.dumps(doc))
    return str(p)


LANTERN = {
    "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"children": [1, 2, 3]}, {"mesh": 0}, {"mesh": 1}, {"mesh": 2}],
    "meshes": [{"primitives": [{"material": 0}]}, {"primitives": [{"material": 1}]}, {"primitives": [{"material": 2}]}],
    "materials": [
        {"pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}},
        {"pbrMetallicRoughness": {"baseColorFactor": [0, 0, 0, 1]}, "emissiveFactor": [1, 1, 0.35]},
        {"pbrMetallicRoughness": {"baseColorFactor": [0.77, 0.77, 0.77, 0]}}],
}


def test_gltf_flat_emissive_is_read_per_primitive_in_scene_order(tmp_path):
    prims = formats.gltf_primitive_materials(_write_gltf(tmp_path, LANTERN))
    assert [p["emissive"] for p in prims] == [None, (1.0, 1.0, 0.35), None]


def test_a_material_with_an_emissive_map_is_not_treated_as_flat(tmp_path):
    doc = {**LANTERN, "materials": [{"emissiveFactor": [1, 1, 1], "emissiveTexture": {"index": 0}}] + LANTERN["materials"][1:]}
    assert formats.gltf_primitive_materials(_write_gltf(tmp_path, doc))[0]["emissive"] is None


def test_emissive_strength_extension_scales_the_colour(tmp_path):
    doc = {**LANTERN, "materials": [LANTERN["materials"][0], {"emissiveFactor": [0.5, 0.25, 0.0],
           "extensions": {"KHR_materials_emissive_strength": {"emissiveStrength": 2.0}}}, LANTERN["materials"][2]]}
    assert formats.gltf_primitive_materials(_write_gltf(tmp_path, doc))[1]["emissive"] == (1.0, 0.5, 0.0)


def test_actors_are_matched_to_primitives_by_base_colour(tmp_path):
    prims = formats.gltf_primitive_materials(_write_gltf(tmp_path, LANTERN))
    assert formats.match_flat_emissive((0.0, 0.0, 0.0), prims, 7) == (1.0, 1.0, 0.35)     # whatever order the importer used
    assert formats.match_flat_emissive((1.0, 1.0, 1.0), prims, 0) is None
    assert formats.match_flat_emissive((0.5, 0.5, 0.5), prims, 5) is None


def test_two_materials_of_one_colour_fall_back_to_position():
    prims = [{"color": (0.5, 0.5, 0.5), "emissive": None}, {"color": (0.5, 0.5, 0.5), "emissive": (1.0, 0.0, 0.0)}]
    assert formats.match_flat_emissive((0.5, 0.5, 0.5), prims, 1) == (1.0, 0.0, 0.0)
    assert formats.match_flat_emissive((0.5, 0.5, 0.5), prims, 0) is None


def test_assimp_emissive_colour_is_read_when_not_black():
    assert formats._material_emissive_color({"COLOR_EMISSIVE": [1.0, 1.0, 0.35]}) == (1.0, 1.0, 0.3499999940395355)
    assert formats._material_emissive_color({"COLOR_EMISSIVE": [0.0, 0.0, 0.0]}) is None
    assert formats._material_emissive_color({}) is None
