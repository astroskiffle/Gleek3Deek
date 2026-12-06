import types
import numpy as np
import pytest

import viewer_camera as vc


def _stub(measure=False, pts=(), sel=(), vis=None):
    n = 3
    actors = [types.SimpleNamespace(GetVisibility=(lambda i=i: True if vis is None else vis[i])) for i in range(n)]
    return types.SimpleNamespace(measure_on=measure, _meas_pts=list(pts), sel_parts=list(sel), actors=actors)


def test_f_prefers_measure_then_selection_then_model():
    t = vc.CameraMixin._frame_target
    assert t(_stub(measure=True, pts=[np.zeros(3)], sel=[1]))[0] == "measure"
    assert t(_stub(measure=False, pts=[np.zeros(3)], sel=[1]))[0] == "parts"       # points left over do not count
    assert t(_stub(measure=True, pts=[], sel=[1, 2]))[0] == "parts"
    assert t(_stub())[0] == "model"


def test_hidden_or_stale_selection_is_ignored():
    t = vc.CameraMixin._frame_target
    assert t(_stub(sel=[1], vis=[True, False, True]))[0] == "model"
    assert t(_stub(sel=[9]))[0] == "model"


def test_tiny_boxes_are_widened():
    vtk = pytest.importorskip("vtkmodules.vtkRenderingCore")
    if type(vtk).__name__ == "MagicMock" or not hasattr(vtk, "vtkRenderer"):
        pytest.skip("needs the real VTK")
    ren = vtk.vtkRenderer()
    s = types.SimpleNamespace(renderer=ren, _model_bounds=lambda: (np.zeros(3), np.full(3, 100.0)))
    cam = ren.GetActiveCamera()
    cam.SetPosition(0, 0, 500)
    cam.SetFocalPoint(50, 50, 50)
    vc.CameraMixin._frame_box(s, (10, 10, 10), (10, 10, 10))                    # one point
    d = float(np.linalg.norm(np.array(cam.GetPosition()) - np.array(cam.GetFocalPoint())))
    assert 1.0 < d < 400.0                                                          # close, but not at the point itself
