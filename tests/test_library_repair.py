"""A damaged library offers its newest good copy, and "Clean up library..." also finds favourite folders that are gone and left-over
entries of the visual search index."""
import json
import os
import shutil
import types

import pytest

import library
import mcp_core as core
import mcp_library_write as W
import viewer as viewer_mod
import visual_index as vi
from library import Library

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture
def lib(tmp_path):
    (tmp_path / "m").mkdir()
    for n in ("a.glb", "b.glb", "c.glb"):
        (tmp_path / "m" / n).write_bytes(n.encode() * 50)
    lb = Library(str(tmp_path / library.LIB_NAME))
    lb.add_fav(str(tmp_path / "m"))
    lb.set_rating([str(tmp_path / "m" / "a.glb")], 4)
    lb.change_tags([str(tmp_path / "m" / "b.glb")], [], ["car"])                # the .bak now holds the rating, not yet the tag
    return lb


def _damage(lb, text='{"gleek3deek_library": 1, "files": {'):
    with open(lb.path, "w", encoding="utf-8") as f:
        f.write(text)
    return Library(lb.path)


def test_a_damaged_library_can_be_restored_from_its_backup(lib, tmp_path):
    bad = _damage(lib)
    assert bad.files == {} and os.path.isfile(bad.damaged)
    best = bad.best_backup()
    assert best["path"] == lib.path + ".bak" and (best["files"], best["favourites"]) == (1, 1)
    assert bad.restore(best["path"]) and Library(lib.path).get(str(tmp_path / "m" / "a.glb"))["rating"] == 4
    assert Library(lib.path).is_fav(str(tmp_path / "m")) and os.path.isfile(bad.damaged)


def test_the_good_copy_survives_when_the_offer_is_declined(lib, tmp_path):
    bad = _damage(lib)
    for i in range(3):                                                         # each save turns the file before it into the .bak
        bad.set_rating([str(tmp_path / "m" / "c.glb")], i + 1)
    kept = bad.damaged + ".bak"
    assert len(Library._read(kept)[0]) == 1 and bad.get(str(tmp_path / "m" / "a.glb"))["rating"] == 0
    assert bad.restore(kept)
    again = Library(lib.path)
    assert again.get(str(tmp_path / "m" / "a.glb"))["rating"] == 4 and again.get(str(tmp_path / "m" / "c.glb"))["rating"] == 3


def test_the_newest_good_copy_is_offered(lib, tmp_path):
    folder = tmp_path / "library-backups"
    folder.mkdir()
    for name, age in (("old.json", 5000), ("newer.json", -5000)):
        shutil.copy(lib.path, folder / name)
        t = os.stat(lib.path).st_mtime - age
        os.utime(folder / name, (t, t))
    (folder / "broken.json").write_text("{")
    t += 9000
    os.utime(folder / "broken.json", (t, t))
    assert _damage(lib).best_backup()["path"] == str(folder / "newer.json")


def test_no_offer_without_a_usable_copy_or_without_damage(lib):
    assert lib.damaged == "" and Library(lib.path).damaged == ""
    with open(lib.path + ".bak", "w", encoding="utf-8") as f:
        f.write("also broken")
    assert _damage(lib, "").best_backup() is None


def test_a_locked_library_is_not_called_damaged(lib, monkeypatch):
    def locked(_p):
        raise PermissionError("in use")
    monkeypatch.setattr(Library, "_read", staticmethod(locked))
    lb = Library(lib.path)
    assert lb.error and lb.damaged == "" and os.path.isfile(lib.path)


def _cfg(lb, roots):
    return core.Config(roots=[str(r) for r in roots], out=os.path.dirname(lb.path), library=lb.path, allow_library_write=True)


def test_missing_favourites_and_unplugged_drives(lib, tmp_path, monkeypatch):
    gone = tmp_path / "gone"
    gone.mkdir()
    lib.add_fav(str(gone))
    gone.rmdir()
    assert W.missing_favourites(lib) == ([str(gone)], [])
    real = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda p: False if str(p) in (os.sep, str(gone)) else real(p))
    assert W.missing_favourites(lib) == ([], [str(gone)])                      # its drive is not there either: not offered


def test_dropping_a_favourite_keeps_the_rest_and_makes_a_backup(lib, tmp_path):
    lib.add_fav(str(tmp_path / "gone"))
    r = W.drop_favourites(_cfg(lib, [tmp_path]), [str(tmp_path / "gone"), str(tmp_path / "never a favourite")])
    now = Library(lib.path)
    assert r["applied"] == 1 and now.fav_paths() == [str(tmp_path / "m")] and len(now.files) == 2
    assert len(Library._read(r["backup"])[2]) == 2
    assert W.drop_favourites(_cfg(lib, [tmp_path]), []) == {"applied": 0}


@pytest.fixture
def index(lib, tmp_path):
    m = tmp_path / "m"
    ix = vi.VisualIndex(vi.visual_index_path(lib.path))
    for n in ("a.glb", "b.glb", "c.glb"):
        ix.set(library.fingerprint(str(m / n)), [1.0, 0.0], str(m / n))
    ix.set("999:elsewhere", [0.0, 1.0], str(tmp_path / "other" / "x.glb"))
    ix.save()
    os.rename(m / "b.glb", m / "b renamed.glb")
    os.remove(m / "c.glb")
    return ix


def _files(folder):
    return [(str(p), p.stat().st_size, 0) for p in folder.iterdir()]


def test_leftovers_of_the_index(index, tmp_path):
    m = tmp_path / "m"
    moved, gone = index.leftovers(_files(m), [str(m)], library.fingerprint)
    assert [(o, n) for _i, o, n in moved] == [(str(m / "b.glb"), str(m / "b renamed.glb"))]
    assert [p for _i, p in gone] == [str(m / "c.glb")]                         # not the one outside the folders that were searched
    assert len(index) == 4


@needs_qt
def test_the_clean_up_window_does_it_all(lib, index, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from panels_dialogs import LibraryCleanupDialog, _LibraryApplyWorker, _LibraryScanWorker
    for n in ("gone 1", "gone 2"):
        lib.add_fav(str(tmp_path / n))
    lib.set_rating([str(tmp_path / "m" / "c.glb")], 2)                         # labelled, and deleted
    dlg = LibraryCleanupDialog(None, lib.path, [str(tmp_path / "m")])
    scan = _LibraryScanWorker(lib.path, dlg.roots())
    scan.done.connect(dlg._scan_done)
    scan.failed.connect(lambda t: pytest.fail(t))
    scan.run()
    app.processEvents()
    assert dlg.apply_btn.isEnabled() and dlg.fav_list.count() == 2 and dlg.index_list.count() == 1
    assert dlg.summary.text() == "5 things to clean up" and "(2)" in dlg.fav_box.heading.text() and "1 moved model" in dlg.notes.text()
    from PySide6.QtCore import Qt
    keep = next(dlg.fav_list.item(i) for i in range(2) if dlg.fav_list.item(i).text().endswith("gone 2"))
    keep.setCheckState(Qt.Unchecked)
    favs = [dlg.fav_list.item(i).text() for i in range(2) if dlg.fav_list.item(i).checkState() == Qt.Checked]
    work = _LibraryApplyWorker(lib.path, dlg.roots(), favs, dlg._index_moved, dlg._index_gone)
    work.done.connect(dlg._apply_done)
    work.failed.connect(lambda t: pytest.fail(t))
    work.run()
    text = dlg.done_label.text()
    assert "1 file re-linked" in text and "1 favourite folder removed" in text and "1 search index entry removed" in text
    now, ix = Library(lib.path), vi.VisualIndex.load(index.path)
    assert now.get(str(tmp_path / "m" / "b renamed.glb"))["tags"] == ["car"]
    assert now.fav_paths() == [str(tmp_path / "m"), str(tmp_path / "gone 2")]
    assert sorted(os.path.basename(e["path"]) for e in ix.entries.values()) == ["a.glb", "b renamed.glb", "x.glb"]


@needs_qt
def test_nothing_is_offered_for_removal_when_the_search_did_not_finish(lib, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])                          # noqa: F841 (kept alive)
    from panels_dialogs import LibraryCleanupDialog
    dlg = LibraryCleanupDialog(None, lib.path, [str(tmp_path)])
    dlg._scan_done({"moves": [], "ambiguous": [], "scan_incomplete": True}, {"entries": [{"was": "/a/x.glb"}], "scan_incomplete": True},
                   {"offline": ["Z:/models"]})
    assert dlg.drop_box.isHidden() and not dlg.apply_btn.isEnabled()
    assert "too large" in dlg.notes.text() and "1 favourite folder is on a drive" in dlg.notes.text()
    assert dlg.summary.text() == "Nothing to change" and dlg.close_btn.text() == "Close"


@needs_qt
def test_the_window_is_as_tall_as_its_results(lib, tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from panels_dialogs import LibraryCleanupDialog
    dlg = LibraryCleanupDialog(None, lib.path, [str(tmp_path)])
    dlg.show()
    heights = []
    for n in (0, 1, 30):
        rows = [{"was": f"/a/{i}.glb", "now": f"/b/{i}.glb"} for i in range(n)]
        dlg._scan_done({"moves": rows, "ambiguous": []}, {"entries": rows}, {"index_gone": [(str(i), f"/a/{i}.glb") for i in range(n)]})
        for _ in range(4):
            app.processEvents()
        heights.append(dlg.height())
        if n:                                                                  # every row is seen, up to six; then the list scrolls
            assert dlg.index_list.height() >= dlg.index_list.height_of(min(n, 2))
    dlg.close()
    assert heights[0] < heights[1] < heights[2] <= dlg.screen().availableGeometry().height() * 0.9 + 1
    assert heights[0] < 200 and heights[1] < 480


@needs_qt
@pytest.mark.parametrize("answer, rating", [("Yes", 4), ("No", 0)])
def test_the_offer_when_the_program_starts(lib, tmp_path, monkeypatch, answer, rating):
    import main_library
    asked, box = [], main_library.QMessageBox
    monkeypatch.setattr(box, "question", lambda *a: (asked.append(a[2]), getattr(box, answer))[1])
    win = types.SimpleNamespace(library=_damage(lib), _galleries=[], _refresh_favourites=lambda: None,
                                statusBar=lambda: types.SimpleNamespace(showMessage=lambda *a: None))
    for _ in range(2):                                                         # asked once only
        main_library.LibraryMixin._offer_library_restore(win)
    assert len(asked) == 1 and "1 labelled file and 1 favourite folder" in asked[0]
    assert win.library.get(str(tmp_path / "m" / "a.glb"))["rating"] == rating


@needs_qt
def test_only_the_page_on_screen_counts_for_the_size(lib, tmp_path):
    """Windows keeps a window at least as tall as its layout asks for at its width. The hidden first page used to count there, so the window
    stayed tall after a scan and the lower half of the first page stayed on the screen, with buttons that did nothing."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from panels_dialogs import LibraryCleanupDialog
    dlg = LibraryCleanupDialog(None, lib.path, [str(tmp_path / str(i)) for i in range(12)])
    dlg.show()
    app.processEvents()
    first = dlg.layout().totalHeightForWidth(dlg.width())
    dlg._scan_done({"moves": []}, {"entries": []}, {})
    for _ in range(4):
        app.processEvents()
    assert [not p.isHidden() for p in dlg.stack._pages] == [False, True, False]
    assert dlg.layout().totalMinimumHeightForWidth(dlg.width()) <= dlg.height() < first / 2
    assert not dlg.scan_btn.isVisible() and not dlg.roots_list.isVisible()
    dlg._show_page(0)
    for _ in range(4):
        app.processEvents()
    assert dlg.scan_btn.isVisible() and dlg.height() >= first - 2
    dlg.close()
