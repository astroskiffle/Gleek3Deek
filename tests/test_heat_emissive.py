import types

import pytest

pytest.importorskip("PySide6.QtWidgets")
import viewer_uv


class _P:
    def SetLighting(self, v): pass
    def SetInterpolation(self, v): pass
    def SetTexture(self, n, t): pass


class _CD:
    def RemoveArray(self, n): pass
    def SetScalars(self, a): pass


def _stub(broken):
    calls = []
    st = {"pd": types.SimpleNamespace(GetCellData=lambda: _CD()), "old": None,
          "m": types.SimpleNamespace(SetScalarVisibility=lambda v: None, SetScalarMode=lambda v: None,
                                     SetColorMode=lambda v: None),
          "actor": types.SimpleNamespace(GetProperty=lambda: _P(), SetTexture=lambda t: None), "tex": None}
    return types.SimpleNamespace(_uv_saved={1: st}, _emis_broken=broken, mode="surface", _install_env=lambda: None,
                                 set_mode=lambda m, force=False: calls.append((m, force))), calls


def test_restoring_the_heatmap_gives_a_glow_switched_off_by_it_another_try():
    v, calls = _stub(True)
    viewer_uv.UvMixin._uv_restore_heatmap(v)
    assert v._emis_broken is False and calls == [("surface", True)]


def test_restoring_leaves_a_working_glow_alone():
    v, calls = _stub(False)
    viewer_uv.UvMixin._uv_restore_heatmap(v)
    assert calls == []


def test_a_colour_map_taken_off_and_put_back_is_kept():
    vtk = pytest.importorskip("vtkmodules.vtkRenderingCore")
    from vtkmodules.vtkRenderingCore import vtkActor, vtkTexture
    from formats import set_prop_texture
    prop = vtkActor().GetProperty()
    if "Mock" in type(prop).__name__ or "Mock" in type(vtkTexture()).__name__:
        pytest.skip("mocked VTK")
    for name in ("albedoTex", "emissiveTex"):
        tex = vtkTexture()
        tex.UseSRGBColorSpaceOff()                   # how the viewer keeps colour maps
        set_prop_texture(prop, name, tex)
        assert prop.GetTexture(name) is tex
        assert not tex.GetUseSRGBColorSpace()        # and the flag is back as it was
        prop.RemoveTexture(name)
    nrm = vtkTexture()
    set_prop_texture(prop, "normalTex", nrm)
    assert prop.GetTexture("normalTex") is nrm
