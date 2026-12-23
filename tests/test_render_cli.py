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


def test_dry_run_lists_files_and_renders_nothing(tmp_path, capsys):
    import render_cli
    model = tmp_path / "car.obj"
    model.write_text("v 0 0 0\n")
    out = tmp_path / "out"
    out.mkdir()
    (out / "car_depth.png").write_bytes(b"x")
    code = render_cli.run([str(model), "--out", str(out), "--maps", "depth,parts", "--screenshot",
                           "--turntable", "gif", "--contact-sheet", "--dry-run"])
    text = capsys.readouterr().out
    assert code == 0
    assert "keep" in text and "car_depth.png" in text and "(exists)" in text
    for name in ("car_parts.png", "car_parts.json", "car_screenshot.png", "car_turntable.gif", "contact_sheet.png"):
        assert name in text
    assert "nothing was rendered" in text
    assert sorted(p.name for p in out.iterdir()) == ["car_depth.png"]      # nothing written
    # --force turns a kept file into a write
    render_cli.run([str(model), "--out", str(out), "--maps", "depth", "--dry-run", "--force"])
    assert "write" in capsys.readouterr().out


def test_dry_run_does_not_create_out_folder(tmp_path, capsys):
    import render_cli
    model = tmp_path / "a.obj"
    model.write_text("v 0 0 0\n")
    out = tmp_path / "new"
    assert render_cli.run([str(model), "--out", str(out), "--dry-run", "--view", "top", "--ortho"]) == 0
    text = capsys.readouterr().out
    assert not out.exists() and "top, orthographic" in text and "a_depth.png" in text


def test_changed_models_and_snapshot(tmp_path):
    import render_cli
    a = tmp_path / "a.obj"
    a.write_text("1")
    s1 = render_cli.snapshot([str(a), str(tmp_path / "missing.obj")])
    assert list(s1) == [str(a)]
    assert render_cli.changed_models(s1, s1) == []
    a.write_text("22")
    s2 = render_cli.snapshot([str(a)])
    assert render_cli.changed_models(s1, s2) == [str(a)]
    assert render_cli.changed_models({}, s2) == [str(a)]


def test_watch_loop_renders_changed_files_once():
    import render_cli
    state = {"v": {"a": (1, 1), "b": (1, 1)}}
    ticks = []
    rendered = []

    def models():
        return list(state["v"])

    def snap_patch(paths):
        return {p: state["v"][p] for p in paths if p in state["v"]}

    orig = render_cli.snapshot
    render_cli.snapshot = snap_patch
    try:
        def sleep(t):
            ticks.append(t)
            if len(ticks) == 3:                      # a changes after the third wait
                state["v"]["a"] = (2, 5)

        def stop():
            return len(ticks) >= 8
        render_cli.watch_loop(models, rendered.append, sleep, 1.0, stop, say=lambda t: None, settle=0.1)
    finally:
        render_cli.snapshot = orig
    assert rendered == ["a"]


def test_watch_loop_waits_for_a_file_that_is_still_changing():
    import render_cli
    state = {"v": {"a": (1, 1)}, "n": 0}
    rendered, ticks = [], []

    def snap(paths):
        return {p: state["v"][p] for p in paths}

    def sleep(t):
        ticks.append(t)
        if t == 0.1 and state["n"] == 0:             # change while settling: file still being written
            state["n"] = 1
            state["v"]["a"] = (3, 9)
        elif len(ticks) == 1:
            state["v"]["a"] = (2, 2)

    orig = render_cli.snapshot
    render_cli.snapshot = snap
    try:
        render_cli.watch_loop(lambda: ["a"], rendered.append, sleep, 1.0, lambda: len(ticks) >= 6, say=lambda t: None, settle=0.1)
    finally:
        render_cli.snapshot = orig
    assert rendered == ["a"]                          # rendered once, after it settled


def test_strip_watch():
    import render_cli
    assert render_cli._strip_watch(["m.obj", "--watch", "--watch-interval", "2", "--out", "o"]) == ["m.obj", "--out", "o"]
    assert render_cli._strip_watch(["m.obj", "--watch-interval=3", "--watch"]) == ["m.obj"]


def test_pt_state_line_reports_denoiser_status():
    import render_cli

    class T:
        denoise_ok, denoise_error, guided_ok, guided_error = True, "", False, "no guides"
    assert "denoiser ok" in render_cli.pt_state_line(T()) and "guided denoise failed" in render_cli.pt_state_line(T())
    T.guided_ok = True
    assert render_cli.pt_state_line(T()).endswith("guided denoise: no error")
    T.denoise_ok, T.denoise_error = False, "no OptiX"
    assert "unavailable: no OptiX" in render_cli.pt_state_line(T())
    assert "not running" in render_cli.pt_state_line(None)


def test_white_backdrop_means_no_sky_no_floor_and_a_white_background():
    look = _look("--white-backdrop")
    assert look["skybox"] is False and look["floor"] is False
    assert look["bg_index"] == _look("--background", "white")["bg_index"]


def test_white_backdrop_does_not_override_what_was_asked_for():
    look = _look("--white-backdrop", "--floor", "--background", "#102030")
    assert look["floor"] is True and look["skybox"] is False
    assert look["bg_color"] == _look("--background", "#102030")["bg_color"] and "bg_index" not in look
    assert _look("--white-backdrop", "--skybox")["skybox"] is True
    assert _look("--white-backdrop", "--background", "transparent")["transparent"] is True


def test_ground_material_options_are_checked_and_turn_the_floor_on():
    look = _look("--ground-material", "Glossy-White", "--ground-roughness", "0.2", "--ground-colour", "#102030")
    assert look["ground"]["material"] == "glossy_white" and look["ground"]["rough"] == 0.2
    assert look["ground"]["color"] == pytest.approx([0x10 / 255, 0x20 / 255, 0x30 / 255]) and look["floor"] is True
    assert _look("--ground-material", "mirror", "--no-floor")["floor"] is False                 # an explicit --no-floor wins
    assert "ground" not in _look("--floor")
    mirror_on_white = _look("--white-backdrop", "--ground-material", "mirror")
    assert mirror_on_white["floor"] is True and mirror_on_white["skybox"] is False              # a mirror floor on the white backdrop
    for bad in (("--ground-material", "wood"), ("--ground-reflectivity", "2"), ("--ground-roughness", "-0.1"),
                ("--ground-colour", "red")):
        with pytest.raises(ValueError):
            _look(*bad)


def test_focus_and_saved_cameras_are_checked(tmp_path):
    import json
    import render_look as rl
    assert _look("--focus", "sign,3")["focus"] == "sign,3"
    with pytest.raises(ValueError):
        _look("--focus", "")
    with pytest.raises(ValueError):
        _look("--focus", "sign", "--camera-position", "1,2,3")
    cam = rl.camera_dict({"position": (1, 2, 3), "target": (0, 0, 0), "view_up": (0, 1, 0), "fov_y": 30, "parallel": False,
                          "parallel_scale": 1}, (1200, 800), "Y", "D:/m/scene.glb", (1200, 800))
    assert cam["blender"]["location"] == [1.0, -3.0, 2.0] and cam["blender"]["up"] == [0.0, -0.0, 1.0]   # Y-up glTF -> Z-up Blender
    assert "blender" not in rl.camera_dict({**{"position": (1, 2, 3), "target": (0, 0, 0), "view_up": (0, 1, 0), "fov_y": 30,
                                               "parallel": False, "parallel_scale": 1}}, (64, 64), "Y", "D:/m/part.step")
    f = tmp_path / "c.json"
    f.write_text(json.dumps(cam))
    look = _look("--camera", str(f))
    assert look["camera_file"]["position"] == [1.0, 2.0, 3.0] and look["camera_file"]["window"] == (1200, 800)
    with pytest.raises(ValueError):
        _look("--camera", str(f), "--azimuth", "30")                # a saved camera replaces the other camera settings
    bad = tmp_path / "bad.json"
    bad.write_text('{"kind": "something else"}')
    with pytest.raises(ValueError):
        _look("--camera", str(bad))
    with pytest.raises(ValueError):
        _look("--save-camera", str(f))                              # exists: only with --force
    assert _look("--save-camera", str(f), "--force")["save_camera"] == str(f)


@pytest.mark.parametrize("extra", [["--views", "front,front", "--screenshot"], ["--views", "sideways", "--screenshot"], ["--views", "", "--screenshot"],
                                   ["--views", "front,back"], ["--views", "front", "--screenshot", "--maps", "depth"],
                                   ["--views", "front", "--screenshot", "--view", "top"], ["--views", "front", "--screenshot", "--view=top"],
                                   ["--views", "front", "--screenshot", "--turntable", "gif"], ["--views", "front", "--screenshot", "--camera", "c.json"],
                                   ["--views", "front", "--screenshot", "--save-camera", "c.json"]])
def test_views_refuses_what_it_cannot_do(tmp_path, capsys, extra):
    import render_cli
    m = tmp_path / "a.obj"
    m.write_text("v 0 0 0\n")
    assert render_cli.run([str(m), "--out", str(tmp_path / "o"), *extra]) == 2
    assert "--views" in capsys.readouterr().err and not (tmp_path / "o").exists()


def test_views_dry_run_lists_a_folder_per_view(tmp_path, capsys):
    import os
    import render_cli
    m = tmp_path / "a.obj"
    m.write_text("v 0 0 0\n")
    assert render_cli.run([str(m), "--out", str(tmp_path / "o"), "--screenshot", "--views", "top, iso", "--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "view: top, iso" in text and os.path.join("o", "top", "a_screenshot.png") in text and os.path.join("o", "iso", "a_screenshot.png") in text


@pytest.mark.parametrize("extra", [[], ["--ortho"], ["--fov", "50", "--frame", "tight"], ["--floor", "--azimuth", "20", "--elevation", "10", "--zoom", "1.3"]])
def test_every_view_has_the_camera_of_a_run_of_its_own(tmp_path, monkeypatch, extra):
    """The model is loaded once for all views, and no view may inherit anything from the one before it."""
    import viewer
    if viewer._QtBase is object:
        pytest.skip("needs the real Qt")
    import formats
    import render_cli
    import render_look
    m = tmp_path / "a.obj"
    m.write_text("v 0 0 0\nv 3 0 0\nv 0 1 0\nv 0 0 2\nf 1 2 3\nf 1 3 4\nf 1 2 4\nf 2 3 4\n")
    cams, loads, load, shot = [], [], formats.load_scene, render_look.shot

    def look_at(v, *a):
        c = v.renderer.GetActiveCamera()
        cams.append((c.GetPosition(), c.GetFocalPoint(), c.GetViewUp(), c.GetViewAngle(), c.GetParallelProjection(), c.GetParallelScale()))
        return shot(v, *a)
    monkeypatch.setattr(render_look, "shot", look_at)
    monkeypatch.setattr(formats, "load_scene", lambda *a, **k: (loads.append(1), load(*a, **k))[1])
    names = ["front", "back", "top", "iso"]
    base = [str(m), "--screenshot", "--window", "320x240", "--quiet", *extra]
    assert render_cli.run(base + ["--out", str(tmp_path / "all"), "--views", ",".join(names)]) == 0
    together, cams[:] = list(cams), []
    assert len(loads) == 1 and len(together) == 4
    for n in names:
        assert render_cli.run(base + ["--out", str(tmp_path / n), "--view", n]) == 0
        assert (tmp_path / "all" / n / "a_screenshot.png").read_bytes() == (tmp_path / n / "a_screenshot.png").read_bytes()
    assert cams == together
    assert not list((tmp_path / "all").rglob("*.part"))


def test_views_keep_and_reuse_a_camera_each_and_write_the_audit(tmp_path, monkeypatch):
    """What gleek_compare_models does: the second model from the cameras of the first, all views in one run, with the model's numbers."""
    import json
    import viewer
    if viewer._QtBase is object:
        pytest.skip("needs the real Qt")
    import cli
    import render_cli
    import render_look
    one, two = tmp_path / "one.obj", tmp_path / "two.obj"
    one.write_text("v 0 0 0\nv 3 0 0\nv 0 1 0\nv 0 0 2\nf 1 2 3\nf 1 3 4\nf 1 2 4\nf 2 3 4\n")
    two.write_text("v 0 0 0\nv 5 0 0\nv 0 1 0\nv 0 0 2\nf 1 2 3\nf 1 3 4\n")
    cams, shot = [], render_look.shot

    def look_at(v, *a):
        c = v.renderer.GetActiveCamera()
        cams.append((c.GetPosition(), c.GetFocalPoint(), c.GetViewAngle()))
        return shot(v, *a)
    monkeypatch.setattr(render_look, "shot", look_at)
    base = ["--screenshot", "--quiet", "--window", "320x240"]
    many = ["--views", "front,iso"]
    keep = str(tmp_path / "cam_{view}.json")
    audit = tmp_path / "audit.json"
    assert render_cli.run([str(one), *base, *many, "--out", str(tmp_path / "a"), "--save-camera", keep, "--audit", str(audit)]) == 0
    assert render_cli.run([str(two), *base, *many, "--out", str(tmp_path / "b"), "--camera", keep]) == 0
    assert cams[2:] == cams[:2] and cams[0] != cams[1]
    want = cli.audit_file(str(one), {"info", "textures"}, ("m", "m"))
    got = json.loads(audit.read_text(encoding="utf-8"))
    assert got["info"]["tris"] == 4 and {k: json.loads(json.dumps(want[k])) for k in got} == got
    for n in ("front", "iso"):
        alone = str(tmp_path / f"alone_{n}.json")
        assert render_cli.run([str(one), *base, "--out", str(tmp_path / n), "--view", n, "--save-camera", alone]) == 0
        assert json.load(open(alone)) == json.load(open(tmp_path / f"cam_{n}.json"))
        assert render_cli.run([str(two), *base, "--out", str(tmp_path / (n + "2")), "--camera", alone]) == 0
        for all_, single in (("a/" + n + "/one", n + "/one"), ("b/" + n + "/two", n + "2/two")):
            assert (tmp_path / (all_ + "_screenshot.png")).read_bytes() == (tmp_path / (single + "_screenshot.png")).read_bytes()
    assert render_cli.run([str(one), *base, "--out", str(tmp_path / "c"), "--audit", str(audit)]) == 2      # never replaced without --force
