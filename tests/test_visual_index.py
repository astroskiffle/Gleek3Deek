"""The visual-search core (no Qt, no real ML package needed): the index file, cosine search, and build_or_update's
bookkeeping. A tiny deterministic FakeEmbedder stands in for the real CLIP model, so these tests run without torch or
open-clip-torch installed, the same way the app itself does when those optional packages are missing."""
import hashlib
import sys

import numpy as np
import pytest

import visual_index as vi


def _vec(text: str, dim: int = 8) -> np.ndarray:
    """A deterministic, unit-length vector from a string: close for similar strings, far for different ones, with no ML
    package involved."""
    h = hashlib.sha256(text.encode()).digest()
    v = np.frombuffer((h * ((dim // len(h)) + 1))[:dim * 4], dtype=np.uint8).astype(np.float32).reshape(dim, 4).sum(1)
    v = v - v.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


class FakeEmbedder:
    """embed_text("mossy rock") and embed_image of a file whose stem is "mossy_rock" land on the same vector, so a
    search for one phrase finds the thumbnail named after it, without ever loading a real model."""

    def embed_text(self, text: str) -> np.ndarray:
        return _vec(text.lower().replace(" ", "_"))

    def embed_image(self, path: str) -> np.ndarray:
        import os
        stem = os.path.splitext(os.path.basename(path))[0]
        return _vec(stem)


def test_available_is_false_without_the_optional_packages():
    # torch / open-clip-torch are not installed in the test environment, which is exactly the "not installed" case
    # the app itself must handle gracefully (visual search simply unavailable, nothing else breaks).
    assert vi.available() is False


def test_diagnose_names_the_real_import_error():
    # In the test environment torch itself is missing, so diagnose() should name that import, not open_clip's.
    detail = vi.diagnose()
    assert "import torch failed" in detail


def test_diagnose_is_empty_when_everything_imports(monkeypatch):
    import types
    monkeypatch.setitem(__import__("sys").modules, "torch", types.ModuleType("torch"))
    monkeypatch.setitem(__import__("sys").modules, "open_clip", types.ModuleType("open_clip"))
    assert vi.diagnose() == ""


def test_embedder_tries_offline_before_touching_the_network(monkeypatch):
    # Once the weights are cached, Embedder() should ask open_clip for them with HF_HUB_OFFLINE set (silent, no
    # network, and consistent with "nothing leaves this machine"), and only retry without it - a real, one-time
    # network fetch - if the offline attempt fails because nothing is cached yet.
    import os
    import sys
    import types

    calls = []

    class FakeModel:
        def eval(self):
            return self

    def fake_create_model_and_transforms(model, pretrained):
        calls.append(os.environ.get("HF_HUB_OFFLINE"))
        if len(calls) == 1:
            raise OSError("not cached locally")          # simulates a cold cache: offline attempt must fail first
        return FakeModel(), None, object()

    fake_torch = types.ModuleType("torch")
    fake_torch.no_grad = lambda: __import__("contextlib").nullcontext()
    fake_open_clip = types.ModuleType("open_clip")
    fake_open_clip.create_model_and_transforms = fake_create_model_and_transforms
    fake_open_clip.get_tokenizer = lambda model: object()

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "open_clip", fake_open_clip)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("HF_HUB_VERBOSITY", raising=False)

    vi.Embedder()

    assert calls == ["1", None]                          # first attempt offline, second attempt (the fallback) not
    assert "HF_HUB_OFFLINE" not in os.environ             # restored to how it was (unset) once the fallback ran
    # HF_HUB_VERBOSITY silences huggingface_hub's own "unauthenticated requests" log notice; HF_HUB_OFFLINE alone
    # does not touch what gets logged, only whether a network request is made.
    assert os.environ.get("HF_HUB_VERBOSITY") == "error"


def test_embedder_does_not_override_an_hf_hub_verbosity_the_person_already_set(monkeypatch):
    import os
    import sys
    import types

    class FakeModel:
        def eval(self):
            return self

    fake_torch = types.ModuleType("torch")
    fake_torch.no_grad = lambda: __import__("contextlib").nullcontext()
    fake_open_clip = types.ModuleType("open_clip")
    fake_open_clip.create_model_and_transforms = lambda model, pretrained: (FakeModel(), None, object())
    fake_open_clip.get_tokenizer = lambda model: object()

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "open_clip", fake_open_clip)
    monkeypatch.setenv("HF_HUB_VERBOSITY", "debug")

    vi.Embedder()

    assert os.environ.get("HF_HUB_VERBOSITY") == "debug"


def test_index_save_and_load_roundtrip(tmp_path):
    p = str(tmp_path / "lib.json.visual-index.json")
    idx = vi.VisualIndex(p)
    idx.set("abc123", _vec("mossy_rock"), "/models/mossy_rock.glb")
    idx.set("def456", _vec("red_bicycle"), "/models/red_bicycle.glb")
    idx.save()

    again = vi.VisualIndex.load(p)
    assert len(again) == 2
    assert again.entries["abc123"]["path"] == "/models/mossy_rock.glb"
    assert again.model == vi.CLIP_MODEL


def test_load_of_missing_or_damaged_file_is_an_empty_index(tmp_path):
    missing = vi.VisualIndex.load(str(tmp_path / "nope.visual-index.json"))
    assert len(missing) == 0

    bad = tmp_path / "bad.visual-index.json"
    bad.write_text("not json at all {{{", encoding="utf-8")
    loaded = vi.VisualIndex.load(str(bad))
    assert len(loaded) == 0


def test_search_ranks_the_closest_vector_first(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("rock", _vec("mossy_rock"), "/models/rock.glb")
    idx.set("bike", _vec("red_bicycle"), "/models/bike.glb")
    idx.set("vase", _vec("cracked_vase"), "/models/vase.glb")

    hits = idx.search(_vec("mossy_rock"), top=3)
    assert hits[0][0] == "rock"
    assert hits[0][1] == pytest.approx(1.0, abs=1e-6)       # identical vector: perfect cosine similarity
    assert [h[0] for h in hits] == ["rock", "bike", "vase"] or hits[0][0] == "rock"


def test_search_on_an_empty_index_returns_nothing(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    assert idx.search(_vec("anything"), top=5) == []


def test_search_min_score_drops_weak_matches(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("rock", _vec("mossy_rock"), "/models/rock.glb")
    idx.set("bike", _vec("red_bicycle"), "/models/bike.glb")
    hits = idx.search(_vec("mossy_rock"), top=5, min_score=0.99)
    assert [h[0] for h in hits] == ["rock"]                 # only the identical vector clears a 0.99 bar


def _unit(x: float, y: float) -> np.ndarray:
    v = np.array([x, y], dtype=np.float32)
    return v / np.linalg.norm(v)


def test_near_duplicate_pairs_finds_only_close_vectors(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _unit(1.0, 0.0), "/models/a.glb")
    idx.set("b", _unit(0.999, 0.0447), "/models/b.glb")       # cosine similarity with a: ~0.999
    idx.set("c", _unit(0.0, 1.0), "/models/c.glb")            # orthogonal to both: cosine 0.0
    pairs = idx.near_duplicate_pairs(min_score=0.97)
    assert len(pairs) == 1
    score, p, q = pairs[0]
    assert {p, q} == {"a", "b"}
    assert score == pytest.approx(0.999, abs=1e-3)


def test_near_duplicate_pairs_respects_min_score(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _unit(1.0, 0.0), "/models/a.glb")
    idx.set("b", _unit(0.999, 0.0447), "/models/b.glb")
    assert idx.near_duplicate_pairs(min_score=0.9999) == []


def test_near_duplicate_pairs_can_be_restricted_to_some_ids(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _unit(1.0, 0.0), "/models/a.glb")
    idx.set("b", _unit(0.999, 0.0447), "/models/b.glb")
    assert idx.near_duplicate_pairs(ids=["a"], min_score=0.9) == []       # fewer than two entries in scope
    assert idx.near_duplicate_pairs(ids=["a", "nonexistent"], min_score=0.9) == []


def test_near_duplicate_pairs_on_fewer_than_two_entries_is_empty(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    assert idx.near_duplicate_pairs() == []
    idx.set("a", _unit(1.0, 0.0), "/models/a.glb")
    assert idx.near_duplicate_pairs(min_score=-1.0) == []


def test_near_duplicate_pairs_ranks_best_first(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _unit(1.0, 0.0), "/models/a.glb")
    idx.set("b", _unit(0.999, 0.0447), "/models/b.glb")       # ~0.999 with a
    idx.set("c", _unit(0.98, 0.1989), "/models/c.glb")        # ~0.98 with a
    pairs = idx.near_duplicate_pairs(min_score=0.9)
    assert [round(s, 2) for s, _, _ in pairs] == sorted((round(s, 2) for s, _, _ in pairs), reverse=True)
    assert pairs[0][0] > pairs[-1][0]


def test_near_duplicate_pairs_max_pairs_is_a_safety_valve(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    for i in range(6):                                        # 15 possible pairs, all identical (score 1.0)
        idx.set(str(i), _unit(1.0, 0.0), f"/models/{i}.glb")
    pairs = idx.near_duplicate_pairs(min_score=0.9, max_pairs=3)
    assert len(pairs) == 3
    assert all(s == pytest.approx(1.0) for s, _, _ in pairs)


def test_drop_missing_removes_only_the_stale_entries(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _vec("a"), "/models/a.glb")
    idx.set("b", _vec("b"), "/models/b.glb")
    removed = idx.drop_missing(["a"])
    assert removed == 1
    assert set(idx.entries) == {"a"}


def test_drop_missing_in_scope_leaves_entries_outside_the_scanned_roots_alone(tmp_path):
    # Regression: an entry from outside the scanned roots must never be touched, "missing" or not - it was never a
    # candidate the scan could have found in the first place.
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    inside = tmp_path / "scanned"
    inside.mkdir()
    idx.set("stays_a", _vec("a"), str(inside / "a.glb"))          # inside the scanned root, still present -> kept
    idx.set("gone_b", _vec("b"), str(inside / "b.glb"))           # inside the scanned root, no longer found -> dropped
    idx.set("outside_c", _vec("c"), str(tmp_path / "elsewhere" / "c.glb"))  # outside the scanned root -> untouched

    removed = idx.drop_missing_in_scope(["stays_a"], [str(inside)])
    assert removed == 1
    assert set(idx.entries) == {"stays_a", "outside_c"}


def test_refresh_paths_updates_an_already_indexed_entry_moved_to_a_new_path(tmp_path):
    # Regression: renaming or moving a model keeps its content_id (same content), so it was always treated as
    # "already indexed" and silently skipped by build_or_update/the pending calculation -- meaning its stored path
    # never got refreshed by anything, even repeated rebuilds, and a stale path makes visual_search filter the hit
    # out entirely (it skips anything whose stored path is no longer a file).
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _vec("a"), "/models/old_name.glb")
    updated = idx.refresh_paths([("/models/new_name.glb", "a")])
    assert updated == 1
    assert idx.entries["a"]["path"] == "/models/new_name.glb"


def test_refresh_paths_leaves_an_unchanged_path_alone(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _vec("a"), "/models/a.glb")
    updated = idx.refresh_paths([("/models/a.glb", "a")])
    assert updated == 0
    assert idx.entries["a"]["path"] == "/models/a.glb"


def test_refresh_paths_never_adds_a_not_yet_indexed_model(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    updated = idx.refresh_paths([("/models/new.glb", "never_seen")])
    assert updated == 0
    assert "never_seen" not in idx.entries


def test_refresh_paths_only_touches_ids_it_was_given(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("a", _vec("a"), "/models/old_a.glb")
    idx.set("b", _vec("b"), "/models/b.glb")                     # not passed in -- must be left alone
    idx.refresh_paths([("/models/new_a.glb", "a")])
    assert idx.entries["a"]["path"] == "/models/new_a.glb"
    assert idx.entries["b"]["path"] == "/models/b.glb"


def test_embedder_sets_hf_xet_log_dest_off_by_default(monkeypatch):
    # A fd-level redirect of the "unauthenticated requests" notice was tried and reverted: it actively broke real
    # search results on Windows (lost output, exit code 1, on a plain non-redirected run) for a cosmetic warning
    # that never stopped search from working correctly even while it was visible. HF_XET_LOG_DEST is a real,
    # confirmed-present config knob in hf_xet's own compiled binary for where it sends its log output - unlike the
    # fd redirect, setting it touches no stream or file descriptor, so it carries none of that risk either way.
    import os
    import sys
    import types

    class FakeModel:
        def eval(self):
            return self

    fake_torch = types.ModuleType("torch")
    fake_torch.no_grad = lambda: __import__("contextlib").nullcontext()
    fake_open_clip = types.ModuleType("open_clip")
    fake_open_clip.create_model_and_transforms = lambda model, pretrained: (FakeModel(), None, object())
    fake_open_clip.get_tokenizer = lambda model: object()

    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setitem(sys.modules, "open_clip", fake_open_clip)
    monkeypatch.delenv("HF_XET_LOG_DEST", raising=False)

    vi.Embedder()

    assert os.environ.get("HF_XET_LOG_DEST") == "off"


def test_build_or_update_only_embeds_pending_models(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    idx.set("already", _vec("already"), "/models/already.glb")
    thumb = tmp_path / "mossy_rock.png"
    thumb.write_bytes(b"not a real picture, just a stand-in file")
    models = [("/models/already.glb", "already"), ("/models/mossy_rock.glb", "new1")]

    stats = vi.build_or_update(models, idx, FakeEmbedder(), render_thumb=lambda p: str(thumb))
    assert stats["candidates"] == 2
    assert stats["pending_before"] == 1
    assert stats["embedded"] == 1
    assert stats["total_in_index"] == 2
    assert "new1" in idx.entries


def test_build_or_update_deletes_the_thumbnail_after_embedding(tmp_path, monkeypatch):
    """Regression: the thumbnail is scratch -- render_thumb's caller (gleek_visual_index_build) only kept the
    embedding vector, but nothing ever removed the rendered PNG itself, so its output folder never went empty and
    every batch call left its thumbnails behind for good."""
    import os
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    thumb = tmp_path / "mossy_rock.png"
    thumb.write_bytes(b"not a real picture, just a stand-in file")
    models = [("/models/mossy_rock.glb", "new1")]

    stats = vi.build_or_update(models, idx, FakeEmbedder(), render_thumb=lambda p: str(thumb))
    assert stats["embedded"] == 1
    assert not thumb.exists()                          # the thumbnail is gone once it's been embedded...
    assert "new1" in idx.entries                        # ...but its vector is kept


def test_build_or_update_deletes_the_thumbnail_even_when_embedding_fails(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    thumb = tmp_path / "broken.png"
    thumb.write_bytes(b"stand-in file")
    models = [("/models/broken.glb", "broken")]

    class ExplodingEmbedder:
        def embed_image(self, path):
            raise RuntimeError("boom")

    stats = vi.build_or_update(models, idx, ExplodingEmbedder(), render_thumb=lambda p: str(thumb))
    assert stats["failed"] == 1
    assert not thumb.exists()                           # still cleaned up, even though the embed itself blew up


def test_build_or_update_never_deletes_the_model_itself(tmp_path):
    """A render_thumb that hands back the model's own path unchanged (real code never does, but a caller could)
    must never have that file removed -- only a thumbnail distinct from the model is scratch."""
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    model = tmp_path / "widget.glb"
    model.write_bytes(b"the actual model, not a thumbnail")
    models = [(str(model), "widget")]

    stats = vi.build_or_update(models, idx, FakeEmbedder(), render_thumb=lambda p: p)
    assert stats["embedded"] == 1
    assert model.exists()                                # still there
    assert "widget" in idx.entries


def test_build_or_update_counts_render_failures(tmp_path):
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    thumb = tmp_path / "ok.png"
    thumb.write_bytes(b"stand-in file")
    models = [("/models/ok.glb", "ok"), ("/models/broken.glb", "broken")]

    def render_thumb(path):
        return None if "broken" in path else str(thumb)

    stats = vi.build_or_update(models, idx, FakeEmbedder(), render_thumb)
    assert stats["embedded"] == 1
    assert stats["failed"] == 1
    assert "ok" in idx.entries and "broken" not in idx.entries


def test_build_or_update_respects_the_deadline(tmp_path):
    import time
    idx = vi.VisualIndex(str(tmp_path / "x.visual-index.json"))
    models = [(f"/models/m{i}.glb", f"id{i}") for i in range(5)]

    stats = vi.build_or_update(models, idx, FakeEmbedder(), render_thumb=lambda p: p, deadline=time.time() - 1)
    assert stats["stopped_early"] is True
    assert stats["embedded"] == 0


def test_visual_index_path_is_a_sidecar_of_the_library():
    assert vi.visual_index_path("/x/gleek3deek-library.json") == "/x/gleek3deek-library.json.visual-index.json"
