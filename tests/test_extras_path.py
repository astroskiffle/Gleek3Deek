"""The `extras` folder beside the packaged program: packages installed there with `pip install --target` get their `.pth` files read
(pip never does that for such a folder), which the MCP package needs on Windows for pywin32."""
import os
import sys
from pathlib import Path

import pytest

import extras_path as E

PYWIN32_PTH = """# .pth file for the PyWin32 extensions
win32
win32\\lib
Pythonwin
# And some hackery to deal with environments where the post_install script
# isn't run.
import pywin32_bootstrap
"""


def _make(tmp_path):
    d = tmp_path / "extras"
    (d / "win32" / "lib").mkdir(parents=True)
    (d / "Pythonwin").mkdir()
    (d / "pywin32_system32").mkdir()
    (d / "pywin32.pth").write_text(PYWIN32_PTH.replace("win32\\lib", "win32/lib"))
    return d


def test_read_pth_gives_the_folders_that_exist_and_the_import_lines(tmp_path):
    d = _make(tmp_path)
    paths, imports = E.read_pth(d)
    assert paths == [str(d / "win32"), str(d / "win32" / "lib"), str(d / "Pythonwin")]
    assert imports == ["import pywin32_bootstrap"]


def test_read_pth_skips_comments_blanks_and_missing_folders(tmp_path):
    d = tmp_path / "extras"
    d.mkdir()
    (d / "a.pth").write_text("\n# a comment\nnot_there\n   \nreal\n")
    (d / "real").mkdir()
    (d / "notes.txt").write_text("win32")                       # only .pth files count
    assert E.read_pth(d) == ([str(d / "real")], [])
    assert E.read_pth(tmp_path / "nope") == ([], [])


def test_add_extras_puts_the_pth_folders_on_the_path_and_survives_a_failing_import(tmp_path, monkeypatch):
    d = _make(tmp_path)
    monkeypatch.setattr(E, "extras_dir", lambda: d)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert E.add_extras() == str(d)                              # "import pywin32_bootstrap" does not exist here: not fatal
    for p in (d, d / "win32", d / "win32" / "lib", d / "Pythonwin"):
        assert str(p) in sys.path
    assert str(d / "pywin32_system32") in sys.path               # pywintypes looks for its DLL in the sys.path folders when frozen
    assert sys.path.index(str(d)) > 0                            # at the end side: the program's own packages win
    n = len(sys.path)
    E.add_extras()
    assert len(sys.path) == n                                    # a second call adds nothing


def test_an_import_line_in_a_pth_file_is_run(tmp_path, monkeypatch):
    d = tmp_path / "extras"
    d.mkdir()
    (d / "x.pth").write_text("import os; os.environ['GLEEK_PTH_TEST'] = 'ran'\n")
    monkeypatch.setattr(E, "extras_dir", lambda: d)
    monkeypatch.delenv("GLEEK_PTH_TEST", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    E.add_extras()
    assert os.environ.get("GLEEK_PTH_TEST") == "ran"
    monkeypatch.delenv("GLEEK_PTH_TEST", raising=False)


def test_the_pywin32_dll_folder_is_also_searched_as_a_path_folder():
    assert E.SEARCH_DLL_FOLDERS == ("pywin32_system32",)


def test_the_pywin32_dll_folder_is_listed():
    assert "pywin32_system32" in E.DLL_FOLDERS and "mitsuba" in E.DLL_FOLDERS


def test_torchs_own_dll_folder_is_listed():
    # torch's native DLLs live in torch/lib, not the extras root: without this, `import torch` fails with a DLL-load
    # error that visual_index.available() silently reads as "not installed".
    assert "torch/lib" in E.DLL_FOLDERS


def test_no_extras_folder_is_fine(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "extras_dir", lambda: tmp_path / "missing")
    assert E.add_extras() is None


def test_cad_reader_prefers_an_installed_cadquery_in_extras(tmp_path, monkeypatch):
    """run.bat: cadquery's OpenCASCADE needs VTK 9.6.2, the program needs newer, so cadquery lives in `extras` and goes FIRST
    for the CAD reader's own process (and only when it is there, and never in the packaged program)."""
    d = tmp_path / "extras"
    monkeypatch.setattr(E, "extras_dir", lambda: d)
    monkeypatch.setattr(sys, "path", ["/somewhere", str(d)])
    assert E.prefer_extras_for_cad() is False and sys.path == ["/somewhere", str(d)]      # no extras folder: nothing changes
    (d / "OCP").mkdir(parents=True)
    assert E.prefer_extras_for_cad() is True
    assert sys.path[0] == str(d) and sys.path.count(str(d)) == 1
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "path", ["/somewhere"])
    assert E.prefer_extras_for_cad() is False and sys.path == ["/somewhere"]
