"""Many models in one call: gleek_batch_inspect, gleek_contact_sheet and gleek_search_notes (all read-only), against the stand-in main.py."""
import asyncio
import json
import os

import pytest

pytest.importorskip("mcp")
pytest.importorskip("PIL")

import mcp_assets as A
import mcp_batch as B
import notes
from mcp_core import ToolError
from tests.test_mcp_server import call, setup, texts  # noqa: F401  (the fixture and helpers)


def models_in(models, names):
    for n in names:
        (models / n).write_bytes(b"x" * 10)


def js(app, name, args):
    return json.loads(texts(call(app, name, args)))


def test_batch_inspect_gives_one_row_per_model_worst_first(setup):
    app, cfg, models = setup
    models_in(models, ["b.glb", "sub1.obj"])
    r = js(app, "gleek_batch_inspect", {"folder": str(models)})
    assert r["ok"] and r["inspected"] == 3 and r["matched"] == 3
    row = r["models"][0]
    assert row["triangles"] == 1000 and row["high"] == 1 and row["parts"] is None or row["high"] == 1
    assert row["top_issues"][0].startswith("high: Non-manifold edges")
    assert r["totals"]["with_high_issues"] == 3
    one = js(app, "gleek_batch_inspect", {"paths": [str(models / "a.glb")], "top_issues": 0})
    assert one["inspected"] == 1 and "top_issues" not in one["models"][0]


def test_batch_inspect_pages_with_offset_and_refuses_bad_input(setup, tmp_path):
    app, cfg, models = setup
    models_in(models, ["b.glb", "c.glb"])
    r = js(app, "gleek_batch_inspect", {"folder": str(models), "limit": 2})
    assert r["inspected"] == 2 and r["next_offset"] == 2 and r["matched"] == 3
    r2 = js(app, "gleek_batch_inspect", {"folder": str(models), "limit": 2, "offset": 2})
    assert r2["inspected"] == 1 and "next_offset" not in r2
    outside = tmp_path / "x.glb"
    outside.write_bytes(b"x")
    assert js(app, "gleek_batch_inspect", {"paths": [str(outside)]})["ok"] is False
    assert js(app, "gleek_batch_inspect", {"paths": [str(models / "a.glb")], "query": "a"})["ok"] is False
    assert js(app, "gleek_batch_inspect", {"limit": 99})["ok"] is False
    assert js(app, "gleek_batch_inspect", {"paths": [str(models / "a.glb")], "top_issues": 11})["ok"] is False
    assert js(app, "gleek_batch_inspect", {"paths": []})["ok"] is False


def test_batch_inspect_reports_a_model_that_fails_and_carries_on(setup):
    app, cfg, models = setup
    models_in(models, ["broken.glb"])
    real = B.core.parse_info
    B.core.parse_info = lambda res: None if "broken" in (res.stdout or "") else real(res)
    try:
        # the stand-in prints the same for each file; make parse fail for one by name instead
        calls = []
        orig = B.core.run

        def run(cfg_, cmd, timeout=None):
            calls.append(cmd)
            return orig(cfg_, cmd, timeout)
        B.core.run = run
        B.core.parse_info = lambda res: None if "broken.glb" in " ".join(calls[-1]) else real(res)
        r = js(app, "gleek_batch_inspect", {"folder": str(models)})
    finally:
        B.core.run, B.core.parse_info = orig, real
    assert r["inspected"] == 1 and r["failed"][0]["path"].endswith("broken.glb")


def test_contact_sheet_makes_one_picture_with_numbered_models(setup):
    app, cfg, models = setup
    models_in(models, ["b.glb"])
    out = call(app, "gleek_contact_sheet", {"folder": str(models), "size": 128, "columns": 2})
    s = json.loads(texts(out))
    assert s["ok"] and s["columns"] == 2 and s["rows"] == 1 and os.path.exists(s["sheet"])
    assert [m["label"][:2] for m in s["models"]] == ["1.", "2."] and s["models"][0]["path"].endswith("a.glb")
    assert any(getattr(c, "type", "") == "image" for c in out.content)
    made = [d for d in os.listdir(cfg.out) if os.path.isdir(os.path.join(cfg.out, d))]
    assert len(made) == 1 and made[0].startswith("contact_sheet")
    assert os.listdir(os.path.join(cfg.out, made[0])) == ["contact_sheet.png"]


def test_contact_sheet_removes_only_its_own_tile_folders(setup):
    app, cfg, models = setup
    out = call(app, "gleek_contact_sheet", {"folder": str(models), "size": 128})
    s = json.loads(texts(out))
    d = os.path.dirname(s["sheet"])
    assert s["tiles_removed"] == 1 and sorted(os.listdir(d)) == ["contact_sheet.png"]
    assert os.path.exists(os.path.join(cfg.out, "last_args.txt")) and (models / "a.glb").exists()        # nothing else was touched
    kept = json.loads(texts(call(app, "gleek_contact_sheet", {"folder": str(models), "size": 128, "keep_tiles": True})))
    d2 = os.path.dirname(kept["sheet"])
    assert "tiles_removed" not in kept and sorted(os.listdir(d2)) == ["01", "contact_sheet.png"] and len(kept["files"]) == 2


def test_tile_removal_ignores_anything_it_did_not_make(setup, tmp_path):
    app, cfg, models = setup
    out_dir = tmp_path / "out" / "x"
    out_dir.mkdir(parents=True)
    keep = out_dir / "notes"                                             # not a numbered folder
    keep.mkdir()
    (keep / "f.txt").write_text("x")
    elsewhere = tmp_path / "elsewhere" / "01"                            # outside the output folder
    elsewhere.mkdir(parents=True)
    assert B._remove_tiles(cfg, out_dir, [keep, elsewhere]) == 0
    assert (keep / "f.txt").exists() and elsewhere.exists()
    assert B._remove_tiles(cfg, tmp_path / "elsewhere", [elsewhere]) == 0         # the folder is not inside the output folder


def test_contact_sheet_refuses_bad_values_before_rendering(setup):
    app, cfg, models = setup
    for bad in ({"size": 50}, {"columns": 0}, {"limit": 25}, {"paths": [str(models / "nope.glb")]}):
        assert js(app, "gleek_contact_sheet", bad)["ok"] is False
    assert not os.path.exists(cfg.out) or not [d for d in os.listdir(cfg.out) if os.path.isdir(os.path.join(cfg.out, d))]


def test_contact_sheet_pages_a_search(setup):
    app, cfg, models = setup
    models_in(models, ["b.glb", "c.glb"])
    s = js(app, "gleek_contact_sheet", {"folder": str(models), "limit": 2, "size": 128})
    assert len(s["models"]) == 2 and s["next_offset"] == 2


# ----- notes search

def add_note(model, text, author="Mark", status=None, part=None, reply=None):
    st = notes.NoteStore(str(model), "")
    n = st.add(text, author=author, part=part)
    if reply:
        st.reply(n["id"], reply, author="Sam") if hasattr(st, "reply") else None
    if status == "resolved":
        st.set_status(n["id"], notes.RESOLVED, "Mark") if hasattr(st, "set_status") else None
    return st


def test_search_notes_finds_words_across_models(setup):
    app, cfg, models = setup
    models_in(models, ["b.glb"])
    add_note(models / "a.glb", "The lid is flipped inside out")
    add_note(models / "b.glb", "Texture looks stretched on the lid", author="Claude (AI assistant)")
    add_note(models / "b.glb", "Unrelated remark")
    r = js(app, "gleek_search_notes", {"query": "LID"})
    assert r["total"] == 2 and r["searched_notes_files"] == 2
    assert {os.path.basename(n["model"]) for n in r["notes"]} == {"a.glb", "b.glb"}
    assert any(n.get("by_assistant") for n in r["notes"])
    assert js(app, "gleek_search_notes", {"query": "lid stretched"})["total"] == 1
    assert js(app, "gleek_search_notes", {"author": "claude"})["total"] == 1
    assert js(app, "gleek_search_notes", {})["total"] == 3
    assert js(app, "gleek_search_notes", {"query": "nothing like this"})["total"] == 0


def test_search_notes_filters_by_status_and_pages(setup):
    app, cfg, models = setup
    for i in range(5):
        add_note(models / "a.glb", f"issue number {i}")
    r = js(app, "gleek_search_notes", {"query": "issue", "limit": 2})
    assert r["total"] == 5 and r["shown"] == 2 and r["next_offset"] == 2
    assert js(app, "gleek_search_notes", {"query": "issue", "status": "resolved"})["total"] == 0
    assert js(app, "gleek_search_notes", {"query": "issue", "status": "all"})["total"] == 5
    with pytest.raises(Exception):                                                        # refused by the tool's own schema
        call(app, "gleek_search_notes", {"status": "weird"})
    assert js(app, "gleek_search_notes", {"limit": 0})["ok"] is False


def test_search_notes_stays_inside_allowed_folders_and_skips_links(setup, tmp_path):
    app, cfg, models = setup
    other = tmp_path / "other"
    other.mkdir()
    (other / "z.glb").write_bytes(b"x")
    add_note(other / "z.glb", "secret lid note")
    assert js(app, "gleek_search_notes", {"query": "secret"})["total"] == 0
    assert js(app, "gleek_search_notes", {"folder": str(other)})["ok"] is False
    target = tmp_path / "real.g3dnotes.json"
    target.write_text(json.dumps({"notes": [{"id": "x", "text": "linked lid", "status": "open"}]}))
    try:
        os.symlink(target, models / "a.glb.g3dnotes.json")
    except (OSError, NotImplementedError):
        pytest.skip("no symbolic links here")
    assert js(app, "gleek_search_notes", {"query": "linked"})["total"] == 0
