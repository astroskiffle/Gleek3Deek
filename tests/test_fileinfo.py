"""What the preview pane says about a file: type explanation, properties, library data, facts, relations."""
import os
import struct

import pytest

import fileinfo
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def test_type_descriptions():
    assert fileinfo.type_info("x/model.LWO")[0] == "Lightwave Object"
    name, what = fileinfo.type_info("m.mtl")
    assert "Material" in name and ".obj" in what
    assert fileinfo.type_info("q.zzz")[0] == "ZZZ file"
    assert fileinfo.type_info(".png")[0] == "PNG picture"
    from formats import ALL_EXTS
    missing = sorted(e for e in ALL_EXTS if e not in fileinfo.TYPE_INFO)
    assert missing == []                           # every model type the program lists has a description


def test_support_notes():
    assert "directly" in fileinfo.support_note("a.obj")
    assert "Assimp" in fileinfo.support_note("a.lwo")
    assert "Blender" in fileinfo.support_note("a.blend")
    assert "closed format" in fileinfo.support_note("a.c4d")
    assert fileinfo.support_note("a.png") == ""


def test_properties(tmp_path):
    p = tmp_path / "a.obj"
    p.write_bytes(b"x" * 3000)
    pr = fileinfo.properties(str(p))
    assert "2.9 KB" in pr["size"] and "3,000 bytes" in pr["size"] and pr["modified"] and pr["folder"] == str(tmp_path)
    assert fileinfo.properties(str(tmp_path / "gone"))["size"] == ""


def test_obj_stl_ply_gltf_facts(tmp_path):
    (tmp_path / "a.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nvt 0 0\nusemtl m\nf 1 2 3 4\n")
    assert fileinfo.quick_facts(str(tmp_path / "a.obj"))[0] == "4 vertices, 2 triangles (1 face)"
    (tmp_path / "b.obj").write_text("v 0 0 0\nf 1 1 1\n")
    assert any("No UV" in x for x in fileinfo.quick_facts(str(tmp_path / "b.obj")))
    stl = tmp_path / "c.stl"
    stl.write_bytes(b"\0" * 80 + struct.pack("<I", 2) + b"\0" * 100)
    assert fileinfo.quick_facts(str(stl)) == ["2 triangles (binary STL)"]
    ply = tmp_path / "d.ply"
    ply.write_bytes(b"ply\nformat ascii 1.0\nelement vertex 5\nproperty float x\nproperty uchar red\nelement face 3\nend_header\n")
    facts = fileinfo.quick_facts(str(ply))
    assert "5 vertices, 3 faces" in facts[0] and any("colours" in x for x in facts)
    g = tmp_path / "e.gltf"
    g.write_text('{"asset": {"version": "2.0", "generator": "Blender"}, "meshes": [{}, {}], "materials": [{}]}')
    assert fileinfo.quick_facts(str(g))[0] == "2 meshes, 1 material"
    j = tmp_path / "f.json"
    j.write_text('{"a": 1, "b": 2}')
    assert "2 entries" in fileinfo.quick_facts(str(j))[0]
    bad = tmp_path / "g.json"
    bad.write_text("{nope")
    assert fileinfo.quick_facts(str(bad)) == ["Not valid JSON."]
    assert fileinfo.quick_facts(str(tmp_path / "missing.obj")) == []          # never raises


def test_uses_and_used_by(tmp_path):
    (tmp_path / "a.obj").write_text("mtllib a.mtl\nv 0 0 0\n")
    (tmp_path / "a.mtl").write_text("newmtl m\nmap_Kd Tex.png\n")
    (tmp_path / "Tex.png").write_bytes(b"x")
    (tmp_path / "other.obj").write_text("v 1 1 1\n")
    r = fileinfo.report(str(tmp_path / "a.obj"))
    assert r["uses"] == ["a.mtl", "Tex.png"]
    assert fileinfo.report(str(tmp_path / "a.mtl"))["used_by"] == ["a.obj"]
    assert fileinfo.report(str(tmp_path / "Tex.png"))["used_by"] == ["a.mtl"]
    assert fileinfo.report(str(tmp_path / "other.obj"))["uses"] == []


def test_info_html_has_type_properties_library_and_relations(tmp_path):
    p = tmp_path / "a.lwo"
    p.write_bytes(b"x" * 10)
    import preview
    meta = {"rating": 4, "color": "green", "tags": ["car", "hero & co"]}
    h = preview.info_html(str(p), meta, {"facts": ["1 thing"], "uses": [], "used_by": ["b.mtl"]})
    for needle in ("Lightwave Object", "Assimp", "PROPERTIES", "10 bytes", "LIBRARY", "★★★★", "Green",
                   "CONTENTS", "1 thing", "RELATED FILES", "Used by", "b.mtl"):
        assert needle in h, needle
    # tags are shaded chips, one per tag, not one comma-joined string
    assert "car&nbsp;" in h and "hero &amp; co&nbsp;" in h
    assert "car, hero" not in h
    none = preview.info_html(str(p), None, None)
    assert "not rated" in none and "Reading the file" in none


def test_info_html_tags_chip_uses_theme_colours(tmp_path):
    p = tmp_path / "a.obj"
    p.write_bytes(b"x")
    import preview
    import theme
    h = preview.info_html(str(p), {"tags": ["car"]}, {"facts": [], "uses": [], "used_by": []})
    assert theme.BORDER_HI in h and theme.TEXT_2 in h
    none = preview.info_html(str(p), {"tags": []}, {"facts": [], "uses": [], "used_by": []})
    assert "none" in none and theme.BORDER_HI not in none


def test_info_html_tag_chips_are_kept_apart_so_they_cannot_visually_merge(tmp_path):
    """Regression test for two earlier attempts at this: the first relied on CSS margin-right between adjacent
    <span> chips, which Qt's rich-text engine ignores on inline spans, so the tags rendered as one squashed,
    unreadable run with no gap at all. The second used a single plain space as the separator, which (per a
    screenshot) rendered with a visibly uneven width between different chip pairs -- a plain breaking space's
    rendered width seems to vary with its neighbouring glyphs under Qt's rich-text layout. The fix is
    preview.TAG_GAP: two non-breaking spaces, which are excluded from that adjustment and render at one fixed
    width throughout."""
    p = tmp_path / "a.obj"
    p.write_bytes(b"x")
    import preview
    h = preview.info_html(str(p), {"tags": ["car", "scifi"]}, {"facts": [], "uses": [], "used_by": []})
    assert f"</span>{preview.TAG_GAP}<span" in h   # the fixed-width gap sits between two chip spans
    assert "</span><span" not in h                 # never directly adjacent
    assert "</span> <span" not in h                # and never a single plain space either


@needs_qt
def test_pane_fills_the_info_panel(tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from preview import PreviewPane
    (tmp_path / "a.obj").write_text("mtllib a.mtl\nv 0 0 0\n")
    (tmp_path / "a.mtl").write_text("newmtl m\n")
    pv = PreviewPane()
    pv.show_path(str(tmp_path / "a.mtl"), None, {"rating": 2, "color": "", "tags": ["x"]})
    pv._pool.waitForDone(5000)
    app.processEvents()
    txt = pv.info.toPlainText()
    assert "Wavefront Material Library" in txt and "x" in txt and "Used by" in txt and "a.obj" in txt
    pv.show_path(str(tmp_path / "a.mtl"), None, {"rating": 5, "color": "", "tags": ["x"]})     # a rating changed
    assert "★★★★★" in pv.info.toPlainText()


def test_big_obj_is_not_counted(tmp_path, monkeypatch):
    monkeypatch.setattr(fileinfo, "_OBJ_MAX", 100)
    p = tmp_path / "big.obj"
    p.write_text("v 0 0 0\n" * 50)
    assert "counts skipped" in fileinfo.quick_facts(str(p))[0]


def test_stale_report_is_not_computed(tmp_path):
    p = tmp_path / "a.obj"
    p.write_text("v 0 0 0\n")
    assert fileinfo.report_if_wanted(str(p), lambda q: False) is None
    assert fileinfo.report_if_wanted(str(p), lambda q: True)["facts"]
    assert fileinfo.report_if_wanted(str(p))["facts"]
