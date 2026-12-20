"""Changing the library from the MCP server: off by default, preview first, backup and audit log, relink of moved files (no Qt)."""
import json
import os
import shutil

import pytest

import library as lib_mod
import mcp_assets as A
import mcp_library_write as W
from mcp_core import Config, ToolError


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def read_lib(path):
    return json.loads(open(path, encoding="utf-8").read())


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "models"
    chair = put(root / "chair.glb", b"c" * 2000)
    put(root / "table.fbx", b"t" * 5000)
    put(root / "notes.txt", b"hello")
    fp = lib_mod.fingerprint(str(chair))
    libp = tmp_path / "gleek3deek-library.json"
    libp.write_text(json.dumps({"gleek3deek_library": 1, "files": {
        "models/chair.glb": {"tags": ["furniture"], "color": "red", "rating": 4, "fp": fp}}, "smart_folders": {"s": "tag:x"},
        "favourite_folders": ["models"]}), encoding="utf-8")
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=str(libp), allow_library_write=True)
    os.makedirs(cfg.out, exist_ok=True)
    A.LIB_CACHE.clear()
    return cfg, root, libp, tmp_path


def test_off_by_default(world):
    cfg, root, libp, _ = world
    cfg.allow_library_write = False
    with pytest.raises(ToolError, match="allow-library-write"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}])
    with pytest.raises(ToolError, match="allow-library-write"):
        W.relink_library(cfg)


def test_a_preview_changes_nothing(world):
    cfg, root, libp, _ = world
    before = libp.read_bytes()
    r = W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 2, "add_tags": ["Wood"], "color": "blue"}])
    assert r["dry_run"] and r["to_change"] == 1
    row = r["changes"][0]
    assert row["before"]["rating"] == 4 and row["after"] == {"tags": ["furniture", "Wood"], "color": "blue", "rating": 2}
    assert libp.read_bytes() == before
    assert os.listdir(cfg.out) == []                               # no backup or log for a preview


def test_applying_writes_backs_up_and_logs(world):
    cfg, root, libp, _ = world
    old = libp.read_bytes()
    r = W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 2, "remove_tags": ["FURNITURE"], "add_tags": ["wood"]},
                             {"path": str(root / "table.fbx"), "set_tags": ["a", "b", "a"], "color": "green"}], dry_run=False)
    assert r["applied"] == 2
    d = read_lib(libp)
    assert d["files"]["models/chair.glb"]["tags"] == ["wood"] and d["files"]["models/chair.glb"]["rating"] == 2
    assert d["files"]["models/chair.glb"]["fp"]
    assert d["files"]["models/table.fbx"]["tags"] == ["a", "b"] and d["files"]["models/table.fbx"]["color"] == "green"
    assert d["smart_folders"] == {"s": "tag:x"} and d["favourite_folders"] == ["models"]       # the rest is kept
    assert open(r["backup"], "rb").read() == old                                                 # the old library is kept
    line = json.loads(open(r["audit_log"], encoding="utf-8").read().splitlines()[-1])
    assert line["tool"] == "gleek_set_metadata" and len(line["changes"]) == 2
    assert os.path.exists(str(libp) + ".bak")
    A.LIB_CACHE.clear()
    assert A.find_models(cfg, query="tag:wood")["total"] == 1                                    # the read tools see it at once


def test_clearing_every_label_removes_the_entry(world):
    cfg, root, libp, _ = world
    W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 0, "color": "", "set_tags": []}], dry_run=False)
    assert "models/chair.glb" not in read_lib(libp)["files"]


@pytest.mark.parametrize("bad, why", [
    ({"path": "chair.glb", "rating": 1}, "absolute"),
    ({"rating": 1}, "path"),
    ({"path": "{r}/chair.glb", "rating": 6}, "rating"),
    ({"path": "{r}/chair.glb", "rating": True}, "rating"),
    ({"path": "{r}/chair.glb", "color": "pink"}, "color"),
    ({"path": "{r}/chair.glb"}, "nothing to change"),
    ({"path": "{r}/chair.glb", "set_tags": ["a"], "add_tags": ["b"]}, "either"),
    ({"path": "{r}/chair.glb", "add_tags": "wood"}, "list"),
    ({"path": "{r}/chair.glb", "tags": ["x"]}, "unknown"),
    ({"path": "{r}/notes.txt", "rating": 1}, "model"),
    ({"path": "{r}/missing.glb", "rating": 1}, "no such file"),
])
def test_bad_requests_are_refused_and_change_nothing(world, bad, why):
    cfg, root, libp, _ = world
    before = libp.read_bytes()
    bad = {k: (v.replace("{r}", str(root)) if isinstance(v, str) else v) for k, v in bad.items()}
    with pytest.raises(ToolError, match=why):
        W.set_metadata(cfg, [bad], dry_run=False)
    assert libp.read_bytes() == before


def test_files_outside_the_allowed_folders_and_repeats_are_refused(world):
    cfg, root, libp, tmp = world
    put(tmp / "elsewhere" / "x.glb")
    with pytest.raises(ToolError, match="outside"):
        W.set_metadata(cfg, [{"path": str(tmp / "elsewhere" / "x.glb"), "rating": 1}], dry_run=False)
    with pytest.raises(ToolError, match="twice"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}, {"path": str(root / "chair.glb"), "rating": 2}])
    with pytest.raises(ToolError, match="1 to"):
        W.set_metadata(cfg, [])
    with pytest.raises(ToolError, match="dry_run"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}], dry_run="no")


def test_nothing_changes_when_the_values_are_the_same(world):
    cfg, root, libp, _ = world
    r = W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 4}], dry_run=False)
    assert r["to_change"] == 0 and "applied" not in r and os.listdir(cfg.out) == []


def test_no_library_or_a_damaged_one_is_never_created_or_moved(world):
    cfg, root, libp, tmp = world
    libp.write_text("{not json", encoding="utf-8")
    with pytest.raises(ToolError, match="could not be read"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}], dry_run=False)
    assert libp.read_text() == "{not json" and not list(tmp.glob("*.damaged*"))
    cfg.library = str(tmp / "nope.json")
    with pytest.raises(ToolError, match="no library"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}])


def test_a_failing_backup_stops_the_change(world, monkeypatch):
    cfg, root, libp, _ = world
    before = libp.read_bytes()
    monkeypatch.setattr(shutil, "copy2", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(ToolError, match="nothing was changed"):
        W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "rating": 1}], dry_run=False)
    assert libp.read_bytes() == before


def test_relink_finds_a_moved_file_and_applies_it(world):
    cfg, root, libp, _ = world
    (root / "new").mkdir()
    shutil.move(str(root / "chair.glb"), str(root / "new" / "chair.glb"))
    pre = W.relink_library(cfg)
    assert pre["dry_run"] and pre["moved_files_found"] == 1 and pre["moves"][0]["now"].endswith(os.path.join("new", "chair.glb"))
    assert "models/chair.glb" in read_lib(libp)["files"]                                 # preview left it alone
    r = W.relink_library(cfg, dry_run=False)
    assert r["applied"] == 1
    d = read_lib(libp)["files"]
    assert "models/chair.glb" not in d and d["models/new/chair.glb"]["rating"] == 4 and d["models/new/chair.glb"]["color"] == "red"
    assert W.relink_library(cfg)["moved_files_found"] == 0


def test_relink_leaves_ambiguous_and_unmatched_ones_alone(world):
    cfg, root, libp, _ = world
    os.remove(root / "chair.glb")
    put(root / "a" / "c1.glb", b"c" * 2000)
    put(root / "b" / "c2.glb", b"c" * 2000)                                              # identical content in two places
    r = W.relink_library(cfg, dry_run=False)
    assert r["moved_files_found"] == 0 and len(r["ambiguous"]) == 1 and "applied" not in r
    assert "models/chair.glb" in read_lib(libp)["files"]
    os.remove(root / "a" / "c1.glb")
    os.remove(root / "b" / "c2.glb")
    assert len(W.relink_library(cfg)["not_found"]) == 1


def test_relink_will_not_overwrite_a_labelled_file(world):
    cfg, root, libp, _ = world
    shutil.move(str(root / "chair.glb"), str(root / "chair2.glb"))
    W.set_metadata(cfg, [{"path": str(root / "chair2.glb"), "rating": 1}], dry_run=False)   # the new place already has labels
    assert W.relink_library(cfg)["moved_files_found"] == 0


def test_prune_forgets_only_labels_whose_file_is_gone_for_good(world):
    cfg, root, libp, _ = world
    put(root / "gone.glb", b"g" * 300)
    W.set_metadata(cfg, [{"path": str(root / "gone.glb"), "rating": 3, "color": "green"}], dry_run=False)
    os.remove(root / "gone.glb")                                                       # deleted outside the app, no copy anywhere
    (root / "new").mkdir()
    shutil.move(str(root / "chair.glb"), str(root / "new" / "chair.glb"))                # moved: must be kept for relink
    before = libp.read_bytes()
    r = W.prune_library(cfg)
    assert r["dry_run"] and r["forgotten_entries"] == 1 and r["entries"][0]["was"].endswith("gone.glb")
    assert any("relink" in k["why"] for k in r["kept"]) and libp.read_bytes() == before
    r = W.prune_library(cfg, dry_run=False)
    assert r["applied"] == 1 and os.path.exists(r["backup"]) and "prune" in open(r["audit_log"]).read()
    d = read_lib(libp)["files"]
    assert "models/gone.glb" not in d and "models/chair.glb" in d                      # the moved one is still there to relink
    assert W.relink_library(cfg, dry_run=False)["applied"] == 1


def test_prune_keeps_entries_it_cannot_check_and_refuses_off(world):
    cfg, root, libp, _ = world
    d = read_lib(libp)
    d["files"]["models/nofp.glb"] = {"rating": 2}                                      # no fingerprint: cannot be told from a moved file
    libp.write_text(json.dumps(d), encoding="utf-8")
    A.LIB_CACHE.clear()
    r = W.prune_library(cfg, dry_run=False)
    assert r["forgotten_entries"] == 0 and any(k["was"].endswith("nofp.glb") for k in r["kept"])
    assert "models/nofp.glb" in read_lib(libp)["files"]
    cfg.allow_library_write = False
    with pytest.raises(ToolError, match="allow-library-write"):
        W.prune_library(cfg)


def test_prune_does_nothing_when_the_search_did_not_finish(world, monkeypatch):
    cfg, root, libp, _ = world
    os.remove(root / "chair.glb")
    real = A.scan
    monkeypatch.setattr(A, "scan", lambda *a, **k: (real(*a, **k)[0], True))
    before = libp.read_bytes()
    with pytest.raises(ToolError, match="did not finish"):
        W.prune_library(cfg, dry_run=False)
    assert libp.read_bytes() == before


def test_merge_tags_off_by_default(world):
    cfg, root, libp, _ = world
    cfg.allow_library_write = False
    with pytest.raises(ToolError, match="allow-library-write"):
        W.merge_tags(cfg, "furniture", "wood")


def test_merge_tags_preview_changes_nothing(world):
    cfg, root, libp, _ = world
    before = libp.read_bytes()
    r = W.merge_tags(cfg, "FURNITURE", "wood")                          # matched without regard to case
    assert r["dry_run"] and r["files_with_tag"] == 1 and r["to_change"] == 1
    row = r["changes"][0]
    assert row["before"] == ["furniture"] and row["after"] == ["wood"]
    assert libp.read_bytes() == before
    assert os.listdir(cfg.out) == []                                    # no backup or log for a preview


def test_merge_tags_applies_renames_across_files_and_backs_up(world):
    cfg, root, libp, _ = world
    W.set_metadata(cfg, [{"path": str(root / "table.fbx"), "set_tags": ["furniture", "oak"]}], dry_run=False)
    old = libp.read_bytes()
    r = W.merge_tags(cfg, "furniture", "wood", dry_run=False)
    assert r["applied"] == 2
    d = read_lib(libp)["files"]
    assert d["models/chair.glb"]["tags"] == ["wood"]
    assert d["models/table.fbx"]["tags"] == ["wood", "oak"]             # table already had "furniture": renamed in place
    assert open(r["backup"], "rb").read() == old
    line = json.loads(open(r["audit_log"], encoding="utf-8").read().splitlines()[-1])
    assert line["tool"] == "gleek_merge_tags" and len(line["changes"]) == 2
    A.LIB_CACHE.clear()
    assert A.find_models(cfg, query="tag:wood")["total"] == 2


def test_merge_tags_drops_the_old_tag_when_the_new_one_is_already_there(world):
    cfg, root, libp, _ = world
    W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "add_tags": ["wood"]}], dry_run=False)  # now ["furniture", "wood"]
    r = W.merge_tags(cfg, "furniture", "wood", dry_run=False)
    assert r["applied"] == 1
    assert read_lib(libp)["files"]["models/chair.glb"]["tags"] == ["wood"]      # no duplicate


def test_merge_tags_case_only_fix_does_not_reorder(world):
    cfg, root, libp, _ = world
    W.set_metadata(cfg, [{"path": str(root / "chair.glb"), "set_tags": ["old", "furniture"]}], dry_run=False)
    r = W.merge_tags(cfg, "FURNITURE", "Furniture", dry_run=False)
    assert r["applied"] == 1
    assert read_lib(libp)["files"]["models/chair.glb"]["tags"] == ["old", "Furniture"]           # position kept


def test_merge_tags_nothing_to_change_when_no_file_has_the_tag(world):
    cfg, root, libp, _ = world
    r = W.merge_tags(cfg, "nonexistent", "wood", dry_run=False)
    assert r["to_change"] == 0 and "applied" not in r and os.listdir(cfg.out) == []


@pytest.mark.parametrize("old, new, why", [
    ("", "wood", "real tag"),
    ("furniture", "", "must not be empty"),
    ("furniture", "   ", "must not be empty"),
])
def test_merge_tags_bad_requests_are_refused_and_change_nothing(world, old, new, why):
    cfg, root, libp, _ = world
    before = libp.read_bytes()
    with pytest.raises(ToolError, match=why):
        W.merge_tags(cfg, old, new, dry_run=False)
    assert libp.read_bytes() == before


def test_merge_tags_validates_dry_run_and_limit(world):
    cfg, root, libp, _ = world
    with pytest.raises(ToolError, match="dry_run"):
        W.merge_tags(cfg, "furniture", "wood", dry_run="no")
    with pytest.raises(ToolError, match="limit"):
        W.merge_tags(cfg, "furniture", "wood", limit=0)
