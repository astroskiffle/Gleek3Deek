"""Exploded view: parts move apart from the model's centre and come back together."""
import pytest

import viewer as viewer_mod
import viewer_explode as ex

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_offsets_radiate_from_the_middle_of_the_whole_model():
    centres = [(0, 0, 0), (10, 0, 0), (5, 0, 0)]                  # the middle is x = 5
    offs = ex.explode_offsets(centres, 1.0, reach=1.0)
    assert offs == [(-5.0, 0.0, 0.0), (5.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
    assert ex.explode_offsets(centres, 0.0) == [(0, 0, 0)] * 3 or all(abs(c) < 1e-9 for o in ex.explode_offsets(centres, 0.0) for c in o)
    half = ex.explode_offsets(centres, 0.5, reach=1.0)
    assert half[1] == (2.5, 0.0, 0.0)
    assert ex.explode_offsets([], 1.0) == []


@needs_qt
def test_viewer_explodes_and_returns(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gpucheck
    from vtkmodules.vtkRenderingCore import vtkActor
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(400, 300)
        app.processEvents()
        v.show_model(gpucheck.build_emissive_scene(), "t", "")
        n = len(v.actors)
        if n < 2:
            pytest.skip("test scene has one part")
        assert v.can_explode()
        before = [a.GetPosition() for a in v.actors]
        v.set_explode(1.0)
        moved = [a.GetPosition() for a in v.actors]
        assert any(m != b for m, b in zip(moved, before))
        v.set_explode(0.0)
        assert [a.GetPosition() for a in v.actors] == before
        v.set_explode(0.5)
        v.show_model(gpucheck.build_emissive_scene(), "t2", "")
        assert v.explode == 0.0 and all(a.GetPosition() == (0.0, 0.0, 0.0) for a in v.actors)
    finally:
        v.close()


@needs_qt
def test_one_part_cannot_explode():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        src = vtkCubeSource(); src.Update()
        m = vtkPolyDataMapper(); m.SetInputData(src.GetOutput())
        a = vtkActor(); a.SetMapper(m)
        v.show_model([a], "cube", "")
        assert not v.can_explode()
        v.set_explode(1.0)
        assert v.explode == 0.0 and a.GetPosition() == (0.0, 0.0, 0.0)
    finally:
        v.close()
