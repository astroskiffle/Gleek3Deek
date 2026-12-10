"""The ground floor's material: the presets and the numbers they give the path tracer (ground_material.py, no Qt)."""
import numpy as np
import pytest

import ground_material as gm
import mcp_core as core
import pt_core


def test_every_preset_round_trips_and_the_default_is_matte():
    assert gm.DEFAULTS == {"floor_material": "matte", "floor_rough": 1.0, "floor_reflect": 0.0, "floor_color": None}
    for k in gm.keys():
        env = dict(gm.DEFAULTS)
        gm.apply_material(env, k)
        assert env["floor_material"] == k and gm.preset_for(env) == k
    env = dict(gm.DEFAULTS)
    assert gm.preset_for(env) == "matte" and gm.color_override(env) is None


def test_changing_a_number_makes_it_custom_and_changing_it_back_finds_the_preset_again():
    env = dict(gm.DEFAULTS)
    gm.apply_material(env, "mirror")
    env["floor_rough"] = 0.3
    assert gm.preset_for(env) == gm.GROUND_CUSTOM
    env["floor_rough"] = 0.0
    assert gm.preset_for(env) == "mirror"
    env["floor_color"] = None                                   # a mirror in the panorama's own colour is not the preset
    assert gm.preset_for(env) == gm.GROUND_CUSTOM


def test_names_resolve_from_the_command_line_spelling():
    assert gm.names() == ["matte", "satin", "glossy-white", "polished-black", "mirror"]
    assert gm.resolve("Glossy-White") == "glossy_white" and gm.resolve("polished black") == "polished_black"
    with pytest.raises(ValueError, match="unknown ground material"):
        gm.resolve("wood")


def test_settings_are_cleaned_into_the_defaults():
    e = dict(gm.DEFAULTS)
    gm.clean_into(e, {"floor_material": "mirror", "floor_rough": 5, "floor_reflect": "x", "floor_color": [2, 0.5, "a"]})
    assert e["floor_material"] == "mirror" and e["floor_rough"] == 1.0 and e["floor_reflect"] == 0.0     # clipped; junk ignored
    assert e["floor_color"] is None                                                                      # a bad colour is no colour
    gm.clean_into(e, {"floor_material": "nonsense", "floor_color": [0.1, 0.2, 0.3]})
    assert e["floor_material"] == "mirror" and e["floor_color"] == [0.1, 0.2, 0.3]


def test_reflectivity_becomes_a_coat_and_near_the_top_metal():
    matte = gm.pt_params({"floor_rough": 1.0, "floor_reflect": 0.0})
    assert matte == {"rough": 1.0, "metal": 0.0, "specular": 1.0, "coat": 0.0, "coat_rough": 0.5}      # exactly the old matte ground
    glossy = gm.pt_params({"floor_rough": 0.1, "floor_reflect": 0.45})
    assert glossy["metal"] == 0.0 and 0.5 < glossy["coat"] < 1.0 and glossy["specular"] > 1.0
    mirror = gm.pt_params({"floor_rough": 0.0, "floor_reflect": 1.0})
    assert mirror["metal"] == pytest.approx(0.95) and mirror["coat"] == 1.0 and mirror["coat_rough"] >= 0.02


def test_the_ground_sheet_carries_the_material():
    p = gm.pt_params({"floor_rough": 0.2, "floor_reflect": 0.8})
    m = pt_core.floor_disc((0, 0, 0), (0, 0, 1), (1, 0, 0), 10.0, (0.5, 0.5, 0.5), **p)
    assert (m.rough, m.metal, m.specular, m.coat, m.coat_rough) == (p["rough"], p["metal"], p["specular"], p["coat"], p["coat_rough"])
    assert m.two_sided and m.alpha_tex is not None                                # still a soft-edged two-sided sheet
    old = pt_core.floor_disc((0, 0, 0), (0, 0, 1), (1, 0, 0), 10.0, (0.5, 0.5, 0.5))
    assert (old.rough, old.metal, old.specular, old.coat) == (1.0, 0.0, 1.0, 0.0)  # callers that give nothing get the matte floor


def test_the_ai_tools_pass_the_ground_material_on(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    a = core.look_args(cfg, {"ground_material": "Polished_Black", "ground_roughness": 0.2, "ground_reflectivity": 0.9,
                             "ground_colour": "#112233"})
    assert a[a.index("--ground-material") + 1] == "polished-black"
    assert a[a.index("--ground-roughness") + 1] == "0.2" and a[a.index("--ground-reflectivity") + 1] == "0.9"
    assert a[a.index("--ground-colour") + 1] == "#112233"
    assert "--ground-material" not in core.look_args(cfg, {})
    for bad in ({"ground_material": "wood"}, {"ground_roughness": 2}, {"ground_colour": "red"}):
        with pytest.raises(core.ToolError):
            core.look_args(cfg, bad)
