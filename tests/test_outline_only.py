"""Outline only: the surface draws nothing (see-through) or a flat background colour (hidden lines), and the sharp edges
that make the picture are switched on and off with it."""
import pytest

import viewer as viewer_mod
import viewer_helpers
from panels_scene import VIEW_CHANNELS, OUTLINE_MODES

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_the_shader_bodies_exist():
    assert "discard" in viewer_helpers.VIEW_SHADERS["lines_see"]
    assert "@FILL@" in viewer_helpers.VIEW_SHADERS["lines_fill"]
    assert [k for k, _l in VIEW_CHANNELS][-2:] == list(OUTLINE_MODES)


def _cube():
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkCubeSource(); s.Update()
    m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
    a = vtkActor(); a.SetMapper(m)
    return a


@needs_qt
def test_outline_modes_turn_the_edges_on_and_back_off():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        v.settings.setValue("sharp_on", "false")
        v.act_sharp.setChecked(False)
        v.show_model([_cube()], "c", "")
        v.set_view_channel("lines_see")
        assert v.mode == "lines_see" and v.sharp_on() and len(v._sharp_actors) == 1       # edges came on by themselves
        v.set_view_channel("lines_fill")
        assert v.mode == "lines_fill" and v.sharp_on()
        code = v._view_shader_code("lines_fill")
        assert "@FILL@" not in code and "vec3(" in code
        v.set_view_channel("albedo")
        assert not v.sharp_on() and v._sharp_actors == []                                 # and went off again
        v.act_sharp.setChecked(True)                                                      # the person's own choice stays
        v.set_view_channel("lines_see")
        v.set_view_channel("surface")
        assert v.sharp_on()
    finally:
        v.close()


@needs_qt
def test_the_fill_follows_the_background_and_v_skips_the_outline_modes():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        v.show_model([_cube()], "c", "")
        v.set_view_channel("lines_fill")
        v.set_background(3)                                                               # white
        assert "vec3(1.0000, 1.0000, 1.0000)" in v._view_shader_code("lines_fill")
        v.set_background(4)                                                               # black
        assert "vec3(0.0000, 0.0000, 0.0000)" in v._view_shader_code("lines_fill")
        v.set_mode("surface", force=True)
        seen = set()
        for _ in range(6):
            v.cycle_view_channel()
            seen.add(v.mode)
        assert not any(m.startswith("lines_") for m in seen)
    finally:
        v.close()
