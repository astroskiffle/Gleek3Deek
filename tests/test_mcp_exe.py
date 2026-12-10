"""The MCP server in the packaged program: the console exe is used, the windowed one is refused, and a missing or broken 'mcp'
package gets a message that says what to do. No Qt and no mcp package needed."""
import sys
from pathlib import Path

import pytest

import mcp_core as core
import mcp_server as S


def test_console_exe_is_the_c_build_beside_the_windowed_one(tmp_path):
    win = tmp_path / "Gleek3Deek.exe"
    win.write_bytes(b"x")
    assert core.console_exe(str(win)) == str(win)                       # no console build there: unchanged
    con = tmp_path / "Gleek3Deekc.exe"
    con.write_bytes(b"x")
    assert core.console_exe(str(win)) == str(con)
    assert core.console_exe(str(con)) == str(con)                       # already the console one
    py = tmp_path / "python.exe"
    py.write_bytes(b"x")
    assert core.console_exe(str(py)) == str(py)                         # anything else is left alone


def test_a_packaged_config_runs_renders_through_the_console_exe(tmp_path, monkeypatch):
    win, con = tmp_path / "Gleek3Deek.exe", tmp_path / "Gleek3Deekc.exe"
    win.write_bytes(b"x")
    con.write_bytes(b"x")
    monkeypatch.setattr(sys, "executable", str(win))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    assert cfg.python == str(con)
    assert core.command(cfg, "render", ["m.glb"]) == [str(con), "render", "m.glb"]       # no main.py: the exe is the program
    assert core.command(cfg, "version", []) == [str(con), "--version"]
    monkeypatch.delattr(sys, "frozen")
    assert core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o")).python == str(win)  # from source: this Python, as before


def test_the_windowed_exe_cannot_run_a_stdio_server(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdin", None)
    assert S.console_missing() is True
    monkeypatch.setenv("TMP", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    import tempfile
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    assert S.main(["--allow", str(tmp_path), "--out", str(tmp_path)]) == 2
    assert "Gleek3Deekc.exe" in (tmp_path / "gleek3deek_mcp_error.txt").read_text()
    monkeypatch.delattr(sys, "frozen")
    assert S.console_missing() is False                                  # from source it is never refused


def _no_sdk(monkeypatch, errors):
    monkeypatch.setattr(S, "_Server", None)
    monkeypatch.setattr(S, "_sdk_errors", errors)


def test_a_missing_package_says_how_to_install_it(monkeypatch):
    gone = [ModuleNotFoundError("No module named 'mcp'", name="mcp"), ModuleNotFoundError("No module named 'mcp'", name="mcp")]
    _no_sdk(monkeypatch, gone)
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert "pip install mcp" in S.sdk_message()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    m = S.sdk_message()
    assert "install_mcp_exe.bat" in m and "Gleek3Deekc.exe" in m and "pip install" not in m
    with pytest.raises(SystemExit, match="install_mcp_exe.bat"):
        S._need_sdk()


def test_a_package_that_will_not_load_shows_the_real_error(monkeypatch):
    broken = [ModuleNotFoundError("No module named 'pydantic_core'", name="pydantic_core"),
              ImportError("cannot import name 'TypeAliasType' from 'typing_extensions'")]
    _no_sdk(monkeypatch, broken)
    monkeypatch.delattr(sys, "frozen", raising=False)
    m = S.sdk_message()
    assert "installed but could not be loaded" in m and "pydantic_core" in m and "typing_extensions" in m and "pip install --upgrade mcp" in m
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "install_mcp_exe.bat again" in S.sdk_message()


def test_no_message_when_the_package_loads(monkeypatch):
    monkeypatch.setattr(S, "_Server", object())
    assert S.sdk_message() == ""
    S._need_sdk()


def test_check_says_ok_or_what_is_wrong(monkeypatch, capsys):
    monkeypatch.setattr(S, "_Server", object())
    assert S.main(["--check"]) == 0
    assert "loads: OK" in capsys.readouterr().out
    _no_sdk(monkeypatch, [ModuleNotFoundError("No module named 'pywintypes'", name="pywintypes"), ImportError("x")])
    assert S.main(["--check"]) == 1
    assert "pywintypes" in capsys.readouterr().err


def _spec_stdlib():
    """The standard-library modules the spec adds for the MCP add-on (read from the spec text, which PyInstaller runs)."""
    import ast
    import os
    import re
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    text = open(os.path.join(here, "gleek3deek.spec"), encoding="utf-8").read()
    m = re.search(r"^MCP_STDLIB = (\[.*\])$", text, re.M)
    assert m, "the spec has no MCP_STDLIB list"
    return set(ast.literal_eval(m.group(1)))


def test_the_spec_lists_the_stdlib_modules_the_mcp_addon_needs():
    names = _spec_stdlib()
    for must in ("zoneinfo", "asyncio.windows_events", "asyncio.proactor_events", "_overlapped", "msvcrt", "_winapi",
                 "ctypes.wintypes", "winreg", "ssl", "http.client", "email.message", "concurrent.futures"):
        assert must in names, must
    assert not names & {"fcntl", "termios", "pwd", "grp", "resource"}           # POSIX-only: do not exist on Windows


def test_everything_the_mcp_package_pulls_in_from_the_stdlib_is_in_the_spec():
    pytest.importorskip("mcp")
    import json
    import subprocess
    code = (
        "import sys, json\n"
        "import mcp, mcp.types, mcp.client, mcp.server.stdio\n"
        "from mcp.server.mcpserver import MCPServer\n"
        "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] in sys.stdlib_module_names)))\n")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-500:]
    loaded = json.loads(r.stdout.strip().splitlines()[-1])
    posix = {"fcntl", "grp", "pwd", "termios", "resource", "curses", "tty", "posix", "posixpath", "genericpath", "readline"}
    names = _spec_stdlib()
    missing = [n for n in loaded
               if n.split(".")[0] not in posix and n not in names and not n.startswith("_") and "._" not in n
               and n.split(".")[0] not in sys.builtin_module_names
               and n not in ("sys", "builtins", "site", "sitecustomize", "usercustomize")
               and not n.startswith(("encodings.", "encodings"))]
    assert not missing, missing


def test_the_build_script_stops_early_when_the_program_in_dist_is_running():
    import os
    bat = open(os.path.join(os.path.dirname(__file__), "..", "build_exe.bat"), "rb").read().decode("utf-8")
    assert "\r\n" in bat and "\n" not in bat.replace("\r\n", "")            # a batch file needs CRLF line endings throughout
    assert ":lockcheck_running" in bat and ":lockcheck_done" in bat
    assert "Get-Process -Name Gleek3Deek,Gleek3Deekc" in bat                # both programs, windowed and console
    assert "StartsWith($d.Path" in bat                                      # only copies inside dist\ count, not an installed one
    assert "if %errorlevel%==3 goto :lockcheck_running" in bat              # a missing PowerShell (9009) is not "running"
    assert bat.index(":lockcheck_done") < bat.index("rem Usage:")           # before any work is done
    assert bat.index("Get-Process") < bat.index("python -m pip install")    # and before the slow part
    assert bat.count("goto :lockcheck_done") == 2


def test_the_build_script_makes_the_folder_build_unless_asked_for_one_file():
    import os
    bat = open(os.path.join(os.path.dirname(__file__), "..", "build_exe.bat"), "rb").read()
    text = bat.decode("utf-8")
    assert b"\n" not in bat.replace(b"\r\n", b"")                                   # Windows line ends throughout
    assert 'set "GLEEK_ONEDIR=1"' in text and 'if /i "%1"=="onefile" set "GLEEK_ONEDIR="' in text
    assert text.index('set "GLEEK_ONEDIR=1"') < text.index('if /i "%1"=="onefile"') < text.index('set "OUTD=dist"')   # decided before it is used
    assert 'if /i "%1"=="onedir"' not in text                                       # the old opt-in is gone


def test_the_formats_installer_and_its_check_are_wired_in():
    root = Path(__file__).resolve().parent.parent
    bat = (root / "install_formats_exe.bat").read_bytes()
    assert b"\r\n" in bat and b"\r\n" in (root / "build_exe.bat").read_bytes()
    text = bat.decode("ascii")
    assert "usd-core" in text and "cadquery" in text and "formats-check" in text and "exe_python.txt" in text
    assert '"%~1"=="usd"' in text and '"%~1"=="cad"' in text                     # one part can be asked for
    build = (root / "build_exe.bat").read_text()
    assert "install_formats_exe.bat" in build and "formats_check.py" in build
    spec = (root / "gleek3deek.spec").read_text()
    assert '"formats_check"' in spec and '"pxr"' in spec and '"OCP"' in spec        # in the exe; the packages themselves are not
    assert 'sys.argv[1] == "formats-check"' in (root / "main.py").read_text(encoding="utf-8")


def test_formats_check_names_the_part_that_does_not_load(capsys, monkeypatch):
    import formats_check as fc
    monkeypatch.setattr(fc, "check_usd", lambda: None)
    monkeypatch.setattr(fc, "check_cad", lambda: "ModuleNotFoundError: No module named 'x'")
    assert fc.main(["usd"]) == 0
    assert fc.main(["cad"]) == 1
    assert fc.main([]) == 1                                                        # no argument: both
    err = capsys.readouterr().err
    assert "CAD: cadquery is installed but does not work" in err and "install_formats_exe.bat" in err
    assert "USD:" not in err


def test_a_missing_reader_in_the_exe_points_at_the_installer(monkeypatch):
    import formats, usd_reader
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "cadquery", None)                              # import fails
    with pytest.raises(formats.LoadError, match=r"(?s)BREP .*install_formats_exe.bat cad"):
        formats._load_step_inprocess("x.brep")


def test_the_spec_bundles_the_standard_library_modules_cadquery_needs():
    spec = (Path(__file__).resolve().parent.parent / "gleek3deek.spec").read_text()
    for m in ("'timeit'", "'dataclasses'", "'msvcrt'", "'concurrent.futures'", "'multiprocessing'", "'unittest'"):
        assert m in spec
