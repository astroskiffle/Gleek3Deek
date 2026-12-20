"""Converting a model to another format from the MCP server: gleek_export.

No permission flag is needed beyond --out (the same as a render): nothing is ever changed, moved or deleted, a new
file is simply written into its own new folder inside the output folder. Runs `main.py export` as a subprocess,
the same way a render does, so this long-lived server process never itself needs to load VTK.
"""
from __future__ import annotations

import json
import os

import mcp_core as core
import part_select
from mcp_core import Config, ToolError, check_readable

FORMATS = ("stl", "stl-ascii", "obj", "glb", "ply", "ply-ascii")
MAX_NAME = 80


def _parse(stdout: str):
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def export_model(cfg: Config, path: str, format: str, name: str = None, parts=None, simplify: float = None,
                 materials: bool = True, origin: str = "keep") -> dict:
    """Convert a model to STL, OBJ, glTF binary (GLB) or PLY. GLB and OBJ keep materials and textures unless
    materials=false; STL and PLY are geometry only either way. simplify (percent of triangles to keep, 1 to 100)
    reduces the triangle count, but it is not available for GLB (no decimated glTF writer here), and for OBJ it
    drops materials too, the same way the app's own export dialog does when simplifying. parts limits the export
    to some parts, written the same way gleek_inspect numbers them (e.g. '1,15-17,\"Bezel Frame\"'); the default is
    every part. Writes one new file into its own folder in the output folder; the source model is never changed,
    moved or deleted."""
    real = str(check_readable(cfg, path))
    if not isinstance(format, str) or format not in FORMATS:
        raise ToolError(f"format must be one of {', '.join(FORMATS)}")
    if name is not None and (not isinstance(name, str) or not name.strip() or len(name) > MAX_NAME or any(c in name for c in "/\\:\0")):
        raise ToolError("name must be a short plain file stem, with no path separators")
    parts_spec = None
    if parts is not None:
        try:
            parts_spec = part_select.spec_from(parts, "parts")
        except ValueError as e:
            raise ToolError(str(e))
    if simplify is not None and (isinstance(simplify, bool) or not isinstance(simplify, (int, float)) or not 1 <= simplify <= 100):
        raise ToolError("simplify must be a number from 1 to 100")
    if not isinstance(materials, bool):
        raise ToolError("materials must be true or false")
    if origin not in ("keep", "centre", "base"):
        raise ToolError("origin must be keep, centre or base")
    if format == "glb" and simplify is not None:
        raise ToolError("format glb does not support simplify (no decimated glTF writer here); drop simplify, or choose obj, stl or ply")

    out_dir = core.new_out_dir(cfg, os.path.splitext(os.path.basename(real))[0])
    args = [real, "--out", str(out_dir), "--format", format]
    if name:
        args += ["--name", name]
    if parts_spec:
        args += ["--parts", parts_spec]
    if simplify is not None:
        args += ["--simplify", str(simplify)]
    if not materials:
        args += ["--no-materials"]
    if origin != "keep":
        args += ["--origin", origin]
    cmd = core.command(cfg, "export", args)
    res = core.run(cfg, cmd, cfg.timeout)
    out = {"ok": False, "seconds": round(res.seconds, 1)}
    if res.timed_out:
        out["message"] = "timed out after %d s" % round(res.seconds)
    elif res.code == 0:
        info = _parse(res.stdout) or {}
        files = core.files_in(out_dir)
        if files:
            out["ok"] = True
            out["path"] = info.get("path", files[0])
            for k in ("format", "size", "objects", "faces", "materials", "textures", "faces_before"):
                if k in info:
                    out[k] = info[k]
        else:
            out["message"] = "the command finished but made no file"
    elif res.code == 2:
        out["message"] = "the export command refused these settings: " + core.reason(res.stderr or res.stdout)
    elif res.code == 3:
        out["message"] = "the model could not be exported: " + core.reason(res.stderr or res.stdout)
    else:
        out["message"] = f"the export command failed (exit {res.code}): " + core.tail(res.stderr, 600)
    if not out["ok"]:
        core.drop_if_empty(cfg, out_dir)
    log = core.tail(res.stdout)
    if log:
        out["log"] = log
    return out
