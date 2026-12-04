"""Renaming a folder from the thumbnail / details view: the menu entry and F2, the data that follows the folder, undo."""
from fakes import patch_main
import os
import types

import pytest

import library as L
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _lib(tmp_path):
    return L.Library(str(tmp_path / L.LIB_NAME))


def test_library_moves_file_data_and_favourites_with_the_folder(tmp_path):
    lib = _lib(tmp_path)
    (tmp_path / "Cars" / "inner").mkdir(parents=True)
    (tmp_path / "Other").mkdir()
    a, b, c = (str(tmp_path / "Cars" / "a.obj"), str(tmp_path / "Cars" / "inner" / "b.obj"), str(tmp_path / "Other" / "c.obj"))
    for p in (a, b, c):
        open(p, "w").write("v 0 0 0\n")
    lib.set_rating([a, b, c], 4)
    lib.add_fav(str(tmp_path / "Cars"))
    lib.add_fav(str(tmp_path / "Cars" / "inner"))
    lib.add_fav(str(tmp_path / "Other"))
    os.rename(tmp_path / "Cars", tmp_path / "Vehicles")
    n = lib.rename_folder(str(tmp_path / "Cars"), str(tmp_path / "Vehicles"))
    assert n == 2
    assert lib.get(str(tmp_path / "Vehicles" / "a.obj"))["rating"] == 4
    assert lib.get(str(tmp_path / "Vehicles" / "inner" / "b.obj"))["rating"] == 4
    assert lib.get(c)["rating"] == 4                                   # a file elsewhere is untouched
    favs = [os.path.normpath(p) for p in lib.fav_paths()]
    assert favs == [str(tmp_path / "Vehicles"), str(tmp_path / "Vehicles" / "inner"), str(tmp_path / "Other")]
    again = L.Library(str(tmp_path / L.LIB_NAME))                      # and it was saved
    assert again.get(str(tmp_path / "Vehicles" / "a.obj"))["rating"] == 4
    assert lib.rename_folder(str(tmp_path / "Nothing"), str(tmp_path / "X")) == 0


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


@needs_qt
@pytest.mark.parametrize("details", [False, True])
def test_menu_entry_and_f2_on_a_folder(app, tmp_path, details):
    import gallery
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.populate(str(tmp_path))
    if details:
        g.set_view("details")
    g.show()
    app.processEvents()
    sub = os.path.join(str(tmp_path), "sub")
    asked, files = [], []
    g.rename_folder_requested.connect(asked.append)
    g.rename_requested.connect(files.append)
    it = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == sub)
    acts = _popup_actions(g, g.visualItemRect(it).center())
    assert "Rename folder…" in acts
    acts["Rename folder…"].trigger()
    assert asked == [sub]
    g.setCurrentItem(it)
    g._rename_key()
    assert asked[-1] == sub and files == []
    f = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0].endswith("a.obj"))
    g.setCurrentItem(f)
    g._rename_key()                                                    # on a file F2 still renames the file
    assert files and asked[-1] == sub
    g.close()


class _Box:
    @staticmethod
    def warning(*a):
        _Box.texts.append(a[2])
    texts = []


def _stub(tmp_path, lib, settings=None):
    import main
    galleries = []
    active = types.SimpleNamespace(folder=str(tmp_path), virtual="", populate=lambda p: [])
    other = types.SimpleNamespace(folder="", virtual="", populate=lambda p: others.append(p) or [])
    others = []
    galleries = [active, other]
    jumped = []
    st = {"recent_folders": [], "fileops/recent": []}
    thumbs = types.SimpleNamespace(_cache_file=lambda p: None, adopt=lambda c, n: None)
    s = types.SimpleNamespace(library=lib, thumbs=thumbs, current_path="", _galleries=galleries, gallery=active,
                              settings=types.SimpleNamespace(value=lambda k, d=None: st.get(k, d), setValue=lambda k, v: st.__setitem__(k, v)),
                              goto_folder=jumped.append, _request_thumbs=lambda *a: None, _refresh_favourites=lambda: None,
                              _library_saved=lambda: None, _under=main.MainWindow._under, _swap_prefix=main.MainWindow._swap_prefix)
    s._model_snapshot = lambda f, cap=4000: main.MainWindow._model_snapshot(s, f, cap)
    return s, other, others, jumped, st


@needs_qt
def test_apply_rename_moves_everything_that_remembers_the_path(app, tmp_path, monkeypatch):
    import main
    lib = _lib(tmp_path)
    (tmp_path / "Cars" / "inner").mkdir(parents=True)
    a = str(tmp_path / "Cars" / "a.obj")
    open(a, "w").write("v 0 0 0\n")
    lib.set_rating([a], 3)
    lib.add_fav(str(tmp_path / "Cars"))
    s, other, others, jumped, st = _stub(tmp_path, lib)
    s.current_path = a
    other.folder = str(tmp_path / "Cars" / "inner")
    st["recent_folders"] = [str(tmp_path / "Cars"), str(tmp_path / "Elsewhere")]
    err = main.MainWindow._apply_folder_rename(s, str(tmp_path / "Cars"), str(tmp_path / "Vehicles"))
    assert err == "" and (tmp_path / "Vehicles" / "a.obj").exists() and not (tmp_path / "Cars").exists()
    assert lib.get(str(tmp_path / "Vehicles" / "a.obj"))["rating"] == 3
    assert s.current_path == str(tmp_path / "Vehicles" / "a.obj")
    assert others == [str(tmp_path / "Vehicles" / "inner")]            # the other pane followed
    assert st["recent_folders"] == [str(tmp_path / "Vehicles"), str(tmp_path / "Elsewhere")]
    assert [os.path.normpath(p) for p in lib.fav_paths()] == [str(tmp_path / "Vehicles")]


@needs_qt
def test_apply_rename_refuses_the_library_folder_and_reports_os_errors(app, tmp_path):
    import main
    sub = tmp_path / "lib"
    sub.mkdir()
    lib = L.Library(str(sub / L.LIB_NAME))
    s, *_ = _stub(tmp_path, lib)
    assert "library file is inside" in main.MainWindow._apply_folder_rename(s, str(sub), str(tmp_path / "new"))
    lib2 = _lib(tmp_path)
    s2, *_ = _stub(tmp_path, lib2)
    err = main.MainWindow._apply_folder_rename(s2, str(tmp_path / "missing"), str(tmp_path / "x"))
    assert err                                                         # the OS error text comes back, nothing is raised


@needs_qt
def test_rename_dialog_checks_the_name(app, tmp_path, monkeypatch):
    import main
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    lib = _lib(tmp_path)
    s, *_ = _stub(tmp_path, lib)
    s._undo, s.MAX_UNDO = [], 20
    s._update_undo_action = lambda: None
    s._refresh_gallery = lambda select="": None
    s.statusBar = lambda: types.SimpleNamespace(showMessage=lambda *a: None)
    s._apply_folder_rename = lambda a, b, mover=os.rename: main.MainWindow._apply_folder_rename(s, a, b, mover)
    patch_main(monkeypatch, "QMessageBox", _Box)
    answers = iter([("bad:name", True), ("two", True), ("three", True)])
    monkeypatch.setattr(main.QInputDialog, "getText", staticmethod(lambda *a, **k: next(answers)))
    _Box.texts = []
    main.MainWindow._rename_folder(s, str(tmp_path / "one"))            # a forbidden character
    main.MainWindow._rename_folder(s, str(tmp_path / "one"))            # a name that exists
    assert len(_Box.texts) == 2 and (tmp_path / "one").exists()
    main.MainWindow._rename_folder(s, str(tmp_path / "one"))
    assert (tmp_path / "three").exists() and not (tmp_path / "one").exists()
    assert s._undo[-1]["folder"] == (str(tmp_path / "one"), str(tmp_path / "three"))


@needs_qt
def test_undo_puts_the_old_folder_name_back(app, tmp_path, monkeypatch):
    import main
    (tmp_path / "one").mkdir()
    (tmp_path / "one" / "a.obj").write_text("v 0 0 0\n")
    lib = _lib(tmp_path)
    lib.set_rating([str(tmp_path / "one" / "a.obj")], 5)
    s, *_ = _stub(tmp_path, lib)
    s._undo, s.MAX_UNDO = [], 20
    s._update_undo_action = lambda: None
    s._refresh_gallery = lambda select="": None
    s.statusBar = lambda: types.SimpleNamespace(showMessage=lambda *a: None)
    s._apply_folder_rename = lambda a, b, mover=os.rename: main.MainWindow._apply_folder_rename(s, a, b, mover)
    patch_main(monkeypatch, "QMessageBox", _Box)
    monkeypatch.setattr(main.QInputDialog, "getText", staticmethod(lambda *a, **k: ("two", True)))
    main.MainWindow._rename_folder(s, str(tmp_path / "one"))
    assert (tmp_path / "two" / "a.obj").exists()
    main.MainWindow._undo_last(s)
    assert (tmp_path / "one" / "a.obj").exists() and not (tmp_path / "two").exists()
    assert lib.get(str(tmp_path / "one" / "a.obj"))["rating"] == 5      # the data came back with the name
    (tmp_path / "x").mkdir()
    s._undo.append({"label": "t", "moves": [], "models": [], "batch": False, "folder": (str(tmp_path / "x"), str(tmp_path / "gone"))})
    _Box.texts = []
    main.MainWindow._undo_last(s)                                       # the renamed folder is gone: reported, nothing raised
    assert _Box.texts
