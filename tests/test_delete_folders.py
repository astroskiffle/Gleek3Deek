"""Deleting folders from the thumbnail / details view: menu entry, Delete key, confirmation, Recycle Bin only."""
from fakes import patch_main
import os
import shutil
import types
from pathlib import Path

import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _popup_actions(g, pos):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    seen = {}

    def grab():
        pop = QApplication.activePopupWidget()
        if pop is None:
            QTimer.singleShot(50, grab)
            return
        seen["acts"] = {x.text().split("\t")[0]: x for x in pop.actions() if x.text()}
        pop.close()
    QTimer.singleShot(50, grab)
    g._context_menu(pos)
    return seen["acts"]


def _gallery(app, tmp_path, details):
    import gallery
    (tmp_path / "sub").mkdir()
    (tmp_path / "other").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.populate(str(tmp_path))
    if details:
        g.set_view("details")
    g.show()
    app.processEvents()
    return g


def _item(g, path):
    return next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == path)


@needs_qt
@pytest.mark.parametrize("details", [False, True])
def test_menu_and_delete_key_ask_for_the_folder(app, tmp_path, details):
    g = _gallery(app, tmp_path, details)
    sub = os.path.join(str(tmp_path), "sub")
    asked = []
    g.delete_folders_requested.connect(asked.append)
    files = []
    g.delete_requested.connect(files.append)
    it = _item(g, sub)
    acts = _popup_actions(g, g.visualItemRect(it).center())
    assert "Delete folder…" in acts
    acts["Delete folder…"].trigger()
    assert asked == [[sub]]
    g.setCurrentItem(it)
    it.setSelected(True)
    g._delete_key()                                          # the Delete key on a selected folder
    assert asked[-1] == [sub] and files == []
    g.clearSelection()
    f = _item(g, os.path.join(str(tmp_path), "a.obj"))
    g.setCurrentItem(f)
    f.setSelected(True)
    g._delete_key()                                          # a file still goes the file way
    assert files and asked[-1] == [sub]
    g.close()


@needs_qt
def test_files_have_no_delete_folder_entry(app, tmp_path):
    g = _gallery(app, tmp_path, False)
    acts = _popup_actions(g, g.visualItemRect(_item(g, os.path.join(str(tmp_path), "a.obj"))).center())
    assert "Delete folder…" not in acts
    g.close()


@needs_qt
def test_protected_folders_and_counting(tmp_path):
    import main
    assert main.MainWindow._folder_protected(os.path.abspath(os.sep))
    assert main.MainWindow._folder_protected(str(Path.home()))
    assert not main.MainWindow._folder_protected(str(tmp_path / "x"))
    (tmp_path / "d" / "e").mkdir(parents=True)
    (tmp_path / "d" / "one.txt").write_text("1")
    (tmp_path / "d" / "e" / "two.txt").write_text("2")
    assert main.MainWindow._folder_contents(str(tmp_path / "d")) == (2, 1, False)
    assert main.MainWindow._folder_contents(str(tmp_path / "d"), cap=2)[2] is True


class _Box:
    """Stand-in for QMessageBox: answers Yes (or Cancel) and records what it was asked."""
    Warning = Yes = Cancel = 1
    answer = 1
    texts = []

    def __init__(self, *a): pass
    def setIcon(self, *a): pass
    def setWindowTitle(self, *a): pass
    def setText(self, t): _Box.texts.append(t)
    def setInformativeText(self, t): _Box.texts.append(t)
    def setStandardButtons(self, *a): pass
    def setDefaultButton(self, *a): pass
    def exec(self): return _Box.answer
    @staticmethod
    def information(*a): _Box.texts.append("info")
    @staticmethod
    def warning(*a): _Box.texts.append("warning: " + a[2])


def _stub(tmp_path, favs):
    import main
    removed, shown = [], []
    lib = types.SimpleNamespace(fav_paths=lambda: list(favs), remove_fav=lambda p: (removed.append(p), favs.remove(p)))
    other = types.SimpleNamespace(folder=str(tmp_path / "sub" / "deep"), populate=lambda p: shown.append(p) or [])
    active = types.SimpleNamespace(folder=str(tmp_path))
    st = types.SimpleNamespace(showMessage=lambda *a: None)
    s = types.SimpleNamespace(library=lib, current_path="", _galleries=[active, other], gallery=active, _folder_protected=main.MainWindow._folder_protected,
                              _folder_contents=main.MainWindow._folder_contents, _refresh_favourites=lambda: None,
                              _library_saved=lambda: None, _refresh_gallery=lambda: None, statusBar=lambda: st,
                              _request_thumbs=lambda *a: None)
    return s, removed, shown


@needs_qt
def test_delete_moves_to_the_bin_and_tidies_up(tmp_path, monkeypatch):
    import main
    sub = tmp_path / "sub"
    (sub / "deep").mkdir(parents=True)
    (sub / "m.obj").write_text("v 0 0 0\n")
    binned = []
    patch_main(monkeypatch, "QMessageBox", _Box)
    monkeypatch.setattr(main.QFile, "moveToTrash", staticmethod(lambda p: (binned.append(p), shutil.rmtree(p), True)[2]))
    _Box.answer, _Box.texts = 1, []
    favs = [str(sub), str(sub / "deep"), str(tmp_path)]
    s, removed, shown = _stub(tmp_path, favs)
    main.MainWindow._delete_folders(s, [str(sub)])
    assert binned == [str(sub)] and not sub.exists()
    assert set(removed) == {str(sub), str(sub / "deep")} and favs == [str(tmp_path)]   # favourites inside it go too
    assert shown == [str(tmp_path)]                                                    # the other pane showing it goes up
    assert any("1 file" in t and "1 folder" in t for t in _Box.texts)


@needs_qt
def test_cancel_and_failure_never_delete_permanently(tmp_path, monkeypatch):
    import main
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "m.obj").write_text("v 0 0 0\n")
    patch_main(monkeypatch, "QMessageBox", _Box)
    called = []
    monkeypatch.setattr(main.QFile, "moveToTrash", staticmethod(lambda p: called.append(p) or False))
    s, _r, _s = _stub(tmp_path, [])
    _Box.answer, _Box.texts = 0, []
    main.MainWindow._delete_folders(s, [str(sub)])                  # cancelled
    assert called == [] and sub.exists()
    _Box.answer, _Box.texts = 1, []
    main.MainWindow._delete_folders(s, [str(sub)])                  # the Recycle Bin refuses
    assert called == [str(sub)] and sub.exists() and (sub / "m.obj").exists()
    assert any("nothing was deleted permanently" in t for t in _Box.texts)
    _Box.texts = []
    main.MainWindow._delete_folders(s, [os.path.abspath(os.sep)])   # a drive root is refused
    assert _Box.texts == ["info"]
