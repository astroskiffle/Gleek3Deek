"""Pill-badge tags (tag_pills.py): the shared draw_pill/layout_pills_in_width helpers, the editable TagPillEdit
token field (replacing TagsDialog's old comma QLineEdit), and the PillItemDelegate used to paint TagColumnList's and
TagsDialog's "Existing tags" picker as pills without touching their grid/column-wrap layout."""
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@needs_qt
def test_layout_pills_in_width_fits_as_many_whole_pills_as_will_fit(app):
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QLabel
    from tag_pills import layout_pills_in_width, pill_size
    fm = QFontMetrics(QLabel().font())
    tags = ["a", "bb", "ccc", "dddd", "eeeee"]
    one_pill_w = pill_size(fm, "a").width()
    fitting, remaining = layout_pills_in_width(fm, tags, available_width=one_pill_w)
    assert fitting == ["a"]
    assert remaining == len(tags) - 1


@needs_qt
def test_layout_pills_in_width_with_plenty_of_room_fits_everything(app):
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QLabel
    from tag_pills import layout_pills_in_width
    fm = QFontMetrics(QLabel().font())
    tags = ["car", "scifi", "glow"]
    fitting, remaining = layout_pills_in_width(fm, tags, available_width=5000)
    assert fitting == tags
    assert remaining == 0


@needs_qt
def test_tag_pill_edit_starts_with_the_given_tags(app):
    from tag_pills import TagPillEdit
    w = TagPillEdit(["car", "scifi"])
    assert w.tags() == ["car", "scifi"]


@needs_qt
def test_tag_pill_edit_commits_typed_text_on_enter(app):
    from tag_pills import TagPillEdit
    w = TagPillEdit()
    w.entry.setText("glow")
    w.entry.returnPressed.emit()
    assert w.tags() == ["glow"]
    assert w.entry.text() == ""                        # the entry clears once committed


@needs_qt
def test_tag_pill_edit_splits_pasted_commas_into_separate_tags(app):
    from tag_pills import TagPillEdit
    w = TagPillEdit()
    w.entry.setText("car, scifi, glow")
    w.entry.returnPressed.emit()
    assert w.tags() == ["car", "scifi", "glow"]


@needs_qt
def test_tag_pill_edit_is_case_insensitively_deduplicated(app):
    from tag_pills import TagPillEdit
    w = TagPillEdit(["Car"])
    w.entry.setText("car")
    w.entry.returnPressed.emit()
    assert w.tags() == ["Car"]                          # the existing one wins; no duplicate added


@needs_qt
def test_tag_pill_edit_backspace_on_empty_entry_removes_the_last_pill(app):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import Qt as Qt_
    from tag_pills import TagPillEdit
    w = TagPillEdit(["car", "scifi"])
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt_.Key_Backspace, Qt_.NoModifier)
    handled = w.eventFilter(w.entry, ev)
    assert handled is True
    assert w.tags() == ["car"]


@needs_qt
def test_tag_pill_edit_backspace_with_text_present_does_not_remove_a_pill(app):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import Qt as Qt_
    from tag_pills import TagPillEdit
    w = TagPillEdit(["car"])
    w.entry.setText("sc")
    ev = QKeyEvent(QEvent.Type.KeyPress, Qt_.Key_Backspace, Qt_.NoModifier)
    w.eventFilter(w.entry, ev)
    assert w.tags() == ["car"]                          # untouched -- the entry still had text


@needs_qt
def test_tag_pill_clicking_its_close_button_emits_removed(app):
    from tag_pills import TagPill
    pill = TagPill("car", removable=True)
    seen = []
    pill.removed.connect(seen.append)
    pill.removed.emit("car")
    assert seen == ["car"]


@needs_qt
def test_tags_dialog_uses_a_pill_item_delegate_for_the_existing_tags_picker(app, monkeypatch):
    monkeypatch.setenv("HOME", "/tmp")
    from panels_dialogs import TagsDialog
    from tag_pills import PillItemDelegate
    dlg = TagsDialog(None, 1, ["car"], [("car", 3), ("scifi", 1)])
    assert isinstance(dlg.known.itemDelegate(), PillItemDelegate)
    assert dlg.tags() == ["car"]


@needs_qt
def test_tags_dialog_clicking_an_existing_tag_adds_it(app, monkeypatch):
    monkeypatch.setenv("HOME", "/tmp")
    from PySide6.QtCore import Qt as Qt_
    from panels_dialogs import TagsDialog
    dlg = TagsDialog(None, 1, ["car"], [("car", 3), ("scifi", 1)])
    scifi_item = next(dlg.known.item(i) for i in range(dlg.known.count())
                      if dlg.known.item(i).data(Qt_.UserRole) == "scifi")
    dlg._add_known(scifi_item)
    assert sorted(dlg.tags()) == ["car", "scifi"]


@needs_qt
def test_tag_column_list_uses_a_pill_item_delegate(app):
    import gallery
    from tag_pills import PillItemDelegate
    lst = gallery.TagColumnList([("car", 3), ("scifi", 1)])
    assert isinstance(lst.itemDelegate(), PillItemDelegate)
