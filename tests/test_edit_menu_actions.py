"""Edit menu: Cut/Copy/Paste are enabled only when there's something to act on -- a selection for Cut/Copy, a
file-shaped clipboard for Paste -- the same gates the gallery's own right-click menu already uses."""
import types
from unittest.mock import MagicMock

from fakes import patch_main

import main


def _window(selected=(), has_urls=False):
    s = types.SimpleNamespace()
    s.gallery = types.SimpleNamespace(selected_files=lambda: list(selected))
    s.act_cut = MagicMock()
    s.act_copy = MagicMock()
    s.act_paste = MagicMock()
    mime = types.SimpleNamespace(hasUrls=lambda: has_urls)
    clipboard = types.SimpleNamespace(mimeData=lambda: mime)
    qapp = MagicMock()
    qapp.clipboard = lambda: clipboard
    return s, qapp


def test_cut_and_copy_disabled_with_no_selection(monkeypatch):
    s, qapp = _window(selected=())
    patch_main(monkeypatch, "QApplication", qapp)
    main.MainWindow._update_edit_actions(s)
    s.act_cut.setEnabled.assert_called_once_with(False)
    s.act_copy.setEnabled.assert_called_once_with(False)


def test_cut_and_copy_enabled_with_a_selection(monkeypatch):
    s, qapp = _window(selected=("a.obj", "b.obj"))
    patch_main(monkeypatch, "QApplication", qapp)
    main.MainWindow._update_edit_actions(s)
    s.act_cut.setEnabled.assert_called_once_with(True)
    s.act_copy.setEnabled.assert_called_once_with(True)


def test_paste_enabled_only_when_the_clipboard_has_file_urls(monkeypatch):
    s, qapp = _window(has_urls=True)
    patch_main(monkeypatch, "QApplication", qapp)
    main.MainWindow._update_edit_actions(s)
    s.act_paste.setEnabled.assert_called_once_with(True)


def test_paste_disabled_with_a_textual_or_empty_clipboard(monkeypatch):
    s, qapp = _window(has_urls=False)
    patch_main(monkeypatch, "QApplication", qapp)
    main.MainWindow._update_edit_actions(s)
    s.act_paste.setEnabled.assert_called_once_with(False)


def test_paste_disabled_when_the_clipboard_has_no_mime_data_at_all(monkeypatch):
    s, qapp = _window()
    qapp.clipboard = lambda: types.SimpleNamespace(mimeData=lambda: None)
    patch_main(monkeypatch, "QApplication", qapp)
    main.MainWindow._update_edit_actions(s)
    s.act_paste.setEnabled.assert_called_once_with(False)
