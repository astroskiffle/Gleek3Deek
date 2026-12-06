import types
import numpy as np
import pytest

import notes
import viewer_pins as vp


def test_local_and_world_round_trip_through_a_part_matrix():
    ang = np.radians(30)
    m = np.eye(4)
    m[:3, :3] = [[np.cos(ang), -np.sin(ang), 0], [np.sin(ang), np.cos(ang), 0], [0, 0, 1]]
    m[:3, 3] = [5, -2, 7]
    w = [1.5, 2.0, 3.0]
    loc = vp.to_local(m.flatten().tolist(), w)
    assert np.allclose(vp.to_world(m.flatten().tolist(), loc), w)
    m2 = m.copy(); m2[:3, 3] += [10, 0, 0]                                 # the part was exploded 10 along X
    assert np.allclose(vp.to_world(m2.flatten().tolist(), loc), np.array(w) + [10, 0, 0])


def test_find_part_survives_reordering_and_detects_missing():
    acts = [types.SimpleNamespace(_name="a"), types.SimpleNamespace(_name="b"), types.SimpleNamespace(_name="")]
    assert vp.find_part(acts, "b", 1) == 1
    assert vp.find_part(acts, "b", 0) == 1                                 # parts re-ordered: found by name
    assert vp.find_part(acts, "Part 3", 2) == 2                            # unnamed parts get "Part N"
    assert vp.find_part(acts, "gone", 1) == -1


def test_pin_numbers_follow_creation_order_and_ignore_the_filter(tmp_path):
    m = tmp_path / "x.glb"; m.write_bytes(b"x")
    s = notes.NoteStore(str(m))
    a = s.add("one", pin={"part": "p", "local": [0, 0, 0]})
    s.add("no pin")
    b = s.add("two", pin={"part": "p", "local": [1, 0, 0]})
    s.set_resolved(a["id"], True)
    assert [(i, n["text"]) for i, n in s.pins("all")] == [(1, "one"), (2, "two")]
    assert [(i, n["text"]) for i, n in s.pins("open")] == [(2, "two")]         # still number 2, not 1
    assert s.set_pin(b["id"], None) and [i for i, _n in s.pins("all")] == [1]
    assert s.set_pin(b["id"], {"part": "q", "local": [2, 2, 2]}) and notes.NoteStore(str(m)).get(b["id"])["pin"]["part"] == "q"


def _real_viewer():
    pytest.importorskip("PySide6.QtWidgets")
    import viewer as vmod
    from vtkmodules.vtkRenderingCore import vtkActor
    if not hasattr(vtkActor, "GetMatrix") or not hasattr(vmod.Viewer, "show") or not hasattr(vmod.Viewer, "_pins_update"):
        pytest.skip("needs the real Qt and VTK")
    return vmod


def test_pins_follow_an_exploded_part_and_hide_with_it():
    vmod = _real_viewer()
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    app = QApplication.instance() or QApplication([])
    v = vmod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        acts = []
        for i in range(2):
            s = vtkCubeSource(); s.Update(); mp = vtkPolyDataMapper(); mp.SetInputData(s.GetOutput())
            a = vtkActor(); a.SetMapper(mp); a._name = f"cube{i}"; a.SetPosition(i * 3.0, 0, 0); acts.append(a)
        v.show_model(acts, "m", "")
        v._annotation_renderer()
        pin = {"part": "cube1", "index": 1, "local": [0.5, 0.0, 0.0]}
        v.set_pins([("n1", 1, pin, False)])
        v._pins_update()
        it = v._pin_items[0]
        assert np.allclose(it["pos"], [3.5, 0, 0])
        acts[1].SetPosition(13.0, 0, 0)                                    # exploded
        v._pins_update()
        assert np.allclose(it["pos"], [13.5, 0, 0])
        acts[1].VisibilityOff()
        v._pins_update()
        assert it["pos"] is None and not it["dot"].GetVisibility()
        v.set_pins([])
        assert v._pin_items == []
    finally:
        v.close()


def test_hiding_pins_keeps_them_but_removes_them_from_view_and_hit_testing():
    vmod = _real_viewer()
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    app = QApplication.instance() or QApplication([])
    v = vmod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        s = vtkCubeSource(); s.Update(); mp = vtkPolyDataMapper(); mp.SetInputData(s.GetOutput())
        a = vtkActor(); a.SetMapper(mp); a._name = "cube"
        v.show_model([a], "m", "")
        v._annotation_renderer()
        v.set_pins([("n1", 1, {"part": "cube", "index": 0, "local": [0.0, 0.0, 0.5]}, False)])
        v.set_pins_visible(True); v._pins_update()
        assert v._pin_items[0]["dot"].GetVisibility() and v._pin_items[0]["pos"] is not None
        v.set_pins_visible(False)
        it = v._pin_items[0]
        assert not it["dot"].GetVisibility() and it["pos"] is None and len(v._pin_items) == 1 and not v.act_pins.isChecked()
        assert v._pin_hit(200, 150) == ""
        v.set_pin_mode(True)                                           # placing a pin turns them back on
        assert v.pins_visible and v.act_pins.isChecked() and it["dot"].GetVisibility()
    finally:
        v.close()


def test_note_snapshots_return_pictures_and_put_everything_back():
    vmod = _real_viewer()
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    app = QApplication.instance() or QApplication([])
    v = vmod.Viewer()
    try:
        v.show(); v.resize(400, 300); app.processEvents()
        s = vtkCubeSource(); s.Update(); mp = vtkPolyDataMapper(); mp.SetInputData(s.GetOutput())
        a = vtkActor(); a.SetMapper(mp); a._name = "cube"
        v.show_model([a], "m", ""); app.processEvents()
        cam = v.camera_state()
        pin_cam = dict(cam, pos=[cam["pos"][0] + 1.0, cam["pos"][1], cam["pos"][2]])
        notes_ = [{"id": "n1", "pin": {"part": "cube", "index": 0, "local": [0, 0, .5], "camera": pin_cam}}, {"id": "n2"}]
        v.set_pin_mode(False)
        v.set_pins_visible(False)
        v.set_pins([("n1", 1, notes_[0]["pin"], False)])
        shots, overview = v.note_snapshots(notes_)
        assert set(shots) == {"n1"} and shots["n1"][:2] == b"\xff\xd8" and overview[:2] == b"\xff\xd8"     # JPEG data
        assert np.allclose(v.camera_state()["pos"], cam["pos"]) and v.pins_visible is False and v._pin_selected == ""
    finally:
        v.close()
