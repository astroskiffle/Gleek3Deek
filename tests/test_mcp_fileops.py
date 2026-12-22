"""Copying models with their companions from the MCP server: off by default, preview first, never overwrites (no Qt)."""
import json
import os

import pytest

import mcp_fileops as F
from mcp_core import Config, ToolError


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def world(tmp_path):
    src = tmp_path / "models"
    put(src / "chair.glb", b"c" * 500)
    put(src / "kit.obj", b"mtllib kit.mtl\n")
    put(src / "kit.mtl", b"newmtl m\n")
    dest = tmp_path / "delivery"
    dest.mkdir()
    cfg = Config(roots=[str(src), str(dest)], out=str(tmp_path / "out"), allow_copy=True)
    return cfg, src, dest, tmp_path


def test_off_by_default(world):
    cfg, src, dest, _ = world
    cfg.allow_copy = False
    with pytest.raises(ToolError, match="allow-copy"):
        F.copy_models(cfg, [str(src / "chair.glb")], str(dest))


def test_preview_copies_nothing(world):
    cfg, src, dest, _ = world
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=True)
    assert r["ok"] and r["dry_run"] and r["to_copy"] == 1
    assert not (dest / "chair.glb").exists()


def test_apply_copies_the_model_and_logs_it(world):
    cfg, src, dest, _tmp = world
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False)
    assert r["ok"] and r["copied"] == 1
    assert (dest / "chair.glb").read_bytes() == b"c" * 500
    assert (src / "chair.glb").is_file()                 # the original is left in place
    log = open(os.path.join(cfg.out, F.LOG_NAME), encoding="utf-8").read()
    assert "chair.glb" in log


def test_companions_travel_with_the_model(world):
    cfg, src, dest, _ = world
    r = F.copy_models(cfg, [str(src / "kit.obj")], str(dest), dry_run=False)
    assert r["ok"] and r["files_written"] == 2
    assert (dest / "kit.obj").is_file() and (dest / "kit.mtl").is_file()


def test_a_clashing_name_is_never_overwritten(world):
    cfg, src, dest, _ = world
    put(dest / "chair.glb", b"already here")
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False)
    assert r["ok"] and r["copied"] == 1
    assert (dest / "chair.glb").read_bytes() == b"already here"             # untouched
    assert any(f for f in os.listdir(dest) if f != "chair.glb" and f.startswith("chair"))  # the new copy got a number


def test_only_model_files_may_be_copied(world):
    cfg, src, dest, _ = world
    put(src / "notes.txt", b"hi")
    with pytest.raises(ToolError, match="model"):
        F.copy_models(cfg, [str(src / "notes.txt")], str(dest))


def test_paths_must_be_inside_allowed_folders(world, tmp_path):
    cfg, src, dest, _ = world
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"x")
    with pytest.raises(ToolError):
        F.copy_models(cfg, [str(outside)], str(dest))


def test_dest_must_be_an_existing_allowed_folder(world):
    cfg, src, dest, _ = world
    with pytest.raises(ToolError):
        F.copy_models(cfg, [str(src / "chair.glb")], str(src / "nope"))


def test_paths_list_bounds_are_enforced(world):
    cfg, src, dest, _ = world
    with pytest.raises(ToolError, match="1 to"):
        F.copy_models(cfg, [], str(dest))
    with pytest.raises(ToolError, match="1 to"):
        F.copy_models(cfg, [str(src / "chair.glb")] * 51, str(dest))


def test_dry_run_must_be_a_bool(world):
    cfg, src, dest, _ = world
    with pytest.raises(ToolError, match="dry_run"):
        F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run="yes")


def test_move_must_be_a_bool(world):
    cfg, src, dest, _ = world
    with pytest.raises(ToolError, match="move"):
        F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False, move="yes")


def test_move_preview_moves_nothing(world):
    cfg, src, dest, _ = world
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=True, move=True)
    assert r["ok"] and r["dry_run"] and r["move"] and r["to_copy"] == 1
    assert (src / "chair.glb").is_file() and not (dest / "chair.glb").exists()


def test_move_takes_the_original_away(world):
    cfg, src, dest, _ = world
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False, move=True)
    assert r["ok"] and r["copied"] == 1 and r["move"]
    assert (dest / "chair.glb").read_bytes() == b"c" * 500
    assert not (src / "chair.glb").exists()               # the original is gone, unlike a plain copy
    log = open(os.path.join(cfg.out, F.LOG_NAME), encoding="utf-8").read()
    assert "chair.glb" in log and '"move": true' in log


def test_move_still_never_overwrites_the_destination(world):
    cfg, src, dest, _ = world
    put(dest / "chair.glb", b"already here")
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False, move=True)
    assert r["ok"] and r["copied"] == 1
    assert (dest / "chair.glb").read_bytes() == b"already here"             # untouched
    assert not (src / "chair.glb").exists()                                 # the source still went, to the numbered name
    assert any(f for f in os.listdir(dest) if f != "chair.glb" and f.startswith("chair"))


def test_default_stays_copy_when_move_is_not_given(world):
    cfg, src, dest, _ = world
    r = F.copy_models(cfg, [str(src / "chair.glb")], str(dest), dry_run=False)
    assert r["ok"] and not r["move"]
    assert (src / "chair.glb").is_file()                   # unchanged default behaviour: still a copy
