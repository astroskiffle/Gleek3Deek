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
