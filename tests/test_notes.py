import json
import os
import time

import notes


def _model(tmp_path, name="robot.glb"):
    p = tmp_path / name
    p.write_bytes(b"x")
    return str(p)


def test_add_reply_resolve_edit_delete_and_reload(tmp_path):
    m = _model(tmp_path)
    s = notes.NoteStore(m)
    assert s.notes == [] and not os.path.exists(notes.sidecar_path(m))
    n = s.add("  Seam on the left arm  ", "ann", {"name": "arm", "index": 3})
    assert n["text"] == "Seam on the left arm" and n["status"] == "open"
    assert s.add("   ") is None
    s.reply(n["id"], "Fixed in v2", "bob")
    s.set_resolved(n["id"], True, "bob")
    s2 = notes.NoteStore(m)
    got = s2.get(n["id"])
    assert got["status"] == "resolved" and got["resolved_by"] == "bob" and got["replies"][0]["text"] == "Fixed in v2"
    assert got["part"] == {"name": "arm", "index": 3}
    assert s2.counts() == (0, 1)
    s2.set_resolved(n["id"], False)
    assert s2.counts() == (1, 0) and "resolved_by" not in s2.get(n["id"])
    assert s2.edit(n["id"], "Seam on the right arm") and s2.get(n["id"])["text"].endswith("right arm")
    assert [x["id"] for x in s2.visible("open")] == [n["id"]] and s2.visible("resolved") == []
    s2.delete(n["id"])
    assert not os.path.exists(notes.sidecar_path(m))                  # the last note removed: no empty file left behind


def test_summary_counts_and_cost_when_no_notes(tmp_path):
    m = _model(tmp_path)
    assert notes.summary(m) is None
    s = notes.NoteStore(m)
    a = s.add("one")
    s.add("two")
    s.set_resolved(a["id"], True)
    assert notes.summary(m) == (1, 1)


def test_damaged_file_is_ignored_and_not_lost(tmp_path):
    m = _model(tmp_path)
    (tmp_path / "robot.glb.g3dnotes.json").write_text("{ not json", encoding="utf-8")
    s = notes.NoteStore(m)
    assert s.notes == []
    s.add("fresh")
    assert notes.NoteStore(m).notes[0]["text"] == "fresh"
    assert os.path.exists(notes.sidecar_path(m) + ".bak")


def test_two_copies_merge_by_id(tmp_path):
    m = _model(tmp_path)
    a = notes.NoteStore(m)
    first = a.add("shared")
    b = notes.NoteStore(m)                                            # a second copy of the app
    b.add("from b")
    time.sleep(0.01)
    a.reply(first["id"], "from a")                                    # a saves after b: must keep b's note
    final = notes.NoteStore(m)
    assert sorted(n["text"] for n in final.notes) == ["from b", "shared"]
    c = notes.NoteStore(m)
    d = notes.NoteStore(m)
    nid = [n["id"] for n in c.notes if n["text"] == "shared"][0]
    c.reply(nid, "r1")
    d.reply(nid, "r2")
    texts = [r["text"] for r in notes.NoteStore(m).get(nid)["replies"]]
    assert sorted(texts) == ["from a", "r1", "r2"]


def test_a_deleted_note_is_not_brought_back_by_the_merge(tmp_path):
    m = _model(tmp_path)
    a = notes.NoteStore(m)
    n1, n2 = a.add("keep"), a.add("drop")
    b = notes.NoteStore(m)
    b.add("extra")
    a.delete(n2["id"])
    assert sorted(x["text"] for x in notes.NoteStore(m).notes) == ["extra", "keep"]


def test_sidecar_follows_a_rename(tmp_path):
    m = _model(tmp_path)
    notes.NoteStore(m).add("note")
    new = str(tmp_path / "robot2.glb")
    os.rename(m, new)
    assert notes.move_sidecar(m, new)
    assert notes.summary(new) == (1, 0) and notes.summary(m) is None
    other = _model(tmp_path, "other.glb")
    notes.NoteStore(other).add("keep me")
    assert not notes.move_sidecar(new, other)                         # never overwrites a file's notes


def test_read_only_folder_falls_back_to_the_chosen_folder(tmp_path, monkeypatch):
    m = _model(tmp_path)
    fb = str(tmp_path / "central")
    s = notes.NoteStore(m, fb)
    monkeypatch.setattr(os, "access", lambda *a, **k: False)          # the model's folder cannot be written to
    s.add("kept elsewhere")
    monkeypatch.undo()
    assert not os.path.exists(notes.sidecar_path(m))
    again = notes.NoteStore(m, fb)
    assert again.notes[0]["text"] == "kept elsewhere"
    assert notes.summary(m, fb) == (1, 0)


def test_unicode_and_file_is_plain_json(tmp_path):
    m = _model(tmp_path)
    notes.NoteStore(m).add("Naht öffnen – 継ぎ目")
    data = json.loads(open(notes.sidecar_path(m), encoding="utf-8").read())
    assert data["version"] == 1 and data["model"] == "robot.glb" and "継ぎ目" in data["notes"][0]["text"]


def test_thread_html_escapes_and_lists_replies():
    from panels_notes import thread_html, one_line
    n = {"id": "1", "text": "a <b>bold</b>\nline", "author": "x&y", "created": "2026-01-02T03:04:05", "status": "open",
         "replies": [{"id": "r", "text": "ok", "author": "z", "created": "2026-01-02T04:00:00"}], "part": {"name": "arm"}}
    h = thread_html(n)
    assert "&lt;b&gt;" in h and "x&amp;y" in h and "<br>line" in h and "Part: arm" in h and "2026-01-02 03:04" in h
    assert one_line("word " * 40, 20).endswith("…") and len(one_line("word " * 40, 20)) == 20


def test_notes_tab_adds_replies_resolves_and_reports(tmp_path, qapp=None):
    import pytest
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings
    import types
    from panels_notes import NotesTab
    if type(QApplication).__name__ == "MagicMock":
        pytest.skip("needs real Qt")
    app = QApplication.instance() or QApplication([])
    m = _model(tmp_path)
    heard, picked = [], []
    part = types.SimpleNamespace(_name="arm")
    viewer = types.SimpleNamespace(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), path=m, actors=[part],
                                   sel_parts=[0], message=types.SimpleNamespace(emit=lambda s: heard.append(s)),
                                   notes_changed=types.SimpleNamespace(emit=lambda p: heard.append(p)),
                                   highlight_parts=lambda idx: picked.append(idx))
    tab = NotesTab(viewer)
    tab.sync()
    assert tab.store is not None and not tab.reply_btn.isEnabled()
    tab.author.setText("ann")
    tab.part_btn.setChecked(True)
    tab.box.setPlainText("Seam here")
    tab.add_note()
    assert tab.list.count() == 1 and tab.store.notes[0]["part"] == {"name": "arm", "index": 0} and heard[-1] == m
    assert tab.reply_btn.isEnabled() and picked[-1] == [0]
    tab.box.setPlainText("Fixed")
    tab.add_reply()
    assert tab.store.notes[0]["replies"][0]["author"] == "ann" and "(+1)" in tab.list.item(0).text()
    tab.toggle_resolved()
    assert tab.list.count() == 0 and tab.store.counts() == (0, 1)      # resolved notes leave the Open list
    tab.filter.setCurrentIndex(2)
    assert tab.list.count() == 1 and tab.resolve_btn.text() in ("Resolve", "Reopen")


def test_a_note_is_added_even_if_about_selected_part_is_ticked_with_no_part(tmp_path):
    import pytest, types
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings
    from panels_notes import NotesTab
    if type(QApplication).__name__ == "MagicMock":
        pytest.skip("needs real Qt")
    app = QApplication.instance() or QApplication([])
    m = _model(tmp_path)
    heard = []
    viewer = types.SimpleNamespace(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), path=m, actors=[object()],
                                   sel_parts=[], message=types.SimpleNamespace(emit=heard.append))
    tab = NotesTab(viewer)
    tab.sync()
    tab.part_btn.setChecked(True)
    tab.box.setPlainText("no part selected")
    tab.add_note()
    assert tab.store.notes and tab.store.notes[0]["part"] is None and heard


def test_clicking_parts_in_the_view_works_from_the_notes_tab():
    import pytest
    src = open("panels_materials.py", encoding="utf-8").read()
    assert "(self._parts_tab, self.notes_tab)" in src


def test_list_rows_carry_the_pin_numbers(tmp_path):
    import pytest, types
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QSettings
    from panels_notes import NotesTab
    if type(QApplication).__name__ == "MagicMock":
        pytest.skip("needs real Qt")
    app = QApplication.instance() or QApplication([])
    m = _model(tmp_path)
    s = notes.NoteStore(m)
    s.add("first", pin={"part": "p", "local": [0, 0, 0]})
    s.add("plain")
    s.add("third", pin={"part": "p", "local": [1, 0, 0]})
    viewer = types.SimpleNamespace(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), path=m, actors=[object()],
                                   sel_parts=[], message=types.SimpleNamespace(emit=lambda s: None))
    tab = NotesTab(viewer)
    tab.sync()
    tips = [tab.list.item(i).toolTip() for i in range(tab.list.count())]
    assert "Pin 1" in tips[0] and "Pin" not in tips[1] and "Pin 2" in tips[2]


def test_ctrl_click_deselects_a_part_that_a_note_selected():
    import pytest, types
    pytest.importorskip("PySide6.QtWidgets")
    import panels_materials as pm
    if not hasattr(pm.MaterialsPanel, "_sync_list_to_view"):
        pytest.skip("not available")

    class Item:
        def __init__(self): self.sel = False
        def setSelected(self, on): self.sel = on
    class Parts:
        def __init__(self, n): self.items = [Item() for _ in range(n)]
        def blockSignals(self, b): pass
        def clearSelection(self):
            for i in self.items: i.sel = False
        def item(self, i): return self.items[i]
    s = types.SimpleNamespace(viewer=types.SimpleNamespace(sel_parts=[1], actors=[0, 0, 0]), parts=Parts(3))
    s._selected_rows = lambda: [i for i, it in enumerate(s.parts.items) if it.sel]
    pm.MaterialsPanel._sync_list_to_view(s)                       # the note selected part 1 in the view only
    assert s._selected_rows() == [1]                              # now the list agrees, so Ctrl+click can toggle it off


def test_ctrl_click_on_empty_space_clears_a_selection_made_by_a_note():
    import pytest, types
    pytest.importorskip("PySide6.QtWidgets")
    import panels_materials as pm
    if type(pm.MaterialsPanel).__name__ == "MagicMock" or not hasattr(pm.MaterialsPanel, "_sync_list_to_view"):
        pytest.skip("needs the real panel")
    calls = []
    s = types.SimpleNamespace(parts=types.SimpleNamespace(clearSelection=lambda: calls.append("list")),
                              viewer=types.SimpleNamespace(highlight_parts=lambda i: calls.append(("view", i))))
    pm.MaterialsPanel._on_part_picked(s, -1, True)
    assert calls == ["list", ("view", [])]


def test_many_summaries_at_once_equal_the_single_ones(tmp_path):
    """The gallery's badges: beside the model, in the spare folder, damaged, and in folders with few and with many models."""
    import json
    fb = tmp_path / "notes"
    fb.mkdir()
    models = []
    for sub, count in (("many", 60), ("few", 4)):
        (tmp_path / sub).mkdir()
        for i in range(count):
            m = str(tmp_path / sub / f"Mödel {i}.glb")
            models.append(m)
            text = json.dumps({"notes": [{"id": "a", "status": "open"}, {"id": "b", "status": "resolved"}][:1 + i % 2]})
            if i % 3 == 0:
                open(notes.sidecar_path(m), "w", encoding="utf-8").write("broken" if i % 9 == 0 else text)
            if i % 4 == 0:
                open(notes.fallback_path(m, str(fb)), "w", encoding="utf-8").write(text)
    for spare in ("", str(fb), str(tmp_path / "missing")):
        want = {m: notes.summary(m, spare) for m in models}
        assert notes.summaries(models, spare) == {m: v for m, v in want.items() if v is not None} and any(want.values())
    assert notes.summaries([]) == {}


def test_many_summaries_do_not_ask_the_disk_about_every_model(tmp_path, monkeypatch):
    models = [str(tmp_path / f"{i}.glb") for i in range(200)]
    asked = []
    monkeypatch.setattr(notes, "summary", lambda *a: asked.append(a))
    notes.summaries(models)
    assert asked == []
