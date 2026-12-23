"""Keyboard Shortcuts dialog (? / Help menu). The dialog itself needs real Qt, but the two pieces that decide what it
shows -- MainWindow._shortcut_groups() and main_widgets.shortcuts_html() -- are plain Python/string code and run for
real here. The whole point of building the dialog from main.py's one `bindings` list (plus the two small side lists
for the handful of shortcuts that aren't built from `bindings`) rather than a hand-written reference page is that it
cannot silently drift out of sync with the real key bindings -- these tests check that property directly."""
import types

import pytest

import main
import main_widgets
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _window(bindings=None, nav=None, gallery=None):
    s = types.SimpleNamespace()
    s._viewer_bindings = bindings if bindings is not None else [
        ("W", lambda: None, "Wireframe"), ("S", lambda: None, "Shaded (surface)"),
        ("F", lambda: None, "Fit view (selection, else whole model)"),
    ]
    s._nav_shortcuts = nav if nav is not None else [("F3", "Dual pane")]
    s._gallery_shortcuts = gallery if gallery is not None else [("F4", "Preview panel")]
    s._shortcut_groups = lambda: main.MainWindow._shortcut_groups(s)
    return s


def test_every_binding_appears_in_some_group():
    """A key present in `_viewer_bindings` always shows up in the dialog's grouping -- nothing silently dropped."""
    s = _window()
    groups = main.MainWindow._shortcut_groups(s)
    shown = {key for _title, rows in groups for key, _desc in rows}
    assert {"W", "S", "F"} <= shown


def test_descriptions_come_straight_from_the_bindings_list_not_a_copy():
    """Change a label in `_viewer_bindings` and the dialog's grouping reflects it immediately -- there is exactly
    one source of truth, not a second hand-maintained description somewhere in _shortcut_groups."""
    s = _window(bindings=[("W", lambda: None, "A brand new label nobody wrote twice")])
    groups = main.MainWindow._shortcut_groups(s)
    rows = [d for _title, rows in groups for k, d in rows if k == "W"]
    assert rows == ["A brand new label nobody wrote twice"]


def test_a_key_not_asked_for_in_any_group_is_simply_absent_not_a_crash():
    """_shortcut_groups only asks for a fixed set of keys per section; a binding that exists but isn't in that set
    (shouldn't happen in practice, but the lookup must not raise either way) is just left out, not an error."""
    s = _window(bindings=[("Ctrl+Alt+Shift+Z", lambda: None, "Something nobody grouped yet")])
    groups = main.MainWindow._shortcut_groups(s)
    shown = {key for _title, rows in groups for key, _desc in rows}
    assert "Ctrl+Alt+Shift+Z" not in shown        # present in the data, absent from a group that never asked for it


def test_nav_and_gallery_shortcuts_appear_too():
    s = _window()
    groups = main.MainWindow._shortcut_groups(s)
    shown = {key for _title, rows in groups for key, _desc in rows}
    assert "F3" in shown and "F4" in shown


def test_every_group_title_is_non_empty_and_unique():
    s = _window()
    groups = main.MainWindow._shortcut_groups(s)
    titles = [title for title, _rows in groups]
    assert all(titles)
    assert len(titles) == len(set(titles))


def test_shortcuts_html_escapes_and_includes_every_row():
    groups = [("Viewing & shading", [("W", "Wireframe"), ("<S>", "Shaded & smooth")])]
    html = main_widgets.shortcuts_html(groups)
    assert "Viewing &amp; shading" in html
    assert "Wireframe" in html and "&lt;S&gt;" in html and "Shaded &amp; smooth" in html


def test_shortcuts_html_skips_an_empty_section():
    groups = [("Empty section", []), ("Real section", [("W", "Wireframe")])]
    html = main_widgets.shortcuts_html(groups)
    assert "Empty section" not in html
    assert "Real section" in html


@needs_qt
def test_shortcuts_dialog_opens_and_shows_known_shortcuts():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    groups = [("Viewing & shading", [("W", "Wireframe")])]
    dlg = main_widgets.ShortcutsDialog(groups)
    try:
        text = dlg.findChild(main_widgets.QTextBrowser).toPlainText()
        assert app is not None and "Wireframe" in text
    finally:
        dlg.close()


def test_show_shortcuts_builds_the_groups_and_opens_one_dialog(monkeypatch):
    """show_shortcuts() is the one place the '?' shortcut and the Help menu's 'Keyboard Shortcuts…' action both call
    -- so there is one behaviour to keep correct, not two. Needs no real Qt: ShortcutsDialog itself is stood in for,
    since only that show_shortcuts() calls it (and calls .exec() on it) is being checked here."""
    called = []
    from fakes import patch_main
    patch_main(monkeypatch, "ShortcutsDialog", lambda groups, parent=None: types.SimpleNamespace(exec=lambda: called.append(groups)))
    s = _window()
    main.MainWindow.show_shortcuts(s)
    assert len(called) == 1
    assert {key for _title, rows in called[0] for key, _desc in rows} == {"W", "S", "F", "F3", "F4"}
