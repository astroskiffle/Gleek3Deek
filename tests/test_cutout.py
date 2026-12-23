"""Cut-out textures (leaves, fences): which ones are drawn with hard edges, and how the actor is set up for it."""
import types

import numpy as np

import formats
from formats import CUTOUT_SLOT, cutout_attach, detect_cutout


def test_a_leaf_mask_is_a_cutout():
    a = np.full(10000, 255, np.uint8)
    a[:2000] = 0                                    # a fifth of the texture is clear
    a[2000:2400] = 128                              # a soft edge
    assert detect_cutout(a)


def test_a_fully_opaque_texture_is_not():
    assert not detect_cutout(np.full(5000, 255, np.uint8))


def test_a_smooth_gradient_such_as_glass_or_a_soft_shadow_is_not():
    assert not detect_cutout(np.linspace(0, 255, 10000).astype(np.uint8))


def test_a_nearly_clear_texture_is_not():
    a = np.zeros(5000, np.uint8)
    assert not detect_cutout(a)


def test_a_few_stray_clear_texels_are_not_enough():
    a = np.full(100000, 255, np.uint8)
    a[:100] = 0
    assert not detect_cutout(a)


def test_empty_alpha_is_not_a_cutout():
    assert not detect_cutout(np.array([], np.uint8))


class Shader:
    def __init__(self):
        self.added, self.cleared = [], []

    def AddFragmentShaderReplacement(self, name, first, value, every):
        self.added.append((name, first, value, every))

    def ClearFragmentShaderReplacement(self, name, first):
        self.cleared.append((name, first))


class Actor:
    def __init__(self):
        self.sp = Shader()
        self.opacity, self.translucent, self.opaque = 1.0, False, False

    def GetShaderProperty(self):
        return self.sp

    def GetProperty(self):
        return self

    def GetMapper(self):
        return None

    def SetOpacity(self, v):
        self.opacity = v

    def SetForceTranslucent(self, v):
        self.translucent = bool(v)

    def SetForceOpaque(self, v):
        self.opaque = bool(v)


def test_attach_adds_a_discard_that_keeps_vtks_own_texture_step():
    a = Actor()
    a._cutout = True
    cutout_attach(a)
    name, first, value, every = a.sp.added[0]
    assert name == CUTOUT_SLOT and first is True and every is False
    assert "discard" in value and "fragOutput0.a" in value
    assert value.rstrip().endswith(CUTOUT_SLOT)          # the tag stays, so VTK still fills in its own code after ours


def test_attach_removes_it_when_the_actor_is_not_a_cutout():
    a = Actor()
    a._cutout = False
    cutout_attach(a)
    assert a.sp.added == [] and a.sp.cleared == [(formats.UNTINT_SLOT, True), (CUTOUT_SLOT, True)]


def _tr(cutout):
    t = object.__new__(formats._Transp)
    t.opacity, t.force_opaque, t.force_translucent, t.layers, t.cutout = 1.0, False, True, [], cutout
    return t


def test_a_cutout_is_opaque_and_flagged_when_transparency_is_respected():
    a = Actor()
    _tr(True).apply(a, solid=False)
    assert a._cutout is True and a.opaque and not a.translucent      # opaque pass: depth is written, leaves sort right


def test_solid_mode_is_never_a_cutout():
    a = Actor()
    _tr(True).apply(a, solid=True)
    assert a._cutout is False and a.opaque


def test_other_materials_keep_their_own_blending():
    a = Actor()
    _tr(False).apply(a, solid=False)
    assert a._cutout is False and a.translucent and not a.opaque


def test_switching_back_and_forth_follows_the_setting():
    a, t = Actor(), _tr(True)
    t.apply(a, solid=False)
    t.apply(a, solid=True)
    assert a._cutout is False
    t.apply(a, solid=False)
    assert a._cutout is True


class FakeArr:
    def __init__(self, n):
        self.n = n

    def GetNumberOfComponents(self):
        return 4


def test_parts_sharing_a_texture_all_see_its_true_alpha(monkeypatch):
    """A leaf atlas shared by several parts: the first part records the alpha and makes the texture solid, and the parts after
    it must not take the solid alpha for the original."""
    tex = np.zeros((100, 4), np.uint8)
    tex[:, 3] = 255
    tex[:30, 3] = 0                                         # a third of the texture is clear
    true_alpha = tex[:, 3].copy()
    monkeypatch.setattr(formats, "numpy_support", types.SimpleNamespace(vtk_to_numpy=lambda arr: tex))
    shared = {}
    first, second = object.__new__(formats._Transp), object.__new__(formats._Transp)
    for t in (first, second):
        t._shared, t.layers = shared, []
    first._add(FakeArr(100), ())
    tex[:, 3] = 255                                          # the first part made the texture solid
    second._add(FakeArr(100), ())
    assert np.array_equal(first.layers[0][3], true_alpha)
    assert np.array_equal(second.layers[0][3], true_alpha)
    assert detect_cutout(second.layers[0][3])


def test_different_textures_are_kept_apart(monkeypatch):
    a, b = np.zeros((50, 4), np.uint8), np.zeros((50, 4), np.uint8)
    a[:, 3], b[:, 3] = 255, 10
    shared, seen = {}, [a, b]
    monkeypatch.setattr(formats, "numpy_support", types.SimpleNamespace(vtk_to_numpy=lambda arr: seen[arr.n]))
    t = object.__new__(formats._Transp)
    t._shared, t.layers = shared, []
    t._add(FakeArr(0), ())
    t._add(FakeArr(1), ())
    assert t.layers[0][3][0] == 255 and t.layers[1][3][0] == 10


def test_stray_alpha_is_ignored_so_solid_parts_are_not_blended():
    """Lantern.glb: a handful of texels dip below 255, which must not make the wood and chain see-through."""
    a = Actor()
    t = _tr(False)
    t.force_translucent, t.stray_alpha, t.has_effect = False, True, False
    t.apply(a, solid=False)
    assert a.opaque and not a.translucent and a._cutout is False


def test_the_alpha_share_that_counts_is_small_but_not_zero():
    assert 0 < formats.ALPHA_SIGNIFICANT <= 0.05


def _make_transp(monkeypatch, alpha, opaque_material, opacity=1.0, translucent=False):
    """A real _Transp built over one texture with the given alpha column, without VTK."""
    tex = np.zeros((1000, 4), np.uint8)
    tex[:, 3] = alpha
    monkeypatch.setattr(formats, "numpy_support", types.SimpleNamespace(vtk_to_numpy=lambda arr: tex))
    monkeypatch.setattr(formats, "_color_array", lambda ds: (None, None))
    img = types.SimpleNamespace(GetPointData=lambda: types.SimpleNamespace(GetScalars=lambda: FakeArr(1000)))
    texture = types.SimpleNamespace(GetInput=lambda: img)
    a = types.SimpleNamespace(
        GetProperty=lambda: types.SimpleNamespace(GetOpacity=lambda: opacity),
        GetForceOpaque=lambda: False, GetForceTranslucent=lambda: translucent,
        HasTranslucentPolygonalGeometry=lambda: translucent, GetTexture=lambda: texture)
    return formats._Transp(a, None, {}, opaque_material)


def test_an_opaque_gltf_material_ignores_its_textures_alpha(monkeypatch):
    """Shortland.glb: a baked colour map with real alpha in it, in a material that says OPAQUE, loaded see-through."""
    alpha = np.full(1000, 255, np.uint8)
    alpha[:400] = 90
    assert _make_transp(monkeypatch, alpha, False).has_effect                     # without the material's say-so: translucent
    t = _make_transp(monkeypatch, alpha, True, translucent=True)
    assert t.opaque_material and not t.has_effect and not t.force_translucent


def test_an_opaque_material_still_keeps_a_cutout_or_a_real_opacity(monkeypatch):
    mask = np.full(1000, 255, np.uint8)
    mask[:200] = 0
    assert not _make_transp(monkeypatch, mask, True).opaque_material
    assert not _make_transp(monkeypatch, np.full(1000, 255, np.uint8), True, opacity=0.5).opaque_material
