"""The release zip holds the program only. The first upload of 0.9.15 had the author's library in it, because it was zipped by hand after
build_exe.bat had put the library back."""
import os
import zipfile

import pytest

import library
import release_zip as R
import visual_index as vi

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _put(folder, name, text="x"):
    p = os.path.join(folder, *name.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


@pytest.fixture
def built(tmp_path):
    folder = str(tmp_path / "dist" / "Gleek3Deek")
    for n in ("Gleek3Deek.exe", "Gleek3Deekc.exe", "exe_python.txt", "_internal/notes/a.txt", "_internal/é b.dll"):
        _put(folder, n)
    return folder, str(tmp_path / "build" / "files.txt"), str(tmp_path / "dist" / "Gleek3Deek.zip")


def test_what_is_put_back_after_the_build_stays_out_of_the_zip(built):
    folder, lst, out = built
    assert R.main(["list", folder, lst]) == 0
    for n in (library.LIB_NAME, library.LIB_NAME + ".bak", vi.visual_index_path(library.LIB_NAME), "notes/a.json", "library-backups/b.json",
              "extras/mcp/x.py", "something the program saves in a later version.json"):
        _put(folder, n)
    assert R.main(["zip", folder, lst, out]) == 0
    with zipfile.ZipFile(out) as z:
        assert sorted(z.namelist()) == sorted("Gleek3Deek/" + n for n in (
            "Gleek3Deek.exe", "Gleek3Deekc.exe", "exe_python.txt", "_internal/notes/a.txt", "_internal/é b.dll"))
        assert z.testzip() is None


def test_a_folder_with_saved_data_is_not_a_fresh_build(built, capsys):
    folder, lst, out = built
    _put(folder, library.LIB_NAME)
    assert R.main(["list", folder, lst]) == 1 and not os.path.exists(lst)
    _put(os.path.dirname(lst), "files.txt", "Gleek3Deek.exe\n" + library.LIB_NAME + "\n")
    assert R.main(["zip", folder, lst, out]) == 1 and not os.path.exists(out)
    assert "saved data" in capsys.readouterr().out


def test_a_zip_that_fails_leaves_nothing_half_written(built):
    folder, lst, out = built
    R.write_list(folder, lst)
    os.remove(os.path.join(folder, "Gleek3Deekc.exe"))
    assert R.main(["zip", folder, lst, out]) == 1
    assert os.listdir(os.path.dirname(out)) == ["Gleek3Deek"]


def test_the_build_lists_its_files_before_it_puts_the_data_back():
    with open(os.path.join(ROOT, "build_exe.bat"), "rb") as f:
        text = f.read().decode("ascii")
    build, listed = text.index("-m PyInstaller"), text.index("release_zip.py list")
    installers = text.index("copy /y install_visual_search_exe.bat")
    assert build < installers < listed < text.index('call :restore_data ".dist_keep"') < text.index("release_zip.py zip")
    assert listed < text.index('move "%KEEPD%"')
