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

import contextlib
import json
import os
import sys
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


class EmbedderUnavailable(RuntimeError):
    """Raised instead of ImportError so callers can give one plain message regardless of which package is missing."""


# One specific notice ("You are sending unauthenticated requests to the HF Hub...") kept surviving three targeted
# fixes: HF_HUB_OFFLINE, then HF_HUB_VERBOSITY, then wrapping sys.stdout/sys.stderr (both the model-loading call and,
# once that alone turned out not to be enough, every embed_image/embed_text call too). A search of the installed
# huggingface_hub, hf_xet, open_clip and timm packages' own source (including hf_xet's compiled .pyd, byte-searched
# directly, not just grepped as text) never turned up the literal notice text either. Confirmed by redirecting the
# whole process's stdout/stderr to files (`... 1>out.txt 2>err.txt`): the notice vanished from the console and
# showed up in one of the files - so it IS a plain write to the real OS file descriptor, just not through Python's
# sys.stdout/sys.stderr objects, which a Python-level wrap can't see - almost certainly a compiled extension (open
# question which one) using its own C/Rust-level stdio handle that happens to share the same underlying fd 1/2 but
# bypasses Python's io layer entirely. The only thing guaranteed to see a write like that is the file descriptor
# itself, so redirect fd 1 and 2 through a pipe for this window, with a background thread copying every other line
# straight through to the real descriptors - this still works from inside the MCP server (whose JSON-RPC runs over
# stdio) as well as the CLI, since nothing else written during the window is lost, only the one matching line.
_SILENCED_SUBSTRINGS = ("sending unauthenticated requests", "unauthenticated requests to the HF Hub")


def _pump_filtered(read_fd: int, real_fd: int) -> None:
    buf = b""
    try:
        while True:
            try:
                chunk = os.read(read_fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace")
                if not any(marker in text for marker in _SILENCED_SUBSTRINGS):
                    os.write(real_fd, line + b"\n")
    finally:
        if buf and not any(marker in buf.decode("utf-8", "replace") for marker in _SILENCED_SUBSTRINGS):
            os.write(real_fd, buf)
        os.close(read_fd)


@contextlib.contextmanager
def _hf_hub_quiet():
    import threading

    sys.stdout.flush()
    sys.stderr.flush()
    saved_out = os.dup(1)
    saved_err = os.dup(2)
    out_r, out_w = os.pipe()
    err_r, err_w = os.pipe()
    t_out = threading.Thread(target=_pump_filtered, args=(out_r, saved_out), daemon=True)
    t_err = threading.Thread(target=_pump_filtered, args=(err_r, saved_err), daemon=True)
    t_out.start()
    t_err.start()
    try:
        os.dup2(out_w, 1)
        os.dup2(err_w, 2)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved_out, 1)                  # fd 1/2 point at the real output again...
        os.dup2(saved_err, 2)
        os.close(out_w)                        # ...so the pipes can be torn down: this is what makes each pump
        os.close(err_w)                        # thread see EOF and exit, after flushing anything still buffered
        t_out.join(timeout=2)
        t_err.join(timeout=2)
        os.close(saved_out)                    # only close our duplicate of the real fds once the pump threads,
        os.close(saved_err)                    # which write to them, have actually finished using them


class Embedder:
    """Loads the CLIP model once (a few seconds, mostly spent reading the weights from disk) and keeps it in memory for
    every embed_image / embed_text call after that. Raises EmbedderUnavailable if the optional packages are missing."""

    def __init__(self):
        # Both must be set before huggingface_hub is imported (transitively, by open_clip below): it reads
        # HF_HUB_VERBOSITY once, at its own import time, to set its logger's level, so setting it any later does not
        # silence the "unauthenticated requests" notice that logger prints (HF_HUB_OFFLINE alone does not silence
        # it either - that one only controls whether a network request is made at all, not what gets logged).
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
        with _hf_hub_quiet():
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
        # _hf_hub_quiet wraps every call into open_clip/torch, not just __init__'s model load: the HF Hub notice
        # turned out to survive the __init__-only window too, which means it isn't necessarily printed while the
        # model loads - get_tokenizer()/encode_image()/encode_text() can each lazily touch huggingface_hub on their
        # own first real use (e.g. a tokenizer backed by a HF repo that only resolves on first call), not at
        # construction time.
        with _hf_hub_quiet():
            with Image.open(path) as im:
                tensor = self._preprocess(im.convert("RGB")).unsqueeze(0)
            with self._torch.no_grad():
                feat = self._model.encode_image(tensor)
                feat = feat / feat.norm(dim=-1, keepdim=True)
        return feat[0].cpu().numpy().astype(np.float32)

    def embed_text(self, text: str) -> np.ndarray:
        """A unit-length vector for a search phrase, directly comparable to embed_image's vectors (cosine similarity)."""
        with _hf_hub_quiet():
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
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                pass                                # an unreadable index is treated as empty; build() repopulates it
        return self

    def save(self):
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
        real_roots = [os.path.realpath(r) for r in roots]

        def in_scope(path: str) -> bool:
            real = os.path.realpath(path)
            return any(real == r or real.startswith(r + os.sep) for r in real_roots)

        gone = [k for k, e in self.entries.items() if k not in keep and in_scope(e.get("path", ""))]
        for k in gone:
            del self.entries[k]
        return len(gone)

    def search(self, query_vector: np.ndarray, top: int = 20, min_score: float | None = None) -> list:
        """The `top` entries closest to `query_vector` by cosine similarity, as (content_id, score, path), best first."""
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
    return {"candidates": len(models), "pending_before": len(todo), "embedded": embedded, "failed": failed,
            "stopped_early": stopped_early, "total_in_index": len(index.entries)}
