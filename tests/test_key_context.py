import types
import numpy as np
import pytest

import viewer_camera as vc
import viewer_measure as vm


def test_target_box_for_measure_and_parts():
    pts = [np.array([0., 0, 0]), np.array([2., 4, 6])]
    lo, hi = vc.CameraMixin._target_box(None, "measure", pts)
    assert list(lo) == [0, 0, 0] and list(hi) == [2, 4, 6]
    actors = [types.SimpleNamespace(GetBounds=lambda: (0, 1, 0, 1, 0, 1)),
              types.SimpleNamespace(GetBounds=lambda: (5, 6, -2, 0, 3, 4))]
    s = types.SimpleNamespace(actors=actors)
    lo, hi = vc.CameraMixin._target_box(s, "parts", [0, 1])
    assert list(lo) == [0, -2, 0] and list(hi) == [6, 1, 4]


def test_measure_undo_point_removes_last():
    calls = []
    s = types.SimpleNamespace(_meas_pts=[1, 2, 3], _measure_rebuild=lambda: calls.append("r"),
                              measure_changed=types.SimpleNamespace(emit=lambda: calls.append("e")))
    vm.MeasureMixin.measure_undo_point(s)
    assert s._meas_pts == [1, 2] and calls == ["r", "e"]
    s._meas_pts = []
    vm.MeasureMixin.measure_undo_point(s)
    assert calls == ["r", "e"]                                     # nothing to undo, nothing emitted


def test_escape_leaves_measure_before_closing():
    mv = pytest.importorskip("main_viewer")
    cls = next(c for c in vars(mv).values() if isinstance(c, type) and hasattr(c, "_escape"))
    log = []
    viewer = types.SimpleNamespace(measure_on=True, set_measure_mode=lambda on: log.append(("measure", on)))
    app = types.SimpleNamespace(viewer=viewer, stack=types.SimpleNamespace(currentWidget=lambda: viewer),
                                statusBar=lambda: types.SimpleNamespace(showMessage=lambda *a: log.append("msg")),
                                close_viewer=lambda: log.append("close"))
    cls._escape(app)
    assert log == [("measure", False), "msg"]
    viewer.measure_on = False
    sel = [True]
    viewer.clear_part_selection = lambda: bool(sel and sel.pop())      # one selection to clear
    cls._escape(app)
    assert log[-1] == "msg"                                            # cleared the selection, stayed in the viewer
    cls._escape(app)
    assert log[-1] == "close"


def test_views_frame_the_selection_but_r_shows_the_model():
    vtk = pytest.importorskip("vtkmodules.vtkRenderingCore")
    if type(vtk).__name__ == "MagicMock" or not hasattr(vtk, "vtkRenderer"):
        pytest.skip("needs the real VTK")
    ren = vtk.vtkRenderer()
    if type(ren.GetActiveCamera().GetDistance()).__name__ == "MagicMock":
        pytest.skip("needs the real VTK")
    msgs = []
    far = types.SimpleNamespace(GetBounds=lambda: (90, 100, 0, 10, 0, 10), GetVisibility=lambda: True)
    near = types.SimpleNamespace(GetBounds=lambda: (0, 1, 0, 1, 0, 1), GetVisibility=lambda: True)
    s = types.SimpleNamespace(renderer=ren, actors=[near, far], measure_on=False, _meas_pts=[], sel_parts=[0],
                              rw=types.SimpleNamespace(Render=lambda: None),
                              message=types.SimpleNamespace(emit=msgs.append),
                              _axes_vectors=lambda: (np.array([0., 0, 1]), np.array([0., -1, 0]), np.array([1., 0, 0])),
                              _model_bounds=lambda: (np.zeros(3), np.array([100., 10, 10])))
    s._frame_target = lambda: vc.CameraMixin._frame_target(s)
    s._target_box = lambda k, w: vc.CameraMixin._target_box(s, k, w)
    s._frame_box = lambda lo, hi: vc.CameraMixin._frame_box(s, lo, hi)
    s._reset_camera = lambda: ren.ResetCamera(0, 100, 0, 10, 0, 10)
    cam = ren.GetActiveCamera()
    cam.SetPosition(0, 0, 500); cam.SetFocalPoint(50, 5, 5)
    vc.CameraMixin.set_view(s, "top")
    assert np.allclose(cam.GetFocalPoint(), (0.5, 0.5, 0.5), atol=0.6) and msgs
    vc.CameraMixin.set_view(s, "top", scope="model")
    assert cam.GetFocalPoint()[0] > 30                                   # whole model again


def test_clear_part_selection():
    sc = pytest.importorskip("viewer_scene")
    cls = next(c for c in vars(sc).values() if isinstance(c, type) and hasattr(c, "clear_part_selection"))
    cleared = []
    panel = types.SimpleNamespace(parts=types.SimpleNamespace(clearSelection=lambda: cleared.append(1)))
    s = types.SimpleNamespace(sel_parts=[2], _materials_panel=panel, highlight_parts=lambda i: cleared.append(i))
    assert cls.clear_part_selection(s) is True and cleared == [1, []]
    s.sel_parts = []
    assert cls.clear_part_selection(s) is False
