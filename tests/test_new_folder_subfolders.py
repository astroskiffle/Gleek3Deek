"""New folder (menu, Ctrl+Shift+N, undo) and the flat view of a folder together with all its sub-folders."""
from fakes import patch_main
import os
import types

import pytest

import gallery as G
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _obj(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("v 0 0 0\n")
    return str(p)


def test_scan_tree_lists_every_model_below_and_skips_hidden_folders(tmp_path):
    a = _obj(tmp_path / "a.obj")
    b = _obj(tmp_path / "x" / "b.obj")
    c = _obj(tmp_path / "x" / "y" / "c.obj")
    _obj(tmp_path / ".hidden" / "d.obj")
    (tmp_path / "x" / "notes.txt").write_text("hi")
    got = G.scan_tree(str(tmp_path))
    assert sorted(e["path"] for e in got) == sorted([a, b, c])
    assert all(not e["dir"] for e in got)                              # no folder tiles in the flat list


def test_scan_tree_stops_at_the_limit(tmp_path):
    for i in range(5):
        _obj(tmp_path / f"d{i}" / "m.obj")
    assert len(G.scan_tree(str(tmp_path), cap=3)) == 3


def test_folder_name_rules():
    import main_folders as mf
    assert mf.folder_name_problem("Cars") == ""
    assert mf.folder_name_problem("New folder 2") == ""
    for bad in ("", ".", "..", "a/b", "a:b", "x?", "dot."):
        assert mf.folder_name_problem(bad), bad


class _Box:
    texts = []

    @classmethod
    def warning(cls, parent, title, text, *a):
        cls.texts.append(text)


def _stub(tmp_path):
    s = types.SimpleNamespace()
    s._undo, s.MAX_UNDO = [], 20
    s._update_undo_action = lambda: None
    s.refreshed = []
    s._refresh_gallery = lambda select="": s.refreshed.append(select)
    s.statusBar = lambda: types.SimpleNamespace(showMessage=lambda *a: None)
    s.gallery = types.SimpleNamespace(folder=str(tmp_path))
    return s


@needs_qt
def test_new_folder_checks_the_name_makes_it_and_undo_removes_it(app, tmp_path, monkeypatch):
    import main
    (tmp_path / "taken").mkdir()
    s = _stub(tmp_path)
    patch_main(monkeypatch, "QMessageBox", _Box)
    answers = iter([("bad/name", True), ("taken", True), ("", True), ("Props", False), ("Props", True)])
    monkeypatch.setattr(main.QInputDialog, "getText", staticmethod(lambda *a, **k: next(answers)))
    _Box.texts = []
    for _ in range(4):
        main.MainWindow._new_folder(s, str(tmp_path))
    assert len(_Box.texts) == 2 and not (tmp_path / "Props").exists()   # bad name and existing name warned; empty/cancel silent
    main.MainWindow._new_folder(s, str(tmp_path))
    assert (tmp_path / "Props").is_dir()
    assert s.refreshed[-1] == str(tmp_path / "Props")                   # and selected
    assert s._undo[-1]["made_folder"] == str(tmp_path / "Props")
    main.MainWindow._undo_last(s)
    assert not (tmp_path / "Props").exists()


@needs_qt
def test_undo_keeps_a_new_folder_that_got_files(app, tmp_path, monkeypatch):
    import main
    s = _stub(tmp_path)
    patch_main(monkeypatch, "QMessageBox", _Box)
    monkeypatch.setattr(main.QInputDialog, "getText", staticmethod(lambda *a, **k: ("Props", True)))
    main.MainWindow._new_folder(s, str(tmp_path))
    _obj(tmp_path / "Props" / "m.obj")
    _Box.texts = []
    main.MainWindow._undo_last(s)
    assert (tmp_path / "Props" / "m.obj").exists() and len(_Box.texts) == 1   # nothing lost


@needs_qt
def test_gallery_flat_view_follows_the_toggle(app, tmp_path):
    a = _obj(tmp_path / "a.obj")
    b = _obj(tmp_path / "x" / "b.obj")
    g = G.Gallery()
    g.populate(str(tmp_path))
    assert g.file_paths() == [a]                                       # the normal view: this folder only
    g.set_recursive(True)
    assert sorted(g.file_paths()) == sorted([a, b])
    assert g.set_recursive(True) == []
    g.set_recursive(False)
    assert g.file_paths() == [a]
