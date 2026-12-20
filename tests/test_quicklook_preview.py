"""Eagle-style hover preview and Space quick-look: the preview panel shows whatever's under the mouse (or the
current selection on Space), without ever changing which files are actually selected."""
import os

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


def _gallery(app, tmp_path, *names):
    import gallery
    for n in names:
        (tmp_path / n).write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.library = _lib(tmp_path)
    g.populate(str(tmp_path))
    g.show()
    app.processEvents()
    return g


def _item_pos(g, name):
    item = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0].endswith(name))
    return g.visualItemRect(item).center()


@needs_qt
def test_file_at_identifies_the_model_under_a_point(app, tmp_path):
    g = _gallery(app, tmp_path, "a.obj", "b.obj")
    assert g._file_at(_item_pos(g, "a.obj")).endswith("a.obj")
    assert g._file_at(_item_pos(g, "b.obj")).endswith("b.obj")
    assert g._file_at(g.rect().bottomRight()) == ""   # nothing there
    g.close()


@needs_qt
def test_hovering_a_different_file_emits_hover_changed_and_leaving_clears_it(app, tmp_path):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    g = _gallery(app, tmp_path, "a.obj", "b.obj")
    seen = []
    g.hover_changed.connect(seen.append)

    def move_to(pos):
        ev = QMouseEvent(QEvent.MouseMove, QPointF(pos), QPointF(pos), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        g.mouseMoveEvent(ev)

    move_to(_item_pos(g, "a.obj"))
    move_to(_item_pos(g, "a.obj"))                      # staying on the same file: no duplicate signal
    move_to(_item_pos(g, "b.obj"))
    assert len(seen) == 2
    assert seen[0].endswith("a.obj") and seen[1].endswith("b.obj")
    g.leaveEvent(QEvent(QEvent.Leave))
    assert seen[-1] == ""                               # leaving reverts to "nothing hovered"
    assert g.selectedItems() == []                       # hovering never selected anything
    g.close()


@needs_qt
def test_space_shortcut_emits_quicklook_requested(app, tmp_path):
    from PySide6.QtGui import QShortcut
    from PySide6.QtGui import QKeySequence
    g = _gallery(app, tmp_path, "a.obj")
    seen = []
    g.quicklook_requested.connect(lambda: seen.append(True))
    sc = next(s for s in g.findChildren(QShortcut) if s.key() == QKeySequence("Space"))
    sc.activated.emit()
    assert seen == [True]
    g.close()


@needs_qt
def test_preview_hover_shows_the_hovered_file_without_touching_selection(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    import main
    if not isinstance(main.QMainWindow, type):
        pytest.skip("no Qt")
    (tmp_path / "lib").mkdir()
    a = tmp_path / "lib" / "a.obj"
    b = tmp_path / "lib" / "b.obj"
    a.write_text("v 0 0 0\n")
    b.write_text("v 0 0 0\n")
    w = main.MainWindow(None)
    try:
        w.show()
        w.preview_btn.setChecked(True)
        w.goto_folder(str(tmp_path / "lib"))
        app.processEvents()
        it_a = next(w.gallery.item(i) for i in range(w.gallery.count()) if w.gallery.item(i).data(0x0100)[0].endswith("a.obj"))
        w.gallery.setCurrentItem(it_a)
        app.processEvents()
        assert w.preview.current().endswith("a.obj")
        w._preview_hover(w.gallery, str(b))                           # hovering b shows b...
        assert w.preview.current().endswith("b.obj")
        assert w.gallery._current_file().endswith("a.obj")            # ...but a is still the actual selection
        w._preview_hover(w.gallery, "")                                # the mouse left: back to the real selection
        assert w.preview.current().endswith("a.obj")
    finally:
        w.close()
        w.deleteLater()


@needs_qt
def test_quicklook_opens_the_preview_panel_if_it_was_closed(app, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    import main
    if not isinstance(main.QMainWindow, type):
        pytest.skip("no Qt")
    (tmp_path / "lib").mkdir()
    a = tmp_path / "lib" / "a.obj"
    a.write_text("v 0 0 0\n")
    w = main.MainWindow(None)
    try:
        w.show()
        w.preview_btn.setChecked(False)
        w.goto_folder(str(tmp_path / "lib"))
        app.processEvents()
        it_a = next(w.gallery.item(i) for i in range(w.gallery.count()) if w.gallery.item(i).data(0x0100)[0].endswith("a.obj"))
        w.gallery.setCurrentItem(it_a)
        app.processEvents()
        assert not w.preview.isVisible()
        w._quicklook(w.gallery)
        app.processEvents()
        assert w.preview_btn.isChecked() and w.preview.isVisible()
        assert w.preview.current().endswith("a.obj")
    finally:
        w.close()
        w.deleteLater()
