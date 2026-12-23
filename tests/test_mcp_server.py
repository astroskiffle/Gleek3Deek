"""The MCP server end to end, against a stand-in for main.py (no Qt, no window): tools are listed, a render comes back with its
picture, and anything outside the allowed folders is refused. Skipped when the optional 'mcp' package is not installed."""
import json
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
        pic, name = Image.new("RGB", (2000, 1000), (200, 30, 30)), os.path.basename(a[1])
        with open(os.path.join(os.path.dirname(a[1]), "runs.txt"), "a") as f:
            f.write(" ".join(a) + "\\n")
        def camera(v):
            if "--save-camera" in a:
                f = a[a.index("--save-camera") + 1].replace("{view}", v)
                if os.path.exists(f):
                    print("error: camera exists", file=sys.stderr); sys.exit(2)
                open(f, "w").write("camera of " + v)
            if "--camera" in a and not os.path.exists(a[a.index("--camera") + 1].replace("{view}", v)):
                print("error: no such camera", file=sys.stderr); sys.exit(2)
        if "--audit" in a and "noaudit" not in name:
            json.dump({"info": {"tris": 500, "parts": 2, "mats": 1}, "textures": {"unique_images": 3, "vram_bytes": 1048576}},
                      open(a[a.index("--audit") + 1], "w"))
        if "--views" not in a:
            camera("")
        if "--views" in a:
            for v in a[a.index("--views") + 1].split(","):
                if v == "back" and "badview" in name:
                    print("  failed: back: no luck", file=sys.stderr); continue
                camera(v)
                if v == "back" and "crash" in name:
                    os._exit(9)
                if "broken" in name:
                    print("  failed: cannot read it", file=sys.stderr); sys.exit(3)
                os.makedirs(os.path.join(out, v), exist_ok=True)
                pic.save(os.path.join(out, v, "m_screenshot.png"))
            sys.exit(3 if "badview" in name else 0)
        pic.save(os.path.join(out, "m_screenshot.png"))
        print("  wrote m_screenshot.png"); sys.exit(0)
    if a[:1] == ["export"]:
        if "fail" in a[1]:
            print("error: could not be exported", file=sys.stderr); sys.exit(3)
        out = a[a.index("--out") + 1]
        fmt = a[a.index("--format") + 1]
        name = a[a.index("--name") + 1] if "--name" in a else os.path.splitext(os.path.basename(a[1]))[0]
        ext = {"stl": "stl", "stl-ascii": "stl", "obj": "obj", "glb": "glb", "ply": "ply", "ply-ascii": "ply"}[fmt]
        p = os.path.join(out, name + "." + ext)
        open(p, "wb").write(b"x")
        open(os.path.join(os.path.dirname(os.path.dirname(out)), "last_args.txt"), "w").write(" ".join(a))
        result = {"ok": True, "skipped": False, "path": p, "format": fmt, "size": 1, "objects": 2, "faces": 100,
                  "materials": 1 if "--no-materials" not in a else 0, "textures": 1 if "--no-materials" not in a else 0,
                  "uvs": True, "colors": False}
        print(json.dumps(result)); sys.exit(0)
    if "--info" in a:
        print(json.dumps({"files": [{"file": a[0], "triangles": 12, "info": {"tris": 1000},
                          "mesh": {"tris": 1000, "tests": {"nonman": 30, "boundary": 5}},
                          "part_list": {"count": 3, "parts": [
                              {"part": 1, "name": "Body", "faces": 10}, {"part": 2, "name": "Lid", "faces": 5},
                              {"part": 3, "name": "Lid", "faces": 5}]}}]})); sys.exit(0)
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


def test_the_thirty_one_tools_are_listed_with_a_required_path(setup):
    app, _cfg, _ = setup
    tools = {t.name: t for t in asyncio.run(app.list_tools())}
    assert set(tools) == {"gleek_version", "gleek_list_models", "gleek_inspect", "gleek_render", "gleek_animate",
                          "gleek_render_views", "gleek_compare_images", "gleek_issues", "gleek_list_notes", "gleek_add_note",
                          "gleek_find_models", "gleek_library_info", "gleek_model_files", "gleek_check_folder",
                          "gleek_set_metadata", "gleek_relink_library", "gleek_prune_library", "gleek_merge_tags",
                          "gleek_search_notes", "gleek_batch_inspect", "gleek_contact_sheet",
                          "gleek_tidy_renders", "gleek_compare_models", "gleek_compare_roundtrip", "gleek_visual_index_build",
                          "gleek_visual_search", "gleek_find_near_duplicates", "gleek_export", "gleek_copy_models",
                          "gleek_suggest_tags", "gleek_rename_model"}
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
    runs = open(os.path.join(models, "runs.txt")).read().splitlines()
    assert len(runs) == 1 and "--views front,back,iso" in runs[0] and "--size 300" in runs[0]       # the model is loaded once


@pytest.mark.parametrize("name, made, why, runs", [
    ("badview.glb", ["front", "iso"], "the model could not be rendered: no luck", 1),
    ("broken.glb", [], "the model could not be rendered: cannot read it", 1),
    ("crash.glb", ["front", "back", "iso"], None, 3),                    # the views the crash cost are made one by one
])
def test_a_view_that_fails_does_not_cost_the_others(setup, name, made, why, runs):
    app, _cfg, models = setup
    (models / name).write_bytes(b"x")
    r = json.loads(texts(call(app, "gleek_render_views", {"path": str(models / name), "views": ["front", "back", "iso"]})))
    assert r["ok"] is bool(made) and r["views"] == made
    assert r.get("failed", {}) == {v: why for v in ("front", "back", "iso") if v not in made}
    assert len(open(os.path.join(models, "runs.txt")).read().splitlines()) == runs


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


# ----- review notes

def _notes_file(models):
    return models / "a.glb.g3dnotes.json"


def test_adding_a_note_is_refused_unless_the_person_switched_it_on(setup):
    app, cfg, models = setup
    r = texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "check the lid"}))
    assert '"ok": false' in r and "--allow-notes" in r
    assert not _notes_file(models).exists()


def test_a_note_is_added_listed_and_signed_as_the_assistant(setup):
    app, cfg, models = setup
    cfg.allow_notes = True
    r = texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "  The back looks flipped.  "}))
    assert '"ok": true' in r and "Claude (AI assistant)" in r
    assert _notes_file(models).exists()
    listed = texts(call(app, "gleek_list_notes", {"path": str(models / "a.glb")}))
    assert "The back looks flipped." in listed and '"by_assistant": true' in listed and '"open": 1' in listed
    import notes
    n = notes.NoteStore(str(models / "a.glb"), "").notes
    assert len(n) == 1 and n[0]["status"] == "open" and n[0]["author"] == "Claude (AI assistant)" and not n[0]["part"]


def test_a_note_about_a_part_stores_the_apps_reference(setup):
    app, cfg, models = setup
    cfg.allow_notes = True
    assert '"ok": true' in texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "dented", "part": 1}))
    assert '"ok": true' in texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "named", "part": "body"}))
    import notes
    got = [n["part"] for n in notes.NoteStore(str(models / "a.glb"), "").notes]
    assert got == [{"name": "Body", "index": 0}, {"name": "Body", "index": 0}]
    listed = texts(call(app, "gleek_list_notes", {"path": str(models / "a.glb")}))
    assert '"number": 1' in listed


def test_bad_part_values_are_refused_and_nothing_is_written(setup):
    app, cfg, models = setup
    cfg.allow_notes = True
    for bad in (9, "Nothing", "Lid"):                       # no such number, no such name, a name two parts share
        r = texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "x", "part": bad}))
        assert '"ok": false' in r, bad
    assert not _notes_file(models).exists()


def test_empty_overlong_and_outside_notes_are_refused(setup, tmp_path):
    app, cfg, models = setup
    cfg.allow_notes = True
    for text in ("", "   "):
        assert '"ok": false' in texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": text}))
    assert '"ok": false' in texts(call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "x" * 2001}))
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "b.glb").write_bytes(b"x")
    r = texts(call(app, "gleek_add_note", {"path": str(other / "b.glb"), "text": "x"}))
    assert '"ok": false' in r and not (other / "b.glb.g3dnotes.json").exists()
    assert not _notes_file(models).exists()


def test_adding_keeps_the_notes_people_already_wrote(setup):
    app, cfg, models = setup
    import notes
    st = notes.NoteStore(str(models / "a.glb"), "")
    mine = st.add("my own note", "mark")
    st.reply(mine["id"], "a reply", "mark")
    st.set_resolved(st.add("old", "mark")["id"], True, "mark")
    cfg.allow_notes = True
    call(app, "gleek_add_note", {"path": str(models / "a.glb"), "text": "from the assistant"})
    after = notes.NoteStore(str(models / "a.glb"), "")
    assert [n["text"] for n in after.visible("all")] == ["my own note", "old", "from the assistant"]
    assert after.get(mine["id"])["replies"][0]["text"] == "a reply" and after.counts() == (2, 1)
    assert os.path.exists(str(_notes_file(models)) + ".bak")


def test_listing_filters_clips_and_needs_no_switch(setup):
    app, cfg, models = setup
    import notes
    st = notes.NoteStore(str(models / "a.glb"), "")
    st.add("x" * 900, "mark")
    done = st.add("finished", "mark")
    st.set_resolved(done["id"], True, "mark")
    p = str(models / "a.glb")
    openr = texts(call(app, "gleek_list_notes", {"path": p}))
    assert '"text_cut": true' in openr and "finished" not in openr and '"resolved": 1' in openr
    assert "finished" in texts(call(app, "gleek_list_notes", {"path": p, "status": "resolved"}))
    assert '"listed": 2' in texts(call(app, "gleek_list_notes", {"path": p, "status": "all"}))
    assert '"ok": false' in texts(call(app, "gleek_list_notes", {"path": p, "status": "bogus"}))
    assert '"ok": false' in texts(call(app, "gleek_list_notes", {"path": p, "limit": 0}))
    (models / "b.glb").write_bytes(b"x")
    assert "no notes" in texts(call(app, "gleek_list_notes", {"path": str(models / "b.glb")}))


def test_a_notes_file_that_is_a_symbolic_link_is_not_followed(setup, tmp_path):
    app, cfg, models = setup
    cfg.allow_notes = True
    target = tmp_path / "secret.json"
    target.write_text("{}")
    try:
        os.symlink(target, _notes_file(models))
    except (OSError, NotImplementedError, AttributeError):
        pytest.skip("symbolic links are not available here")
    p = str(models / "a.glb")
    assert '"ok": false' in texts(call(app, "gleek_add_note", {"path": p, "text": "x"}))
    assert '"ok": false' in texts(call(app, "gleek_list_notes", {"path": p}))
    assert target.read_text() == "{}"


def test_the_asset_tools_answer_through_the_server_and_refuse_outside_paths(setup, tmp_path):
    app, cfg, models = setup
    cfg.library = str(tmp_path / "none.json")
    found = json.loads(texts(call(app, "gleek_find_models", {"limit": 5})))
    assert found["ok"] and found["total"] >= 1 and "path" in found["models"][0]
    assert json.loads(texts(call(app, "gleek_library_info", {})))["found"] is False
    info = json.loads(texts(call(app, "gleek_model_files", {"path": str(models / "a.glb")})))
    assert info["ok"] and info["ext"] == "glb"
    chk = json.loads(texts(call(app, "gleek_check_folder", {"folder": str(models)})))
    assert chk["ok"] and "summary" in chk
    outside = json.loads(texts(call(app, "gleek_check_folder", {"folder": str(tmp_path)})))
    assert outside["ok"] is False and "outside" in outside["message"]


def test_a_refused_render_leaves_no_empty_folder(setup):
    app, cfg, models = setup
    assert core._run_lock.acquire(blocking=False)                       # another render is "running"
    try:
        r = texts(call(app, "gleek_render", {"path": str(models / "a.glb")}))
        v = texts(call(app, "gleek_render_views", {"path": str(models / "a.glb")}))
        s = texts(call(app, "gleek_contact_sheet", {"folder": str(models), "size": 128}))
    finally:
        core._run_lock.release()
    assert '"ok": false' in r and '"ok": false' in v and '"ok": false' in s
    assert not [d for d in os.listdir(cfg.out) if os.path.isdir(os.path.join(cfg.out, d))] if os.path.exists(cfg.out) else True


def _compare(app, models, before, after, views=("front", "back")):
    for n in (before, after):
        (models / n).write_bytes(b"x")
    r = json.loads(texts(call(app, "gleek_compare_models", {"before": str(models / before), "after": str(models / after), "views": list(views)})))
    f = models / "runs.txt"
    runs = f.read_text().splitlines() if f.exists() else []
    return r, runs


def test_comparing_two_models_loads_each_of_them_once(setup):
    app, _cfg, models = setup
    r, runs = _compare(app, models, "one.glb", "two.glb")
    assert r["ok"] and sorted(r["views"]) == ["back", "front"] and "failed" not in r
    assert len(runs) == 2 and all("--views front,back" in x for x in runs)
    assert "--save-camera" in runs[0] and "--camera" in runs[1] and "--save-camera" not in runs[1]
    want = {"triangles": 500, "parts": 2, "materials": 1, "textures": 3, "texture_memory_mb": 1.0, "file_mb": 0.0}
    assert r["numbers"] == {"before": want, "after": want, "triangles_kept_pct": 100.0}
    assert sorted(os.listdir(r["output_dir"])) == ["back_after", "back_before", "back_difference.png", "camera_back.json", "camera_front.json",
                                                   "comparison.png", "front_after", "front_before", "front_difference.png"]
    assert os.listdir(os.path.join(r["output_dir"], "back_after")) == ["m_screenshot.png"]


def test_comparing_models_without_the_audit_file_audits_them_separately(setup):
    app, _cfg, models = setup
    r, _runs = _compare(app, models, "noaudit1.glb", "noaudit2.glb")
    assert r["ok"] and r["numbers"]["before"]["triangles"] == 1000


@pytest.mark.parametrize("before, after, failed, runs", [
    ("badview.glb", "two.glb", {"back": "before: the model could not be rendered: no luck"}, 2),
    ("one.glb", "badview.glb", {"back": "after: the model could not be rendered: no luck"}, 2),
    ("broken.glb", "two.glb", {v: "before: the model could not be rendered: cannot read it" for v in ("front", "back")}, 1),
    ("crash1.glb", "crash2.glb", {}, 4),
])
def test_comparing_models_when_something_fails(setup, before, after, failed, runs):
    app, _cfg, models = setup
    r, made = _compare(app, models, before, after)
    assert r.get("failed", {}) == failed and len(made) == runs
    assert r["ok"] is (len(failed) < 2) and sorted(r["views"]) == sorted({"front", "back"} - set(failed))
    if "badview" in after:
        assert "--views front,back" in made[1]
    elif "badview" in before:
        assert "--views front " in made[1]                               # nothing to compare the other view with
