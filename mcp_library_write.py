"""Changing the library from the MCP server: set tags, colours and ratings, and re-attach labels to files that were moved.

Switched off unless the person starts the server with --allow-library-write. When it is on, it can only change the library file
(tags, colour, rating and the path an entry belongs to): never a model, a picture or a note, and it never deletes a file.
Every call previews by default (dry_run), a real change copies the library into the output folder first and writes one line
about it to an audit log there, and the app's own saving code does the writing (a backup beside the library, and changes made
by the app in the meantime are kept). No Qt here: plain Python, so it can be tested without a window.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import library as lib_mod
import mcp_assets as assets
from mcp_core import Config, ToolError, append_log, backup_library, check_readable

MAX_CHANGES = 100                                  # most files one set_metadata call may change
MAX_TAGS_PER_CALL = 20                             # most tags one change may add, remove or set
LOG_NAME = "gleek-library-changes.log"
OPS = ("path", "rating", "color", "add_tags", "remove_tags", "set_tags")


def _need_on(cfg: Config) -> None:
    if not cfg.allow_library_write:
        raise ToolError("changing the library is switched off: the person has to start the server with --allow-library-write first")
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")


def _open(cfg: Config):
    path = assets.find_library(cfg)
    if not path or not os.path.isfile(path):
        raise ToolError("no library file was found: start the server with --library FILE (an existing library; one is never created here)")
    if os.path.getsize(path) > assets.MAX_LIB_MB * 1024 * 1024:
        raise ToolError(f"the library file is larger than {assets.MAX_LIB_MB} MB")
    if not os.access(path, os.W_OK):
        raise ToolError("the library file is read-only")
    lib = lib_mod.Library.open_existing(path)
    if lib is None:
        raise ToolError("the library file could not be read; it was left as it is")
    return lib


def _tag_list(name: str, v) -> list:
    if not isinstance(v, list) or not all(isinstance(t, str) for t in v):
        raise ToolError(f"{name} must be a list of text tags")
    if len(v) > MAX_TAGS_PER_CALL:
        raise ToolError(f"{name} may hold at most {MAX_TAGS_PER_CALL} tags per file")
    return lib_mod.clean_tags(v)                   # tidied; duplicates collapse


def _plan_one(cfg: Config, lib, ch) -> dict:
    if not isinstance(ch, dict):
        raise ToolError("each change must be an object like {\"path\": ..., \"rating\": 4}")
    extra = [k for k in ch if k not in OPS]
    if extra:
        raise ToolError(f"unknown field(s) {', '.join(sorted(map(str, extra)))}: use {', '.join(OPS)}")
    real = str(check_readable(cfg, ch.get("path")))
    if not assets._is_model(real):
        raise ToolError(f"only model files can be labelled: {real}")
    if not any(k in ch for k in OPS[1:]):
        raise ToolError(f"nothing to change for {real}: give rating, color, add_tags, remove_tags or set_tags")
    if "set_tags" in ch and ("add_tags" in ch or "remove_tags" in ch):
        raise ToolError("use either set_tags, or add_tags and remove_tags, not both")
    before = lib.get(real)
    after = {"tags": list(before["tags"]), "color": before["color"], "rating": before["rating"]}
    if "rating" in ch:
        r = ch["rating"]
        if isinstance(r, bool) or not isinstance(r, int) or not 0 <= r <= lib_mod.RATING_MAX:
            raise ToolError(f"rating must be a whole number from 0 (none) to {lib_mod.RATING_MAX}")
        after["rating"] = r
    if "color" in ch:
        c = ch["color"]
        if not isinstance(c, str) or (c.strip() and lib_mod.normalise_color(c) == ""):
            raise ToolError("color must be one of " + ", ".join(lib_mod.COLOR_KEYS) + ", or \"\" to clear it")
        after["color"] = lib_mod.normalise_color(c)
    if "set_tags" in ch:
        after["tags"] = _tag_list("set_tags", ch["set_tags"])
    else:
        rem = {t.lower() for t in _tag_list("remove_tags", ch["remove_tags"])} if "remove_tags" in ch else set()
        add = _tag_list("add_tags", ch["add_tags"]) if "add_tags" in ch else []
        kept = [t for t in after["tags"] if t.lower() not in rem]
        after["tags"] = lib_mod.clean_tags(kept + add)
        if len(kept) + len([a for a in add if a.lower() not in {k.lower() for k in kept}]) > lib_mod.MAX_TAGS:
            raise ToolError(f"a file can have at most {lib_mod.MAX_TAGS} tags: {real}")
    return {"path": real, "before": before, "after": after, "changed": before != after}


def _backup_and_log(cfg: Config, lib, what: str, rows: list) -> dict:
    """Before the library is written: a copy of it in the output folder and a line in the audit log. If either fails, nothing is changed."""
    try:
        copy = backup_library(cfg, lib.path)
        log = append_log(cfg, LOG_NAME, what, {"library": lib.path, "backup": copy, "changes": rows})
    except OSError as e:
        raise ToolError(f"could not write the backup or the audit log in the output folder, so nothing was changed: {e}")
    return {"backup": copy, "audit_log": log}


def _save(lib) -> None:
    if not lib.save():
        raise ToolError(lib.error or "the library could not be saved")
    assets.LIB_CACHE.pop("v", None)


def set_metadata(cfg: Config, changes, dry_run: bool = True) -> dict:
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise ToolError(f"changes must be a list of 1 to {MAX_CHANGES} items")
    lib = _open(cfg)
    plan, seen = [], set()
    for ch in changes:
        row = _plan_one(cfg, lib, ch)
        k = os.path.normcase(row["path"])
        if k in seen:
            raise ToolError(f"{row['path']} appears twice: combine its changes into one item")
        seen.add(k)
        plan.append(row)
    todo = [r for r in plan if r["changed"]]
    out = {"ok": True, "dry_run": dry_run, "library": lib.path, "files": len(plan), "to_change": len(todo), "changes": plan}
    if dry_run:
        out["note"] = "preview only: nothing was changed. Repeat the call with dry_run=false to apply it."
        return out
    if not todo:
        out["note"] = "nothing to change: the library already has these values."
        return out
    out.update(_backup_and_log(cfg, lib, "gleek_set_metadata", todo))
    for r in todo:
        a = r["after"]
        lib.set_labels(r["path"], rating=a["rating"], color=a["color"], tags=a["tags"])
    _save(lib)
    out["applied"] = len(todo)
    out["note"] = ("the library was updated; a copy of the old one is in the backup folder, and the app keeps its own .bak beside the "
                   "library. A running app may need the library reopened (or a restart) to show the change.")
    return out


def _analyse(cfg: Config, lib, roots: list) -> dict:
    """Labelled files inside the allowed folders whose file is gone: those whose content is now found elsewhere in `roots` (moves),
    several candidates (ambiguous), and none (unmatched, with a reason)."""
    missing = []
    for nk, e in lib.files.items():
        ap = lib.abspath(e["p"])
        if not any(assets._inside(str(r), ap) for r in cfg.roots) or os.path.exists(ap):
            continue
        missing.append((ap, e))
    files, incomplete = assets.scan(roots, True, assets._is_model, time.time() + assets.TIME_BUDGET)
    by_size: dict = {}
    for p, s, _m in files:
        by_size.setdefault(s, []).append(p)
    taken, moves, unmatched, ambiguous = set(), [], [], []
    for ap, e in sorted(missing, key=lambda x: x[0].lower()):
        fp = e.get("fp") or ""
        label = {"tags": e["tags"], "colour": e["color"], "rating": e["rating"]}
        try:
            size = int(fp.split(":", 1)[0]) if ":" in fp else -1
        except ValueError:
            size = -1
        if size < 0:
            unmatched.append({"was": ap, **label, "why": "the library has no fingerprint for it", "fingerprint": False})
            continue
        cands = [c for c in by_size.get(size, []) if lib_mod.fingerprint(c) == fp
                 and lib_mod._nk(lib.key(c)) not in lib.files and os.path.normcase(c) not in taken]
        if len(cands) == 1:
            taken.add(os.path.normcase(cands[0]))
            moves.append({"was": ap, "now": cands[0], **label})
        elif cands:
            ambiguous.append({"was": ap, "candidates": cands[:10], **label})
        else:
            unmatched.append({"was": ap, **label, "why": "no file with the same content was found in the searched folders",
                              "fingerprint": True})
    return {"moves": moves, "ambiguous": ambiguous, "unmatched": unmatched, "incomplete": incomplete}


def relink_library(cfg: Config, dry_run: bool = True, folder: str | None = None, limit: int = 100) -> dict:
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= assets.MAX_PAGE:
        raise ToolError(f"limit must be a whole number from 1 to {assets.MAX_PAGE}")
    lib = _open(cfg)
    roots = [str(check_readable(cfg, folder, "dir"))] if folder else [str(r) for r in cfg.roots]
    a = _analyse(cfg, lib, roots)
    moves = a["moves"]
    out = {"ok": True, "dry_run": dry_run, "library": lib.path, "searched": roots, "moved_files_found": len(moves),
           "moves": moves[:limit], "ambiguous": a["ambiguous"][:limit], "not_found": a["unmatched"][:limit], "truncated": len(moves) > limit,
           "scan_incomplete": a["incomplete"]}
    if dry_run:
        out["note"] = ("preview only: nothing was changed. Each 'move' re-attaches the labels of a file that is gone to the file with "
                       "the same content now found elsewhere. Repeat with dry_run=false to apply all of them. 'ambiguous' ones need "
                       "the person to choose, and are never changed.")
        return out
    if not moves:
        out["note"] = "nothing to re-attach."
        return out
    out.update(_backup_and_log(cfg, lib, "gleek_relink_library", moves))
    done = 0
    for m in moves:
        if lib.reattach(m["was"], m["now"]):
            done += 1
    _save(lib)
    out["applied"] = done
    out["note"] = "the library was updated; a copy of the old one is in the backup folder. No model file was touched."
    return out


def missing_favourites(lib) -> tuple:
    """(favourite folders that no longer exist, those on a drive or share that is not connected just now)."""
    gone, offline = [], []
    for p in lib.fav_paths():
        if not os.path.isdir(p):
            (gone if os.path.isdir(Path(p).anchor or os.sep) else offline).append(p)
    return gone, offline


def drop_favourites(cfg: Config, folders: list) -> dict:
    """Take folders off the favourites (for the app's own clean-up window; not offered to an assistant). The folders themselves, if
    they are there, are not touched."""
    _need_on(cfg)
    lib = _open(cfg)
    drop = [p for p in folders if lib.is_fav(p)]
    if not drop:
        return {"applied": 0}
    out = _backup_and_log(cfg, lib, "remove_favourites", [{"folder": p} for p in drop])
    away = {lib_mod._nk(lib.key(p)) for p in drop}
    lib.favourites = [f for f in lib.favourites if lib_mod._nk(f) not in away]
    lib._fav_dirty = True
    _save(lib)
    return {**out, "applied": len(drop)}


def _plan_merge(lib, old_t: str, new_t: str) -> list:
    """Every file with tag `old_t` (matched without regard to case), with the tag replaced by `new_t` in place; if the
    file already has `new_t` too (or the rename collides with another tag once cased alike), the duplicate is dropped
    rather than kept twice. Order is otherwise preserved, so a pure case-fix (e.g. "WOOD" -> "Wood") never shows as a
    reorder. Nothing here is written to the library."""
    old_l = old_t.lower()
    plan = []
    for e in lib.files.values():
        if not any(t.lower() == old_l for t in e["tags"]):
            continue
        before = list(e["tags"])
        after, seen = [], set()
        for t in before:
            rep = new_t if t.lower() == old_l else t
            rl = rep.lower()
            if rl in seen:
                continue
            seen.add(rl)
            after.append(rep)
        plan.append({"path": lib.abspath(e["p"]), "before": before, "after": after, "changed": after != before})
    return plan


def merge_tags(cfg: Config, old: str, new: str, dry_run: bool = True, limit: int = 100) -> dict:
    """Rename tag `old` to `new` on every file that has it (case-insensitive match on `old`); where a file already
    has `new` too, `old` is simply dropped there instead of duplicating it. A one-shot fix for tag spellings that
    drifted apart over time (e.g. "wood"/"Wood"/"timber" -> one canonical tag)."""
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= assets.MAX_PAGE:
        raise ToolError(f"limit must be a whole number from 1 to {assets.MAX_PAGE}")
    if not isinstance(old, str) or not isinstance(new, str):
        raise ToolError("old and new must be text")
    old_t, new_t = lib_mod.clean_tag(old), lib_mod.clean_tag(new)
    if not old_t:
        raise ToolError("old must name a real tag")
    if not new_t:
        raise ToolError("new must not be empty; use gleek_set_metadata's remove_tags to delete a tag instead")
    lib = _open(cfg)
    plan = _plan_merge(lib, old_t, new_t)
    todo = [r for r in plan if r["changed"]]
    out = {"ok": True, "dry_run": dry_run, "library": lib.path, "old": old_t, "new": new_t, "files_with_tag": len(plan),
           "to_change": len(todo), "changes": todo[:limit], "truncated": len(todo) > limit}
    if dry_run:
        out["note"] = (f'preview only: nothing was changed. Every file tagged "{old_t}" (any case) will have it replaced by '
                       f'"{new_t}"; where a file already has "{new_t}" too, "{old_t}" is simply dropped there instead of '
                       "duplicating it. Repeat the call with dry_run=false to apply it.")
        return out
    if not todo:
        out["note"] = f'nothing to change: no file has the tag "{old_t}".'
        return out
    out.update(_backup_and_log(cfg, lib, "gleek_merge_tags", todo))
    for r in todo:
        lib.set_tags(r["path"], r["after"])
    _save(lib)
    out["applied"] = len(todo)
    out["note"] = ("the library was updated; a copy of the old one is in the backup folder, and the app keeps its own .bak beside the "
                   "library. A running app may need the library reopened (or a restart) to show the change.")
    return out


def prune_library(cfg: Config, dry_run: bool = True, folder: str | None = None, limit: int = 100) -> dict:
    """Forget the labels of files that are gone for good: no file of the same content anywhere in the allowed folders. Entries that
    can be re-attached, that are ambiguous, or that have no fingerprint to check are always kept. Only the library file changes."""
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= assets.MAX_PAGE:
        raise ToolError(f"limit must be a whole number from 1 to {assets.MAX_PAGE}")
    lib = _open(cfg)
    only = str(check_readable(cfg, folder, "dir")) if folder else None
    a = _analyse(cfg, lib, [str(r) for r in cfg.roots])          # always look everywhere for the content, whatever `folder` is
    drop = [u for u in a["unmatched"] if u["fingerprint"] and (only is None or assets._inside(only, u["was"]))]
    keep = ([{"was": m["was"], "why": "its file was found elsewhere: use gleek_relink_library"} for m in a["moves"]]
            + [{"was": m["was"], "why": "several files have the same content: needs a person's choice"} for m in a["ambiguous"]]
            + [{"was": u["was"], "why": u["why"]} for u in a["unmatched"] if not u["fingerprint"]])
    out = {"ok": True, "dry_run": dry_run, "library": lib.path, "forgotten_entries": len(drop), "entries": drop[:limit],
           "kept": keep[:limit], "scan_incomplete": a["incomplete"], "truncated": len(drop) > limit}
    if dry_run:
        out["note"] = ("preview only: nothing was changed. These are labels for files that no longer exist anywhere in the allowed "
                       "folders. Repeat with dry_run=false to forget them. No model file is touched or deleted.")
        return out
    if a["incomplete"]:
        raise ToolError("the search of the allowed folders did not finish (too many files or too slow), so a file might still exist: nothing was changed")
    if not drop:
        out["note"] = "nothing to forget."
        return out
    out.update(_backup_and_log(cfg, lib, "gleek_prune_library", drop))
    done = sum(1 for u in drop if lib.drop(u["was"]))
    _save(lib)
    out["applied"] = done
    out["note"] = "those labels were removed from the library; a copy of the old one is in the backup folder. No model file was touched."
    return out
