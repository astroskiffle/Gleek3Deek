"""Renaming a model from the MCP server: off by default, preview first, same folder, same extension, tags/notes
follow the file (no Qt)."""
import json
import os

import pytest

import library as lib_mod
import mcp_rename as R
from mcp_core import Config, ToolError


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def lib_file(path, files):
    data = {"gleek3deek_library": 1, "files": files, "smart_folders": {}, "favourite_folders": []}
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "models"
    put(root / "chair.glb", b"c" * 500)
    put(root / "kit.obj", b"mtllib kit.mtl\n")
    put(root / "kit.mtl", b"newmtl m\n")
    lib = lib_file(tmp_path / "gleek3deek-library.json", {"models/chair.glb": {"tags": ["wood"], "color": "red", "rating": 4}})
    notes_path = root / "chair.glb.g3dnotes.json"
    put(notes_path, json.dumps({"notes": [{"id": "abc123", "text": "check the arm rests"}]}).encode("utf-8"))
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=lib, allow_rename=True)
    return cfg, root, tmp_path


def test_off_by_default(world):
    cfg, root, _ = world
    cfg.allow_rename = False
    with pytest.raises(ToolError, match="allow-rename"):
        R.rename_model(cfg, str(root / "chair.glb"), "armchair")


def test_preview_renames_nothing(world):
    cfg, root, _ = world
    r = R.rename_model(cfg, str(root / "chair.glb"), "armchair", dry_run=True)
    assert r["ok"] and r["dry_run"] and r["changed"]
    assert r["new_path"] == str(root / "armchair.glb")
    assert (root / "chair.glb").is_file() and not (root / "armchair.glb").exists()


def test_apply_renames_and_logs_it(world):
    cfg, root, _tmp = world
    r = R.rename_model(cfg, str(root / "chair.glb"), "armchair", dry_run=False)
    assert r["ok"] and r["renamed"]
    assert (root / "armchair.glb").read_bytes() == b"c" * 500
    assert not (root / "chair.glb").exists()
    log = open(os.path.join(cfg.out, R.LOG_NAME), encoding="utf-8").read()
    assert "chair.glb" in log and "armchair.glb" in log


def test_tags_colour_and_rating_follow_the_rename(world):
    cfg, root, _ = world
    r = R.rename_model(cfg, str(root / "chair.glb"), "armchair", dry_run=False)
    assert r["kept_tags"]
    lib = lib_mod.Library.open_existing(cfg.library)
    meta = lib.get(str(root / "armchair.glb"))
    assert meta["tags"] == ["wood"] and meta["color"] == "red" and meta["rating"] == 4
    assert lib.get(str(root / "chair.glb")) == {"tags": [], "color": "", "rating": 0}


def test_notes_follow_the_rename(world):
    cfg, root, _ = world
    r = R.rename_model(cfg, str(root / "chair.glb"), "armchair", dry_run=False)
    assert r["kept_notes"]
    assert (root / "armchair.glb.g3dnotes.json").is_file()
    assert not (root / "chair.glb.g3dnotes.json").exists()


def test_extension_cannot_change(world):
    cfg, root, _ = world
    with pytest.raises(ToolError, match="extension"):
        R.rename_model(cfg, str(root / "chair.glb"), "chair.obj")
    with pytest.raises(ToolError, match="extension"):
        R.rename_model(cfg, str(root / "chair.glb"), "chair.obj", dry_run=False)


def test_companions_are_not_touched(world):
    cfg, root, _ = world
    R.rename_model(cfg, str(root / "kit.obj"), "furniture-kit", dry_run=False)
    assert (root / "furniture-kit.obj").is_file()
    assert (root / "kit.mtl").is_file()                  # the .mtl keeps its own name; nothing references the obj's name
    assert (root / "furniture-kit.obj").read_bytes() == b"mtllib kit.mtl\n"


def test_a_clashing_name_is_refused(world):
    cfg, root, _ = world
    put(root / "table.glb", b"t")
    with pytest.raises(ToolError, match="already exists"):
        R.rename_model(cfg, str(root / "chair.glb"), "table", dry_run=False)
    assert (root / "chair.glb").is_file()                # untouched


def test_renaming_to_the_same_name_is_a_no_op(world):
    cfg, root, _ = world
    r = R.rename_model(cfg, str(root / "chair.glb"), "chair", dry_run=False)
    assert r["ok"] and not r["changed"]
    assert (root / "chair.glb").is_file()


def test_bad_names_are_refused(world):
    cfg, root, _ = world
    with pytest.raises(ToolError):
        R.rename_model(cfg, str(root / "chair.glb"), "con")       # a reserved Windows name
    with pytest.raises(ToolError):
        R.rename_model(cfg, str(root / "chair.glb"), "bad/name")


def test_only_model_files_may_be_renamed(world):
    cfg, root, _ = world
    put(root / "notes.txt", b"hi")
    with pytest.raises(ToolError, match="model"):
        R.rename_model(cfg, str(root / "notes.txt"), "other")


def test_path_must_be_inside_allowed_folders(world, tmp_path):
    cfg, root, _ = world
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    with pytest.raises(ToolError):
        R.rename_model(cfg, str(outside), "whatever")


def test_dry_run_must_be_a_bool(world):
    cfg, root, _ = world
    with pytest.raises(ToolError, match="dry_run"):
        R.rename_model(cfg, str(root / "chair.glb"), "armchair", dry_run="yes")


def test_new_name_must_be_text(world):
    cfg, root, _ = world
    with pytest.raises(ToolError, match="new_name"):
        R.rename_model(cfg, str(root / "chair.glb"), "   ")
