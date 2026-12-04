"""Copy to / Move to the other pane for folders: the plan, the disk work, the menu and keys, the data that follows."""
from fakes import patch_main
import os
import shutil
import types

import pytest

import folderops
import library as L
import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


def _tree(tmp_path):
    (tmp_path / "A" / "inner").mkdir(parents=True)
    (tmp_path / "A" / "a.obj").write_text("v 0 0 0\n")
    (tmp_path / "A" / "inner" / "b.txt").write_text("b")
    (tmp_path / "B").mkdir()
    return str(tmp_path / "A"), str(tmp_path / "B")


def test_plan_rules(tmp_path):
    a, b = _tree(tmp_path)
    (tmp_path / "B" / "A").mkdir()                                          # the name is taken at the destination
    plan = folderops.plan_folder_transfer([a], b, False)
    assert plan.items == [(a, os.path.join(b, "A (2)"))] and not plan.skipped
    inner = os.path.join(a, "inner")
    plan = folderops.plan_folder_transfer([a, inner, b, a], inner, True)
    reasons = dict(plan.skipped)
    assert "inside itself" in reasons[a] and "inside itself" in reasons[inner]          # a folder into its own subfolder, or into itself
    assert (b, os.path.join(inner, "B")) in plan.items and len(plan.items) == 1
    assert dict(folderops.plan_folder_transfer([a], a, False).skipped)[a].startswith("a folder cannot")       # into itself
    assert "already" in dict(folderops.plan_folder_transfer([a], str(tmp_path), True).skipped)[a]
    assert "cannot be moved" in dict(folderops.plan_folder_transfer([a], b, True, protected=lambda p: True).skipped)[a]
    assert folderops.plan_folder_transfer([str(tmp_path / "nope")], b, False).skipped
    assert folderops.plan_folder_transfer([a], str(tmp_path / "nodest"), False).skipped


def test_copy_and_move_on_disk(tmp_path):
    a, b = _tree(tmp_path)
    folderops.copy_folder(a, os.path.join(b, "A"))
    assert (tmp_path / "B" / "A" / "inner" / "b.txt").exists() and (tmp_path / "A" / "a.obj").exists()
    with pytest.raises(OSError):
        folderops.copy_folder(a, os.path.join(b, "A"))                       # never overwrites
    folderops.move_folder(a, os.path.join(b, "A moved"))
    assert (tmp_path / "B" / "A moved" / "a.obj").exists() and not (tmp_path / "A").exists()


def test_failed_copy_leaves_the_original_and_no_partial_folder(tmp_path, monkeypatch):
    a, b = _tree(tmp_path)

    def boom(src, dst, symlinks=False):
        os.makedirs(dst)
        open(os.path.join(dst, "half"), "w").write("x")
        raise OSError("disk full")
    monkeypatch.setattr(shutil, "copytree", boom)
    with pytest.raises(OSError):
        folderops.copy_folder(a, os.path.join(b, "A"))
    assert not (tmp_path / "B" / "A").exists() and (tmp_path / "A" / "a.obj").exists()
    monkeypatch.setattr(os, "rename", lambda s, d: (_ for _ in ()).throw(OSError("another drive")))
    with pytest.raises(OSError):
        folderops.move_folder(a, os.path.join(b, "A"))                        # the cross-drive path also fails cleanly
    assert not (tmp_path / "B" / "A").exists() and (tmp_path / "A" / "a.obj").exists()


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
@pytest.mark.parametrize("dual", [False, True])
def test_menu_and_keys_only_in_two_pane_mode(app, tmp_path, dual):
    import gallery
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.dual = dual
    g.populate(str(tmp_path))
    g.show()
    app.processEvents()
    sub = os.path.join(str(tmp_path), "sub")
    got, files = [], []
    g.other_pane_folders_requested.connect(lambda f, mv: got.append((f, mv)))
    g.other_pane_requested.connect(lambda f, mv: files.append((f, mv)))
    it = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == sub)
    acts = _popup_actions(g, g.visualItemRect(it).center())
    assert ("Copy to the other pane" in acts) == dual and ("Move to the other pane" in acts) == dual
    g.setCurrentItem(it)
    it.setSelected(True)
    g._other_key(True)
    g._other_key(False)
    if dual:
        acts["Copy to the other pane"].trigger()
        assert got == [([sub], True), ([sub], False), ([sub], False)] and files == []
    else:
        assert got == [] and files == []
    g.close()


class _Box:
    texts = []

    @staticmethod
    def warning(*a):
        _Box.texts.append(a[2])


def _stub(tmp_path, lib, other_folder):
    import main
    st = {"recent_folders": [], "fileops/recent": []}
    active = types.SimpleNamespace(folder=str(tmp_path), virtual="", populate=lambda p: [])
    other = types.SimpleNamespace(folder=other_folder, virtual="", populate=lambda p: [])
    msgs = []
    s = types.SimpleNamespace(
        library=lib, thumbs=types.SimpleNamespace(_cache_file=lambda p: None, adopt=lambda c, n: None), current_path="",
        _galleries=[active, other], gallery=active, _undo=[], MAX_UNDO=20, _update_undo_action=lambda: None,
        settings=types.SimpleNamespace(value=lambda k, d=None: st.get(k, d), setValue=lambda k, v: st.__setitem__(k, v)),
        goto_folder=lambda p: None, _request_thumbs=lambda *a: None, _refresh_favourites=lambda: None, _library_saved=lambda: None,
        _refresh_gallery=lambda select="": None, statusBar=lambda: types.SimpleNamespace(showMessage=lambda m, *a: msgs.append(m)),
        _dual_on=lambda: True, _under=main.MainWindow._under, _swap_prefix=main.MainWindow._swap_prefix,
        _folder_protected=main.MainWindow._folder_protected, _model_snapshot=lambda f, cap=4000: [])
    s._apply_folder_rename = lambda a, b, mover=os.rename: main.MainWindow._apply_folder_rename(s, a, b, mover)
    s._transfer_folders_to = lambda f, d, mv: main.MainWindow._transfer_folders_to(s, f, d, mv)
    return s, active, msgs


@needs_qt
def test_move_to_the_other_pane_keeps_data_and_can_be_undone(app, tmp_path, monkeypatch):
    import main
    a, b = _tree(tmp_path)
    lib = L.Library(str(tmp_path / L.LIB_NAME))
    lib.set_rating([os.path.join(a, "a.obj")], 4)
    s, active, msgs = _stub(tmp_path, lib, b)
    patch_main(monkeypatch, "QMessageBox", _Box)
    main.MainWindow._folders_to_other_pane(s, active, [a], True)
    assert (tmp_path / "B" / "A" / "a.obj").exists() and not (tmp_path / "A").exists()
    assert lib.get(str(tmp_path / "B" / "A" / "a.obj"))["rating"] == 4
    assert s._undo[-1]["folder"] == (a, str(tmp_path / "B" / "A")) and s._undo[-1]["moved"]
    assert any("Moved 1 folder" in m for m in msgs)
    s._refresh_gallery = lambda select="": None
    main.MainWindow._undo_last(s)
    assert (tmp_path / "A" / "a.obj").exists() and not (tmp_path / "B" / "A").exists()
    assert lib.get(os.path.join(a, "a.obj"))["rating"] == 4


@needs_qt
def test_copy_to_the_other_pane_and_the_refusals(app, tmp_path, monkeypatch):
    import main
    a, b = _tree(tmp_path)
    lib = L.Library(str(tmp_path / L.LIB_NAME))
    s, active, msgs = _stub(tmp_path, lib, b)
    patch_main(monkeypatch, "QMessageBox", _Box)
    main.MainWindow._folders_to_other_pane(s, active, [a], False)
    assert (tmp_path / "A" / "a.obj").exists() and (tmp_path / "B" / "A" / "inner" / "b.txt").exists() and s._undo == []
    _Box.texts = []
    main.MainWindow._folders_to_other_pane(s, active, [b], False)       # B is the other pane's own folder
    assert _Box.texts and "inside itself" in _Box.texts[0]
    s._galleries[1].folder = ""                                          # the other pane shows nothing usable
    main.MainWindow._folders_to_other_pane(s, active, [a], False)
    assert "nowhere" in msgs[-1]


class _Btn:
    def __init__(self):
        self.enabled, self.tip, self.shown = None, "", None

    def setVisible(self, v): self.shown = v
    def setIcon(self, i): pass
    def setEnabled(self, e): self.enabled = e
    def setToolTip(self, t): self.tip = t


@needs_qt
def test_toolbar_buttons_work_for_folders_and_files(app, tmp_path, monkeypatch):
    import main
    patch_main(monkeypatch, "tool_icon", lambda *a, **k: None)
    calls = []
    sel = {"files": [], "dirs": []}
    other = types.SimpleNamespace(virtual="", folder=str(tmp_path))
    gal = types.SimpleNamespace(selected_files=lambda: sel["files"], selected_folders=lambda: sel["dirs"])
    split = types.SimpleNamespace(indexOf=lambda p: 0)
    s = types.SimpleNamespace(copy_btn=_Btn(), move_btn=_Btn(), swap_btn=_Btn(), _dual_on=lambda: True, _active=0,
                              pane_split=split, _panes=[object(), object()], _galleries=[gal, other], gallery=gal,
                              _to_other_pane=lambda g, f, mv: calls.append(("files", f, mv)),
                              _folders_to_other_pane=lambda g, f, mv: calls.append(("folders", f, mv)))
    main.MainWindow._update_pane_buttons(s)
    assert s.copy_btn.enabled is False and "files or folders first" in s.copy_btn.tip
    sel["dirs"] = ["/x/dir"]
    main.MainWindow._update_pane_buttons(s)
    assert s.copy_btn.enabled and s.move_btn.enabled and "selected folders" in s.copy_btn.tip
    sel["files"] = ["/x/a.obj"]
    main.MainWindow._update_pane_buttons(s)
    assert "selected items" in s.move_btn.tip
    main.MainWindow._pane_button(s, True)
    assert calls == [("files", ["/x/a.obj"], True), ("folders", ["/x/dir"], True)]
    sel["dirs"] = []
    sel["files"] = ["/x/a.obj"]
    main.MainWindow._update_pane_buttons(s)
    assert "selected files" in s.copy_btn.tip


@needs_qt
@pytest.mark.parametrize("dual", [False, True])
def test_copy_to_and_move_to_for_folders_in_every_mode(app, tmp_path, dual):
    import gallery
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.obj").write_text("v 0 0 0\n")
    g = gallery.Gallery()
    g.resize(500, 400)
    g.dual = dual
    g.populate(str(tmp_path))
    g.show()
    app.processEvents()
    sub = os.path.join(str(tmp_path), "sub")
    a = os.path.join(str(tmp_path), "a.obj")
    got, files = [], []
    g.transfer_items_requested.connect(lambda f, d, mv: got.append((f, d, mv)))
    g.transfer_requested.connect(lambda f, mv: files.append((f, mv)))
    it = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == sub)
    fi = next(g.item(i) for i in range(g.count()) if g.item(i).data(0x0100)[0] == a)
    acts = _popup_actions(g, g.visualItemRect(it).center())
    assert "Copy to…" in acts and "Move to…" in acts
    acts["Move to…"].trigger()
    assert got == [([], [sub], True)]
    g.clearSelection()
    g.setCurrentItem(it)
    it.setSelected(True)
    g._transfer_key(False)                                          # Ctrl+Shift+Y on a folder
    assert got[-1] == ([], [sub], False) and files == []
    fi.setSelected(True)
    g._transfer_key(True)                                           # a folder and a file together
    assert got[-1] == ([a], [sub], True)
    g.clearSelection()
    g.setCurrentItem(fi)
    fi.setSelected(True)
    g._transfer_key(False)                                          # a file alone still uses the file path
    assert files == [([a], False)]
    g.close()


@needs_qt
def test_transfer_items_asks_once_and_sends_files_and_folders(app, tmp_path, monkeypatch):
    import main
    a, b = _tree(tmp_path)
    lib = L.Library(str(tmp_path / L.LIB_NAME))
    s, active, msgs = _stub(tmp_path, lib, b)
    s._fileops_recent = lambda: []
    s._companions_pref = lambda: True
    s._transfer_folders_to = lambda f, d, mv: s.__dict__.setdefault("fold", []).append((f, d, mv))
    s._run_transfer = lambda f, d, mv, c: s.__dict__.setdefault("filed", []).append((f, d, mv, c))
    s.settings = types.SimpleNamespace(value=lambda k, d=None: d, setValue=lambda k, v: s.__dict__.setdefault("saved", {}).__setitem__(k, v))
    patch_main(monkeypatch, "push_recent", lambda lst, d, n: [d])
    monkeypatch.setattr(main.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path / "B")))
    main.MainWindow._transfer_items(s, [], [a], False)                 # folders only: a plain folder chooser
    assert s.fold == [([a], os.path.normpath(str(tmp_path / "B")), False)] and "filed" not in s.__dict__
    assert s.saved["fileops/recent"] == [os.path.normpath(str(tmp_path / "B"))]
    monkeypatch.setattr(main.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    main.MainWindow._transfer_items(s, [], [a], True)                  # cancelled: nothing happens
    assert len(s.fold) == 1

    class _Dlg:
        def __init__(self, *a): pass
        def exec(self): return main.QDialog.Accepted
        def folder(self): return str(tmp_path / "B")
        def include_companions(self): return False
    patch_main(monkeypatch, "TransferDialog", _Dlg)
    main.MainWindow._transfer_items(s, ["/x/a.obj"], [a], True)       # mixed: one dialog, both sent to the same place
    assert s.filed == [(["/x/a.obj"], str(tmp_path / "B"), True, False)] and s.fold[-1] == ([a], str(tmp_path / "B"), True)
