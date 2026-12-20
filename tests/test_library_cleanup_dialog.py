"""LibraryCleanupDialog (Library menu > "Clean up library...") finds library entries whose file is gone, using the
same gleek_relink_library/gleek_prune_library functions the MCP server exposes, and lets a person at the keyboard
review and apply the result without going through an AI assistant. These tests exercise the dialog's own logic
(filling its lists from a preview, enabling Apply, the folder list) without touching real disk or mcp_library_write,
since a real scan is covered by mcp_library_write's own tests."""
import pytest

import viewer as viewer_mod

needs_qt = pytest.mark.skipif(viewer_mod._QtBase is object, reason="needs the real Qt")


@pytest.fixture(scope="module")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _dlg(app, tmp_path, roots=None):
    from panels_dialogs import LibraryCleanupDialog
    lib_path = str(tmp_path / "gleek3deek-library.json")
    return LibraryCleanupDialog(None, lib_path, roots if roots is not None else [str(tmp_path)])


@needs_qt
def test_starts_on_the_folder_picking_page_with_the_given_roots(app, tmp_path):
    dlg = _dlg(app, tmp_path, roots=[str(tmp_path / "a"), str(tmp_path / "b")])
    assert dlg.stack.currentIndex() == 0
    assert dlg.roots() == [str(tmp_path / "a"), str(tmp_path / "b")]


@needs_qt
def test_remove_root_takes_out_only_the_selected_folder(app, tmp_path):
    dlg = _dlg(app, tmp_path, roots=[str(tmp_path / "a"), str(tmp_path / "b")])
    dlg.roots_list.setCurrentRow(0)
    dlg._remove_root()
    assert dlg.roots() == [str(tmp_path / "b")]


@needs_qt
def test_scan_done_with_nothing_found_says_so_and_disables_apply(app, tmp_path):
    dlg = _dlg(app, tmp_path)
    dlg._scan_done({"moves": [], "ambiguous": []}, {"entries": []})
    assert dlg.stack.currentIndex() == 1
    assert "Nothing to clean up" in dlg.summary.text()
    assert not dlg.apply_btn.isEnabled()
    assert not dlg.moves_box.isVisible()
    assert not dlg.drop_box.isVisible()


@needs_qt
def test_scan_done_fills_each_section_and_enables_apply(app, tmp_path):
    dlg = _dlg(app, tmp_path)
    relink = {"moves": [{"was": "/a/Old Name.glb", "now": "/a/moved/New Name.glb", "tags": ["car"], "colour": "", "rating": 0}],
              "ambiguous": [{"was": "/a/Dup.glb", "candidates": ["/a/x.glb", "/a/y.glb"], "tags": [], "colour": "", "rating": 0}]}
    prune = {"entries": [{"was": "/a/Gone.glb", "tags": ["old"], "colour": "", "rating": 0, "why": "no file with the "
                         "same content was found in the searched folders", "fingerprint": True}]}
    dlg._scan_done(relink, prune)
    assert dlg.moves_list.count() == 1
    assert "Old Name.glb" in dlg.moves_list.item(0).text()
    assert "New Name.glb" in dlg.moves_list.item(0).text()          # shows what it would be re-linked to
    assert dlg.ambi_list.count() == 1
    assert dlg.drop_list.count() == 1
    assert "Gone.glb" in dlg.drop_list.item(0).text()
    assert "tags: old" in dlg.drop_list.item(0).text()
    for box in (dlg.moves_box, dlg.ambi_box, dlg.drop_box):
        assert box.isVisible()
    assert dlg.apply_btn.isEnabled()                                 # there's something to apply (moves or drops)


@needs_qt
def test_scan_done_with_only_ambiguous_entries_leaves_apply_disabled(app, tmp_path):
    """Ambiguous entries are never auto-changed (they need a person's choice), so if that's all that's found there's
    nothing for Apply to do."""
    dlg = _dlg(app, tmp_path)
    dlg._scan_done({"moves": [], "ambiguous": [{"was": "/a/Dup.glb", "candidates": [], "tags": [], "colour": "", "rating": 0}]},
                   {"entries": []})
    assert not dlg.apply_btn.isEnabled()
    assert dlg.ambi_box.isVisible()


def test_library_row_label_shows_name_folder_and_tags():
    pytest.importorskip("PySide6")
    from panels_dialogs import _library_row_label
    text = _library_row_label({"was": "/models/Cars/Old Name.glb", "tags": ["car", "scifi"]})
    assert "Old Name.glb" in text
    assert "Cars" in text
    assert "tags: car, scifi" in text


def test_library_row_label_without_tags_omits_the_tags_bit():
    pytest.importorskip("PySide6")
    from panels_dialogs import _library_row_label
    text = _library_row_label({"was": "/models/Cars/Old Name.glb", "tags": []})
    assert "tags:" not in text
