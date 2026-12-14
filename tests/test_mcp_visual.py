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
