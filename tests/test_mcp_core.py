"""The MCP server's rules (mcp_core): which files may be read, how tool parameters become flags, the limits and the result summary."""
import os
import sys
import threading

import pytest

import mcp_core as core
from mcp_core import ToolError


@pytest.fixture
def cfg(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "a.glb").write_bytes(b"x")
    (models / "b.STL").write_bytes(b"x")
    (models / "notes.txt").write_text("x")
    sub = models / "sub"
    sub.mkdir()
    (sub / "c.obj").write_bytes(b"x")
    return core.Config(roots=[str(models)], out=str(tmp_path / "out"))


def model(cfg, name="a.glb"):
    return core.check_readable(cfg, str(cfg.roots[0] / name))


def test_reads_only_inside_the_allowed_folders(cfg, tmp_path):
    assert model(cfg).name == "a.glb"
    outside = tmp_path / "secret.glb"
    outside.write_bytes(b"x")
    for bad in (str(outside), str(cfg.roots[0] / ".." / "secret.glb"), "relative/a.glb", "", "a\0b"):
        with pytest.raises(ToolError):
            core.check_readable(cfg, bad)
    with pytest.raises(ToolError):
        core.check_readable(cfg, str(cfg.roots[0] / "missing.glb"))
    with pytest.raises(ToolError):
        core.check_readable(core.Config(roots=[]), str(cfg.roots[0] / "a.glb"))      # nothing allowed: refuse everything


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need extra rights on Windows")
def test_symbolic_links_are_not_followed(cfg, tmp_path):
    secret = tmp_path / "secret.glb"
    secret.write_bytes(b"x")
    link = cfg.roots[0] / "link.glb"
    os.symlink(secret, link)
    with pytest.raises(ToolError):
        core.check_readable(cfg, str(link))                                      # points outside
    inner = cfg.roots[0] / "inner_link.glb"
    os.symlink(cfg.roots[0] / "a.glb", inner)
    with pytest.raises(ToolError):
        core.check_readable(cfg, str(inner))                                     # even inside: links are refused
    names = [os.path.basename(m["path"]) for m in core.list_models(cfg, str(cfg.roots[0]))["models"]]
    assert not any("link" in n for n in names)


def test_listing(cfg):
    r = core.list_models(cfg, str(cfg.roots[0]))
    assert [os.path.basename(m["path"]) for m in r["models"]] == ["a.glb", "b.STL"]   # no .txt, no sub-folder files
    assert core.list_models(cfg, str(cfg.roots[0]), recursive=True)["count"] == 3
    assert core.list_models(cfg, str(cfg.roots[0]), recursive=True, limit=1)["truncated"] is True
    with pytest.raises(ToolError):
        core.list_models(cfg, str(cfg.roots[0] / "a.glb"))                        # a file, not a folder


def test_each_call_gets_its_own_new_output_folder(cfg):
    a = core.new_out_dir(cfg, "a", now=1000)
    b = core.new_out_dir(cfg, "a", now=1000)
    assert a != b and a.parent == cfg.out and b.parent == cfg.out and not os.listdir(a)
    assert "/" not in core.new_out_dir(cfg, "../../evil name", now=1000).name        # a stem can't climb out
    with pytest.raises(ToolError):
        core.new_out_dir(core.Config(roots=[]), "a")


def test_render_flags(cfg):
    m, out = model(cfg), cfg.out
    a = core.render_args(cfg, m, out, {"kind": "screenshot", "view": "iso", "env": "Photo Studio", "skybox": False, "background": "white",
                                       "floor": False, "raytrace": True, "samples": 64, "default_material": "enamel",
                                       "default_material_colour": "#1E5AA8", "size": 800, "width": 640, "height": 480})
    assert a[:4] == [str(m), "--out", str(out), "--screenshot"]
    for pair in (["--view", "iso"], ["--env", "Photo Studio"], ["--background", "white"], ["--samples", "64"],
                 ["--default-material", "enamel"], ["--default-material-colour", "#1E5AA8"], ["--size", "800"], ["--window", "640x480"]):
        assert a[a.index(pair[0]):a.index(pair[0]) + 2] == pair
    assert "--no-skybox" in a and "--no-floor" in a and "--raytrace" in a
    maps = core.render_args(cfg, m, out, {"kind": "maps", "maps": ["depth", "lines"]})
    assert maps[maps.index("--maps") + 1] == "depth,lines"
    assert core.render_args(cfg, m, out, {"kind": "sheet", "sheet": "hybrid4"})[-2:] == ["--sheet", "hybrid4"]
    assert "--view" not in core.render_args(cfg, m, out, {})                          # unset: the app's defaults apply


@pytest.mark.parametrize("bad", [
    {"view": "sideways"}, {"fov": 5}, {"fov": "wide"}, {"env": "/etc/passwd"}, {"background": "red; rm -rf /"},
    {"default_material_colour": "blue"}, {"samples": 8}, {"raytrace": True, "samples": 100000}, {"size": 100000},
    {"kind": "movie"}, {"kind": "maps", "maps": ["depth", "../x"]}, {"exposure": 9}, {"section_axis": "w"}, {"hdri": "/etc/passwd"},
    {"width": 99999}])
def test_bad_parameters_are_refused(cfg, bad):
    with pytest.raises(ToolError):
        core.render_args(cfg, model(cfg), cfg.out, bad)


def test_no_value_can_become_a_flag(cfg):
    """Every free-text value is checked against a list or a pattern, so none can smuggle in an extra option."""
    for key, val in (("env", "--out"), ("background", "--force"), ("default_material", "--out")):
        with pytest.raises(ToolError):
            core.render_args(cfg, model(cfg), cfg.out, {key: val})


def test_hdri_must_be_inside_the_allowed_folders(cfg, tmp_path):
    ok = cfg.roots[0] / "sky.hdr"
    ok.write_bytes(b"x")
    a = core.render_args(cfg, model(cfg), cfg.out, {"hdri": str(ok)})
    assert a[a.index("--hdri") + 1] == str(ok.resolve())
    far = tmp_path / "sky.hdr"
    far.write_bytes(b"x")
    with pytest.raises(ToolError):
        core.render_args(cfg, model(cfg), cfg.out, {"hdri": str(far)})


def test_animation_flags_and_limits(cfg):
    m = model(cfg)
    a = core.animate_args(cfg, m, cfg.out, {"format": "webp", "duration": 3, "fps": 24, "explode_from": 0, "explode_to": 1, "stagger": 25,
                                            "aspect": "9:16", "zoom_out": True, "pingpong": True, "explode": 0.5})
    assert ["--animate", "webp"] == a[a.index("--animate"):a.index("--animate") + 2]
    assert "--duration" in a and "--frames" not in a and "--zoom-out" in a and "--pingpong" in a
    assert "--explode" not in a                                                    # one amount is for stills
    assert core.animate_args(cfg, m, cfg.out, {"frames": 60})[-2:] == ["--frames", "60"] or "--frames" in core.animate_args(cfg, m, cfg.out, {"frames": 60})
    for bad in ({"format": "avi"}, {"frames": 100000}, {"duration": 600}, {"fps": 500}, {"stagger": 200}, {"aspect": "2:1"}, {"turn": 720}):
        with pytest.raises(ToolError):
            core.animate_args(cfg, m, cfg.out, bad)


def test_info_flags(cfg):
    a = core.info_args(model(cfg), ("mesh", "uv"))
    assert a[1:] == ["--json", "--mesh", "--uv"]
    with pytest.raises(ToolError):
        core.info_args(model(cfg), ("lod",))                                        # the slow one is not offered


def test_command_lines(cfg):
    c = core.command(cfg, "render", ["x"])
    assert c[0] == sys.executable and c[-2:] == ["render", "x"] and c[1].endswith("main.py")
    assert core.command(cfg, "info", ["m", "--json"])[-1] == "--info"
    with pytest.raises(ToolError):
        core.command(cfg, "shell", [])


def test_run_captures_output_and_times_out(cfg):
    r = core.run(cfg, [sys.executable, "-c", "print('hi')"], 20)
    assert r.code == 0 and r.stdout.strip() == "hi"
    r = core.run(cfg, [sys.executable, "-c", "import time; time.sleep(30)"], 1)
    assert r.timed_out and r.code is None


def test_only_one_run_at_a_time(cfg):
    started, release, errors = threading.Event(), threading.Event(), []

    def slow():
        core._run_lock.acquire()
        started.set()
        release.wait(5)
        core._run_lock.release()
    t = threading.Thread(target=slow)
    t.start()
    started.wait(5)
    try:
        with pytest.raises(ToolError, match="already running"):
            core.run(cfg, [sys.executable, "-c", "pass"], 5)
    finally:
        release.set()
        t.join()
    assert core.run(cfg, [sys.executable, "-c", "pass"], 5).code == 0                # free again


def test_summaries(tmp_path):
    d = tmp_path / "o"
    d.mkdir()
    (d / "m_screenshot.png").write_bytes(b"x")
    ok = core.summarise(core.Result(0, "wrote m_screenshot.png", "", 2.0), d)
    assert ok["ok"] and ok["files"] == [str(d / "m_screenshot.png")]
    assert not core.summarise(core.Result(0, "", "", 1.0), tmp_path / "empty")["ok"]
    assert "refused" in core.summarise(core.Result(2, "", "error: bad", 1.0), d)["message"]
    assert "could not be rendered" in core.summarise(core.Result(3, "", "", 1.0), d)["message"]
    assert "desktop session" in core.summarise(core.Result(1, "", "boom", 1.0), d)["message"]
    assert "timed out" in core.summarise(core.Result(None, "", "", 5.0, True), d)["message"]


def test_preview_is_scaled_and_survives_junk(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    p = tmp_path / "big.png"
    PIL.new("RGB", (3000, 1500), (10, 20, 30)).save(p)
    from PIL import Image
    import io
    png = core.preview_png(str(p), 1024)
    assert Image.open(io.BytesIO(png)).size == (1024, 512)
    junk = tmp_path / "junk.png"
    junk.write_bytes(b"not a picture")
    assert core.preview_png(str(junk)) is None
    assert core.preview_png(str(tmp_path / "missing.png")) is None


def test_preview_frames_gives_first_middle_and_last_of_an_animation(tmp_path):
    PIL = pytest.importorskip("PIL.Image")
    frames = [PIL.new("RGB", (64, 32), (i * 10, 0, 0)) for i in range(9)]
    gif = tmp_path / "a.gif"
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=50, loop=0)
    got = core.preview_frames(str(gif))
    assert [n for n, _ in got] == [1, 5, 9]
    still = tmp_path / "s.png"
    frames[0].save(still)
    assert [n for n, _ in core.preview_frames(str(still))] == [1]
    assert core.preview_frames(str(tmp_path / "missing.gif")) == []


def test_inspect_accepts_the_parts_section(tmp_path):
    m = tmp_path / "a.glb"
    assert core.info_args(m, ("parts",)) == [str(m), "--json", "--parts"]
    with pytest.raises(core.ToolError):
        core.info_args(m, ("nonsense",))


def _audit_with_parts(n=5):
    rows = [{"part": i + 1, "name": f"P{i + 1}", "path": ["Grp", f"P{i + 1}"] if i % 2 else [f"P{i + 1}"], "faces": (i + 1) * 100,
             "vertices": 10, "size": [1.0 + i, 2.0, 0.5], "centre": [0, 0, 0], "colour": "#c2bdc9", "opacity": 1.0,
             "maps": ["colour"] if i == 0 else [], "shown": i != 2} for i in range(n)]
    return {"files": [{"file": "x.glb", "info": {"parts": n},
                       "part_list": {"count": n, "listed": n, "parts": rows},
                       "textures": {"entries": [{"role": "Base colour", "width": 2048, "height": 2048, "channels": 3, "bits": 8,
                                                 "colour_space_inferred": "sRGB", "used_by_parts": 1, "repeat_of_earlier_entry": False,
                                                 "very_large": False, "non_power_of_two": False, "vram_bytes": 1}],
                                    "unique_images": 1}}]}


def test_compact_audit_puts_each_part_and_texture_on_one_line():
    out = core.compact_audit(_audit_with_parts())
    f = out["files"][0]
    pl = f["part_list"]
    assert pl["count"] == 5 and pl["listed"] == 5 and "more" not in pl
    assert pl["parts"][0] == "1. P1 | 1 x 2 x 0.5 at 0 x 0 x 0 | 100 faces | #c2bdc9 maps: colour"
    assert "[Grp]" in pl["parts"][1] and pl["parts"][2].endswith("| hidden")
    assert f["textures"]["entries"] == ["Base colour: 2048x2048, 3 ch, 8-bit, sRGB, used by 1 part(s)"]
    assert f["info"] == {"parts": 5}                                    # everything else is untouched
    assert isinstance(_audit_with_parts()["files"][0]["part_list"]["parts"][0], dict)   # and the input is not changed


def test_compact_audit_limits_and_sorts_the_parts():
    out = core.compact_audit(_audit_with_parts(5), parts_limit=2, parts_sort="faces")
    pl = out["files"][0]["part_list"]
    assert pl["listed"] == 2 and pl["sorted_by"] == "faces" and pl["parts"][0].startswith("5. ") and pl["parts"][1].startswith("4. ")
    assert "more" in pl
    sz = core.compact_audit(_audit_with_parts(5), parts_sort="size")["files"][0]["part_list"]["parts"]
    assert sz[0].startswith("5. ")


def test_compact_audit_refuses_bad_limits():
    for lim, srt in ((0, "order"), (501, "order"), (True, "order"), (10, "alphabet")):
        with pytest.raises(core.ToolError):
            core.compact_audit(_audit_with_parts(), lim, srt)


def test_show_and_hide_parts_become_flags_and_are_checked(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    m = tmp_path / "a.glb"
    a = core.render_args(cfg, m, tmp_path, {"show_parts": [15, "Bezel Frame"], "hide_parts": "3-4"})
    assert a[a.index("--show-parts") + 1] == '15,"Bezel Frame"' and a[a.index("--hide-parts") + 1] == "3-4"
    b = core.animate_args(cfg, m, tmp_path, {"show_parts": "1,2"})
    assert b[b.index("--show-parts") + 1] == "1,2" and "--hide-parts" not in b
    assert "--show-parts" not in core.render_args(cfg, m, tmp_path, {})
    for bad in ("", "0", "5-2", [True], ['a"b'], 3.5):
        with pytest.raises(core.ToolError):
            core.render_args(cfg, m, tmp_path, {"show_parts": bad})


def test_the_more_note_only_suggests_sorting_when_unsorted():
    d = _audit_with_parts(5)
    assert "sort" in core.compact_audit(d, parts_limit=2)["files"][0]["part_list"]["more"]
    assert "sort" not in core.compact_audit(d, parts_limit=2, parts_sort="faces")["files"][0]["part_list"]["more"]


NOISE = ("2026-12-09 20:17:28.253 (   1.700s) [386EEE447E2F9B06]    vtkGLTFImporter.cxx:293   WARN| vtkGLTFImporter (000001FBD0545690): "
         "Using multiple texture coordinates for the same model is not supported.\n")


def test_a_failure_message_leads_with_the_reason_not_the_loader_noise(tmp_path):
    err = NOISE * 3 + "  failed: no part or folder is named 'Strap'. Names in this model: A, B\n"
    s = core.summarise(core.Result(3, "", err, 2.0, False), tmp_path)
    assert s["message"] == "the model could not be rendered: no part or folder is named 'Strap'. Names in this model: A, B"
    s = core.summarise(core.Result(2, "", "error: --show-parts: the parts list is empty\n", 0.1, False), tmp_path)
    assert s["message"].endswith("--show-parts: the parts list is empty") and "error:" not in s["message"]
    assert core.reason(NOISE + "  failed: a\n  failed: a\n  failed: b\n") == "a; b"              # repeats are collapsed
    assert core.reason("just some output\nwith no failure line") == "just some output\nwith no failure line"
    assert len(core.reason("failed: " + "x" * 2000)) <= 604


def test_explode_visible_only_becomes_a_flag(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    m = tmp_path / "a.glb"
    assert "--explode-visible-only" in core.render_args(cfg, m, tmp_path, {"explode_visible_only": True})
    assert "--explode-visible-only" in core.animate_args(cfg, m, tmp_path, {"explode_visible_only": True, "show_parts": "1-3"})
    assert "--explode-visible-only" not in core.animate_args(cfg, m, tmp_path, {"explode_visible_only": False})


def test_white_backdrop_is_passed_on(tmp_path):
    cfg = core.Config(roots=[str(tmp_path)], out=str(tmp_path / "o"))
    assert "--white-backdrop" in core.look_args(cfg, {"white_backdrop": True})
    assert "--white-backdrop" not in core.look_args(cfg, {"white_backdrop": False})
    assert "--white-backdrop" not in core.look_args(cfg, {})


def test_focus_saved_cameras_and_diagnostics(cfg):
    m, out = model(cfg), cfg.out
    a = core.render_args(cfg, m, out, {"kind": "screenshot", "focus": ["sign", 3], "save_camera": "ref-iso"})
    assert a[a.index("--focus") + 1] == '"sign",3'
    assert a[a.index("--save-camera") + 1] == str(cfg.out / "cameras" / "ref-iso.json") and "--force" not in a
    with pytest.raises(ToolError):
        core.render_args(cfg, m, out, {"kind": "screenshot", "save_camera": "../evil"})       # names only, no paths
    with pytest.raises(ToolError):
        core.render_args(cfg, m, out, {"kind": "screenshot", "camera": "missing"})
    (cfg.out / "cameras").mkdir(parents=True)
    (cfg.out / "cameras" / "ref-iso.json").write_text("{}")
    assert core.saved_cameras(cfg) == ["ref-iso"]
    assert "--camera" in core.render_args(cfg, m, out, {"kind": "screenshot", "camera": "ref-iso"})
    with pytest.raises(ToolError):
        core.render_args(cfg, m, out, {"kind": "screenshot", "camera": "ref-iso", "zoom": 2})
    with pytest.raises(ToolError):
        core.render_args(cfg, m, out, {"kind": "screenshot", "save_camera": "ref-iso"})      # exists: needs replace_camera
    assert "--force" in core.render_args(cfg, m, out, {"kind": "screenshot", "save_camera": "ref-iso", "replace_camera": True})
    assert core.debug_env({"raytrace": True, "debug": ["no_normal_maps", "no_glow_doubling"]}) == {
        "GLEEK_PT_NO_NORMALMAPS": "1", "GLEEK_PT_NO_GLOWBOTH": "1"}
    assert core.debug_env({"pbr_debug": "normal"}) == {"GK_PBR_DEBUG": "normal"}
    assert core.debug_env({}) == {}
    for bad in ({"debug": ["no_orm"]}, {"raytrace": True, "debug": ["rm -rf"]}, {"raytrace": True, "pbr_debug": "normal"}):
        with pytest.raises(ToolError):
            core.debug_env(bad)
