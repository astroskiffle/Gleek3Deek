"""Visual search in the gallery: the "like:" search-box prefix, and the two background jobs it needs - turning a
phrase into a ranked list of paths, and building the index from thumbnails the gallery already has on screen.

Kept out of gallery.py (already a large file) so that the one genuinely pure piece here (parsing the prefix) is easy
to find and test without Qt, and so the Qt worker classes - which need a live Embedder and VisualIndex, both slow to
set up - sit in one place.

Nothing here imports torch or open-clip-torch at module level: Embedder() is only constructed inside a worker's
run(), on its own thread, the first time it is actually needed - same lazy-import discipline as visual_index.py
itself, so importing this module (which gallery.py always does) costs nothing when visual search is not in use."""
from __future__ import annotations

import re

from PySide6.QtCore import QThread, Signal

import visual_index as vi

_LIKE_RE = re.compile(r"^\s*like\s*:\s*(.*)$", re.IGNORECASE)


def parse_like_query(text: str) -> str | None:
    """The search phrase after a leading "like:" (any case, any amount of space around the colon), or None if
    `text` is not a visual-search query. "like:" with nothing after it is also None - there is nothing to search
    for yet, so the gallery should fall back to its ordinary (empty) filter rather than start a search."""
    m = _LIKE_RE.match(text or "")
    if not m:
        return None
    phrase = m.group(1).strip()
    return phrase or None


# A "like:" search with nothing good to find should say so, not hand back the whole folder just reordered: without
# a cutoff, VisualIndex.search() always returns its full candidate set (ranked, but never trimmed), so a folder with
# nothing resembling the phrase looks exactly like a no-op. RELEVANCE_MARGIN drops anything more than this far (in
# cosine score, both vectors unit-length so the range is roughly -1..1) behind the best match; RELEVANCE_FLOOR drops
# everything when even the best match is unconvincing.
#
# Calibrated against real scores from the packaged open-clip ViT-B-32 model, searching a folder of fantasy-prop
# thumbnails (lanterns, a sword, a cauldron, a mushroom, a battleaxe) for three phrases: a real match ("sword", on
# an actual sword model) scored 0.28-0.31; every model's "baseline" similarity to an unrelated phrase ("pot" on the
# non-cauldron items, "flower" on everything) sat at 0.20-0.24, regardless of query; the one phrase with no good
# match in the folder at all ("flower") topped out at 0.2332, barely above that same baseline. So a real match
# clears roughly 0.25-0.26, and the gap from a lone real match down to the baseline noise is only about 0.05-0.08 -
# too narrow for the original (0.10 margin / 0.15 floor) numbers, which never rejected anything. These tighter
# numbers are still just one folder's worth of evidence, not a general calibration; they may need revisiting as more
# real folders and phrases are tried.
RELEVANCE_MARGIN = 0.05
RELEVANCE_FLOOR = 0.25


def filter_relevant(hits: list, margin: float = RELEVANCE_MARGIN, floor: float = RELEVANCE_FLOOR) -> list:
    """Keeps only the hits - (content_id, score, path) tuples, as VisualIndex.search() returns them, already sorted
    best-first - genuinely close to the best match. Returns [] if `hits` is empty or even the best score is below
    `floor`; otherwise keeps every hit whose score is within `margin` of the best one."""
    if not hits:
        return []
    best = hits[0][1]
    if best < floor:
        return []
    return [h for h in hits if h[1] >= best - margin]


class _Cancelled(Exception):
    """Raised from inside build_or_update's progress callback to stop it early when the person cancels the
    in-app indexing job - build_or_update itself has no idea this module exists, so this is the one place both
    sides agree on."""


class VisualSearchWorker(QThread):
    """Turns one search phrase into a ranked list of (path, score) from an already-loaded index, restricted to one
    folder's models. Reuses one Embedder across calls - constructing it loads the CLIP model, a few seconds - via
    the `embedder_holder` dict the caller keeps alive for the gallery's whole session (holder["embedder"]: None
    until the first search or build, then kept for the rest of the session)."""
    done = Signal(list, int)        # [(path, score), ...] best first; how many candidates had no index entry at all
    failed = Signal(str)

    def __init__(self, embedder_holder: dict, index: "vi.VisualIndex", phrase: str, candidate_ids):
        super().__init__()
        self._holder = embedder_holder
        self._index = index
        self._phrase = phrase
        self._candidate_ids = set(candidate_ids)

    def run(self):
        try:
            embedder = self._holder.get("embedder")
            if embedder is None:
                embedder = vi.Embedder()
                self._holder["embedder"] = embedder
            vec = embedder.embed_text(self._phrase)
        except vi.EmbedderUnavailable as e:
            self.failed.emit(str(e))
            return
        except Exception as e:
            self.failed.emit(f"Visual search failed: {e}")
            return
        hits = self._index.search(vec, top=max(1, len(self._candidate_ids)), candidate_ids=self._candidate_ids)
        hits = filter_relevant(hits)
        indexed_ids = {cid for cid in self._candidate_ids if cid in self._index.entries}
        not_indexed = len(self._candidate_ids) - len(indexed_ids)
        self.done.emit([(path, score) for _cid, score, path in hits], not_indexed)


class VisualIndexWorker(QThread):
    """Builds/updates the visual index for one folder's models, using thumbnails the gallery already rendered -
    saved to temp files by the caller, on the GUI thread, before this worker starts (a QPixmap is not safe to touch
    off the GUI thread, so none of that happens here). A model with no thumbnail yet is left out of `models`
    entirely by the caller: this is "index what's already on screen", not a fresh render - Index again after
    scrolling through the rest, or the MCP build tool with --allow-visual-index, cover the rest."""
    progress = Signal(int, int)
    done = Signal(dict)             # build_or_update's own stats dict
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, embedder_holder: dict, index: "vi.VisualIndex", models: list, thumb_files: dict):
        super().__init__()
        self._holder = embedder_holder
        self._index = index
        self._models = models                  # [(path, content_id), ...] - only those with a thumb_files entry
        self._thumb_files = thumb_files         # path -> temp picture file
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            embedder = self._holder.get("embedder")
            if embedder is None:
                embedder = vi.Embedder()
                self._holder["embedder"] = embedder
        except vi.EmbedderUnavailable as e:
            self.failed.emit(str(e))
            return
        except Exception as e:
            self.failed.emit(f"Indexing failed: {e}")
            return

        def render_thumb(path):
            return self._thumb_files.get(path)

        def progress(done, total, _path):
            if self._cancel:
                raise _Cancelled()
            self.progress.emit(done, total)

        try:
            stats = vi.build_or_update(self._models, self._index, embedder, render_thumb, progress=progress)
        except _Cancelled:
            self._index.save()          # keep whatever was embedded before the cancel - build_or_update() calls
            self.cancelled.emit()       # index.set() as it goes, so this is never half-written, just shorter
            return
        except Exception as e:
            self.failed.emit(f"Indexing failed: {e}")
            return
        self._index.save()
        self.done.emit(stats)


def gather_indexable(entries: list, thumbs: dict, fingerprint) -> tuple:
    """From a gallery's `_entries` (as scanned - every file, directories and related files included) and its
    `_thumbs` cache (path -> QPixmap), the models that can be indexed right now without rendering anything fresh:
    those that are real model files (not a directory, not a "related" picture/sidecar) and already have a thumbnail.
    `fingerprint(path) -> content_id` is library.fingerprint, passed in rather than imported so this stays testable
    without a real model file on disk (a fake fingerprint function that just returns the path works fine in a test).

    Returns (indexable, skipped): indexable is [(path, content_id), ...] ready for VisualIndexWorker/build_or_update;
    skipped is how many real models were left out for having no thumbnail yet."""
    indexable, skipped = [], 0
    for e in entries:
        if e.get("dir") or e.get("related"):
            continue
        path = e.get("path", "")
        if path in thumbs:
            indexable.append((path, fingerprint(path)))
        else:
            skipped += 1
    return indexable, skipped


def candidate_ids(entries: list, fingerprint) -> set:
    """The content ids of every real model currently shown (not a directory, not a "related" file) - what a "like:"
    search should be scoped to. Same fingerprint-injection reasoning as gather_indexable."""
    return {fingerprint(e["path"]) for e in entries if not e.get("dir") and not e.get("related")}
