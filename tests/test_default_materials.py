"""Default materials for parts with no material of their own: the presets, the two-sided path-traced surface (back faces must not
go black), clear-coat, and the repair of normals that have no direction."""
import numpy as np
import pytest

import cad_materials as CM
import pt_core
from pt_core import PtMesh


def _tex(arr, name, mode, raw=False, xf=None):
    return {"type": "bitmap", "raw": raw}


V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
F = np.array([[0, 1, 2]], np.int64)


def test_presets_are_denoiser_friendly():
    assert CM.KEYS == ("aluminium", "abs", "powder", "enamel")
    for p in CM.PRESETS:
        rgb = CM.hex_to_rgb(p.hex)
        assert all(0.04 <= c <= 0.94 for c in rgb), p.key                  # never pure black or white
        assert 0.25 <= p.rough <= 0.65 or p.coat > 0, p.key                 # no mirror-smooth bare surface on big flat faces
        assert p.rough >= 0.25
    assert CM.BY_KEY["aluminium"].metal >= 0.8 and CM.BY_KEY["abs"].metal == 0.0
    assert CM.BY_KEY["enamel"].coat == 1.0 and CM.BY_KEY["enamel"].coat_rough <= 0.05


def test_colour_helpers():
    assert CM.rgb_to_hex(CM.hex_to_rgb("#a8acb0")) == "#A8ACB0"
    assert CM.safe_rgb((0.0, 1.0, 0.5)) == (0.04, 0.94, 0.5)
    with pytest.raises(ValueError):
        CM.hex_to_rgb("blue")


def test_resolve_auto_means_aluminium_for_cad_only():
    assert CM.resolve("auto", True) == "aluminium" and CM.resolve("auto", False) == "none"
    assert CM.resolve("abs", False) == "abs" and CM.resolve("nonsense", True) == "none" and CM.resolve("none", True) == "none"


class _Prop:
    def __init__(self):
        self.c, self.s, self.p = (0.78, 0.82, 0.88), 0.25, 30.0
    def GetColor(self): return self.c
    def SetColor(self, *c): self.c = tuple(c)
    def GetSpecular(self): return self.s
    def SetSpecular(self, v): self.s = v
    def GetSpecularPower(self): return self.p
    def SetSpecularPower(self, v): self.p = v
    def Modified(self): pass


class _Actor:
    def __init__(self):
        self.prop = _Prop()
        self._plain = True
    def GetProperty(self): return self.prop
    def Modified(self): pass


def test_apply_and_put_back():
    a = _Actor()
    assert CM.needs_default(a)
    CM.apply_to_actor(a, "enamel", "#FF0000")                            # a paint takes its colour; channels are kept off 0 and 1
    assert a._pbr == (0.0, 0.4) and a._coat == (1.0, 0.03) and a._defmat == "enamel"
    assert a.prop.c == (0.94, 0.04, 0.04)
    CM.apply_to_actor(a, "aluminium", "#00FF00")                         # a bare metal ignores a tint
    assert a._pbr == (CM.BY_KEY["aluminium"].metal, CM.BY_KEY["aluminium"].rough) and a._coat is None and a.prop.c == pytest.approx(CM.hex_to_rgb("#A8ACB0"))
    CM.apply_to_actor(a, "none")                                         # back to the plain look it was loaded with
    assert a.prop.c == (0.78, 0.82, 0.88) and a.prop.s == 0.25 and not hasattr(a, "_pbr") and a._defmat is None


def test_plain_meshes_are_two_sided_in_the_path_tracer():
    b = pt_core.bsdf_dict(PtMesh("p", V, F, two_sided=True, rough=0.3, metal=1.0), _tex)
    assert b["type"] == "twosided" and b["bsdf"]["type"] == "principled"       # a back face is lit instead of black
    assert pt_core.bsdf_dict(PtMesh("p", V, F), _tex)["type"] == "principled"   # a mesh with its own material is unchanged


def test_clearcoat_reaches_the_material():
    b = pt_core.bsdf_dict(PtMesh("p", V, F, coat=1.0, coat_rough=0.03), _tex)
    assert b["clearcoat"] == 1.0 and b["clearcoat_gloss"] == 1.0
    soft = pt_core.bsdf_dict(PtMesh("p", V, F, coat=0.3, coat_rough=0.15), _tex)
    assert soft["clearcoat"] == 0.3 and 0.0 < soft["clearcoat_gloss"] < 0.6
    assert "clearcoat" not in pt_core.bsdf_dict(PtMesh("p", V, F), _tex)


def test_parts_with_different_coats_are_not_merged():
    a = PtMesh("a", V, F, coat=0.0)
    b = PtMesh("b", V + 5, F, coat=1.0)
    assert len(pt_core.merge_same_material([a, b])) == 2
    c = PtMesh("c", V + 9, F, coat=0.0)
    assert len(pt_core.merge_same_material([a, c])) == 1


def test_repair_normals_gives_sliver_vertices_a_direction():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], np.float32)
    f = np.array([[0, 1, 2], [1, 3, 2]], np.int64)
    n = np.array([[0, 0, 1], [0, 0, 0], [np.nan, 0, 0], [0, 0, 1]], np.float32)
    out = pt_core.repair_normals(v, f, n)
    assert np.all(np.isfinite(out)) and np.allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-5)
    assert np.allclose(out[1], (0, 0, 1)) and np.allclose(out[2], (0, 0, 1))
    good = np.array([[0, 0, 1]] * 4, np.float32)
    assert pt_core.repair_normals(v, f, good) is not None and np.allclose(pt_core.repair_normals(v, f, good), good)


def test_aluminium_blurs_its_plain_view_reflection_more_than_the_path_traced_one():
    pr = CM.BY_KEY["aluminium"]
    assert pr.raster_rough > pr.rough                                     # the plain views need a blurrier reflection to look matte
    a = _Actor()
    CM.apply_to_actor(a, "aluminium")
    assert a._pbr == (pr.metal, pr.rough) and a._pbr_raster == (pr.raster_metal, pr.raster_rough)
    assert 0 <= pr.raster_metal < pr.metal                                 # less metal in the plain views: a metal there only shows a dim room
    CM.apply_to_actor(a, "enamel")                                        # a preset with none of its own drops it
    assert not hasattr(a, "_pbr_raster")
    CM.apply_to_actor(a, "aluminium")
    CM.apply_to_actor(a, "none")
    assert not hasattr(a, "_pbr_raster")
