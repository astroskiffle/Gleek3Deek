"""Render mode: the parts that do not need a GPU (arguments, names, safety)."""
import pytest
from render_cli import build_parser, parse_maps, parse_window, target_path, unique_stems


def test_parse_window():
    assert parse_window("1024x768") == (1024, 768)
    assert parse_window("800×600") == (800, 600)
    for bad in ("1024", "axb", "10x10", "9000x9000", ""):
        with pytest.raises(ValueError):
            parse_window(bad)


def test_parse_maps():
    assert parse_maps("lines,depth") == ["depth", "lines"]        # fixed order
    assert parse_maps("all") == ["depth", "normal", "canny", "lines", "parts"]
    assert parse_maps("") == []
    with pytest.raises(ValueError):
        parse_maps("depth,bogus")


def test_target_path_never_replaces_without_force(tmp_path):
    first = target_path(str(tmp_path), "car", "depth", False)
    assert first and first.endswith("car_depth.png")
    open(first, "w").close()
    assert target_path(str(tmp_path), "car", "depth", False) is None
    assert target_path(str(tmp_path), "car", "depth", True) == first


def test_unique_stems():
    assert unique_stems(["a/car.glb", "b/car.obj", "c/bike.glb"]) == ["car", "car_2", "bike"]


def test_parser_defaults_and_required_out():
    ap = build_parser()
    with pytest.raises(SystemExit):
        ap.parse_args(["model.glb"])                              # --out is required
    a = ap.parse_args(["model.glb", "--out", "x"])
    assert a.view == "front" and a.size == 0 and a.canny == "mid" and not a.force and not a.no_cutout
    a = ap.parse_args(["m.glb", "--out", "x", "--view", "iso", "--fov", "40", "--ortho", "--detail", "high"])
    assert (a.view, a.fov, a.ortho, a.detail) == ("iso", 40.0, True, "high")


def test_turntable_and_contact_sheet_options():
    import render_cli as rc
    ap = rc.build_parser()
    a = ap.parse_args(["m.glb", "--out", "x"])
    assert a.turntable is None and not a.contact_sheet and a.frames == 72 and a.fps == 24.0 and a.cols == 0 and a.cell == 384
    a = ap.parse_args(["m.glb", "--out", "x", "--turntable", "mp4", "--frames", "36", "--turn-size", "480", "--no-follow-light",
                       "--contact-sheet", "--cols", "5", "--cell", "256"])
    assert (a.turntable, a.frames, a.turn_size, a.no_follow_light, a.contact_sheet, a.cols, a.cell) == ("mp4", 36, 480, True, True, 5, 256)


def _look(*extra):
    import render_cli as rc
    from render_look import parse_look
    return parse_look(rc.build_parser().parse_args(["m.glb", "--out", "x", *extra]))


def test_look_defaults_change_nothing():
    assert _look() == {}


def test_look_options_are_checked_and_normalised(tmp_path):
    assert _look("--env", "golden hour")["env_preset"] == "Golden Hour"
    assert _look("--mode", "wire") == {"mode": "wire"}
    assert _look("--matcap", "frostedglass") == {"matcap": "Frosted Glass", "mode": "matcap"}
    assert _look("--background", "White")["bg_index"] == 3
    assert _look("--background", "#ff8000")["bg_color"] == pytest.approx((1.0, 128 / 255.0, 0.0))
    assert _look("--background", "transparent") == {"transparent": True}
    assert _look("--no-axes", "--grid", "--up", "z") == {"axes": False, "grid": True, "up": "Z"}
    assert _look("--exposure", "1.5") == {"exposure": 1.5}
    pano = tmp_path / "sky.hdr"
    pano.write_bytes(b"x")
    assert _look("--hdri", str(pano))["hdri"] == str(pano)
    preset = tmp_path / "mine.json"
    preset.write_text("{}")
    assert _look("--env", str(preset))["env_file"] == str(preset)
    r = _look("--raytrace", "--samples", "64", "--no-denoise")
    assert r == {"raytrace": True, "samples": 64, "denoise": False}
    assert _look("--raytrace")["samples"] == 0 and _look("--raytrace")["denoise"] is True


@pytest.mark.parametrize("bad", [("--env", "nonsense"), ("--matcap", "nonsense"), ("--background", "notacolour"),
                                 ("--exposure", "9"), ("--hdri", "missing.hdr"), ("--samples", "64"), ("--no-denoise",),
                                 ("--raytrace", "--samples", "0"), ("--mode", "wire", "--matcap", "Goosh"),
                                 ("--env", "Overcast", "--hdri", "x")])
def test_look_mistakes_are_refused(bad):
    with pytest.raises(ValueError):
        _look(*bad)


def test_camera_options_are_checked():
    assert _look("--azimuth", "30", "--elevation", "-10", "--zoom", "1.5", "--frame", "tight") == \
        {"azimuth": 30.0, "elevation": -10.0, "zoom": 1.5, "frame": "tight"}
    assert _look("--camera-position", "1,2,3", "--target", "0,0,0") == {"camera_position": (1.0, 2.0, 3.0), "target": (0.0, 0.0, 0.0)}
    for bad in (("--elevation", "95"), ("--zoom", "0"), ("--camera-position", "1,2"), ("--target", "0,0,0"),
                ("--camera-position", "1,2,3", "--azimuth", "10")):
        with pytest.raises(ValueError):
            _look(*bad)


def test_section_and_explode_options_are_checked():
    assert _look("--section", "y:0.4", "--section-flip") == {"section": (1, 0.4), "section_flip": True}
    assert _look("--section", "Z") == {"section": (2, 0.5)}
    assert _look("--explode", "0.6", "--explode-style", "x") == {"explode": 0.6, "explode_style": "x"}
    for bad in (("--section", "w:0.5"), ("--section", "x:2"), ("--section", "x:abc"), ("--section-flip",), ("--explode", "1.5"),
                ("--explode-style", "x")):
        with pytest.raises(ValueError):
            _look(*bad)


def test_render_mode_has_verbose_and_answers_version(capsys):
    import render_cli as rc
    assert rc.build_parser().parse_args(["m.glb", "--out", "x", "--verbose"]).verbose
    assert rc.run(["--version"]) == 0
    assert "Gleek3Deek" in capsys.readouterr().out


def test_main_py_answers_version_without_opening_the_app():
    import subprocess, sys, os
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run([sys.executable, os.path.join(here, "main.py"), "render", "--version"], capture_output=True, text=True,
                       timeout=60, cwd=here)
    assert r.returncode == 0 and r.stdout.startswith("Gleek3Deek ")
