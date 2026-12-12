"""Tidying the output folder for the MCP server: remove folders that hold nothing at all.

Switched off unless the person starts the server with --allow-tidy-out. It can only remove a folder inside the output folder that
contains no file, link or anything else, however deep, using rmdir (which refuses a folder with anything in it), so a file can never
be removed. The output folder itself, links and folders touched in the last few minutes (a render may still be filling them) are
left alone. Previews by default, and every removal is written to an audit log in the output folder. No Qt or VTK.
"""
from __future__ import annotations

import json
import os
import time

from mcp_core import Config, ToolError

LOG_NAME = "gleek-tidy.log"
MIN_AGE_DEFAULT = 10                               # minutes a folder must have been left alone
MAX_FOLDERS = 5000                                 # most folders looked at in one call


def _need_on(cfg: Config) -> None:
    if not cfg.allow_tidy_out:
        raise ToolError("tidying the output folder is switched off: the person has to start the server with --allow-tidy-out first")
    if cfg.out is None or not os.path.isdir(cfg.out):
        raise ToolError("there is no output folder to tidy yet")


def find_empty(cfg: Config, min_age_minutes: float):
    """The outermost folders under the output folder whose whole tree holds nothing but empty folders and has not changed for at
    least `min_age_minutes`. Returns (folders, stopped_early)."""
    out = os.path.realpath(cfg.out)
    cutoff = time.time() - min_age_minutes * 60
    empty: dict = {}                                # folder -> True when its whole tree is empty and old enough
    seen = 0
    stopped = False
    for root, dirs, files in os.walk(out, topdown=False, followlinks=False):
        seen += 1
        if seen > MAX_FOLDERS:
            stopped = True
            break
        if root == out:
            continue
        ok = not files and not os.path.islink(root)
        for d in dirs:
            p = os.path.join(root, d)
            if os.path.islink(p) or not empty.get(p):
                ok = False
        try:
            if ok and os.stat(root).st_mtime > cutoff:
                ok = False
        except OSError:
            ok = False
        empty[root] = ok
    top = sorted(p for p, ok in empty.items() if ok and not empty.get(os.path.dirname(p)))
    return top, stopped


def tidy_outputs(cfg: Config, dry_run: bool = True, min_age_minutes: float = MIN_AGE_DEFAULT, limit: int = 200) -> dict:
    _need_on(cfg)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    if isinstance(min_age_minutes, bool) or not isinstance(min_age_minutes, (int, float)) or not 1 <= min_age_minutes <= 100000:
        raise ToolError("min_age_minutes must be a number from 1 up")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
        raise ToolError("limit must be a whole number from 1 to 1000")
    top, stopped = find_empty(cfg, min_age_minutes)
    out = {"ok": True, "dry_run": dry_run, "output_folder": str(cfg.out), "empty_folders": len(top), "folders": top[:limit],
           "truncated": len(top) > limit, "stopped_early": stopped}
    if dry_run:
        out["note"] = ("preview only: nothing was removed. These folders hold no file at all (not even in sub-folders) and were left alone "
                       f"for at least {min_age_minutes:g} minutes. Repeat with dry_run=false to remove them. Only empty folders are ever "
                       "removed; no file is touched.")
        return out
    removed = []
    for top_dir in top:
        for root, _dirs, _files in os.walk(top_dir, topdown=False, followlinks=False):
            if os.path.islink(root):
                continue
            try:
                os.rmdir(root)                      # refuses anything that is not empty
            except OSError:
                pass
        if not os.path.exists(top_dir):
            removed.append(top_dir)
    if removed:
        try:
            with open(os.path.join(cfg.out, LOG_NAME), "a", encoding="utf-8") as f:
                f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": "gleek_tidy_renders", "removed": removed},
                                   ensure_ascii=False) + "\n")
        except OSError:
            out["log_warning"] = "the folders were removed but the audit log could not be written"
    out["removed"] = len(removed)
    out["audit_log"] = os.path.join(str(cfg.out), LOG_NAME)
    out["note"] = "removed empty folders only; no file was touched."
    return out
