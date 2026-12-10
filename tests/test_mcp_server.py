"""The MCP server end to end, against a stand-in for main.py (no Qt, no window): tools are listed, a render comes back with its
picture, and anything outside the allowed folders is refused. Skipped when the optional 'mcp' package is not installed."""
import asyncio
import os
import sys
import textwrap

import pytest

pytest.importorskip("mcp")
pytest.importorskip("PIL")

import mcp_core as core
import mcp_server as S

FAKE = textwrap.dedent('''
    import sys, os, json
    a = sys.argv[1:]
    if a[:1] == ["--version"]:
        print("Gleek3Deek 0.0-test"); sys.exit(0)
    if a[:1] == ["--list-formats"]:
        print("formats here"); sys.exit(0)
    if a[:1] == ["render"]:
        out = a[a.index("--out") + 1]
        open(os.path.join(os.path.dirname(os.path.dirname(out)), "last_args.txt"), "w").write(" ".join(a))
        from PIL import Image
        Image.new("RGB", (2000, 1000), (200, 30, 30)).save(os.path.join(out, "m_screenshot.png"))
        print("  wrote m_screenshot.png"); sys.exit(0)
    if "--info" in a:
        print(json.dumps({"files": [{"file": a[0], "triangles": 12, "info": {"tris": 1000},
                          "mesh": {"tris": 1000, "tests": {"nonman": 30, "boundary": 5}}}]})); sys.exit(0)
    sys.exit(2)
''')


@pytest.fixture
def setup(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "a.glb").write_bytes(b"x")
    fake = tmp_path / "fake_main.py"
    fake.write_text(FAKE)
    cfg = core.Config(roots=[str(models)], out=str(tmp_path / "out"), main=str(fake))
    return S.build_server(cfg), cfg, models


def call(app, name, args):
    return asyncio.run(app.call_tool(name, args))


def texts(result):
    return "".join(getattr(c, "text", "") for c in result.content)


def test_the_eight_tools_are_listed_with_a_required_path(setup):
    app, _cfg, _ = setup
    tools = {t.name: t for t in asyncio.run(app.list_tools())}
    assert set(tools) == {"gleek_version", "gleek_list_models", "gleek_inspect", "gleek_render", "gleek_animate",
                          "gleek_render_views", "gleek_compare_images", "gleek_issues"}
    assert tools["gleek_render"].input_schema["required"] == ["path"]
    assert "raytrace" in tools["gleek_render"].input_schema["properties"]
    assert "explode_to" in tools["gleek_animate"].input_schema["properties"]
    assert "preview" in tools["gleek_render"].input_schema["properties"] and "preview" in tools["gleek_animate"].input_schema["properties"]
    assert tools["gleek_compare_images"].input_schema["required"] == ["before", "after"]


def test_render_returns_files_and_a_scaled_picture(setup):
    app, cfg, models = setup
    r = call(app, "gleek_render", {"path": str(models / "a.glb"), "view": "iso", "env": "Photo Studio"})
    assert '"ok": true' in texts(r)
    kinds = [getattr(c, "type", "") for c in r.content]
    assert kinds[0] == "text" and "image" in kinds
    made = [p for p in os.listdir(cfg.out)]
    assert len(made) == 1 and os.path.exists(os.path.join(cfg.out, made[0], "m_screenshot.png"))
    args = open(os.path.join(os.path.dirname(cfg.out), "last_args.txt")).read()
    assert "--screenshot" in args and "--view iso" in args and "--env Photo Studio" in args


def test_each_call_makes_a_new_folder_and_nothing_is_replaced(setup):
    app, cfg, models = setup
    call(app, "gleek_render", {"path": str(models / "a.glb")})
    call(app, "gleek_render", {"path": str(models / "a.glb")})
    assert len([d for d in os.listdir(cfg.out) if os.path.isdir(os.path.join(cfg.out, d))]) == 2


def test_outside_paths_and_bad_values_are_refused(setup, tmp_path):
    app, cfg, models = setup
    outside = tmp_path / "x.glb"
    outside.write_bytes(b"x")
    for args in ({"path": str(outside)}, {"path": str(models / "a.glb"), "view": "sideways"},
                 {"path": str(models / "a.glb"), "raytrace": True, "samples": 100000}):
        try:
            r = call(app, "gleek_render", args)
        except Exception:
            continue
        assert getattr(r, "is_error", True) or '"ok": false' in texts(r)           # refused, and the reply says why
    assert not os.path.exists(cfg.out) or not os.listdir(cfg.out)                      # nothing was made


def test_inspect_list_and_animate(setup):
    app, _cfg, models = setup
    assert "triangles" in texts(call(app, "gleek_inspect", {"path": str(models / "a.glb")}))
    assert "a.glb" in texts(call(app, "gleek_list_models", {"folder": str(models)}))
    assert "0.0-test" in texts(call(app, "gleek_version", {}))
    r = call(app, "gleek_animate", {"path": str(models / "a.glb"), "format": "webp", "duration": 2, "explode_from": 0, "explode_to": 1})
    assert '"ok": true' in texts(r)


def test_a_refused_call_comes_back_with_its_reason(setup):
    """A bad value or a path outside the allowed folders must reach the assistant as text saying why, not as a generic tool error."""
    app, _cfg, models = setup
    r = call(app, "gleek_animate", {"path": str(models / "a.glb"), "explode_to": 100})
    t = texts(r)
    assert '"ok": false' in t and "explode_to" in t
    r = call(app, "gleek_render", {"path": str(models.parent / "elsewhere.glb")})
    assert '"ok": false' in texts(r)
    assert not os.path.exists(_cfg.out) or not os.listdir(_cfg.out)


def test_inspect_refuses_a_bad_parts_limit_and_offers_the_new_options(setup):
    app, _cfg, models = setup
    t = {x.name: x for x in asyncio.run(app.list_tools())}["gleek_inspect"].input_schema["properties"]
    assert "parts_limit" in t and "parts_sort" in t
    assert '"ok": false' in texts(call(app, "gleek_inspect", {"path": str(models / "a.glb"), "parts_limit": 9999}))


def test_show_and_hide_parts_reach_the_render_command(setup):
    app, cfg, models = setup
    props = {t.name: t for t in asyncio.run(app.list_tools())}
    assert "show_parts" in props["gleek_render"].input_schema["properties"]
    assert "hide_parts" in props["gleek_animate"].input_schema["properties"]
    r = call(app, "gleek_render", {"path": str(models / "a.glb"), "show_parts": [15, "Bezel Frame"], "hide_parts": "3-4"})
    assert '"ok": true' in texts(r)
    args = open(os.path.join(os.path.dirname(cfg.out), "last_args.txt")).read()
    assert '--show-parts 15,"Bezel Frame"' in args and "--hide-parts 3-4" in args and "--explode-visible-only" not in args
    call(app, "gleek_animate", {"path": str(models / "a.glb"), "show_parts": "1-3", "explode_to": 1, "explode_visible_only": True})
    assert "--explode-visible-only" in open(os.path.join(os.path.dirname(cfg.out), "last_args.txt")).read()
    assert "explode_visible_only" in props["gleek_render"].input_schema["properties"]
    assert '"ok": false' in texts(call(app, "gleek_animate", {"path": str(models / "a.glb"), "show_parts": "0"}))


def test_a_preview_is_small_and_never_path_traced(setup):
    app, cfg, models = setup
    call(app, "gleek_render", {"path": str(models / "a.glb"), "preview": True, "raytrace": True, "samples": 64})
    args = open(os.path.join(os.path.dirname(cfg.out), "last_args.txt")).read()
    assert "--raytrace" not in args and "--samples" not in args and "--size 384" in args
    call(app, "gleek_animate", {"path": str(models / "a.glb"), "preview": True, "frames": 200})
    args = open(os.path.join(os.path.dirname(cfg.out), "last_args.txt")).read()
    assert "--turn-size 320" in args and "--frames 24" in args


def test_the_views_sheet_has_one_tile_per_view(setup):
    from PIL import Image
    app, cfg, models = setup
    r = call(app, "gleek_render_views", {"path": str(models / "a.glb"), "views": ["front", "back", "iso"], "size": 300})
    t = texts(r)
    assert '"ok": true' in t and '"views": [' in t and "views.png" in t
    assert [getattr(c, "type", "") for c in r.content].count("image") == 1            # the sheet only, not every tile
    made = [d for d in os.listdir(cfg.out) if os.path.isdir(os.path.join(cfg.out, d))]
    assert len(made) == 1
    folder = os.path.join(cfg.out, made[0])
    assert sorted(os.listdir(folder)) == ["back", "front", "iso", "views.png"]
    assert os.path.exists(os.path.join(folder, "iso", "m_screenshot.png"))
    with Image.open(os.path.join(folder, "views.png")) as im:
        assert im.width > 2 * 2000 and im.height > 2000 / 2                 # 3 views of 2000 x 1000 in 2 columns
    args = open(os.path.join(cfg.out, "last_args.txt")).read()
    assert "--view iso" in args and "--size 300" in args


def test_the_views_sheet_refuses_bad_requests_before_making_anything(setup):
    app, cfg, models = setup
    for bad in ({"views": ["front"]}, {"views": ["front", "front"]}, {"columns": 9},
                {"raytrace": True, "views": ["front", "back", "left", "right", "top"]}, {"size": 10}):
        t = texts(call(app, "gleek_render_views", {"path": str(models / "a.glb"), **bad}))
        assert '"ok": false' in t, bad
    assert not os.path.exists(cfg.out) or not os.listdir(cfg.out)


def test_comparing_two_renders_reports_how_they_differ(setup):
    from PIL import Image
    app, cfg, models = setup
    call(app, "gleek_render", {"path": str(models / "a.glb")})
    first = [os.path.join(cfg.out, d, "m_screenshot.png") for d in os.listdir(cfg.out)][0]
    same = texts(call(app, "gleek_compare_images", {"before": first, "after": first}))
    assert '"verdict": "identical"' in same and "diff.png" in same
    other = models / "other.png"
    img = Image.new("RGB", (2000, 1000), (200, 30, 30))
    img.paste((0, 0, 255), (0, 0, 500, 250))                                  # a corner of the picture changed
    img.save(other)
    r = call(app, "gleek_compare_images", {"before": first, "after": str(other)})
    t = texts(r)
    assert '"changed_pct": 6.25' in t and "A1" in t and '"verdict": "clear differences"' in t
    assert [getattr(c, "type", "") for c in r.content].count("image") == 1
    small = models / "small.png"
    Image.new("RGB", (100, 50), (200, 30, 30)).save(small)
    assert '"ok": false' in texts(call(app, "gleek_compare_images", {"before": first, "after": str(small)}))
    assert '"verdict": "identical"' in texts(call(app, "gleek_compare_images", {"before": first, "after": str(small), "fit": "resize"}))


def test_comparing_refuses_pictures_outside_the_allowed_places(setup, tmp_path):
    from PIL import Image
    app, cfg, models = setup
    outside = tmp_path / "private.png"
    Image.new("RGB", (10, 10)).save(outside)
    ok = models / "ok.png"
    Image.new("RGB", (10, 10)).save(ok)
    t = texts(call(app, "gleek_compare_images", {"before": str(outside), "after": str(ok)}))
    assert '"ok": false' in t and "outside" in t
    assert '"ok": false' in texts(call(app, "gleek_compare_images", {"before": str(ok), "after": str(models / "a.glb")}))


def test_issues_come_back_ranked(setup):
    app, _cfg, models = setup
    t = texts(call(app, "gleek_issues", {"path": str(models / "a.glb")}))
    assert '"ok": true' in t and "Non-manifold edges" in t and '"high": 1' in t
    assert t.index("Non-manifold edges") < t.index("Open (boundary) edges")
    assert '"ok": false' in texts(call(app, "gleek_issues", {"path": str(models / "a.glb"), "limit": 0}))
