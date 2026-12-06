import json
import types
import pytest

import notes
import notes_report as rep


def _notes():
    return [
        {"id": "a", "text": "Seam <b>here</b>\nsecond line", "author": "ann & co", "created": "2026-01-02T10:00:00", "status": "open",
         "replies": [{"id": "r", "text": "On it", "author": "bob", "created": "2026-01-02T11:00:00"}],
         "part": {"name": "arm", "index": 1}, "pin": {"part": "arm", "local": [0, 0, 0]}},
        {"id": "b", "text": "Scale off", "author": "bob", "created": "2026-01-01T09:00:00", "status": "resolved",
         "resolved_by": "ann", "resolved_at": "2026-01-03T09:00:00", "replies": []},
        {"id": "c", "text": "Eyes glossy", "author": "ann", "created": "2026-01-03T08:00:00", "status": "open", "replies": [],
         "pin": {"part": "head", "local": [1, 1, 1]}},
    ]


def test_pin_numbers_match_the_panel_and_the_model():
    assert rep.pin_numbers(_notes()) == {"a": 1, "c": 2}


def test_open_notes_come_first_then_resolved():
    assert [n["id"] for n in rep.select_notes(_notes())] == ["a", "c", "b"]
    assert [n["id"] for n in rep.select_notes(_notes(), include_resolved=False)] == ["a", "c"]


def test_html_is_escaped_self_contained_and_complete():
    h = rep.html_report("robot <1>.glb", _notes(), {"a": b"\xff\xd8jpeg"}, b"\xff\xd8over", author="me", generated="2026-02-03 04:05")
    assert "robot &lt;1&gt;.glb" in h and "Seam &lt;b&gt;here&lt;/b&gt;<br>second line" in h and "ann &amp; co" in h
    assert "<script" not in h.lower() and "http://" not in h and "https://" not in h          # nothing is loaded from anywhere
    assert h.count("data:image/jpeg;base64,") == 2                                           # the overview and note a
    assert "On it" in h and "Resolved by ann" in h and "Part: arm" in h
    assert h.index("<h2>Open</h2>") < h.index("Eyes glossy") < h.index("<h2>Resolved</h2>") < h.index("Scale off")
    assert "<span class='badge'>1</span>" in h and "<span class='badge'>2</span>" in h and "nopin" in h


def test_html_with_no_notes_and_resolved_left_out():
    assert "There are no notes to show" in rep.html_report("x.glb", [])
    h = rep.html_report("x.glb", _notes(), include_resolved=False)
    assert "Scale off" not in h and "resolved notes left out" in h


def test_markdown_lists_pins_replies_and_groups():
    m = rep.markdown_report("x.glb", _notes(), author="me", generated="2026-02-03 04:05")
    assert m.startswith("# Review notes: x.glb") and "**Pin 1** ann & co" in m and "(part: arm)" in m
    assert "On it" in m and m.index("## Open") < m.index("## Resolved") and "**2** open, **1** resolved" in m


def test_mailto_is_short_and_encoded():
    u = rep.mailto_url("Review notes: a b.glb", "line1\nline2 " + "x" * 5000)
    assert u.startswith("mailto:?subject=Review%20notes%3A%20a%20b.glb&body=line1%0Aline2")
    assert len(u) < 1500


def test_safe_stem():
    assert rep.safe_stem('a/b:c*.glb ') == "a_b_c_.glb" and rep.safe_stem("...") == "model"


def _tab(tmp_path, snap=None):
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings
    from panels_notes import NotesTab
    if type(QApplication).__name__ == "MagicMock":
        pytest.skip("needs real Qt")
    QApplication.instance() or QApplication([])
    m = tmp_path / "robot.glb"; m.write_bytes(b"x")
    s = notes.NoteStore(str(m))
    s.add("first", "ann", pin={"part": "p", "local": [0, 0, 0], "camera": {"pos": [0, 0, 1]}})
    s.add("second")
    v = types.SimpleNamespace(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), path=str(m), actors=[object()],
                              sel_parts=[], message=types.SimpleNamespace(emit=lambda x: None))
    if snap is not None:
        v.note_snapshots = snap
    tab = NotesTab(v)
    tab.sync()
    return tab


def test_tab_builds_each_report_kind(tmp_path):
    seen = []
    tab = _tab(tmp_path, snap=lambda ns: (seen.append([n["id"] for n in ns]) or {ns[0]["id"]: b"jpg"}, b"over"))
    h = tab.build_report("html").decode()
    assert "data:image/jpeg;base64," in h and seen and "first" in h
    assert "data:image" not in tab.build_report("html_text").decode()
    assert "- " in tab.build_report("md").decode()
    data = json.loads(tab.build_report("json"))
    assert data["model"] == "robot.glb" and [n["text"] for n in data["notes"]] == ["first", "second"]
    assert tab.export_btn.isEnabled() and tab.email_btn.isEnabled()


def test_no_notes_means_nothing_to_export(tmp_path):
    tab = _tab(tmp_path)
    for n in list(tab.store.notes):
        tab.store.delete(n["id"])
    tab._fill()
    assert tab.build_report("html") is None and not tab.export_btn.isEnabled()
