"""gleek_suggest_tags: renders a picture and hands back the library's tag vocabulary and this file's own labels, so an AI
assistant can look at the picture and decide tags itself. Needs no permission flag; never writes to the library."""
import json
import os
import textwrap

import pytest

pytest.importorskip("PIL")

import library as lib_mod
import mcp_assets as A
import mcp_suggest as suggest
from mcp_core import Config, ToolError
from tests.test_mcp_server import call, setup as app_setup, texts  # noqa: F401  (the fixture and helpers)

FAKE = textwrap.dedent('''
    import sys, os
    a = sys.argv[1:]
    if a[:1] == ["render"]:
        out = a[a.index("--out") + 1]
        from PIL import Image
        Image.new("RGB", (640, 480), (10, 120, 60)).save(os.path.join(out, "m_screenshot.png"))
        print("  wrote m_screenshot.png"); sys.exit(0)
    sys.exit(2)
''')


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "models"
    chair = put(root / "chair.glb", b"c" * 500)
    put(root / "table.glb", b"t" * 500)
    libp = tmp_path / "gleek3deek-library.json"
    libp.write_text(json.dumps({"gleek3deek_library": 1, "files": {
        "models/chair.glb": {"tags": ["furniture", "wood"], "color": "red", "rating": 4, "fp": lib_mod.fingerprint(str(chair))},
        "models/table.glb": {"tags": ["furniture", "glass"], "color": "", "rating": 0, "fp": lib_mod.fingerprint(str(root / "table.glb"))}},
        "smart_folders": {}, "favourite_folders": []}), encoding="utf-8")
    fake = tmp_path / "fake_main.py"
    fake.write_text(FAKE)
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=str(libp), main=str(fake))
    A.LIB_CACHE.clear()
    return cfg, root, chair, libp


def test_renders_a_picture_and_reports_existing_labels(world):
    cfg, root, chair, _libp = world
    r = suggest.suggest_tags(cfg, str(chair))
    assert r["ok"] and r["files"]
    assert os.path.isfile(r["files"][0])
    assert r["existing_tags"] == ["furniture", "wood"] and r["existing_color"] == "red" and r["existing_rating"] == 4
    assert "instructions" in r and "gleek_add_note" in r["instructions"]


def test_vocabulary_is_ranked_across_the_library(world):
    cfg, root, chair, _libp = world
    r = suggest.suggest_tags(cfg, str(chair))
    tags = {t["tag"]: t["files"] for t in r["library_tag_vocabulary"]}
    assert tags["furniture"] == 2 and tags["wood"] == 1 and tags["glass"] == 1


def test_works_with_no_library_at_all(tmp_path):
    root = tmp_path / "models"
    chair = put(root / "chair.glb", b"x")
    fake = tmp_path / "fake_main.py"
    fake.write_text(FAKE)
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=str(tmp_path / "nope.json"), main=str(fake))
    r = suggest.suggest_tags(cfg, str(chair))
    assert r["ok"] and r["existing_tags"] == [] and r["library_tag_vocabulary"] == []


def test_a_model_with_no_labels_yet_gets_an_empty_existing_tags(world):
    cfg, root, _chair, _libp = world
    put(root / "lamp.glb", b"x")
    r = suggest.suggest_tags(cfg, str(root / "lamp.glb"))
    assert r["ok"] and r["existing_tags"] == [] and r["existing_color"] == "" and r["existing_rating"] == 0


def test_a_custom_view_and_size_reach_the_render(world):
    cfg, root, chair, _libp = world
    r = suggest.suggest_tags(cfg, str(chair), view="front", size=256)
    assert r["ok"]


def test_a_bad_view_is_refused(world):
    cfg, root, chair, _libp = world
    with pytest.raises(ToolError):
        suggest.suggest_tags(cfg, str(chair), view="sideways")


def test_path_outside_allowed_folders_is_refused(world, tmp_path):
    cfg, root, chair, _libp = world
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    with pytest.raises(ToolError):
        suggest.suggest_tags(cfg, str(outside))


def test_through_the_server_returns_a_picture_and_the_instructions(app_setup):
    app, cfg, models = app_setup
    r = call(app, "gleek_suggest_tags", {"path": str(models / "a.glb")})
    t = texts(r)
    assert '"ok": true' in t and "gleek_add_note" in t
    kinds = [getattr(c, "type", "") for c in r.content]
    assert kinds[0] == "text" and "image" in kinds
