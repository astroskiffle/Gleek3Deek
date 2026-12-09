"""Part properties card: facts about the clicked part, or the totals of a selection."""
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _box(x=2, y=1, z=1, color=(1.0, 0.0, 0.0), name="Door", path=("Car", "Door")):
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    s = vtkCubeSource(); s.SetXLength(x); s.SetYLength(y); s.SetZLength(z); s.Update()
    m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
    a = vtkActor(); a.SetMapper(m)
    a.GetProperty().SetColor(*color)
    a._name, a._path = name, path
    return a


@needs_qt
def test_facts_for_one_part_and_for_a_selection():
    import partinfo
    acts = [_box(), _box(4, 2, 1, (0.0, 1.0, 0.0), "Wheel", ("Car", "Wheels", "Wheel")), _box(1, 1, 1, name="", path=None)]
    f = dict(partinfo.part_facts(acts, [1], "Y"))
    assert f["Name"] == "Wheel" and f["Place in file"] == "Car  ▸  Wheels  ▸  Wheel"
    assert f["Colour"] == "#00ff00" and f["Faces"] == "6" and f["Vertices"] == "24"
    assert f["Width (X)"] == "4.000" and f["Height (Y)"] == "2.000" and f["Maps"].startswith("none")
    assert f["Shown"] == "yes" and f["Part"] == "2 of 3"
    z = dict(partinfo.part_facts(acts, [0], "Z"))
    assert "Depth (Y)" in z and "Height (Z)" in z                       # the labels follow the up axis
    assert "Place in file" not in dict(partinfo.part_facts(acts, [2], "Y"))
    acts[0].SetVisibility(False)
    g = dict(partinfo.part_facts(acts, [0, 1], "Y"))
    assert g["Parts selected"] == "2 of 3" and g["Faces"] == "12" and g["Hidden"] == "1"
    assert g["Materials"] == "2"
    assert partinfo.part_facts(acts, [], "Y") == [] and partinfo.part_facts(acts, [9], "Y") == []
    assert "<table" in partinfo.facts_html([("A<b>", "1 & 2")]) and "&lt;b&gt;" in partinfo.facts_html([("A<b>", "x")])


@needs_qt
def test_the_card_follows_the_selection_in_the_panel():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from panels_materials import MaterialsPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_box(), _box(4, 2, 1, (0.0, 1.0, 0.0), "Wheel", ("Car", "Wheels", "Wheel"))], "car", "")
        panel = MaterialsPanel(None, v)
        panel.show(); panel._parts_tex_sync()
        assert "Click a part" in panel.part_props.text()
        panel.parts.item(1).setSelected(True)
        assert "Wheel" in panel.part_props.text() and "#00ff00" in panel.part_props.text()
        panel.parts.clearSelection()
        panel.parts.item(0).setSelected(True)
        panel.parts.item(1).setSelected(True)
        assert "Parts selected" in panel.part_props.text()
        panel.parts.clearSelection()
        assert "Click a part" in panel.part_props.text()
        panel.close()
    finally:
        v.close()


@needs_qt
def test_ctrl_click_on_empty_space_unselects_all_parts(monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from panels_materials import MaterialsPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        v.show_model([_box(), _box(4, 2, 1, (0.0, 1.0, 0.0), "Wheel", ("Car", "Wheels", "Wheel"))], "car", "")
        panel = MaterialsPanel(None, v)
        panel.show(); panel._parts_tex_sync()
        v.parts_pick_on = True
        panel.parts.item(0).setSelected(True)
        panel.parts.item(1).setSelected(True)
        assert panel._selected_rows() == [0, 1]
        monkeypatch.setattr(v, "_pick_part", lambda x, y: -1)               # nothing under the cursor
        v.click_choose_part(5, 5, add=False)                               # a plain click on empty space keeps the selection
        assert panel._selected_rows() == [0, 1]
        v.click_choose_part(5, 5, add=True)                                # Ctrl+click on empty space clears it
        assert panel._selected_rows() == [] and "Click a part" in panel.part_props.text()
        monkeypatch.setattr(v, "_pick_part", lambda x, y: 1)
        v.click_choose_part(5, 5, add=True)                                # Ctrl+click on a part still adds it
        assert panel._selected_rows() == [1]
        panel.close()
    finally:
        v.close()


@needs_qt
def test_part_list_gives_each_part_as_plain_data():
    import partinfo
    acts = [_box(), _box(4, 2, 1, (0.0, 1.0, 0.0), "Wheel", ("Car", "Wheels", "Wheel")), _box(1, 1, 1, name="", path=None)]
    acts[2].SetVisibility(False)
    r = partinfo.part_list(acts, scale=10.0)
    assert r["count"] == 3 and r["listed"] == 3 and "truncated" not in r
    a, b, c = r["parts"]
    assert a["part"] == 1 and a["name"] == "Door" and a["size"] == [20.0, 10.0, 10.0] and a["colour"] == "#ff0000"
    assert b["name"] == "Wheel" and b["path"] == ["Car", "Wheels", "Wheel"] and b["faces"] == 6 and b["vertices"] == 24
    assert c["name"] == "Part 3" and c["path"] is None and c["shown"] is False and c["maps"] == []
    cut = partinfo.part_list(acts, limit=2)
    assert cut["listed"] == 2 and cut["count"] == 3 and cut["truncated"] is True
    import json
    json.dumps(r)                                                           # plain data only


@needs_qt
def test_audit_parts_section_is_off_unless_asked():
    from analysis import audit_model
    acts = [_box(), _box(name="Wheel")]
    assert "part_list" not in audit_model(acts, "x.glb", {"info"})
    assert audit_model(acts, "x.glb", {"parts"})["part_list"]["count"] == 2
