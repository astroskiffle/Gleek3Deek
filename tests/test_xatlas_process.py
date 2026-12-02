"""xatlas in its own process: the progress parser, the job files, cancel, failures and the fall-back. A stand-in
worker script plays the part of `main.py xatlas-worker`, so no xatlas or Qt is needed."""
import os
import sys
import textwrap
import time
import types

import numpy as np
import pytest

import uvgen
import xatlas_worker as xw

MESH = [(np.zeros((3, 3), np.float32), np.array([[0, 1, 2]], np.uint32))]


def _script(tmp_path, body: str):
    p = tmp_path / "fake_worker.py"
    p.write_text(textwrap.dedent(body))
    return p


def _use(monkeypatch, script):
    monkeypatch.setattr(uvgen, "_worker_command", lambda job, out: [sys.executable, str(script), job, out])


GOOD = """
    import sys, time
    import numpy as np
    sys.path.insert(0, {root!r})
    import xatlas_worker as xw
    job, out = sys.argv[1], sys.argv[2]
    with np.load(job) as z:
        meshes, size, pad = xw.unpack_job(z)
    sys.stdout.write("Computing charts [###   ] 50%\\r"); sys.stdout.flush(); time.sleep(0.4)
    sys.stdout.write("Packing charts [#####] 100%\\n"); sys.stdout.flush()
    n = len(meshes[0][1])
    res = {{"meshes": [(meshes[0][1].reshape(-1), np.arange(n * 3, dtype=np.uint32).reshape(n, 3),
                       np.zeros((n * 3, 2), np.float32))], "width": 64.0, "height": 64.0, "charts": 7}}
    np.savez(out, **xw.pack_result(res))
"""


def _good(tmp_path):
    return _script(tmp_path, GOOD.format(root=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def test_progress_lines_are_read_into_a_share_of_the_run():
    assert uvgen.parse_progress("Computing charts [###   ] 50%") == ("Computing charts", pytest.approx(0.03 + 0.77 * 0.5))
    assert uvgen.parse_progress("Packing charts 100%")[1] == pytest.approx(0.97)
    assert uvgen.parse_progress("Building output meshes 0%")[1] == pytest.approx(0.97)
    assert uvgen.parse_progress("Something else 40%")[1] is None            # an unknown stage: no bar from it
    assert uvgen.parse_progress("no percentage here") == ("no percentage here", None)
    assert uvgen.parse_progress("Computing charts 100%")[1] < 1.0


def test_job_and_result_files_round_trip(tmp_path):
    job = xw.pack_job(MESH + MESH, 512, 3)
    np.savez(tmp_path / "j.npz", **job)
    with np.load(tmp_path / "j.npz") as z:
        meshes, size, pad = xw.unpack_job(z)
    assert len(meshes) == 2 and size == 512 and pad == 3 and meshes[0][1].dtype == np.uint32
    res = {"meshes": [(np.arange(3), np.array([[0, 1, 2]]), np.zeros((3, 2)))], "width": 8, "height": 4, "charts": 2}
    np.savez(tmp_path / "r.npz", **xw.pack_result(res))
    with np.load(tmp_path / "r.npz") as z:
        back = xw.unpack_result(z)
    assert back["width"] == 8.0 and back["charts"] == 2 and back["meshes"][0][1].shape == (1, 3)


def test_the_worker_main_runs_a_job_with_a_stand_in_xatlas(monkeypatch, tmp_path, capsys):
    m = types.ModuleType("xatlas")

    class Opt:
        pass

    class Atlas:
        width = height = 32
        chart_count = 1

        def add_mesh(self, pos, idx):
            self.idx = np.asarray(idx)

        def generate(self, chart_options=None, pack_options=None, verbose=False):
            assert verbose is False                                  # xatlas's printout is off unless asked for

        def get_mesh(self, i):
            n = len(self.idx)
            return self.idx.reshape(-1), np.arange(n * 3, dtype=np.uint32).reshape(n, 3), np.zeros((n * 3, 2), np.float32)
    m.Atlas, m.ChartOptions, m.PackOptions = Atlas, Opt, Opt
    monkeypatch.setitem(sys.modules, "xatlas", m)
    monkeypatch.delenv("GLEEK_XATLAS_VERBOSE", raising=False)
    np.savez(tmp_path / "j.npz", **xw.pack_job(MESH, 256, 4))
    assert xw.main([str(tmp_path / "j.npz"), str(tmp_path / "r.npz")]) == 0
    with np.load(tmp_path / "r.npz") as z:
        assert xw.unpack_result(z)["charts"] == 1
    assert xw.main(["only-one-argument"]) == 2
    assert xw.main([str(tmp_path / "missing.npz"), str(tmp_path / "x.npz")]) == 1
    assert "Error" in capsys.readouterr().err


def test_a_run_returns_the_result_and_reports_progress(monkeypatch, tmp_path):
    _use(monkeypatch, _good(tmp_path))
    seen = []
    orig = uvgen._watch_output

    def watch(stream):
        orig(stream)
        seen.append(dict(uvgen.PROGRESS))                              # what the run had reported when its output ended
    monkeypatch.setattr(uvgen, "_watch_output", watch)
    res = uvgen.run_xatlas(MESH, 256, 4)
    assert res["charts"] == 7 and res["width"] == 64.0 and res["meshes"][0][1].shape == (1, 3)
    assert seen and seen[0]["frac"] == pytest.approx(0.97) and "pack" in seen[0]["stage"].lower()
    assert uvgen.PROGRESS == {"stage": "", "frac": None}              # cleared afterwards


def test_cancel_kills_the_process_at_once(monkeypatch, tmp_path):
    _use(monkeypatch, _script(tmp_path, "import time\ntime.sleep(60)\n"))
    t0 = time.monotonic()
    flag = {"stop": False}

    def cancel():
        if time.monotonic() - t0 > 0.5:
            flag["stop"] = True
        return flag["stop"]
    with pytest.raises(uvgen.UVGenError, match="cancelled"):
        uvgen.run_xatlas(MESH, 256, 4, cancel)
    assert time.monotonic() - t0 < 5.0                                # nowhere near the 60 s the worker wanted


def test_a_worker_that_fails_gives_its_message_and_a_crash_gives_a_note(monkeypatch, tmp_path):
    _use(monkeypatch, _script(tmp_path, "import sys\nsys.stderr.write('xatlas: out of memory\\n')\nsys.exit(1)\n"))
    with pytest.raises(uvgen.UVGenError, match="out of memory"):
        uvgen.run_xatlas(MESH, 256, 4)
    _use(monkeypatch, _script(tmp_path, "import os\nos._exit(3)\n"))
    with pytest.raises(uvgen.UVGenError, match="exit code 3"):
        uvgen.run_xatlas(MESH, 256, 4)


def test_without_a_process_xatlas_runs_here(monkeypatch):
    def refuse(*a, **k):
        raise OSError("no processes")
    monkeypatch.setattr(uvgen.subprocess, "Popen", refuse)
    monkeypatch.setattr(xw, "run_job", lambda meshes, size, padding, verbose=False: {"charts": 9})
    assert uvgen.run_xatlas(MESH, 256, 4)["charts"] == 9


def test_the_worker_command_for_a_script_and_for_the_packaged_exe(monkeypatch):
    cmd = uvgen._worker_command("j", "r")
    assert cmd[0] == sys.executable and cmd[1].endswith("main.py") and cmd[2:] == ["xatlas-worker", "j", "r"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert uvgen._worker_command("j", "r") == [sys.executable, "xatlas-worker", "j", "r"]


def test_a_silent_crash_is_retried_once_without_progress_output(monkeypatch, tmp_path):
    body = GOOD.format(root=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    crashy = "import os\nif os.environ.get('GLEEK_XATLAS_VERBOSE') != '0':\n    os._exit(3)\n" + textwrap.dedent(body)
    _use(monkeypatch, _script(tmp_path, crashy))
    res = uvgen.run_xatlas(MESH, 256, 4)
    assert res["charts"] == 7 and res["retried_quiet"] is True


def test_a_crash_that_repeats_is_reported_and_a_message_is_not_retried(monkeypatch, tmp_path):
    calls = tmp_path / "calls.txt"
    _use(monkeypatch, _script(tmp_path, f"open({str(calls)!r}, 'a').write('x')\nimport os\nos._exit(3)\n"))
    with pytest.raises(uvgen.UVGenError, match="exit code 3"):
        uvgen.run_xatlas(MESH, 256, 4)
    assert calls.read_text() == "xx"                                    # tried twice
    calls.write_text("")
    _use(monkeypatch, _script(tmp_path, f"open({str(calls)!r}, 'a').write('x')\nimport sys\nsys.stderr.write('bad mesh\\n')\nsys.exit(1)\n"))
    with pytest.raises(uvgen.UVGenError, match="bad mesh"):
        uvgen.run_xatlas(MESH, 256, 4)
    assert calls.read_text() == "x"                                     # an error with a message is final
