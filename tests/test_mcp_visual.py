"""mcp_visual's policy layer: off by default, needs the optional packages, and (with a fake embedder standing in for the
real CLIP model, so the test needs neither torch nor open-clip-torch) builds and searches the index correctly."""
import json
import os

import numpy as np
import pytest

import library as lib_mod
import mcp_assets as A
import mcp_visual as V
import visual_index as vi
from mcp_core import Config, ToolError


def put(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "models"
    rock = put(root / "scan_0047.glb", b"r" * 2000)
    bike = put(root / "scan_0048.glb", b"b" * 3000)
    libp = tmp_path / "gleek3deek-library.json"
    libp.write_text(json.dumps({"gleek3deek_library": 1, "files": {}, "smart_folders": {}, "favourite_folders": []}),
                     encoding="utf-8")
    cfg = Config(roots=[str(root)], out=str(tmp_path / "out"), library=str(libp), allow_visual_index=True)
    os.makedirs(cfg.out, exist_ok=True)
    A.LIB_CACHE.clear()
    return cfg, root, rock, bike, libp


class FakeEmbedder:
    def embed_text(self, text):
        return _vec(text)

    def embed_image(self, path):
        return _vec(os.path.splitext(os.path.basename(path))[0])


def _vec(text, dim=8):
    import hashlib
    h = hashlib.sha256(str(text).encode()).digest()
    v = np.frombuffer((h * ((dim // len(h)) + 1))[:dim * 4], dtype=np.uint8).astype(np.float32).reshape(dim, 4).sum(1)
    v = v - v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


def test_build_is_off_by_default(world):
    cfg, *_ = world
    cfg.allow_visual_index = False
    with pytest.raises(ToolError, match="allow-visual-index"):
        V.visual_index_build(cfg)


def test_build_needs_the_optional_packages(world):
    cfg, *_ = world
    assert not vi.available()                     # true in the test environment: torch/open-clip-torch are not installed
    with pytest.raises(ToolError, match="torch"):
        V.visual_index_build(cfg)


def test_search_needs_the_optional_packages(world):
    cfg, *_ = world
    with pytest.raises(ToolError, match="torch"):
        V.visual_search(cfg, "mossy rock")


def test_search_empty_query_is_refused(world, monkeypatch):
    cfg, *_ = world
    monkeypatch.setattr(vi, "available", lambda: True)
    with pytest.raises(ToolError, match="non-empty"):
        V.visual_search(cfg, "   ")


def test_build_then_search_end_to_end(world, monkeypatch):
    cfg, root, rock, bike, libp = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    monkeypatch.setattr(V, "_render_thumb", lambda cfg, model, out_dir: str(model))  # "thumbnail" is just the model path

    stats = V.visual_index_build(cfg, limit=10)
    assert stats["ok"] is True
    assert stats["embedded"] == 2
    assert stats["total_in_index"] == 2
    assert os.path.isfile(vi.visual_index_path(str(libp)))

    # searching for a phrase that happens to hash close to one file's stem finds that file first
    target_stem = os.path.splitext(os.path.basename(str(rock)))[0]
    result = V.visual_search(cfg, target_stem)
    assert result["ok"] is True
    assert result["total"] >= 1
    assert result["models"][0]["path"] == str(rock)

    # calling build again embeds nothing new (both models already indexed)
    again = V.visual_index_build(cfg, limit=10)
    assert again["embedded"] == 0
    assert again["total_in_index"] == 2


def test_search_before_any_build_says_so(world, monkeypatch):
    cfg, *_ = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    result = V.visual_search(cfg, "mossy rock")
    assert result["ok"] is True
    assert result["total"] == 0
    assert "gleek_visual_index_build" in result["message"]


def test_search_is_scoped_to_the_allowed_folder(world, monkeypatch, tmp_path):
    cfg, root, rock, bike, libp = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("outside", _vec("outside"), str(tmp_path / "elsewhere" / "other.glb"))   # never under cfg.roots
    idx.set("inside", _vec("inside"), str(rock))
    idx.save()

    result = V.visual_search(cfg, "inside")
    paths = [m["path"] for m in result["models"]]
    assert str(rock) in paths
    assert not any("elsewhere" in p for p in paths)


def test_a_folder_scoped_build_does_not_drop_entries_from_other_folders(world, monkeypatch):
    """Regression: calling visual_index_build(folder=X) where X's own models are already fully indexed used to run
    drop_missing() against X's (narrow) candidate list, so every entry indexed from outside X looked "missing" and
    got deleted — wiping out the rest of the index on an otherwise ordinary, already-complete scoped call."""
    cfg, root, rock, bike, libp = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    monkeypatch.setattr(V, "_render_thumb", lambda cfg, model, out_dir: str(model))

    sub = put(root / "subfolder" / "widget.glb", b"w" * 1000)
    stats = V.visual_index_build(cfg, limit=10)                 # indexes rock, bike and subfolder/widget.glb
    assert stats["embedded"] == 3
    assert stats["total_in_index"] == 3

    # a second call scoped to the (already fully-indexed) subfolder alone must not touch the other two entries
    scoped = V.visual_index_build(cfg, folder=str(root / "subfolder"), limit=10)
    assert scoped["message"] == "every model already has an up to date entry"
    assert scoped["total_in_index"] == 3
    assert scoped.get("dropped_stale", 0) == 0

    result = V.visual_search(cfg, os.path.splitext(os.path.basename(str(rock)))[0])
    paths = [m["path"] for m in result["models"]]
    assert str(rock) in paths and str(bike) in paths and str(sub) in paths


def test_build_refreshes_the_stored_path_of_a_renamed_model(world, monkeypatch):
    """Regression: a renamed/moved model keeps its content_id (same content), so it was always treated as
    "already indexed" and excluded from the pending list -- meaning nothing ever refreshed its stored path, even
    on repeated rebuilds, and a stale path makes visual_search silently drop it (it skips any hit whose stored
    path is no longer a file)."""
    cfg, root, rock, bike, libp = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    monkeypatch.setattr(V, "_render_thumb", lambda cfg, model, out_dir: str(model))

    V.visual_index_build(cfg, limit=10)                             # indexes rock and bike at their original paths
    cid = lib_mod.fingerprint(str(rock))

    renamed = root / "renamed_rock.glb"
    os.rename(rock, renamed)

    # before a rebuild, searching still returns the stale path, and it's filtered out as "not a file"
    stale = V.visual_search(cfg, os.path.splitext(os.path.basename(str(rock)))[0])
    assert str(rock) not in [m["path"] for m in stale["models"]]
    assert str(renamed) not in [m["path"] for m in stale["models"]]

    again = V.visual_index_build(cfg, limit=10)
    assert again["embedded"] == 0                                   # same content_id -- never re-embedded
    assert again["refreshed_paths"] == 1

    idx = vi.VisualIndex.load(vi.visual_index_path(str(libp)))
    assert idx.entries[cid]["path"] == str(renamed)

    found = V.visual_search(cfg, os.path.splitext(os.path.basename(str(rock)))[0])
    assert str(renamed) in [m["path"] for m in found["models"]]


def test_build_refreshes_paths_even_when_nothing_new_is_pending(world, monkeypatch):
    """The "every model already has an up to date entry" early-return branch has to refresh renamed/moved paths
    too, not just the main build path -- a library where nothing is newly pending is exactly the common case for a
    person who just renamed a file and nothing else."""
    cfg, root, rock, bike, libp = world
    monkeypatch.setattr(vi, "available", lambda: True)
    monkeypatch.setattr(vi, "Embedder", FakeEmbedder)
    monkeypatch.setattr(V, "_render_thumb", lambda cfg, model, out_dir: str(model))

    V.visual_index_build(cfg, limit=10)
    cid = lib_mod.fingerprint(str(bike))
    renamed = root / "renamed_bike.glb"
    os.rename(bike, renamed)

    stats = V.visual_index_build(cfg, limit=10)
    assert stats["message"] == "every model already has an up to date entry"
    assert stats["refreshed_paths"] == 1

    idx = vi.VisualIndex.load(vi.visual_index_path(str(libp)))
    assert idx.entries[cid]["path"] == str(renamed)


def _unit(x: float, y: float) -> np.ndarray:
    v = np.array([x, y], dtype=np.float32)
    return v / np.linalg.norm(v)


def test_find_near_duplicates_before_any_build_says_so(world):
    cfg, *_ = world
    result = V.find_near_duplicates(cfg)
    assert result["ok"] is True and result["total"] == 0
    assert "gleek_visual_index_build" in result["message"]


def test_find_near_duplicates_needs_no_optional_packages(world):
    cfg, root, rock, bike, libp = world
    assert not vi.available()                       # true in the test environment: torch/open-clip-torch are not installed
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("rock", _unit(1.0, 0.0), str(rock))
    idx.set("bike", _unit(0.999, 0.0447), str(bike))
    idx.save()
    result = V.find_near_duplicates(cfg)             # no monkeypatching of vi.available/Embedder needed
    assert result["ok"] is True and result["total"] == 1


def test_find_near_duplicates_finds_and_ranks_pairs(world):
    cfg, root, rock, bike, libp = world
    vase = put(root / "scan_0049.glb", b"v" * 1000)
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("rock", _unit(1.0, 0.0), str(rock))
    idx.set("bike", _unit(0.999, 0.0447), str(bike))  # near-identical to rock
    idx.set("vase", _unit(0.0, 1.0), str(vase))       # orthogonal: not a near-duplicate of anything
    idx.save()
    result = V.find_near_duplicates(cfg, min_score=0.97)
    assert result["total"] == 1 and not result["truncated"]
    pair = result["pairs"][0]
    assert {pair["a"], pair["b"]} == {str(rock), str(bike)}
    assert pair["score"] == pytest.approx(0.999, abs=1e-3)
    assert result["scanned"] == 3 and result["index_size"] == 3


def test_find_near_duplicates_respects_min_score(world):
    cfg, root, rock, bike, libp = world
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("rock", _unit(1.0, 0.0), str(rock))
    idx.set("bike", _unit(0.999, 0.0447), str(bike))
    idx.save()
    assert V.find_near_duplicates(cfg, min_score=0.9999)["total"] == 0


def test_find_near_duplicates_is_scoped_to_the_allowed_folder(world, tmp_path):
    cfg, root, rock, bike, libp = world
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("inside", _unit(1.0, 0.0), str(rock))
    outside = put(tmp_path / "elsewhere" / "other.glb")
    idx.set("outside", _unit(0.999, 0.0447), str(outside))    # near-identical to "inside", but outside cfg.roots
    idx.save()
    result = V.find_near_duplicates(cfg)
    assert result["total"] == 0 and result["scanned"] == 1    # the outside entry is never considered


def test_find_near_duplicates_ignores_entries_whose_file_is_gone(world):
    cfg, root, rock, bike, libp = world
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("rock", _unit(1.0, 0.0), str(rock))
    idx.set("gone", _unit(0.999, 0.0447), str(root / "missing.glb"))
    idx.save()
    result = V.find_near_duplicates(cfg)
    assert result["total"] == 0 and result["scanned"] == 1


def test_find_near_duplicates_validates_min_score_and_limit(world):
    cfg, *_ = world
    idx = vi.VisualIndex(vi.visual_index_path(str(cfg.library)))
    idx.set("rock", _unit(1.0, 0.0), "/models/rock.glb")
    idx.set("bike", _unit(0.999, 0.0447), "/models/bike.glb")
    idx.save()
    with pytest.raises(ToolError, match="min_score"):
        V.find_near_duplicates(cfg, min_score=1.5)
    with pytest.raises(ToolError, match="min_score"):
        V.find_near_duplicates(cfg, min_score="high")
    with pytest.raises(ToolError, match="limit"):
        V.find_near_duplicates(cfg, limit=0)
    with pytest.raises(ToolError, match="limit"):
        V.find_near_duplicates(cfg, limit=101)


def test_find_near_duplicates_truncates_to_limit(world):
    cfg, root, rock, bike, libp = world
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    paths = [put(root / f"scan_{i:04d}.glb", bytes([i] * 100)) for i in range(4)]
    for i, p in enumerate(paths):
        idx.set(str(i), _unit(1.0, 0.0), str(p))       # all identical: 6 possible pairs
    idx.save()
    result = V.find_near_duplicates(cfg, limit=2)
    assert result["total"] == 6 and len(result["pairs"]) == 2 and result["truncated"] is True


def test_find_near_duplicates_scan_cap_is_enforced(world, monkeypatch):
    cfg, root, rock, bike, libp = world
    idx = vi.VisualIndex(vi.visual_index_path(str(libp)))
    idx.set("rock", _unit(1.0, 0.0), str(rock))
    idx.set("bike", _unit(0.999, 0.0447), str(bike))
    idx.save()
    monkeypatch.setattr(V, "MAX_DUP_SCAN", 1)
    with pytest.raises(ToolError, match="2 indexed models"):
        V.find_near_duplicates(cfg)
