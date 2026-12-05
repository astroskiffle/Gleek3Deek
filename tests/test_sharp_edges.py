"""Sharp edges: an outline along creases with its own angle and colour."""
import pytest

import viewer as viewer_mod
import viewer_sharp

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
        v.settings.setValue("sharp_color", "#14161a")
        v.settings.setValue("sharp_angle", 30)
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
        v.show_model([_cube_actor()], "cube2", "")                         # a new model opens plain, old lines gone
        assert v._sharp_actors == []
        v.set_sharp(True)
        assert len(v._sharp_actors) == 1
        n_lines = lambda: v._sharp_actors[0].GetMapper().GetInput().GetNumberOfCells() if v._sharp_actors else 0
        assert n_lines() > 0
        v.show_model([_sphere_actor()], "ball", "")                        # a smooth ball: no creases past 30 degrees
        v.set_sharp(True)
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
        v.show_model([_cube_actor(), _cube_actor()], "two", "")
        v.set_sharp(True)
        assert len(v._sharp_actors) == 2
        v.set_part_visible(1, False)
        assert len(v._sharp_actors) == 1
        v.settings.setValue("sharp_angle", 500)
        assert v.sharp_angle() == 85
        v.settings.setValue("sharp_color", "nonsense")
        assert v.sharp_color() == "#14161a"
    finally:
        v.close()


def test_a_newly_opened_model_starts_without_the_outline():
    import viewer as viewer_mod
    if viewer_mod._QtBase is object:
        import pytest
        pytest.skip("needs the real Qt")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper

    def cube():
        s = vtkCubeSource(); s.Update()
        m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
        a = vtkActor(); a.SetMapper(m)
        return a
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([cube()], "a", "")
        v.set_sharp(True)
        v.act_sharp.setChecked(True)
        assert v.sharp_on() and v._sharp_actors
        v.show_model([cube()], "b", "")                  # the next model opens plain
        assert not v.sharp_on() and v._sharp_actors == [] and not v.act_sharp.isChecked()
        v.set_view_channel("lines_see")                  # the outline-only modes still bring it back by themselves
        assert v.sharp_on()
    finally:
        v.close()


def test_a_big_model_is_outlined_on_worker_threads_and_reuses_the_result(monkeypatch):
    import time
    import viewer as viewer_mod
    if viewer_mod._QtBase is object:
        pytest.skip("needs the real Qt")
    import viewer_sharp
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(viewer_sharp, "SYNC_FACES", 0)                   # treat every model as big
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_cube_actor(), _cube_actor()], "two", "")
        v.set_sharp(True)
        assert v._sharp_actors == [] and v._sharp_pending is not None     # building in slices: the window is not blocked
        end = time.time() + 20
        while v._sharp_pending is not None and time.time() < end:
            app.processEvents(); time.sleep(0.01)
        assert len(v._sharp_actors) == 2
        v.set_part_visible(1, False)                                      # cached outlines: instant, no new build
        assert len(v._sharp_actors) == 1 and v._sharp_pending is None
        v.set_sharp(True)
        v.show_model([_cube_actor()], "next", "")                         # a new model drops the old results and builds
        assert v._sharp_actors == [] and not v.sharp_on()
    finally:
        v.close()


def test_distance_fade_compiles_and_follows_the_camera():
    import viewer as viewer_mod
    if viewer_mod._QtBase is object:
        pytest.skip("needs the real Qt")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.settings.setValue("sharp_fade", "false")
        v.show_model([_cube_actor()], "c", "")
        v.set_sharp(True)
        la = v._sharp_actors[0]
        assert la.GetShaderProperty().GetNumberOfShaderReplacements() == 1          # fade off: only the hidden-line nudge
        v.set_sharp_fade(True)
        la = v._sharp_actors[0]
        assert la.GetShaderProperty().GetNumberOfShaderReplacements() == 4
        v.rw.Render()
        assert not v._sharp_fade_broken                                                      # the shader built
        vals = v._sharp_fade_vals
        assert vals["uD1"] > vals["uD0"] > 0                                                 # nearest and farthest distances
        assert "uD0" in la.GetShaderProperty().GetFragmentCustomUniforms().GetDeclarations()
        v.set_sharp_fade_strength(80)
        assert abs(v._sharp_fade_vals["uK"] - 0.8) < 1e-6
        before = vals["uD0"]
        v.renderer.GetActiveCamera().Dolly(2.0)                                              # move closer: distances shrink
        assert v._sharp_fade_vals["uD0"] < before
        v.set_sharp_fade(False)
        assert v._sharp_actors[0].GetShaderProperty().GetNumberOfShaderReplacements() == 1
    finally:
        v.settings.setValue("sharp_fade", "false")
        v.close()


def test_hidden_line_nudge_is_a_world_distance_that_follows_the_view():
    import viewer as viewer_mod
    if viewer_mod._QtBase is object:
        pytest.skip("needs the real Qt")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.settings.setValue("sharp_fade", "false")
        v.show_model([_cube_actor()], "c", "")
        v.set_sharp(True)
        la = v._sharp_actors[0]
        assert "gkSharpK" in la.GetShaderProperty().GetVertexCustomUniforms().GetDeclarations()
        v.rw.Render()
        assert not v._sharp_bias_broken                                   # the shader built
        k = v._sharp_bias_k
        assert k < 0                                                      # towards the camera = smaller depth
        near, far = v.renderer.GetActiveCamera().GetClippingRange()
        lo, hi = v._model_bounds()
        import numpy as np
        delta = float(np.linalg.norm(np.asarray(hi) - np.asarray(lo))) * viewer_sharp.BIAS_FRACTION
        assert k == pytest.approx(delta * (-2.0 * far * near / (far - near)), rel=1e-6)
        # a graphics card that refuses the shader: plain polygon offset instead, no custom shader
        v._sharp_bias_broken = True
        v.sharp_update(render=False)
        assert v._sharp_actors[0].GetShaderProperty().GetNumberOfShaderReplacements() == 0
    finally:
        v._sharp_bias_broken = False
        v.close()


def test_sharp_outline_is_cut_by_the_cross_section_too():
    import viewer as viewer_mod
    if viewer_mod._QtBase is object:
        pytest.skip("needs the real Qt")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_cube_actor()], "c", "")
        v.set_sharp(True)
        assert v._sharp_actors[0].GetMapper().GetNumberOfClippingPlanes() == 0
        v.set_section(True)                                                  # section after the outline: it is cut as well
        assert v._sharp_actors[0].GetMapper().GetNumberOfClippingPlanes() == 1
        v.sharp_update()                                                     # the outline is rebuilt (angle, parts hidden ...)
        assert v._sharp_actors[0].GetMapper().GetNumberOfClippingPlanes() == 1
        v.set_section(False)
        assert v._sharp_actors[0].GetMapper().GetNumberOfClippingPlanes() == 0
        v.set_section(True)                                                  # section first, outline after
        v.set_sharp(False)
        v.set_sharp(True)
        assert v._sharp_actors[0].GetMapper().GetNumberOfClippingPlanes() == 1
        v.rw.Render()
        assert not v._sharp_bias_broken
    finally:
        v.set_section(False)
        v.close()
