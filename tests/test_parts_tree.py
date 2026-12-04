"""The Parts tree: where the file's own hierarchy comes from, how it is laid out and how ticks behave."""
import pytest

import formats
import panels_scene
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_plan_hangs_parts_under_their_nodes():
    plan = panels_scene.part_tree_plan([("Car", "Wheels", "Left"), ("Car", "Wheels", "Right"), ("Car", "Body"), None, ()])
    assert plan[0] == (("Car", "Wheels"), "Left")           # one part on a node: shown as that node
    assert plan[1] == (("Car", "Wheels"), "Right")
    assert plan[2] == (("Car",), "Body")
    assert plan[3] == ((), None) and plan[4] == ((), None)  # no hierarchy: a plain top-level entry


def test_a_node_holding_several_parts_becomes_a_group():
    plan = panels_scene.part_tree_plan([("Lamp", "Shade"), ("Lamp", "Shade"), ("Lamp", "Base")])
    assert plan[0] == (("Lamp", "Shade"), None) and plan[1] == (("Lamp", "Shade"), None)
    assert plan[2] == (("Lamp",), "Base")


def test_gltf_primitives_carry_their_node_names(tmp_path):
    import json
    import struct
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
           "nodes": [{"name": "Car", "children": [1, 2]}, {"name": "Wheel", "mesh": 0}, {"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                          "min": [0, 0, 0], "max": [1, 1, 0]}],
           "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"byteLength": 36, "uri": "b.bin"}]}
    (tmp_path / "b.bin").write_bytes(struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0))
    p = tmp_path / "car.gltf"
    p.write_text(json.dumps(doc))
    prims = formats.gltf_primitive_materials(str(p))
    assert [x["path"] for x in prims] == [("Car", "Wheel"), ("Car", "Node 2")]


@needs_qt
def test_tree_ticks_follow_the_groups():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    t = panels_scene.PartsList()
    ents = [{"name": "", "info": "1 faces", "path": ("Car", "Wheels", "L"), "checked": True},
            {"name": "", "info": "1 faces", "path": ("Car", "Wheels", "R"), "checked": True},
            {"name": "Seat", "info": "2 faces", "path": ("Car", "Seat"), "checked": True},
            {"name": "Loose", "info": "3 faces", "path": None, "checked": True}]
    t.set_parts(ents)
    assert t.count() == 4 and t.topLevelItemCount() == 2            # the car group and the loose part
    car = t.topLevelItem(0)
    assert car.text(0).startswith("Car") and "3 parts" in car.text(0)
    assert t.row(car) == -1 and [t.row(x) for x in t.leaves(car)] == [0, 1, 2]
    t.item(0).setCheckState(0, Qt.Unchecked)
    t.sync_groups()
    wheels = car.child(0)
    assert wheels.checkState(0) == Qt.PartiallyChecked and car.checkState(0) == Qt.PartiallyChecked
    t.item(1).setCheckState(0, Qt.Unchecked)
    t.sync_groups()
    assert wheels.checkState(0) == Qt.Unchecked and car.checkState(0) == Qt.PartiallyChecked
    car.setSelected(True)                                           # selecting a group selects what is under it
    assert t.selected_rows() == [0, 1, 2]
    t.set_parts(ents)                                               # a rebuild keeps what was open
    assert t.count() == 4
    t.set_parts([{"name": "", "info": "x", "path": None, "checked": True}] * 3)
    assert t.topLevelItemCount() == 3 and [t.row(t.topLevelItem(i)) for i in range(3)] == [0, 1, 2]


@needs_qt
def test_group_tick_hides_its_parts_in_the_viewer():
    pytest.importorskip("PySide6")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from vtkmodules.vtkFiltersSources import vtkCubeSource
    from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
    from panels_materials import MaterialsPanel
    app = QApplication.instance() or QApplication([])
    v = viewer_mod.Viewer()
    try:
        v.show(); v.resize(300, 200); app.processEvents()
        acts = []
        for path in (("Car", "Wheels", "L"), ("Car", "Wheels", "R"), ("Car", "Seat"), None):
            s = vtkCubeSource(); s.Update()
            m = vtkPolyDataMapper(); m.SetInputData(s.GetOutput())
            a = vtkActor(); a.SetMapper(m); a._path = path
            acts.append(a)
        v.show_model(acts, "car", "")
        panel = MaterialsPanel(None, v)
        panel.show(); panel._parts_tex_sync()
        car = panel.parts.topLevelItem(0)
        wheels = car.child(0)
        wheels.setCheckState(0, Qt.Unchecked)                     # the user unticks the Wheels group
        assert [a.GetVisibility() for a in acts] == [False, False, True, True]
        assert car.checkState(0) == Qt.PartiallyChecked
        panel.parts.item(0).setCheckState(0, Qt.Checked)          # ticking one wheel shows it again
        assert acts[0].GetVisibility() and not acts[1].GetVisibility()
        car.setSelected(True)
        assert panel._selected_rows() == [0, 1, 2]
        panel.close()
    finally:
        v.close()
