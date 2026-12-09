import io
import json
import os
import types
from contextlib import redirect_stderr, redirect_stdout

import pytest

import analysis
import cli
import formats
import fakes


@pytest.fixture(autouse=True)
def fake_vtk_arrays(monkeypatch):
    fakes.patch_numpy_support(monkeypatch)


def go(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.run(argv)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def folder(tmp_path, monkeypatch):
    for n in ("a.glb", "b.stl", "skip.bvh", "notes.txt"):
        (tmp_path / n).write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.obj").write_text("x")
    try:
        os.symlink(tmp_path / "a.glb", tmp_path / "link.glb")
    except (OSError, NotImplementedError):
        pass

    def fake_load(p):
        if os.path.basename(p) == "b.stl":
            raise formats.LoadError("broken file")
        return fakes.actors("hole" if os.path.basename(p) == "c.obj" else "good")

    monkeypatch.setattr(cli, "load_scene", fake_load)
    return tmp_path


def test_audit_model_sections_and_text():
    res = analysis.audit_model(fakes.actors(), "/x/cube.glb", {"textures", "mesh", "uv", "measure"}, ("m", "cm"))
    json.dumps(res)                                           # plain data only
    assert res["mesh"]["watertight"] and res["textures"]["unique_images"] == 1
    assert abs(res["measure"]["volume"] - 6e6) < 1 and res["measure"]["unit"] == "cm"
    text = cli.format_text(res, set())
    assert "watertight" in text and "Base colour" in text and "Measure" in text


def test_checks():
    good = analysis.audit_model(fakes.actors(), "/x/g.glb", {"mesh", "uv", "textures"}, ("m", "m"))
    bad = analysis.audit_model(fakes.actors("hole"), "/x/h.glb", {"mesh", "uv"}, ("m", "m"))
    assert cli.run_checks(good, {"holes", "flipped", "duplicates", "open"}, {}) == []
    reasons = cli.run_checks(bad, {"holes", "open"}, {})
    assert any(r.startswith("holes") for r in reasons) and any(r.startswith("open") for r in reasons)
    assert cli.run_checks(good, set(), {"triangles": 5})


def test_single_file_json(folder):
    code, out, err = go([str(folder / "a.glb"), "--all", "--json", "--units", "m:cm"])
    assert code == 0, err
    assert json.loads(out)["files"][0]["measure"]["unit"] == "cm"


def test_folder_run_reports_errors_and_skips(folder):
    code, out, _ = go([str(folder), "--no-isolate", "--mesh"])
    assert code == 3 and "ERROR: broken file" in out and "skipped skip.bvh" in out
    assert "c.obj" not in out                                   # sub-folders need --recursive


def test_fail_on_gives_exit_code_1(folder):
    code, out, _ = go([str(folder), "-r", "--no-isolate", "--mesh", "--fail-on", "holes"])
    assert code == 1 and "FAILED: holes" in out


@pytest.mark.parametrize("argv,fragment", [
    (["/does/not/exist"], "does not exist"),
    (["{d}", "--fail-on", "bogus"], "unknown --fail-on"),
    (["{d}", "--units", "parsec"], "units must be"),
])
def test_usage_errors(folder, argv, fragment):
    code, _out, err = go([a.replace("{d}", str(folder)) for a in argv])
    assert code == 2 and fragment in err


def test_report_safety(folder, tmp_path_factory):
    model = str(folder / "a.glb")
    rep = str(tmp_path_factory.mktemp("rep") / "r.txt")
    assert go([model, "--report", rep, "-q"])[0] == 0 and os.path.exists(rep)
    code, _o, err = go([model, "--report", rep])
    assert code == 2 and "already exists" in err
    assert go([model, "--report", rep, "--force", "-q"])[0] == 0
    code, _o, err = go([str(folder), "--report", str(folder / "audit.txt"), "--no-isolate"])
    assert code == 2 and "inside the folder" in err and not (folder / "audit.txt").exists()


def test_nothing_is_modified(folder):
    before = sorted(os.listdir(folder))
    go([str(folder), "-r", "--all", "--no-isolate"])
    assert sorted(os.listdir(folder)) == before


def test_isolated_mode_survives_a_failing_child(folder):
    code, out, _ = go([str(folder), "--mesh", "--timeout", "60"])
    assert code == 3 and "ERROR" in out                         # every child fails to load these fake files


def test_version_and_list_formats_answer_at_once(folder):
    from app_info import ABOUT
    code, out, _ = go(["--version"])
    assert code == 0 and out.strip() == f"Gleek3Deek {ABOUT['version']}"
    code, out, _ = go(["--list-formats"])
    assert code == 0 and ".glb" in out and ".step" in out and ".usdz" in out and ".blend" in out


def test_verbose_goes_to_the_error_stream_and_leaves_the_result_alone(folder):
    code, out, err = go([str(folder / "a.glb"), "--json", "--verbose"])
    assert code == 0
    assert json.loads(out)["files"][0]["file"].endswith("a.glb")          # stdout is still plain JSON
    assert "[verbose] Gleek3Deek" in err and "a.glb: ok" in err and "graphics log" in err
    code, out2, err2 = go([str(folder / "a.glb"), "--json"])
    assert "[verbose]" not in err2 and json.loads(out2) == json.loads(out)


def test_build_recipe_makes_a_console_exe_beside_the_windowed_one():
    import os
    spec = open(os.path.join(os.path.dirname(__file__), "..", "gleek3deek.spec"), encoding="utf-8").read()
    compile(spec.replace("\r", ""), "gleek3deek.spec", "exec")                  # still valid Python
    assert 'name="Gleek3Deekc"' in spec and "console=True" in spec and 'name="Gleek3Deek",' in spec
    assert "GLEEK_NO_CONSOLE_EXE" in spec
    bat = open(os.path.join(os.path.dirname(__file__), "..", "build_exe.bat"), "rb").read()
    assert b"Gleek3Deekc.exe" in bat and bat.count(b"\n") == bat.count(b"\r\n")  # Windows line endings throughout


def test_animation_flags_parse_and_check():
    import render_cli
    a = render_cli.build_parser().parse_args(["model.glb", "--out", "o", "--animate", "gif", "--explode-from", "0", "--explode-to", "0.8",
                                              "--turn", "90", "--hold", "4", "--pingpong", "--ease", "linear", "--explode-style", "z"])
    assert a.animate == "gif" and a.explode_to == 0.8 and a.turn == 90 and a.hold == 4 and a.pingpong and a.explode_style == "z"


def test_animation_stagger_flags_parse():
    import render_cli
    a = render_cli.build_parser().parse_args(["model.glb", "--out", "o", "--animate", "mp4", "--stagger", "40", "--stagger-order", "inner", "--moving-ground"])
    assert a.stagger == 40 and a.stagger_order == "inner" and a.moving_ground


def test_animation_webp_and_duration_flags_parse():
    import render_cli
    a = render_cli.build_parser().parse_args(["model.glb", "--out", "o", "--animate", "webp", "--duration", "4", "--fps", "30"])
    assert a.animate == "webp" and a.duration == 4 and a.fps == 30


def test_animation_aspect_flag_parses():
    import render_cli
    a = render_cli.build_parser().parse_args(["model.glb", "--out", "o", "--animate", "webp", "--aspect", "9:16"])
    assert a.aspect == "9:16"
    assert render_cli.build_parser().parse_args(["model.glb", "--out", "o", "--animate", "gif"]).aspect is None
