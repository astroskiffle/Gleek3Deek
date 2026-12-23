"""Command-line visual search: build the local index, or search it, without a window and without an AI assistant.

    python main.py visual-index D:\\Models --library D:\\Models\\gleek3deek-library.json
    python main.py visual-index --library D:\\Models\\gleek3deek-library.json --search "mossy rock"

Uses the same embedding model and the same sidecar index file as the MCP server's gleek_visual_index_build /
gleek_visual_search tools (see visual_index.py and mcp_visual.py); building here needs the optional torch and
open-clip-torch packages too (install_visual_search.bat / install_visual_search_exe.bat). No Qt: thumbnails are
rendered offscreen the same way `main.py render` does, into a temporary folder removed once each one is embedded.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time

import library as lib_mod
import mcp_assets as assets
import visual_index as vi


def _scan_models(folders):
    roots = [os.path.realpath(f) for f in folders]
    files, incomplete = assets.scan(roots, True, assets._is_model, time.time() + assets.TIME_BUDGET)
    models = [(p, lib_mod.fingerprint(p)) for p, _size, _mtime in files]
    readable = [m for m in models if m[1]]              # a file that cannot be opened has no id to index it under
    return readable, incomplete, not incomplete and len(readable) == len(models)


def _render_thumb(model_path: str, out_dir: str):
    import render_cli
    stem = os.path.splitext(os.path.basename(model_path))[0]
    code = render_cli.run([model_path, "--out", out_dir, "--screenshot", "--window", f"{vi.THUMB_SIZE}x{vi.THUMB_SIZE}", "--view", "iso"])
    f = os.path.join(out_dir, f"{stem}_screenshot.png")
    return f if code == 0 and os.path.isfile(f) else None


def _default_library(explicit: str) -> str:
    if explicit:
        return explicit
    here = os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.join(here, "gleek3deek-library.json")


def run(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="main.py visual-index",
                                  description="Build or search Gleek3Deek's local visual-search index (needs the optional torch and open-clip-torch packages).")
    ap.add_argument("folders", nargs="*", help="folders to index; with --search, folders to limit results to (default: every result)")
    ap.add_argument("--library", metavar="FILE", help="the library file (default: the one beside the program)")
    ap.add_argument("--limit", type=int, default=200, metavar="N", help="not-yet-indexed models to embed this run (default 200)")
    ap.add_argument("--search", metavar="QUERY", help="search the existing index instead of building it, e.g. --search \"mossy rock\"")
    ap.add_argument("--top", type=int, default=20, metavar="N", help="with --search: matches to show (default 20)")
    args = ap.parse_args(argv)

    if not vi.available():
        detail = vi.diagnose()
        print("Visual search needs the optional 'torch' and 'open-clip-torch' packages: run install_visual_search.bat "
              "(or install_visual_search_exe.bat for the packaged app), then try again."
              + (f"\nReason: {detail}" if detail else ""))
        return 2
    library_path = _default_library(args.library)
    if not os.path.isfile(library_path):
        print(f"No library file at {library_path}. Open Gleek3Deek once (it creates one), or pass --library FILE.")
        return 2
    index = vi.VisualIndex.load(vi.visual_index_path(library_path))
    if index.unread == "locked":
        print(f"{index.path} could not be opened just now (another program may be using it). Try again.", file=sys.stderr)
        return 2

    if args.search:
        if not index.entries:
            print("The visual index is empty. Build it first: python main.py visual-index FOLDER")
            return 1
        embedder = vi.Embedder()
        qvec = embedder.embed_text(args.search)
        roots = [os.path.realpath(f) for f in args.folders] if args.folders else None
        hits = index.search(qvec, top=max(args.top, 1) * (4 if roots else 1))
        shown = 0
        for _cid, score, path in hits:
            if roots and not vi.inside_any(path, roots):
                continue
            if not os.path.isfile(path):
                continue
            print(f"{score:+.4f}  {path}")
            shown += 1
            if shown >= args.top:
                break
        if not shown:
            print("No matches.")
        return 0

    if not args.folders:
        ap.error("give at least one folder to index, or --search \"query\" to search the existing index")
    models, incomplete, saw_all = _scan_models(args.folders)
    # Refresh already-indexed entries whose model was renamed or moved since it was last seen (same content_id, so
    # this never touches a not-yet-indexed model) before deciding what's still pending, so it happens even on a
    # "nothing to do" run below.
    refreshed = index.refresh_paths(models)
    pending = [(p, cid) for p, cid in models if cid not in index.entries]
    print(f"{len(models)} model(s) found, {len(pending)} not yet indexed." + (" (scan stopped early)" if incomplete else ""))
    if refreshed:
        print(f"Updated the stored path of {refreshed} renamed or moved model(s).")
    if not pending:
        # drop_missing_in_scope, not drop_missing: `models` only covers the folders just scanned, so a plain
        # drop_missing(models) would treat every entry from any other folder ever indexed as "missing" and delete
        # it (a real bug this had: running this on one already-complete folder wiped the rest of the index).
        roots = [os.path.realpath(f) for f in args.folders]
        dropped = 0 if not saw_all else index.drop_missing_in_scope((cid for _p, cid in models), roots)
        if dropped:
            print(f"Removed {dropped} stale entr{'y' if dropped == 1 else 'ies'} for files no longer found.")
        if dropped or refreshed:
            index.save()
        print("Nothing to do.")
        return 0
    pending = pending[:max(1, args.limit)]
    embedder = vi.Embedder()

    def progress(i, total, path):
        print(f"[{i + 1}/{total}] {os.path.basename(path)}")

    with tempfile.TemporaryDirectory(prefix="gleek3deek_visual_") as tmp:
        stats = vi.build_or_update(pending, index, embedder, lambda p: _render_thumb(p, tmp), progress=progress)
    index.save()
    print(f"Embedded {stats['embedded']}, failed {stats['failed']}; {stats['total_in_index']} model(s) now in the index.")
    return 0 if stats["failed"] == 0 else 1
