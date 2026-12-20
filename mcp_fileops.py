"""Copying models (with the files they need) from the MCP server: gleek_copy_models.

Switched off unless the person starts the server with --allow-copy. When it is on, it can only copy files that
already exist in an allowed folder to another allowed folder: it never deletes, never moves (so a source file
always stays where it was), and it never overwrites anything -- a clashing name gets a number instead, exactly
as the app's own dual-pane file manager behaves. An OBJ brings its .mtl and textures, a glTF its .bin and images,
a Collada file its images; a companion another model also uses is copied, not taken from it. Every call previews
by default (dry_run); a real copy appends one line to an audit log in the output folder. No Qt here.
"""
from __future__ import annotations

import json
import os
import time

import fileops
import mcp_assets as assets
from mcp_core import Config, ToolError, check_readable

MAX_MODELS = 50                                    # most paths one call may copy
LOG_NAME = "gleek-copy-log.log"


def _need_on(cfg: Config) -> None:
    if not cfg.allow_copy:
        raise ToolError("copying models is switched off: the person has to start the server with --allow-copy first")
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")


def _log(cfg: Config, dest: str, result) -> dict:
    try:
        cfg.out.mkdir(parents=True, exist_ok=True)
        with open(cfg.out / LOG_NAME, "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": "gleek_copy_models", "dest": dest,
                                "models": [{"from": s, "to": d} for s, d, _m in result.models],
                                "files": result.copies, "errors": result.errors}, ensure_ascii=False) + "\n")
    except OSError:
        pass                                        # the copy itself already succeeded; a log failure should not undo it
    return {"audit_log": str(cfg.out / LOG_NAME)}


def copy_models(cfg: Config, paths: list, dest: str, dry_run: bool = True) -> dict:
    """Copy one or more models, and the companion files they need (textures, .mtl, .bin), into another allowed
    folder. The originals are left exactly where they are. Nothing at the destination is ever overwritten: a name
    that is already taken there gets a number instead. A companion another model in the same folder also uses is
    copied there too, never moved away from it."""
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_MODELS:
        raise ToolError(f"paths must be a list of 1 to {MAX_MODELS} model paths")
    real_paths = []
    for p in paths:
        real = str(check_readable(cfg, p))
        if not assets._is_model(real):
            raise ToolError(f"only model files can be copied: {real}")
        real_paths.append(real)
    dest_real = str(check_readable(cfg, dest, "dir"))
    try:
        plan = fileops.plan_transfer(real_paths, dest_real, move=False, companions=True)
    except fileops.FileOpsError as e:
        raise ToolError(str(e))
    bundles = [{"model": b.model.src, "to": b.model.dst,
               "companions": [{"path": c.src, "to": c.dst, "action": c.action} for c in b.companions]}
               for b in plan.bundles]
    out = {"ok": True, "dry_run": dry_run, "dest": dest_real, "requested": len(real_paths), "to_copy": len(plan.bundles),
           "files": plan.file_count(), "models": bundles, "skipped": [{"path": p, "reason": r} for p, r in plan.skipped],
           "notes": plan.notes}
    if dry_run:
        out["note"] = "preview only: nothing was copied. Repeat the call with dry_run=false to copy these files."
        return out
    if not plan.bundles:
        out["note"] = "nothing to copy: every model was skipped (see skipped)." if plan.skipped else "nothing to copy."
        return out
    result = fileops.execute(plan)
    out["copied"] = len(result.models)
    out["copied_models"] = [{"from": s, "to": d} for s, d, _moved in result.models]
    out["files_written"] = len(result.copies)
    out.update(_log(cfg, dest_real, result))
    if result.errors:
        out["errors"] = result.errors
        out["note"] = f"{len(result.errors)} of {len(plan.bundles)} model(s) could not be copied; see errors. The originals were left in place."
    else:
        out["note"] = "copied. The originals were left in place; nothing at the destination was ever overwritten."
    return out
