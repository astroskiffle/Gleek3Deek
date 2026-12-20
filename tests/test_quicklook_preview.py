"""Space quick-look: the preview panel shows the current selection without having to click its toolbar button
first. The preview panel otherwise only follows the real selection (a left-click, or keyboard navigation) --
there used to also be an Eagle-style hover preview that showed whatever was under the mouse, but that was removed
since it meant the panel changed on mouse movement the user didn't intend as a selection."""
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
def test_gallery_has_no_hover_preview_machinery(app, tmp_path):
    """Regression test: hover-driven preview (and the mouse tracking, hover_changed signal and _file_at helper
    it depended on) was deliberately removed, so the preview panel only reacts to an actual selection change."""
    g = _gallery(app, tmp_path, "a.obj")
    assert not hasattr(g, "hover_changed")
    assert not hasattr(g, "_file_at")
    assert not hasattr(g, "_hover_path")
    assert g.hasMouseTracking() is False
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
def test_preview_follows_the_selection_and_main_window_has_no_hover_preview(app, tmp_path, monkeypatch):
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
        assert not hasattr(w, "_preview_hover")        # the hover-driven preview was removed, not just disconnected
        w.preview_btn.setChecked(True)
        w.goto_folder(str(tmp_path / "lib"))
        app.processEvents()
        it_a = next(w.gallery.item(i) for i in range(w.gallery.count()) if w.gallery.item(i).data(0x0100)[0].endswith("a.obj"))
        it_b = next(w.gallery.item(i) for i in range(w.gallery.count()) if w.gallery.item(i).data(0x0100)[0].endswith("b.obj"))
        w.gallery.setCurrentItem(it_a)                 # selecting a file (what a left-click does) ...
        app.processEvents()
        assert w.preview.current().endswith("a.obj")   # ... updates the preview panel
        w.gallery.setCurrentItem(it_b)
        app.processEvents()
        assert w.preview.current().endswith("b.obj")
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
