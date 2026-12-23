"""Copying or moving models (with the files they need) from the MCP server: gleek_copy_models.

Switched off unless the person starts the server with --allow-copy. When it is on, it can only transfer files that
already exist in an allowed folder to another allowed folder, and it never overwrites anything -- a clashing name
gets a number instead, exactly as the app's own dual-pane file manager behaves. By default it copies (the source
always stays where it was); pass move=true to take the source away instead -- for example, landing a model a
Blender MCP session just regenerated into a folder the library watches, without leaving the scratch copy behind.
A companion another model in the same folder also uses is always copied, even in move mode, since taking it would
break that other model. A moved model keeps its tags, colour, rating and review notes, as in the app (the library is
backed up first). An OBJ brings its .mtl and textures, a glTF its .bin and images, a Collada file its images.
Every call previews by default (dry_run); a real transfer appends one line to an audit log in the output folder.
No Qt here.
"""
from __future__ import annotations

import os

import fileops
import mcp_assets as assets
from mcp_core import Config, ToolError, append_log, backup_library, check_readable

MAX_MODELS = 50                                    # most paths one call may copy
LOG_NAME = "gleek-copy-log.log"


def _need_on(cfg: Config) -> None:
    if not cfg.allow_copy:
        raise ToolError("copying models is switched off: the person has to start the server with --allow-copy first")
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")


def _log(cfg: Config, dest: str, move: bool, result, extra: dict) -> dict:
    try:
        append_log(cfg, LOG_NAME, "gleek_copy_models",
                   {"dest": dest, "move": move, "models": [{"from": s, "to": d} for s, d, _m in result.models],
                    "files": result.copies, "errors": result.errors, **extra})
    except OSError:
        pass                                        # the transfer itself already succeeded; a log failure should not undo it
    return {"audit_log": str(cfg.out / LOG_NAME)}


def copy_models(cfg: Config, paths: list, dest: str, dry_run: bool = True, move: bool = False) -> dict:
    """Copy (or, with move=true, move) one or more models, and the companion files they need (textures, .mtl,
    .bin), into another allowed folder. By default the originals are left exactly where they are; move=true takes
    them away instead, except a companion another model in the same folder also uses, which is always copied so
    that model is not broken. Nothing at the destination is ever overwritten: a name that is already taken there
    gets a number instead."""
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if not isinstance(move, bool):
        raise ToolError("move must be true or false")
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_MODELS:
        raise ToolError(f"paths must be a list of 1 to {MAX_MODELS} model paths")
    real_paths = []
    for p in paths:
        real = str(check_readable(cfg, p))
        if not assets._is_model(real):
            raise ToolError(f"only model files can be {'moved' if move else 'copied'}: {real}")
        real_paths.append(real)
    dest_real = str(check_readable(cfg, dest, "dir"))
    try:
        plan = fileops.plan_transfer(real_paths, dest_real, move=move, companions=True)
    except fileops.FileOpsError as e:
        raise ToolError(str(e))
    bundles = [{"model": b.model.src, "to": b.model.dst,
               "companions": [{"path": c.src, "to": c.dst, "action": c.action} for c in b.companions]}
               for b in plan.bundles]
    verb, verbed = ("move", "moved") if move else ("copy", "copied")
    out = {"ok": True, "dry_run": dry_run, "move": move, "dest": dest_real, "requested": len(real_paths),
           "to_copy": len(plan.bundles), "files": plan.file_count(), "models": bundles,
           "skipped": [{"path": p, "reason": r} for p, r in plan.skipped], "notes": plan.notes}
    if dry_run:
        out["note"] = f"preview only: nothing was {verbed}. Repeat the call with dry_run=false to {verb} these files."
        return out
    if not plan.bundles:
        out["note"] = f"nothing to {verb}: every model was skipped (see skipped)." if plan.skipped else f"nothing to {verb}."
        return out
    lib_path, backup = assets.find_library(cfg), None
    if move and lib_path and os.path.isfile(lib_path):       # the labels will follow the files, so the library is about to change
        try:
            backup = backup_library(cfg, lib_path)
        except OSError as e:
            raise ToolError(f"could not back up the library, so nothing was changed: {e}")
    result = fileops.execute(plan)
    gone = [(s, d) for s, d, moved in result.models if moved]
    extra = {}
    if gone:                                                 # as in the app: tags, colour, rating and review notes go with the model
        kept_tags, kept_notes = assets.follow_moves(lib_path, gone)
        extra = {"backup": backup, "kept_tags": kept_tags, "kept_notes": kept_notes}
        if backup and not kept_tags:
            out["warning"] = "the models were moved, but the library could not be updated: gleek_relink_library can re-attach their labels"
    out["copied"] = len(result.models)
    out["copied_models"] = [{"from": s, "to": d} for s, d, _moved in result.models]
    out["files_written"] = len(result.copies) + len(result.moves)
    out.update(_log(cfg, dest_real, move, result, extra))
    if result.errors:
        out["errors"] = result.errors
        out["note"] = (f"{len(result.errors)} of {len(plan.bundles)} model(s) could not be {verbed}; see errors. "
                       "Anything not yet transferred was left in place.")
    elif move:
        out["note"] = "moved. A companion shared with another model was copied, not taken, so that model still has it; nothing at the destination was ever overwritten."
    else:
        out["note"] = "copied. The originals were left in place; nothing at the destination was ever overwritten."
    return out
