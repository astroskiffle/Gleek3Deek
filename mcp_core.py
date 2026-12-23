"""The logic behind the MCP server (see mcp_server.py), with no MCP package and no Qt: which folders may be read, how a tool's
parameters become command-line flags, the limits, and running the existing `render` and `--info` commands as separate processes.

The server never draws anything itself. Each tool call runs `main.py render ...` (or `cli.py --info`) in a process of its own, one
at a time, so a render that crashes cannot take the server down and the app's saved settings are never touched (render mode uses
isolated settings). Models are read only from the folders the user allowed; pictures are written only inside the output folder, in
a new sub-folder per call, so nothing is ever replaced or moved (the one thing removed is a contact sheet's own scratch tiles).
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import ground_material
import part_select

VIEWS = ("front", "back", "left", "right", "top", "bottom", "iso")
MAPS = ("depth", "normal", "canny", "lines", "parts")
SHEETS = ("ortho4", "hybrid4")
ENVS = ("Studio Soft", "Overcast", "Midday Sun", "Golden Hour", "Blue Hour", "Dramatic Rim", "Neutral Grey", "Photo Studio")
BACKGROUNDS = ("dark-gradient", "mid-grey", "light-grey", "white", "black", "transparent")
DEFAULT_MATERIALS = ("auto", "none", "aluminium", "abs", "powder", "enamel")
ANIM_FORMATS = ("gif", "webp", "mp4", "png")
EASES = ("smooth", "linear", "in", "out")
EXPLODE_STYLES = ("radial", "x", "y", "z")
STAGGER_ORDERS = ("outer", "inner")
ASPECTS = ("16:9", "4:3", "1:1", "4:5", "9:16")
FRAMES = ("fit", "tight")
HDRI_EXTS = (".hdr", ".jpg", ".jpeg", ".png")
# Types the listing tool shows (the app reads more; `gleek_version` lists them all). A file with another extension can still be named directly.
MODEL_EXTS = (".glb", ".gltf", ".obj", ".stl", ".ply", ".fbx", ".dae", ".3mf", ".off", ".x3d", ".wrl", ".usd", ".usda", ".usdc", ".usdz",
              ".step", ".stp", ".iges", ".igs", ".brep", ".brp", ".blend", ".abc", ".3ds", ".lwo", ".ase", ".ms3d")

PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
MAX_PICTURE_MB = 60
PREVIEW_STILL_SIZE = 384
PREVIEW_ANIM_SIZE = 320
COLOUR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_LISTED = 500
LOG_TAIL = 1500


class ToolError(ValueError):
    """A problem with a tool call that the client should be told about in plain words."""


def console_exe(path: str) -> str:
    """For the packaged program: the console build beside the windowed one (Gleek3Deek.exe -> Gleek3Deekc.exe) when there is one, else
    `path` unchanged. The windowed exe has no usable standard output, so a render started through it could not report back."""
    p = Path(path)
    if p.suffix.lower() == ".exe" and p.stem.lower() == "gleek3deek":
        c = p.with_name(p.stem + "c" + p.suffix)
        if c.is_file():
            return str(c)
    return str(path)


@dataclass
class Config:
    roots: list = field(default_factory=list)      # folders models (and panoramas) may be read from
    out: Path | None = None                        # where pictures are written; a sub-folder per call
    max_samples: int = 512
    max_frames: int = 240
    max_size: int = 4096
    library: str = ""                              # the library file (tags, colours, ratings) the asset tools may read; "" = the one beside the program
    allow_notes: bool = False                      # may the assistant add a review note beside a model? (off: the server writes only pictures)
    allow_tidy_out: bool = False                   # may the assistant remove empty folders from the output folder?
    allow_library_write: bool = False              # may the assistant change tags, colours, ratings and re-attach moved files in the library?
    allow_visual_index: bool = False                # may the assistant render thumbnails and build the local visual-search index?
    allow_copy: bool = False                        # may the assistant copy models (with their companions) into an allowed folder?
    allow_rename: bool = False                      # may the assistant rename a model file in place, keeping its tags/notes attached?
    timeout: int = 1800                            # seconds for one call
    python: str = ""                               # the interpreter; default is this one
    main: str = ""                                 # main.py; default is the one beside this file

    def __post_init__(self):
        self.roots = [Path(os.path.realpath(r)) for r in self.roots]
        if self.out is not None:
            self.out = Path(os.path.realpath(self.out))
        if not self.python:
            self.python = console_exe(sys.executable) if getattr(sys, "frozen", False) else sys.executable
        if not self.main:
            self.main = str(Path(__file__).resolve().with_name("main.py"))


# ----- paths

def _inside(root: Path, p: Path) -> bool:
    try:
        p.relative_to(root)
        return True
    except ValueError:
        return False


def check_readable(cfg: Config, path: str, want: str = "file") -> Path:
    """The real path of `path` if it is an existing file (or folder, want='dir') inside an allowed folder; otherwise a ToolError.
    A symbolic link is never followed out of the allowed folders: the check is on the fully resolved path."""
    if not cfg.roots:
        raise ToolError("no folders are allowed: start the server with --allow FOLDER (one or more times)")
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ToolError("path is empty or invalid")
    p = Path(path.strip())
    if not p.is_absolute():
        raise ToolError("path must be absolute")
    real = Path(os.path.realpath(p))
    if not any(_inside(r, real) for r in cfg.roots):
        raise ToolError("that path is outside the allowed folders: " + ", ".join(str(r) for r in cfg.roots))
    if os.path.islink(p):
        raise ToolError("symbolic links are not followed")
    if want == "dir":
        if not real.is_dir():
            raise ToolError("not a folder: " + str(p))
    elif not real.is_file():
        raise ToolError("no such file: " + str(p))
    return real


def check_picture(cfg: Config, path: str) -> Path:
    """The real path of a picture the server may read: a picture file inside an allowed folder or inside the output folder (where its
    own renders go). Same rules as check_readable: absolute, no symbolic links, nothing outside."""
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ToolError("path is empty or invalid")
    p = Path(path.strip())
    if not p.is_absolute():
        raise ToolError("path must be absolute")
    real = Path(os.path.realpath(p))
    places = list(cfg.roots) + ([cfg.out] if cfg.out is not None else [])
    if not places:
        raise ToolError("no folders are allowed: start the server with --allow FOLDER and --out FOLDER")
    if not any(_inside(r, real) for r in places):
        raise ToolError("that picture is outside the allowed folders and the output folder: " + ", ".join(str(r) for r in places))
    if os.path.islink(p):
        raise ToolError("symbolic links are not followed")
    if not real.is_file():
        raise ToolError("no such file: " + str(p))
    if real.suffix.lower() not in PICTURE_EXTS:
        raise ToolError("not a picture type I can compare: use one of " + ", ".join(PICTURE_EXTS))
    if real.stat().st_size > MAX_PICTURE_MB * 1024 * 1024:
        raise ToolError(f"that picture is larger than {MAX_PICTURE_MB} MB")
    return real


def check_views(views) -> list:
    """The list of camera views for a views sheet: 2 to 7 different names from VIEWS."""
    if not isinstance(views, (list, tuple)) or not 2 <= len(views) <= len(VIEWS):
        raise ToolError(f"views must be a list of 2 to {len(VIEWS)} of: " + ", ".join(VIEWS))
    out = []
    for v in views:
        v = _choice("views", v, VIEWS)
        if v in out:
            raise ToolError("views must not repeat a view: " + v)
        out.append(v)
    return out


def new_out_dir(cfg: Config, stem: str, now: float | None = None) -> Path:
    """A new, empty folder inside the output folder for one call. Never reuses an existing one."""
    if cfg.out is None:
        raise ToolError("no output folder: start the server with --out FOLDER")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)[:60] or "model"
    base = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    cfg.out.mkdir(parents=True, exist_ok=True)
    for n in range(1000):
        d = cfg.out / f"{safe}_{base}" if n == 0 else cfg.out / f"{safe}_{base}_{n}"
        try:
            d.mkdir()
            return d
        except FileExistsError:
            continue
    raise ToolError("could not make an output folder")


BACKUP_DIR = "library-backups"


def backup_library(cfg: Config, lib_path: str) -> str:
    """Copy the library file into the output folder, under a new name each time, and return the copy's path. Every tool that is about
    to change the library calls this first; an OSError means there is no copy, so nothing may be changed."""
    folder = cfg.out / BACKUP_DIR
    folder.mkdir(parents=True, exist_ok=True)
    stem = "gleek3deek-library-" + time.strftime("%Y%m%d-%H%M%S")
    copy, n = folder / f"{stem}.json", 1
    while copy.exists():
        n += 1
        copy = folder / f"{stem}-{n}.json"
    shutil.copy2(lib_path, copy)
    return str(copy)


def append_log(cfg: Config, log_name: str, tool: str, row: dict) -> str:
    """Add one line about a change to an audit log in the output folder and return the log's path. Raises OSError when it cannot."""
    cfg.out.mkdir(parents=True, exist_ok=True)
    path = cfg.out / log_name
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": tool, **row}, ensure_ascii=False) + "\n")
    return str(path)


def list_models(cfg: Config, folder: str, recursive: bool = False, limit: int = 200) -> dict:
    root = check_readable(cfg, folder, "dir")
    limit = max(1, min(int(limit), MAX_LISTED))
    out, total = [], 0
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            if e.is_symlink():
                continue                                    # links are never followed
            if e.is_dir():
                if recursive:
                    stack.append(Path(e.path))
            elif e.is_file() and e.name.lower().endswith(MODEL_EXTS):
                total += 1
                if len(out) < limit:
                    try:
                        size = e.stat().st_size
                    except OSError:
                        size = None
                    out.append({"path": e.path, "mb": None if size is None else round(size / 1048576, 2)})
    return {"folder": str(root), "count": total, "shown": len(out), "truncated": total > len(out), "models": out}


# ----- parameters to flags

def drop_if_empty(cfg: Config, d) -> bool:
    """Remove the folder a call just made when it ended up with nothing in it (a failed or refused call), with any empty sub-folders.
    Only folders directly inside the output folder, never a link, and only ever with rmdir, which refuses a folder that holds
    anything: a file can never be removed this way. True if the folder is gone."""
    try:
        d = Path(d)
        if cfg.out is None or d.is_symlink() or not d.is_dir() or os.path.dirname(os.path.realpath(d)) != os.path.realpath(cfg.out):
            return False
        for root, dirs, _files in os.walk(d, topdown=False, followlinks=False):
            if not os.path.islink(root):
                try:
                    os.rmdir(root)
                except OSError:
                    pass
        return not d.exists()
    except OSError:
        return False


def _num(name, v, lo, hi, kind=float):
    try:
        x = kind(v)
    except (TypeError, ValueError):
        raise ToolError(f"{name} must be a number") from None
    if not (lo <= x <= hi):
        raise ToolError(f"{name} must be between {lo} and {hi}")
    return x


def _choice(name, v, options):
    if v not in options:
        raise ToolError(f"{name} must be one of: " + ", ".join(options))
    return v


def look_args(cfg: Config, p: dict) -> list:
    """Flags for the options shared by stills and animations. Unset (None) options add nothing, so the app's defaults apply."""
    a = []
    g = p.get
    if g("view") is not None:
        a += ["--view", _choice("view", g("view"), VIEWS)]
    if g("fov") is not None:
        a += ["--fov", str(_num("fov", g("fov"), 10, 90))]
    if g("ortho"):
        a += ["--ortho"]
    if g("azimuth") is not None:
        a += ["--azimuth", str(_num("azimuth", g("azimuth"), -360, 360))]
    if g("elevation") is not None:
        a += ["--elevation", str(_num("elevation", g("elevation"), -88, 88))]
    if g("zoom") is not None:
        a += ["--zoom", str(_num("zoom", g("zoom"), 0.1, 10))]
    if g("frame") is not None:
        a += ["--frame", _choice("frame", g("frame"), FRAMES)]
    if g("up") is not None:
        a += ["--up", _choice("up", str(g("up")).upper(), ("Y", "Z"))]
    if g("env"):
        a += ["--env", _choice("env", g("env"), ENVS)]
    if g("hdri"):
        h = check_readable(cfg, g("hdri"))
        if h.suffix.lower() not in HDRI_EXTS:
            raise ToolError("hdri must be one of: " + ", ".join(HDRI_EXTS))
        a += ["--hdri", str(h)]
    for name in ("skybox", "axes", "grid", "floor", "shadow"):
        if g(name) is not None:
            a += ["--" + name if g(name) else "--no-" + name]
    if g("white_backdrop"):
        a += ["--white-backdrop"]
    if g("ground_material"):
        a += ["--ground-material", _choice("ground_material", str(g("ground_material")).lower().replace("_", "-"), ground_material.names())]
    for name in ("ground_roughness", "ground_reflectivity"):
        if g(name) is not None:
            a += ["--" + name.replace("_", "-"), str(_num(name, g(name), 0, 1))]
    if g("ground_colour"):
        if not COLOUR_RE.match(str(g("ground_colour"))):
            raise ToolError("ground_colour must be #rrggbb")
        a += ["--ground-colour", str(g("ground_colour"))]
    if g("exposure") is not None:
        a += ["--exposure", str(_num("exposure", g("exposure"), -3, 3))]
    if g("background"):
        b = str(g("background"))
        if b not in BACKGROUNDS and not COLOUR_RE.match(b):
            raise ToolError("background must be #rrggbb or one of: " + ", ".join(BACKGROUNDS))
        a += ["--background", b]
    if g("section_axis"):
        pos = _num("section_pos", g("section_pos", 0.5), 0, 1)
        a += ["--section", f"{_choice('section_axis', str(g('section_axis')).lower(), ('x', 'y', 'z'))}:{pos}"]
        if g("section_flip"):
            a += ["--section-flip"]
    if g("explode") is not None:
        a += ["--explode", str(_num("explode", g("explode"), 0, 1))]
    if g("explode_style") is not None:
        a += ["--explode-style", _choice("explode_style", g("explode_style"), EXPLODE_STYLES)]
    if g("explode_visible_only"):
        a += ["--explode-visible-only"]
    for key in ("show_parts", "hide_parts"):
        if g(key) is not None:
            try:
                a += ["--" + key.replace("_", "-"), part_select.spec_from(g(key), key)]
            except ValueError as e:
                raise ToolError(str(e))
    if g("default_material") is not None:
        a += ["--default-material", _choice("default_material", g("default_material"), DEFAULT_MATERIALS)]
    if g("default_material_colour"):
        c = str(g("default_material_colour"))
        if not COLOUR_RE.match(c):
            raise ToolError("default_material_colour must look like #1E5AA8")
        a += ["--default-material-colour", c]
    if g("raytrace"):
        a += ["--raytrace"]
        if g("samples") is not None:
            a += ["--samples", str(_num("samples", g("samples"), 1, cfg.max_samples, int))]
        if g("denoise") is False:
            a += ["--no-denoise"]
    elif g("samples") is not None:
        raise ToolError("samples only applies with raytrace on")
    return a


def window_args(p: dict, cfg: Config) -> list:
    w, h = p.get("width"), p.get("height")
    if w is None and h is None:
        return []
    w = _num("width", w if w is not None else 1024, 256, 2048, int)
    h = _num("height", h if h is not None else 768, 256, 2048, int)
    return ["--window", f"{w}x{h}"]


CAMERA_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
PT_DEBUG = {"no_normal_maps": "GLEEK_PT_NO_NORMALMAPS", "no_orm": "GLEEK_PT_NO_ORM", "no_glow_doubling": "GLEEK_PT_NO_GLOWBOTH",
            "hard_alpha": "GLEEK_PT_HARD_ALPHA", "no_normal_tiling": "GLEEK_PT_NO_NORMAL_TILING", "no_tint": "GLEEK_PT_NO_TINT"}
PBR_DEBUG = ("normal", "up", "sundir", "nl", "sunlit", "refl", "specamb", "axx")


def camera_path(cfg: Config, name) -> Path:
    """Where a saved camera named `name` lives: <output folder>/cameras/<name>.json. Needs an output folder."""
    if cfg.out is None:
        raise ToolError("saved cameras need an output folder (start the server with --out)")
    if not isinstance(name, str) or not CAMERA_NAME_RE.match(name):
        raise ToolError("a camera name is 1 to 40 letters, digits, - or _, starting with a letter or digit")
    return cfg.out / "cameras" / f"{name}.json"


def saved_cameras(cfg: Config) -> list:
    """Names of the cameras saved in the output folder."""
    d = None if cfg.out is None else cfg.out / "cameras"
    if d is None or not d.is_dir():
        return []
    return sorted(p.stem for p in d.glob("*.json") if CAMERA_NAME_RE.match(p.stem))


def camera_args(cfg: Config, p: dict) -> list:
    """--camera / --save-camera / --focus for a still."""
    a = []
    g = p.get
    if g("focus") is not None:
        try:
            a += ["--focus", part_select.spec_from(g("focus"), "focus")]
        except ValueError as e:
            raise ToolError(str(e))
    if g("camera") is not None:
        clash = [k for k in ("azimuth", "elevation", "zoom", "focus") if g(k) is not None] + (["frame=tight"] if g("frame") == "tight" else [])
        if clash:
            raise ToolError("camera (a saved camera) replaces " + ", ".join(clash) + ": leave those out")
        f = camera_path(cfg, g("camera"))
        if not f.is_file():
            have = saved_cameras(cfg)
            raise ToolError(f"no saved camera named '{g('camera')}'" + (f"; saved cameras: {', '.join(have)}" if have else
                                                                         "; save one first with save_camera"))
        a += ["--camera", str(f)]
    if g("save_camera") is not None:
        f = camera_path(cfg, g("save_camera"))
        if f.exists() and not g("replace_camera"):
            raise ToolError(f"a camera named '{g('save_camera')}' is already saved; pick another name or set replace_camera")
        a += ["--save-camera", str(f)] + (["--force"] if f.exists() else [])
    elif g("replace_camera"):
        raise ToolError("replace_camera only applies with save_camera")
    return a


def debug_env(p: dict) -> dict:
    """Environment settings for one render's diagnostic switches (they change only that render): the path tracer's test
    switches and the shaded PBR view's single-value view. Empty when none are asked for."""
    env = {}
    for k in p.get("debug") or []:
        env[PT_DEBUG[_choice("debug", k, tuple(PT_DEBUG))]] = "1"
    if p.get("pbr_debug") is not None:
        env["GK_PBR_DEBUG"] = _choice("pbr_debug", p["pbr_debug"], PBR_DEBUG)
    if (p.get("debug") and not p.get("raytrace")):
        raise ToolError("debug switches act on the path tracer: set raytrace too (pbr_debug is the shaded view's)")
    if p.get("pbr_debug") is not None and p.get("raytrace"):
        raise ToolError("pbr_debug shows the shaded view: leave raytrace off")
    return env


def render_args(cfg: Config, model: Path, out_dir: Path, p: dict) -> list:
    """Arguments after `main.py render` for a still."""
    if p.get("preview"):                                    # a quick small look: no path tracing, a small picture
        p = dict(p, raytrace=False, size=min(int(p.get("size") or PREVIEW_STILL_SIZE), 512))
        p.pop("samples", None)
    a = [str(model), "--out", str(out_dir)]
    kind = p.get("kind", "screenshot")
    if kind == "screenshot":
        a += ["--screenshot"]
    elif kind == "maps":
        maps = p.get("maps") or ["depth", "normal", "canny"]
        if not isinstance(maps, (list, tuple)) or not maps:
            raise ToolError("maps must be a list")
        a += ["--maps", ",".join(_choice("maps", m, MAPS) for m in maps)]
    elif kind == "sheet":
        a += ["--sheet", _choice("sheet", p.get("sheet", "ortho4"), SHEETS)]
    else:
        raise ToolError("kind must be one of: screenshot, maps, sheet")
    if p.get("size") is not None:
        a += ["--size", str(_num("size", p["size"], 128, cfg.max_size, int))]
        if kind == "screenshot" and p.get("width") is None and p.get("height") is None:
            # --size only sizes maps and path-traced pictures; an ordinary screenshot is the window, so the window gets the size too
            w = max(256, min(int(p["size"]), 2048))
            p = dict(p, width=w, height=max(256, round(w * 0.75)))
    return a + window_args(p, cfg) + look_args(cfg, p) + camera_args(cfg, p)


def views_args(cfg: Config, model: Path, out_dir: Path, p: dict, views: list) -> list:
    """render_args for several directions at once: the model is loaded once, and each picture goes in out_dir/<view>."""
    a = render_args(cfg, model, out_dir, {k: x for k, x in p.items() if k != "view"})
    return a + ["--views", ",".join(views)]


def view_problem(res, view: str, out_dir: Path) -> str:
    """Why one view of a --views run has no picture: its own message, else what went wrong with the whole run."""
    own = [ln.strip()[len(f"failed: {view}: "):] for ln in (res.stderr or "").splitlines() if ln.strip().startswith(f"failed: {view}: ")]
    if own and not res.timed_out:
        res = Result(3, "", "failed: " + own[0], res.seconds)
    return summarise(res, out_dir).get("message") or "no picture was made"


def animate_args(cfg: Config, model: Path, out_dir: Path, p: dict) -> list:
    """Arguments after `main.py render` for an animation (a turntable when nothing else is set, an explode when it is)."""
    if p.get("preview"):                                    # a quick small look: no path tracing, few frames, a small picture
        p = dict(p, raytrace=False, size=min(int(p.get("size") or PREVIEW_ANIM_SIZE), 480))
        p.pop("samples", None)
        if p.get("duration") is not None:
            p["duration"] = min(float(p["duration"]), 3.0)
        else:
            p["frames"] = min(int(p.get("frames") or 12), 24)
    a = [str(model), "--out", str(out_dir), "--animate", _choice("format", p.get("format", "gif"), ANIM_FORMATS)]
    if p.get("duration") is not None:
        a += ["--duration", str(_num("duration", p["duration"], 0.5, 30))]
    elif p.get("frames") is not None:
        a += ["--frames", str(_num("frames", p["frames"], 8, cfg.max_frames, int))]
    if p.get("fps") is not None:
        a += ["--fps", str(_num("fps", p["fps"], 1, 60))]
    if p.get("size") is not None:
        a += ["--turn-size", str(_num("size", p["size"], 128, 1440, int))]
    if p.get("turn") is not None:
        a += ["--turn", str(_num("turn", p["turn"], 0, 360))]
    for key, flag in (("explode_from", "--explode-from"), ("explode_to", "--explode-to")):
        if p.get(key) is not None:
            a += [flag, str(_num(key, p[key], 0, 1))]
    if p.get("hold") is not None:
        a += ["--hold", str(_num("hold", p["hold"], 0, 60, int))]
    if p.get("pingpong"):
        a += ["--pingpong"]
    if p.get("ease") is not None:
        a += ["--ease", _choice("ease", p["ease"], EASES)]
    if p.get("stagger") is not None:
        a += ["--stagger", str(_num("stagger", p["stagger"], 0, 90))]
    if p.get("stagger_order") is not None:
        a += ["--stagger-order", _choice("stagger_order", p["stagger_order"], STAGGER_ORDERS)]
    if p.get("aspect") is not None:
        a += ["--aspect", _choice("aspect", p["aspect"], ASPECTS)]
    if p.get("zoom_out"):
        a += ["--zoom-out"]
    if p.get("fit_exploded") is False:
        a += ["--no-fit-exploded"]
    if p.get("moving_ground"):
        a += ["--moving-ground"]
    if p.get("follow_light") is False:
        a += ["--no-follow-light"]
    q = dict(p)
    for k in ("explode",):                                  # a single explode amount belongs to stills; animations use from/to
        q.pop(k, None)
    return a + window_args(p, cfg) + look_args(cfg, q)


def check_density(density) -> str:
    """The density as plain text for the command line, or "" for none. A material name or a number in g/cm3; anything else is refused
    (the command line would refuse it too, but this keeps the reason short and stops odd text reaching it)."""
    if density is None or (isinstance(density, str) and not density.strip()):
        return ""
    if isinstance(density, bool) or not isinstance(density, (int, float, str)):
        raise ToolError("density must be a number in g/cm3 or a material name")
    text = str(density).strip()
    if len(text) > 40 or not re.fullmatch(r"[A-Za-z0-9 ().,+-]+", text):
        raise ToolError("density must be a number in g/cm3 or a material name such as PLA, Aluminium or Steel")
    return text


def info_args(model: Path, sections: tuple = ("textures", "mesh", "measure"), density=None) -> list:
    ok = {"textures", "mesh", "uv", "measure", "parts", "lint"}
    bad = [s for s in sections if s not in ok]
    if bad:
        raise ToolError("sections must be from: " + ", ".join(sorted(ok)))
    d = check_density(density)
    return [str(model), "--json"] + ["--" + s for s in sections] + (["--density", d] if d else [])


# ----- running

_run_lock = threading.Lock()


def command(cfg: Config, mode: str, args: list) -> list:
    """The full command line. mode 'render' runs `main.py render`, 'info' runs `main.py <model> --info` (the same audit as cli.py),
    'export' runs `main.py export` (convert to STL/OBJ/GLB/PLY, no window needed)."""
    base = [cfg.python] if getattr(sys, "frozen", False) else [cfg.python, cfg.main]
    if mode == "render":
        return base + ["render"] + args
    if mode == "export":
        return base + ["export"] + args
    if mode == "info":
        return base + args + ["--info"]
    if mode == "version":
        return base + ["--version"]
    if mode == "formats":
        return base + ["--list-formats"]
    raise ToolError("unknown mode")


@dataclass
class Result:
    code: int | None
    stdout: str
    stderr: str
    seconds: float
    timed_out: bool = False


def run(cfg: Config, cmd: list, timeout: int | None = None, env: dict | None = None) -> Result:
    """Run one command, waiting for the lock first: only one render at a time. A busy server refuses at once rather than queueing."""
    if not _run_lock.acquire(blocking=False):
        raise ToolError("another render is already running; wait for it to finish")
    t0 = time.time()
    try:
        flags = 0x08000000 if os.name == "nt" else 0           # CREATE_NO_WINDOW: no console flashes up
        try:
            cp = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=timeout or cfg.timeout, creationflags=flags, stdin=subprocess.DEVNULL,
                                env=({**os.environ, **env} if env else None))
        except subprocess.TimeoutExpired as e:
            return Result(None, _text(e.stdout), _text(e.stderr), time.time() - t0, True)
        return Result(cp.returncode, cp.stdout or "", cp.stderr or "", time.time() - t0)
    finally:
        _run_lock.release()


def _text(x) -> str:
    return x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")


def tail(text: str, n: int = LOG_TAIL) -> str:
    text = (text or "").strip().replace("\r", "\n")
    return text if len(text) <= n else "..." + text[-n:]


def files_in(d: Path) -> list:
    out = []
    for root, _dirs, names in os.walk(d):
        for n in sorted(names):
            out.append(str(Path(root) / n))
    return sorted(out)


def reason(text: str, n: int = 600) -> str:
    """Why a render stopped, from what it printed: the lines the render command writes for a failure ('failed: ...' or 'error: ...')
    come first, whatever the model loader printed before them. Falls back to the end of the output."""
    lines = [ln.strip() for ln in (text or "").replace("\r", "\n").splitlines()]
    why = [re.sub(r"^(failed|error):\s*", "", ln, flags=re.I) for ln in lines if re.match(r"^(failed|error):", ln, re.I)]
    if why:
        out = "; ".join(dict.fromkeys(why))
        return out if len(out) <= n else out[:n] + "..."
    return tail(text, n)


def summarise(res: Result, out_dir: Path | None) -> dict:
    """The result of a render call as plain data. `ok` is True only when the command succeeded and made at least one file."""
    files = files_in(out_dir) if out_dir else []
    d = {"ok": False, "seconds": round(res.seconds, 1), "output_dir": str(out_dir) if out_dir else None, "files": files}
    if res.timed_out:
        d["message"] = "timed out after %d s; try fewer samples, a smaller size or fewer frames" % round(res.seconds)
    elif res.code == 0 and files:
        d["ok"] = True
    elif res.code == 0:
        d["message"] = "the command finished but made no file"
    elif res.code == 2:
        d["message"] = "the render command refused these settings: " + reason(res.stderr or res.stdout)
    elif res.code == 3:
        d["message"] = "the model could not be rendered: " + reason(res.stderr or res.stdout)
    else:
        d["message"] = ("the render command failed (exit %s). A render needs an unlocked desktop session; "
                        "it cannot run while the screen is locked or a remote session is disconnected. " % res.code) + tail(res.stderr, 600)
    log = tail(res.stdout)
    if log:
        d["log"] = log
    return d


def preview_png(path: str, max_side: int = 1024) -> bytes | None:
    """The first frame of a picture as PNG bytes, scaled to at most max_side on the long side; None when Pillow cannot read it."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            im.seek(0)
            im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
            im.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            im.save(buf, "PNG")
            return buf.getvalue()
    except Exception:
        return None


def preview_frames(path: str, count: int = 3, max_side: int = 1024) -> list:
    """[(frame number from 1, PNG bytes), ...]: one entry for a still picture, and for an animated GIF or WebP the first,
    middle and last frames (up to `count`), so an explode can be judged from where it starts to where it ends. [] when unreadable."""
    try:
        from PIL import Image
        out = []
        with Image.open(path) as im:
            n = max(1, int(getattr(im, "n_frames", 1)))
            idx = sorted({0, n // 2, n - 1}) if (n > 1 and count >= 3) else sorted({0, n - 1})[:max(1, count)]
            for i in idx:
                im.seek(i)
                fr = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                fr.thumbnail((max_side, max_side))
                buf = io.BytesIO()
                fr.save(buf, "PNG")
                out.append((i + 1, buf.getvalue()))
        return out
    except Exception:
        return []


def preview_files(files: list, limit: int = 4) -> list:
    """Paths worth showing in a reply: still pictures and animated pictures (a video has no preview here)."""
    shown = [f for f in files if f.lower().endswith((".png", ".gif", ".webp", ".jpg", ".jpeg"))]
    return shown[:limit]


def parse_info(res: Result):
    """The JSON the audit printed, or None."""
    try:
        return json.loads(res.stdout)
    except Exception:
        return None


PARTS_SORTS = ("order", "faces", "size")


def check_parts_args(parts_limit, parts_sort) -> None:
    if parts_sort not in PARTS_SORTS:
        raise ToolError("parts_sort must be one of: " + ", ".join(PARTS_SORTS))
    if isinstance(parts_limit, bool) or not isinstance(parts_limit, int) or not 1 <= parts_limit <= 500:
        raise ToolError("parts_limit must be a whole number from 1 to 500")


def _dims(v) -> str:
    return " x ".join(f"{x:.4g}" for x in v) if v else "-"


def compact_audit(data: dict, parts_limit: int = 100, parts_sort: str = "order") -> dict:
    """The audit with its two long lists squeezed to one line of text each, so a big model does not flood the conversation:
    the parts (`part_list`, cut at `parts_limit` after sorting by file order, faces or size) and the texture entries.
    Everything else is left as it was. Returns a new dict."""
    check_parts_args(parts_limit, parts_sort)
    out = dict(data)
    files = []
    for f in data.get("files", []):
        f = dict(f)
        pl = f.get("part_list")
        if isinstance(pl, dict):
            rows = list(pl.get("parts") or [])
            if parts_sort == "faces":
                rows.sort(key=lambda r: -(r.get("faces") or 0))
            elif parts_sort == "size":
                rows.sort(key=lambda r: -max(r.get("size") or [0]))
            shown = rows[:parts_limit]
            lines = []
            for r in shown:
                path = r.get("path") or []
                where = f" [{' > '.join(path[:-1])}]" if len(path) > 1 else ""
                maps = f" maps: {', '.join(r['maps'])}" if r.get("maps") else ""
                at = f" at {_dims(r['centre'])}" if r.get("centre") else ""
                lines.append(f"{r['part']}. {r['name']}{where} | {_dims(r.get('size'))}{at} | "
                             f"{r.get('faces', 0):,} faces | {r.get('colour', '-')}{maps}{'' if r.get('shown', True) else ' | hidden'}")
            f["part_list"] = {"count": pl.get("count"), "listed": len(lines), "sorted_by": parts_sort,
                              "format": "number. name [folders] | size (x y z) at centre (x y z) | faces | colour maps",
                              "parts": lines}
            if len(rows) > len(shown) or pl.get("truncated"):
                f["part_list"]["more"] = ("more parts exist than are listed: raise parts_limit (up to 500)"
                                          + ("" if parts_sort != "order" else ", or sort by faces or size to see the biggest first"))
        tx = f.get("textures")
        if isinstance(tx, dict) and isinstance(tx.get("entries"), list):
            tx = dict(tx)
            tx["entries"] = [f"{e.get('role')}: {e.get('width')}x{e.get('height')}, {e.get('channels')} ch, {e.get('bits')}-bit, "
                             f"{e.get('colour_space_inferred')}, used by {e.get('used_by_parts')} part(s)"
                             + (", repeat of an earlier entry" if e.get("repeat_of_earlier_entry") else "")
                             + (", very large" if e.get("very_large") else "")
                             + (", not a power of two" if e.get("non_power_of_two") else "")
                             for e in tx["entries"]]
            f["textures"] = tx
        files.append(f)
    if "files" in out:
        out["files"] = files
    return out
