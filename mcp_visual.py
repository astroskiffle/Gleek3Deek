"""Visual search for the MCP server: build a local index of what every model looks like, then search it by a plain
phrase ("mossy rock", "red toy bicycle"). See visual_index.py for the embedding model and the index file itself; this
module is the read/write policy layer, in the same style as mcp_library_write.py and mcp_tidy.py.

Building the index renders a small thumbnail for every model that does not have one yet (one `main.py render` subprocess
per model, the same way gleek_render does) and runs the local embedding model on it; nothing leaves the machine. It is
gated behind --allow-visual-index, same as the library-write tools are gated behind their own flags, because it writes a
sidecar file next to the library and spends real time and a little disk (the thumbnails go in --out, the vectors in the
sidecar). Searching is read-only and needs no flag, but needs an index already built.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import library as lib_mod
import mcp_assets as assets
import mcp_core as core
import visual_index as vi
from mcp_core import Config, ToolError

MAX_BUILD_LIMIT = 500
MAX_SEARCH_TOP = 100
MAX_DUP_SCAN = 4000                                 # indexed models in scope one gleek_find_near_duplicates call may compare
BUILD_TIME_BUDGET = 240.0                           # seconds one gleek_visual_index_build call may spend rendering thumbnails


def _check_available():
    if not vi.available():
        detail = vi.diagnose()
        raise ToolError("visual search needs the optional 'torch' and 'open-clip-torch' packages: run "
                         "install_visual_search.bat (or install_visual_search_exe.bat for the packaged app), then restart"
                         + (f" (reason: {detail})" if detail else ""))


def _library_path(cfg: Config) -> str:
    lib = assets.find_library(cfg)
    if not lib:
        raise ToolError("no library file was found: start the server with --library FILE (an existing library)")
    return lib


def _render_thumb(cfg: Config, model: Path, out_dir: Path) -> str | None:
    """One small screenshot of `model` in `out_dir`, reusing the same render command gleek_render uses. Returns its path,
    or None if the render produced nothing (an unreadable or empty model)."""
    args = [str(model), "--out", str(out_dir), "--screenshot", "--window", f"{vi.THUMB_SIZE}x{vi.THUMB_SIZE}",
            "--view", "iso"]
    res = core.run(cfg, core.command(cfg, "render", args), cfg.timeout)
    stem = os.path.splitext(model.name)[0]
    f = out_dir / f"{stem}_screenshot.png"
    return str(f) if res.code == 0 and f.is_file() else None


def visual_index_build(cfg: Config, folder: str | None = None, scope: str = "allowed", limit: int = 100) -> dict:
    """Render and embed up to `limit` not-yet-indexed models (oldest-added first) from `folder` (or every allowed folder),
    and save the index. Call again to keep going on a bigger library; already-indexed models are never redone, but a
    renamed or moved one has its stored path refreshed (same content_id) so it doesn't silently drop out of
    gleek_visual_search results."""
    if not cfg.allow_visual_index:
        raise ToolError("visual indexing is switched off: the person has to start the server with --allow-visual-index first")
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")
    _check_available()
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_BUILD_LIMIT:
        raise ToolError(f"limit must be a whole number from 1 to {MAX_BUILD_LIMIT}")
    view = assets.load_view(cfg)
    roots = assets.scope_roots(cfg, folder, scope, view)
    files, incomplete = assets.scan(roots, True, assets._is_model, time.time() + assets.TIME_BUDGET)
    all_models = [(path, lib_mod.fingerprint(path)) for path, _size, _mtime in files]
    lib = vi.VisualIndex.load(vi.visual_index_path(_library_path(cfg)))
    # Refresh already-indexed entries whose model was renamed or moved since it was last seen, before deciding what's
    # still pending -- same content_id, so this never touches a not-yet-indexed model, and it has to happen even when
    # nothing new needs embedding (the early-return branch below).
    refreshed = lib.refresh_paths(all_models)
    pending = [(p, cid) for p, cid in all_models if cid not in lib.entries][:limit]
    if not pending:
        # Only prune entries that are truly gone from disk. `all_models` above is scoped to `folder`/`scope`, so a
        # plain drop_missing(all_models) would make every entry from outside that scope look "missing" and delete
        # it; drop_missing_in_scope only ever considers entries whose own path actually falls under `roots`.
        dropped = 0 if incomplete else lib.drop_missing_in_scope((cid for _p, cid in all_models), roots)
        if dropped or refreshed:
            lib.save()
        return {"ok": True, "candidates": len(all_models), "pending_before": 0, "embedded": 0, "failed": 0,
                "stopped_early": False, "total_in_index": len(lib), "dropped_stale": dropped,
                "refreshed_paths": refreshed,
                "message": "every model already has an up to date entry"}
    embedder = vi.Embedder()
    out_dir = core.new_out_dir(cfg, "visual_index_thumbs")
    try:
        stats = vi.build_or_update(pending, lib, embedder, lambda p: _render_thumb(cfg, Path(p), out_dir),
                                    deadline=time.time() + BUILD_TIME_BUDGET)
    finally:
        core.drop_if_empty(cfg, out_dir)
    lib.save()
    stats["ok"] = True
    stats["candidates"] = len(all_models)
    stats["refreshed_paths"] = refreshed
    if incomplete:
        stats["incomplete"] = f"the folder scan stopped early: narrow 'folder' to cover the rest"
    stats["note"] = ("thumbnails were rendered into the output folder and then removed; only their embedding vectors "
                      "were kept, in " + lib.path)
    return stats


def visual_search(cfg: Config, query: str, top: int = 20, min_score: float | None = None,
                   folder: str | None = None, scope: str = "allowed") -> dict:
    """The models whose thumbnail looks most like `query` describes, best first. Needs an index already built with
    gleek_visual_index_build. Read-only."""
    _check_available()
    if not isinstance(query, str) or not query.strip():
        raise ToolError("query must be a non-empty phrase, like 'mossy rock' or 'red toy bicycle'")
    if len(query) > 300:
        raise ToolError("query must be 300 characters or fewer")
    if isinstance(top, bool) or not isinstance(top, int) or not 1 <= top <= MAX_SEARCH_TOP:
        raise ToolError(f"top must be a whole number from 1 to {MAX_SEARCH_TOP}")
    lib = vi.VisualIndex.load(vi.visual_index_path(_library_path(cfg)))
    if not lib.entries:
        return {"ok": True, "total": 0, "models": [],
                "message": "the visual index is empty: run gleek_visual_index_build first (needs --allow-visual-index)"}
    view = assets.load_view(cfg)
    roots = [str(r) for r in assets.scope_roots(cfg, folder, scope, view)]
    embedder = vi.Embedder()
    qvec = embedder.embed_text(query.strip())
    hits = lib.search(qvec, top=min(MAX_SEARCH_TOP, max(top * 4, top)), min_score=min_score)
    models = []
    for cid, score, path in hits:
        if roots and not any(os.path.realpath(path).startswith(os.path.realpath(r) + os.sep)
                              or os.path.realpath(path) == os.path.realpath(r) for r in roots):
            continue
        if not os.path.isfile(path):
            continue
        meta = view.meta(path)
        models.append({"path": path, "score": round(score, 4), "id": cid, "rating": meta["rating"],
                        "colour": meta["color"], "tags": meta["tags"]})
        if len(models) >= top:
            break
    return {"ok": True, "total": len(models), "models": models, "index_size": len(lib), "model": lib.model,
            "note": "a rough match on what the thumbnail looks like, not a word search; scores run roughly -1 to 1, "
                    "higher is closer. The index may be behind the real library: run gleek_visual_index_build to refresh it."}


def find_near_duplicates(cfg: Config, folder: str | None = None, scope: str = "allowed",
                          min_score: float = 0.97, limit: int = 50) -> dict:
    """Pairs of models whose thumbnails embed close together: a visually-similar-duplicate finder that catches
    re-exports, texture-swap copies and other near-identical variants that exact-content hashing (gleek_check_folder)
    misses. Needs an index already built with gleek_visual_index_build. Read-only, needs no flag, and does not call
    the embedding model again (it only compares vectors already in the index): nothing is ever merged, deleted or
    changed. A high score is a hint for a person (or an AI that can hedge) to look at, never a verdict."""
    if not isinstance(min_score, (int, float)) or isinstance(min_score, bool) or not -1.0 <= min_score <= 1.0:
        raise ToolError("min_score must be a number from -1.0 to 1.0")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_SEARCH_TOP:
        raise ToolError(f"limit must be a whole number from 1 to {MAX_SEARCH_TOP}")
    lib = vi.VisualIndex.load(vi.visual_index_path(_library_path(cfg)))
    if not lib.entries:
        return {"ok": True, "total": 0, "pairs": [],
                "message": "the visual index is empty: run gleek_visual_index_build first (needs --allow-visual-index)"}
    view = assets.load_view(cfg)
    roots = [str(r) for r in assets.scope_roots(cfg, folder, scope, view)]

    def in_scope(path: str) -> bool:
        if not os.path.isfile(path):
            return False
        if not roots:
            return True
        real = os.path.realpath(path)
        return any(real == os.path.realpath(r) or real.startswith(os.path.realpath(r) + os.sep) for r in roots)

    ids = [cid for cid, e in lib.entries.items() if in_scope(e["path"])]
    if len(ids) > MAX_DUP_SCAN:
        raise ToolError(f"{len(ids)} indexed models are in scope, more than the {MAX_DUP_SCAN} this can compare in "
                         "one call: narrow 'folder'")
    pairs = lib.near_duplicate_pairs(ids, min_score=min_score) if len(ids) >= 2 else []
    out = [{"a": lib.entries[ia]["path"], "b": lib.entries[ib]["path"], "score": round(s, 4)} for s, ia, ib in pairs[:limit]]
    return {"ok": True, "total": len(pairs), "truncated": len(pairs) > limit, "pairs": out, "index_size": len(lib),
            "scanned": len(ids),
            "note": ("visually close thumbnails, not a byte check (gleek_check_folder already finds exact-content "
                      "duplicates); a high score is a hint to look, never a verdict -- nothing is merged, deleted or "
                      "changed here. Scores run roughly -1 to 1, higher is closer. The index may be behind the real "
                      "library: run gleek_visual_index_build to refresh it.")}
