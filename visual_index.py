"""Local visual search: find a model by what it looks like ("mossy rock", "red bicycle") even when nothing in its name,
tags or notes says so.

A small on-device CLIP-style model turns a picture of a model, and a search phrase, into vectors that land close together
when they mean similar things. Needs the optional `torch` and `open-clip-torch` packages (`install_visual_search.bat` /
`install_visual_search_exe.bat`); Gleek3Deek runs without them, and visual search is simply unavailable until they are
installed. Everything happens on this machine: no picture, thumbnail or search phrase is ever sent anywhere, and nothing
here is used to train any model.

The index is a sidecar JSON file next to the library (`visual_index_path`): one entry per model's content fingerprint
(`library.fingerprint`, the same id `gleek_find_models` and the library already use), holding its embedding vector and the
path it was last seen at. A model keeps its entry across a rename or move (the fingerprint survives those); its content
changing gives it a new fingerprint, so a later build only re-embeds what actually changed.

This module has no Qt and no VTK, and does not import the optional ML packages until `Embedder()` is actually
constructed, so importing it (from the MCP server or the command line) costs nothing when visual search is not in use.
"""
from __future__ import annotations

import json
import os
import time

import numpy as np

CLIP_MODEL = "ViT-B-32"
CLIP_PRETRAINED = "laion2b_s34b_b79k"
THUMB_SIZE = 256                                    # the picture an index entry is built from
INDEX_SUFFIX = ".visual-index.json"


def available() -> bool:
    """Whether the optional embedding packages are installed."""
    try:
        import torch  # noqa: F401
        import open_clip  # noqa: F401
        return True
    except Exception:
        return False


def diagnose() -> str:
    """Why visual search is unavailable: the real error importing torch or open_clip (a DLL-load failure looks
    different from a plain missing package), instead of available()'s plain yes/no. Empty when both import fine."""
    try:
        import torch  # noqa: F401
    except Exception as e:
        return f"import torch failed: {type(e).__name__}: {e}"
    try:
        import open_clip  # noqa: F401
    except Exception as e:
        return f"import open_clip failed: {type(e).__name__}: {e}"
    return ""


def visual_index_path(library_path: str) -> str:
    """The sidecar file for a given library path. Never created or read from anywhere else."""
    return str(library_path) + INDEX_SUFFIX


def inside_any(path: str, roots) -> bool:
    """Whether `path` is one of the folders `roots` or somewhere below one, links resolved. The one test every visual-search caller
    uses. (Comparing with `root + separator` never matches when the root is a whole drive: "D:\\" already ends in one.)"""
    real = os.path.normcase(os.path.realpath(path))
    for r in roots:
        root = os.path.normcase(os.path.realpath(r))
        if real == root or real.startswith(root.rstrip("\\/") + os.sep):
            return True
    return False


class EmbedderUnavailable(RuntimeError):
    """Raised instead of ImportError so callers can give one plain message regardless of which package is missing."""


class Embedder:
    """Loads the CLIP model once (a few seconds, mostly spent reading the weights from disk) and keeps it in memory for
    every embed_image / embed_text call after that. Raises EmbedderUnavailable if the optional packages are missing."""

    def __init__(self):
        # Both must be set before huggingface_hub is imported (transitively, by open_clip below): it reads
        # HF_HUB_VERBOSITY once, at its own import time, to set its logger's level, so setting it any later does not
        # silence the "unauthenticated requests" notice that logger prints (HF_HUB_OFFLINE alone does not silence
        # it either - that one only controls whether a network request is made at all, not what gets logged).
        #
        # That notice turned out to survive this, plus HF_HUB_OFFLINE, plus two different fd-level output redirects
        # (one of which actively broke real search results on Windows - lost output and exit code 1 on a plain,
        # non-redirected run - before being reverted). A byte-level search of every installed package's own source,
        # including hf_xet's compiled .pyd, never found the literal text, so its real origin was never pinned down.
        # HF_XET_LOG_DEST is a real, confirmed-present config knob in hf_xet's binary (unlike the notice text
        # itself) for where it sends its own log output; trying it costs nothing; if it doesn't help, the notice is
        # believed to be harmless console noise and is no longer worth the risk of touching stdout/stderr for.
        os.environ.setdefault("HF_XET_LOG_DEST", "off")
        os.environ.setdefault("HF_HUB_VERBOSITY", "error")
        try:
            import torch
            import open_clip
        except ImportError as e:
            raise EmbedderUnavailable(
                "visual search needs the optional 'torch' and 'open-clip-torch' packages "
                "(run install_visual_search.bat, or install_visual_search_exe.bat for the packaged app)") from e
        self._torch = torch
        # The weights are cached locally after the first run, so there is no real reason to ask the Hugging Face
        # Hub about them again every time. Try fully offline first - matches "nothing leaves this machine" once the
        # cache is warm - and only fall back to a real (one-time) network fetch if nothing is cached yet.
        prev = os.environ.get("HF_HUB_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            model, _, preprocess = open_clip.create_model_and_transforms(CLIP_MODEL, pretrained=CLIP_PRETRAINED)
        except Exception:
            if prev is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = prev
            model, _, preprocess = open_clip.create_model_and_transforms(CLIP_MODEL, pretrained=CLIP_PRETRAINED)
        model.eval()
        self._model = model
        self._preprocess = preprocess
        self._tokenizer = open_clip.get_tokenizer(CLIP_MODEL)

    def embed_image(self, path: str) -> np.ndarray:
        """A unit-length vector for the picture at `path` (any format Pillow reads)."""
        from PIL import Image
        with Image.open(path) as im:
            tensor = self._preprocess(im.convert("RGB")).unsqueeze(0)
        with self._torch.no_grad():
            feat = self._model.encode_image(tensor)
            feat = feat / feat.norm(dim=-1, keepdim=True)
        return feat[0].cpu().numpy().astype(np.float32)

    def embed_text(self, text: str) -> np.ndarray:
        """A unit-length vector for a search phrase, directly comparable to embed_image's vectors (cosine similarity)."""
        tokens = self._tokenizer([text])
        with self._torch.no_grad():
            feat = self._model.encode_text(tokens)
            feat = feat / feat.norm(dim=-1, keepdim=True)
        return feat[0].cpu().numpy().astype(np.float32)


class VisualIndex:
    """content id -> {"vector": [float, ...], "path": last known absolute path, "built": when embedded}. Vectors are
    stored pre-normalised (unit length), so a search is a plain dot product, no division needed at search time."""

    def __init__(self, path: str):
        self.path = path
        self.model = CLIP_MODEL
        self.entries: dict = {}
        self.unread = ""                           # "locked" or "damaged" when the file is there but could not be read

    @classmethod
    def load(cls, path: str) -> "VisualIndex":
        self = cls(path)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and d.get("gleek3deek_visual_index") == 1:
                    self.model = str(d.get("model") or CLIP_MODEL)
                    for cid, e in (d.get("entries") or {}).items():
                        if isinstance(e, dict) and isinstance(e.get("vector"), list) and e["vector"]:
                            self.entries[str(cid)] = {"vector": [float(x) for x in e["vector"]],
                                                       "path": str(e.get("path") or ""),
                                                       "built": str(e.get("built") or "")}
                else:
                    self.unread = "damaged"
            except OSError:
                self.unread = "locked"
            except (ValueError, TypeError, AttributeError):
                self.unread = "damaged"            # treated as empty; build() repopulates it, and save() keeps the old file
        return self

    def save(self):
        """Write the index. Raises OSError when the file on disk could not be opened at load: this index then only looks empty, and
        writing it would throw away every vector already there."""
        if self.unread == "locked":
            raise OSError(f"{self.path} could not be read earlier, so it was not overwritten: try again")
        if self.unread == "damaged" and os.path.isfile(self.path):
            os.replace(self.path, f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
        self.unread = ""
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"gleek3deek_visual_index": 1, "model": self.model,
                       "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "entries": self.entries}, f)
        os.replace(tmp, self.path)

    def __len__(self):
        return len(self.entries)

    def set(self, content_id: str, vector: np.ndarray, path: str):
        self.entries[str(content_id)] = {"vector": [round(float(x), 6) for x in np.asarray(vector).tolist()],
                                          "path": path, "built": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def refresh_paths(self, models) -> int:
        """Update the stored path of entries already in the index whose model was renamed or moved since it was last
        seen (same content, so the same content_id, just a different path). `models` is the same (path, content_id)
        pairs build_or_update takes; only ids already present are touched -- a not-yet-indexed model is left for
        build_or_update to embed, never added here. Without this, an already-indexed model's stored path goes stale
        the moment it's renamed or moved, which silently drops it out of search results (visual_search skips any hit
        whose stored path is no longer a file) even though its embedding is still perfectly valid; being "already
        indexed" by content_id is also exactly why a plain rebuild alone was never enough to fix it, since nothing
        before this treated an existing entry's path as something that could go stale. Returns how many were updated."""
        updated = 0
        current = {(str(content_id), path) for path, content_id in models}
        for path, content_id in models:
            cid = str(content_id)
            entry = self.entries.get(cid)
            # identical copies share one id: the entry is only out of date when none of them is at the path it holds
            if entry is not None and entry.get("path") != path and (cid, entry.get("path")) not in current:
                entry["path"] = path
                updated += 1
        return updated

    def drop_missing(self, keep_ids) -> int:
        """Remove entries whose id is no longer in `keep_ids` (a model deleted or changed since it was indexed).
        Returns how many were removed. `keep_ids` must cover the WHOLE index's scope (every root it was ever built
        from): a narrower, folder-scoped `keep_ids` would make every entry from outside that folder look "missing"
        and delete it. For a scan limited to specific folders, use drop_missing_in_scope instead."""
        keep = set(keep_ids)
        gone = [k for k in self.entries if k not in keep]
        for k in gone:
            del self.entries[k]
        return len(gone)

    def drop_missing_in_scope(self, keep_ids, roots) -> int:
        """Like drop_missing, but only ever considers entries whose own path falls under one of `roots` for removal:
        safe to call after a scan limited to those folders, since an entry from outside them was never a candidate
        the scan could have found in the first place, "missing" or not. Returns how many were removed."""
        keep = set(keep_ids)
        gone = [k for k, e in self.entries.items() if k not in keep and inside_any(e.get("path", ""), roots)]
        for k in gone:
            del self.entries[k]
        return len(gone)

    def leftovers(self, files, roots, fingerprint) -> tuple:
        """Entries under `roots` whose model is not where it was: ([(id, old path, new path)], [(id, old path)]), the ones found
        elsewhere by content and the ones that are gone. `files` is a complete scan of `roots` as (path, size, ...); an entry from
        outside them is left alone, because the scan could not have found its model. Changes nothing."""
        by_size: dict = {}
        for f in files:
            by_size.setdefault(str(f[1]), []).append(f[0])
        moved, gone = [], []
        for cid, e in self.entries.items():
            path = e.get("path", "")
            if not path or os.path.isfile(path) or not inside_any(path, roots):
                continue
            new = next((p for p in by_size.get(cid.split(":", 1)[0], []) if fingerprint(p) == cid), None)
            if new:
                moved.append((cid, path, new))
            else:
                gone.append((cid, path))
        return moved, gone

    def near_duplicate_pairs(self, ids=None, min_score: float = 0.97, max_pairs: int = 2000) -> list:
        """Every pair of entries (optionally restricted to `ids`, else the whole index) whose vectors are at least
        `min_score` similar by cosine similarity, best (most similar) first, as (score, content_id_a, content_id_b).
        A thumbnail-similarity hint for near-duplicate variants (re-exports, texture swaps) that a byte-for-byte
        content check misses -- never a verdict, and nothing here changes the index or any file.

        O(n^2) in the number of entries considered, so very large scopes should stay off a single call (callers are
        expected to cap how many entries they pass in). `max_pairs` is a safety valve, not a normal limit: once that
        many qualifying pairs are found the scan stops looking at more, so with a very low `min_score` on a large
        index the result can be an arbitrary subset rather than the true best matches -- narrow `min_score` or `ids`
        instead of relying on it."""
        keys = [k for k in (ids if ids is not None else self.entries) if k in self.entries]
        if len(keys) < 2:
            return []
        mat = np.asarray([self.entries[k]["vector"] for k in keys], dtype=np.float32)
        sims = mat @ mat.T
        n = len(keys)
        pairs = []
        for i in range(n):
            for j in range(i + 1, n):
                s = float(sims[i, j])
                if s >= min_score:
                    pairs.append((s, keys[i], keys[j]))
                    if len(pairs) >= max(0, int(max_pairs)):
                        pairs.sort(key=lambda t: -t[0])
                        return pairs
        pairs.sort(key=lambda t: -t[0])
        return pairs

    def search(self, query_vector: np.ndarray, top: int = 20, min_score: float | None = None) -> list:
        """The `top` entries closest to `query_vector` by cosine similarity, as (content_id, score, path), best
        first."""
        if not self.entries:
            return []
        ids = list(self.entries)
        mat = np.asarray([self.entries[i]["vector"] for i in ids], dtype=np.float32)
        scores = mat @ np.asarray(query_vector, dtype=np.float32)
        order = np.argsort(-scores)
        out = []
        for i in order:
            s = float(scores[i])
            if min_score is not None and s < min_score:
                break                               # order is descending, so every later score is lower still
            out.append((ids[i], s, self.entries[ids[i]]["path"]))
            if len(out) >= max(0, int(top)):
                break
        return out


def build_or_update(models: list, index: VisualIndex, embedder: Embedder, render_thumb, progress=None,
                     deadline: float | None = None) -> dict:
    """Embed every model in `models` (a list of (path, content_id) pairs) that is not already in `index`.

    render_thumb(path) -> picture_path renders (or finds a cached) thumbnail for one model and returns its file path, or
    raises / returns None if the model could not be rendered. progress(done, total, path), if given, is called before each
    model. deadline (time.time()-style) stops the run early, leaving the rest for a later call; already-embedded models
    are never redone, so repeated short calls make steady progress on a big library.

    Returns counts: candidates (models passed in), pending_before (not yet indexed), embedded, failed, stopped_early,
    total_in_index (after this call)."""
    todo = [(p, cid) for p, cid in models if cid not in index.entries]
    embedded = failed = 0
    stopped_early = False
    for i, (path, cid) in enumerate(todo):
        if deadline is not None and time.time() > deadline:
            stopped_early = True
            break
        if progress:
            progress(i, len(todo), path)
        thumb = None
        try:
            thumb = render_thumb(path)
            if not thumb or not os.path.isfile(thumb):
                failed += 1
                continue
            vec = embedder.embed_image(thumb)
            index.set(cid, vec, path)
            embedded += 1
        except Exception:
            failed += 1
        finally:
            # The thumbnail is scratch: only its embedding vector is kept (in `index`). Removing it here, rather than
            # leaving it for the caller's out-folder to go empty on its own, is what actually makes that happen --
            # a folder that still holds every rendered PNG never goes empty, so it never gets cleaned up. Never the
            # model itself, though: render_thumb is a render step in real use, but a stand-in (or a future caller)
            # could plausibly hand back the model's own path unchanged, and that must never be removed.
            if thumb and os.path.abspath(thumb) != os.path.abspath(path):
                try:
                    os.remove(thumb)
                except OSError:
                    pass
    return {"candidates": len(models), "pending_before": len(todo), "embedded": embedded, "failed": failed,
            "stopped_early": stopped_early, "total_in_index": len(index.entries)}
