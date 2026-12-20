"""The "Browse by tag" menu (library pull-down) and the gallery's right-click "select all with..." Tag submenu both
pick which tags to show by frequency (so the cap never drops a heavily-used tag just because its name comes late in
the alphabet) but display the resulting shortlist alphabetically -- the same reasoning panels_dialogs.py's TagsDialog
already uses for its "Existing tags" picker, for the same reason: a tag you already know by name is far easier to
scan for in A-Z order than in a rank that reshuffles as usage counts change."""
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _lib(tmp_path):
    import library
    return library.Library(str(tmp_path / library.LIB_NAME))


@needs_qt
def test_browse_by_tag_menu_is_alphabetical_not_by_frequency(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    import main
    if not isinstance(main.QMainWindow, type):
        pytest.skip("no Qt")
    lib_dir = tmp_path / "lib"
    lib_dir.mkdir()
    # "vehicle" is used on far more files than "apple" or "zebra", so a frequency sort would put it first;
    # alphabetically it must land in the middle.
    files = {"a.obj": ["vehicle"], "b.obj": ["vehicle"], "c.obj": ["vehicle"],
             "d.obj": ["apple"], "e.obj": ["zebra"]}
    for name in files:
        (lib_dir / name).write_text("v 0 0 0\n")
    w = main.MainWindow(None)
    try:
        w.show()
        w.goto_folder(str(lib_dir))
        for name, tags in files.items():
            w.library.set_tags(str(lib_dir / name), tags)
        w._build_library_menu()
        tag_menu = next(a.menu() for a in w.library_menu.actions() if a.text() == "Browse by tag")
        labels = [a.text().split("  (")[0] for a in tag_menu.actions()]
        assert labels == sorted(labels, key=str.lower)
        assert set(labels) == {"apple", "vehicle", "zebra"}
    finally:
        w.close()
        w.deleteLater()


@needs_qt
def test_select_matching_tag_submenu_is_alphabetical_not_by_frequency(app, tmp_path):
    import gallery
    from PySide6.QtWidgets import QMenu
    files = {"a.obj": ["vehicle"], "b.obj": ["vehicle"], "c.obj": ["vehicle"],
             "d.obj": ["apple"], "e.obj": ["zebra"]}
    for name in files:
        (tmp_path / name).write_text("v 0 0 0\n")
    lib = _lib(tmp_path)
    for name, tags in files.items():
        lib.set_tags(str(tmp_path / name), tags)
    g = gallery.Gallery()
    g.resize(500, 400)
    g.library = lib
    g.populate(str(tmp_path))
    g.show()
    app.processEvents()
    menu = QMenu()
    g.fill_select_menu(menu)
    tag_menu = next(a.menu() for a in menu.actions() if a.text() == "Tag")
    labels = [a.text().split("  (")[0] for a in tag_menu.actions()
              if a.text() and not a.text().startswith("Untagged")]
    assert labels == sorted(labels, key=str.lower)
    assert set(labels) == {"apple", "vehicle", "zebra"}
    g.close()
