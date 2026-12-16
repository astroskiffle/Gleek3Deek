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


def _presentation_app(in_viewer=True, drawer_open=True):
    """A stand-in MainWindow with just enough of DocksMixin's world for toggle_presentation_mode."""
    log = []
    dock = types.SimpleNamespace(isFloating=lambda: False, hide=lambda: log.append("dock_hide"))
    float_dock = types.SimpleNamespace(isFloating=lambda: True, hide=lambda: log.append("float_hide"))
    return types.SimpleNamespace(
        _presenting=False, _drawer_open=drawer_open, _in_viewer=lambda: in_viewer,
        docks={"materials": dock, "notes": float_dock},
        menuBar=lambda: types.SimpleNamespace(setVisible=lambda on: log.append(("menu", on))),
        statusBar=lambda: types.SimpleNamespace(setVisible=lambda on: log.append(("status", on))),
        left_panel=types.SimpleNamespace(setVisible=lambda on: log.append(("left_panel", on))),
        left_btn=types.SimpleNamespace(setVisible=lambda on: log.append(("left_btn", on))),
        drawer_btn=types.SimpleNamespace(setVisible=lambda on: log.append(("drawer_btn", on))),
        showFullScreen=lambda: log.append("fullscreen"), showNormal=lambda: log.append("normal"),
        _collapse_drawer=lambda animate: log.append(("collapse", animate)),
        _apply_left=lambda: log.append("apply_left"), _apply_drawer=lambda animate: log.append(("apply_drawer", animate)),
        _layout_changed=lambda: log.append("layout_changed"),
    ), log


def test_presentation_mode_hides_chrome_then_restores_it():
    md = pytest.importorskip("main_docks")
    app, log = _presentation_app()
    app._enter_presentation = lambda: md.DocksMixin._enter_presentation(app)
    app._exit_presentation = lambda: md.DocksMixin._exit_presentation(app)
    md.DocksMixin.toggle_presentation_mode(app)
    assert app._presenting is True
    assert ("menu", False) in log and ("status", False) in log
    assert ("left_panel", False) in log and ("left_btn", False) in log and ("drawer_btn", False) in log
    assert ("collapse", False) in log                  # the open drawer is tucked away, not left dangling
    assert "float_hide" in log and "dock_hide" not in log      # only the floating panel needs a direct hide
    assert "fullscreen" in log
    log.clear()
    md.DocksMixin.toggle_presentation_mode(app)
    assert app._presenting is False
    assert "normal" in log and "apply_left" in log and ("apply_drawer", False) in log
    assert ("menu", True) in log and ("status", True) in log
    assert "layout_changed" in log                      # one real save now that the window is back to normal


def test_presentation_mode_does_nothing_in_the_gallery():
    md = pytest.importorskip("main_docks")
    app, log = _presentation_app(in_viewer=False)
    md.DocksMixin.toggle_presentation_mode(app)
    assert app._presenting is False and log == []


def test_save_layout_skipped_while_presenting():
    md = pytest.importorskip("main_docks")
    app = types.SimpleNamespace(_presenting=True)
    md.DocksMixin._save_layout(app)                      # would blow up touching .docks/.settings if it didn't return early


def test_escape_exits_presentation_before_anything_else():
    mv = pytest.importorskip("main_viewer")
    cls = next(c for c in vars(mv).values() if isinstance(c, type) and hasattr(c, "_escape"))
    log = []
    viewer = types.SimpleNamespace(measure_on=True, pt_on=True, pin_mode=True)   # every other mode also "on"
    app = types.SimpleNamespace(viewer=viewer, _presenting=True,
                                toggle_presentation_mode=lambda: log.append("toggled"),
                                stack=types.SimpleNamespace(currentWidget=lambda: viewer))
    cls._escape(app)
    assert log == ["toggled"]                             # nothing else was touched


def test_present_flag_parsed_out_of_the_launch_args():
    m = pytest.importorskip("main")
    assert m._parse_launch_args(["model.obj", "--present"]) == (True, ["model.obj"])
    assert m._parse_launch_args(["--present", "model.obj"]) == (True, ["model.obj"])
    assert m._parse_launch_args(["model.obj"]) == (False, ["model.obj"])
    assert m._parse_launch_args([]) == (False, [])


def test_present_alone_does_not_fall_through_to_the_cli():
    m = pytest.importorskip("main")
    _present, other_args = m._parse_launch_args(["model.obj", "--present"])
    assert not any(a.startswith("-") and not a.startswith("-psn") for a in other_args)   # -> GUI, not cli.run()
    _present, other_args = m._parse_launch_args(["model.obj", "--present", "--verbose"])
    assert any(a.startswith("-") and not a.startswith("-psn") for a in other_args)        # a real option still does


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


def test_orbit_speed_follows_real_time_and_keeps_the_horizon_level(monkeypatch):
    vtk = pytest.importorskip("vtkmodules.vtkRenderingCore")
    if type(vtk).__name__ == "MagicMock" or not hasattr(vtk, "vtkRenderer"):
        pytest.skip("needs the real VTK")
    ren = vtk.vtkRenderer()
    cam = ren.GetActiveCamera()
    cam.SetPosition(10, 0, 0); cam.SetFocalPoint(0, 0, 0); cam.SetViewUp(0, 0, 1)
    u = np.array([0., 0, 1])
    s = types.SimpleNamespace(_dragging=False, actors=[1], isVisible=lambda: True, orbit_speed_idx=0, turntable=True,
                              renderer=ren, rw=types.SimpleNamespace(Render=lambda: None),
                              _axes_vectors=lambda: (u, np.array([0., -1, 0]), np.array([1., 0, 0])))
    s._level_horizon = lambda: vc.CameraMixin._level_horizon(s)
    t = [100.0]
    monkeypatch.setattr(vc.time, "monotonic", lambda: t[0])
    s._orbit_last = 100.0
    t[0] = 100.02
    vc.CameraMixin._orbit_tick(s)
    a1 = np.degrees(np.arctan2(*cam.GetPosition()[1::-1]))
    cam.SetViewUp(0.3, 0, 1)                                     # a tilt that crept in
    t[0] = 100.12                                                # a slow frame: five times the time, five times the turn
    vc.CameraMixin._orbit_tick(s)
    a2 = np.degrees(np.arctan2(*cam.GetPosition()[1::-1]))
    assert abs((a2 - a1) / a1) == pytest.approx(5.0, rel=0.05)
    assert np.allclose(cam.GetViewUp(), (0, 0, 1), atol=1e-6)
