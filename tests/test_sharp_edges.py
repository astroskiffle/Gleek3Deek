"""Sharp edges: an outline along creases with its own angle and colour."""
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _cube_actor():
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkCubeSource(); s.Update()
    m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
    a = vtkActor(); a.SetMapper(m)
    return a


def _sphere_actor():
    from vtkmodules.vtkFiltersSources import vtkSphereSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkSphereSource(); s.SetThetaResolution(40); s.SetPhiResolution(40); s.Update()
    m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
    a = vtkActor(); a.SetMapper(m)
    return a


@needs_qt
def test_outline_follows_the_switch_angle_and_colour():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        v.settings.setValue("sharp_on", "false")
        v.show_model([_cube_actor()], "cube", "")
        assert v._sharp_actors == []
        v.set_sharp(True)
        assert len(v._sharp_actors) == 1
        assert v._sharp_actors[0].GetProperty().GetColor() == pytest.approx((0x14 / 255, 0x16 / 255, 0x1a / 255))
        v.set_sharp_color("#ff0000")
        assert v._sharp_actors[0].GetProperty().GetColor() == (1.0, 0.0, 0.0)
        v.set_sharp(False)
        assert v._sharp_actors == []
        v.set_sharp(True)
        v.show_model([_cube_actor()], "cube2", "")                         # a new model: outlined again, old lines gone
        assert len(v._sharp_actors) == 1
        n_lines = lambda: v._sharp_actors[0].GetMapper().GetInput().GetNumberOfCells() if v._sharp_actors else 0
        assert n_lines() > 0
        v.show_model([_sphere_actor()], "ball", "")                        # a smooth ball: no creases past 30 degrees
        assert n_lines() == 0
        v.settings.setValue("sharp_angle", 5)                              # a very low threshold outlines the facets
        v.sharp_update()
        assert n_lines() > 0
        assert v.sharp_angle() == 5
    finally:
        v.close()


@needs_qt
def test_hidden_parts_have_no_outline_and_the_angle_is_kept_in_range():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200)
        app.processEvents()
        v.settings.setValue("sharp_on", "true")
        v.show_model([_cube_actor(), _cube_actor()], "two", "")
        assert len(v._sharp_actors) == 2
        v.set_part_visible(1, False)
        assert len(v._sharp_actors) == 1
        v.settings.setValue("sharp_angle", 500)
        assert v.sharp_angle() == 85
        v.settings.setValue("sharp_color", "nonsense")
        assert v.sharp_color() == "#14161a"
    finally:
        v.close()
