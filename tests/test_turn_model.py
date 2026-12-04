"""Turn model: quarter-turns kept per file, applied to the viewer and to thumbnails."""
import numpy as np
import pytest

import turn
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _m(t):
    return np.array(t, float).reshape(3, 3)


def test_quarter_turns_are_proper_rotations():
    for ax in "XYZ":
        r = _m(turn.quarter(ax))
        assert np.allclose(r @ r.T, np.eye(3)) and np.isclose(np.linalg.det(r), 1)
        assert turn.quarter(ax, 4) == turn.IDENTITY
        assert turn.quarter(ax, -1) == turn.quarter(ax, 3)
    assert np.allclose(_m(turn.quarter("Z")) @ [1, 0, 0], [0, 1, 0])           # +90° about Z: X goes to Y
    assert np.allclose(_m(turn.quarter("X")) @ [0, 1, 0], [0, 0, 1])           # Y goes to Z


def test_encode_parse_round_trip_and_junk_is_ignored():
    r = turn.mul(turn.quarter("X"), turn.quarter("Y"))
    assert turn.parse(turn.encode(r)) == r
    for junk in ("", "1,2,3", "1,1,0,0,1,0,0,0,1", "a,b", None, "2,0,0,0,1,0,0,0,1"):
        assert turn.parse(junk) == turn.IDENTITY


def test_about_centre_keeps_the_centre_fixed():
    flat = np.array(turn.about_centre(turn.quarter("Z"), (3, 4, 5))).reshape(4, 4)
    assert np.allclose(flat @ [3, 4, 5, 1], [3, 4, 5, 1])
    assert np.allclose(flat @ [4, 4, 5, 1], [3, 5, 5, 1])


def _box(x=2, y=1, z=1):
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkCubeSource(); s.SetXLength(x); s.SetYLength(y); s.SetZLength(z); s.Update()
    m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
    a = vtkActor(); a.SetMapper(m)
    return a


@needs_qt
def test_apply_to_actors_swaps_the_extents():
    a = _box(4, 2, 1)
    turn.apply_to_actors([a], turn.quarter("Z"))
    b = a.GetBounds()
    assert np.allclose([b[1] - b[0], b[3] - b[2], b[5] - b[4]], [2, 4, 1])
    turn.apply_to_actors([a], turn.quarter("Z", -1))
    b = a.GetBounds()
    assert np.allclose([b[1] - b[0], b[3] - b[2], b[5] - b[4]], [4, 2, 1])


@needs_qt
def test_viewer_turns_remembers_and_resets(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    import gallery
    app = QApplication.instance() or QApplication([])
    p = str(tmp_path / "x.obj")
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_box(4, 2, 1)], "x", p)
        v.turn_model("Z")
        b = v.actors[0].GetBounds()
        assert np.allclose([b[1] - b[0], b[3] - b[2]], [2, 4])
        assert gallery.TURN.get(p) == turn.quarter("Z")                       # remembered
        v.show_model([_box(4, 2, 1)], "x", p)                                 # opened again: turned the same way
        b = v.actors[0].GetBounds()
        assert np.allclose([b[1] - b[0], b[3] - b[2]], [2, 4])
        v.reset_position()
        b = v.actors[0].GetBounds()
        assert np.allclose([b[1] - b[0], b[3] - b[2]], [2, 4])                # "Reset position" keeps the turn
        v.reset_turn()
        b = v.actors[0].GetBounds()
        assert np.allclose([b[1] - b[0], b[3] - b[2]], [4, 2])
        assert gallery.TURN.get(p) == turn.IDENTITY
    finally:
        v.close()
        gallery.TURN.set(p, turn.IDENTITY)
