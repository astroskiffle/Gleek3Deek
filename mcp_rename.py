"""Renaming a model from the MCP server: gleek_rename_model.

Switched off unless the person starts the server with --allow-rename. It only renames the one model file given, in
the same folder -- never moves it, never changes its extension (gleek_export converts formats), and never touches
a texture or .mtl it uses: those keep their own names, exactly like the app's own Batch Rename, and nothing inside
them needs to change since they are referenced by their own name, not the model's. The library entry's tags, colour
and rating, and any review notes, follow the file to its new name (the same as the app's own single-file Rename),
with a backup of the library taken first and one line written to an audit log in the output folder, the same
discipline as mcp_library_write.py. Every call previews by default (dry_run). No Qt here.
"""
from __future__ import annotations

import json
import os
import shutil
import time

import fileops
import library as lib_mod
import mcp_assets as assets
import notes as notes_mod
from mcp_core import Config, ToolError, check_readable

LOG_NAME = "gleek-rename-log.log"
BACKUP_DIR = "library-backups"


def _need_on(cfg: Config) -> None:
    if not cfg.allow_rename:
        raise ToolError("renaming a model is switched off: the person has to start the server with --allow-rename first")
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")


def _backup_library(cfg: Config, lib_path: str) -> str | None:
    """A copy of the library before it is touched, same discipline as mcp_library_write.py. None if there is no
    library file to back up (renaming still goes ahead; there is just nothing to keep tags/notes attached to)."""
    if not lib_path or not os.path.isfile(lib_path):
        return None
    out = cfg.out
    bdir = out / BACKUP_DIR
    bdir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = bdir / f"gleek3deek-library-{stamp}.json"
    n = 1
    while copy.exists():
        n += 1
        copy = bdir / f"gleek3deek-library-{stamp}-{n}.json"
    shutil.copy2(lib_path, copy)
    return str(copy)


def _log(cfg: Config, row: dict) -> dict:
    try:
        cfg.out.mkdir(parents=True, exist_ok=True)
        with open(cfg.out / LOG_NAME, "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": "gleek_rename_model", **row}, ensure_ascii=False) + "\n")
    except OSError:
        pass                                        # the rename itself already succeeded; a log failure should not undo it
    return {"audit_log": str(cfg.out / LOG_NAME)}


def rename_model(cfg: Config, path: str, new_name: str, dry_run: bool = True) -> dict:
    """Rename a model file in place (same folder). Its tags, colour, rating and review notes follow it to the new
    name. The extension can't change here (give a bare name, or one with the same extension); use gleek_export to
    convert to a different format instead. A texture or .mtl the model uses keeps its own name untouched."""
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if not isinstance(new_name, str) or not new_name.strip():
        raise ToolError("new_name must be text")
    real = str(check_readable(cfg, path))
    if not assets._is_model(real):
        raise ToolError(f"only model files can be renamed: {real}")
    folder = os.path.dirname(real)
    _old_base, ext = fileops.split_ext(os.path.basename(real))
    n_base, n_ext = fileops.split_ext(new_name.strip())
    if n_ext and n_ext.lower() != ext.lower():
        raise ToolError(f"the file's extension can't change here ({ext} requested as {n_ext}); use gleek_export to convert formats instead")
    name = n_base + ext
    problem = fileops.name_problem(name)
    if problem:
        raise ToolError(problem)
    dst = os.path.join(folder, name)
    same = os.path.normcase(os.path.normpath(dst)) == os.path.normcase(os.path.normpath(real))
    collision = (not same) and os.path.exists(dst)
    out = {"ok": True, "dry_run": dry_run, "path": real, "new_path": dst, "changed": not same}
    if same:
        out["note"] = "that is already its name: nothing to rename."
        return out
    if collision:
        raise ToolError(f"a file called \"{name}\" already exists in that folder")
    if dry_run:
        out["note"] = "preview only: nothing was renamed. Repeat the call with dry_run=false to apply it."
        return out
    lib_path = assets.find_library(cfg)
    backup = None
    try:
        backup = _backup_library(cfg, lib_path)
    except OSError as e:
        raise ToolError(f"could not back up the library, so nothing was changed: {e}")
    try:
        os.rename(real, dst)
    except OSError as e:
        raise ToolError(f"could not rename the file: {e}")
    kept_tags = kept_notes = False
    if lib_path and os.path.isfile(lib_path):
        try:
            lib = lib_mod.Library.open_existing(lib_path)
            if lib is not None:
                lib.rename(real, dst)                  # writes the library itself; keeps tags, colour and rating
                assets.LIB_CACHE.pop("v", None)
                kept_tags = True
        except Exception:
            pass                                       # the rename on disk already succeeded; this is best-effort
    try:
        kept_notes = notes_mod.move_sidecar(real, dst)
    except Exception:
        pass
    out["renamed"] = True
    out["kept_tags"] = kept_tags
    out["kept_notes"] = kept_notes
    out.update(_log(cfg, {"from": real, "to": dst, "backup": backup, "kept_tags": kept_tags, "kept_notes": kept_notes}))
    out["note"] = ("renamed. " + ("Its tags, colour and rating followed it. " if kept_tags else "") +
                   ("Its review notes followed it. " if kept_notes else "") +
                   "A running app may need the folder refreshed (or a restart) to show the change.")
    return out
