"""How a picture looks in render mode: shading, lighting, background, overlays and the path tracer.

The options are the command-line counterparts of the viewer's own controls (they call the same viewer methods), so a render from a
script matches what you would set up by hand. Parsing and checking need no window; applying needs a Viewer.
"""
from __future__ import annotations

import argparse
import os

MODES = ["surface", "wire", "points", "matcap", "albedo", "normals"]
SAMPLE_RANGE = (1, 4096)


def add_look_arguments(p: argparse.ArgumentParser):
    g = p.add_argument_group("Look (shading, lighting, background, path tracing)")
    g.add_argument("--mode", choices=MODES, help="shading: " + ", ".join(MODES) + " (default surface, or matcap with --matcap)")
    g.add_argument("--matcap", metavar="NAME", help="a MatCap by name (as in the M cycle), e.g. \"Studio Soft\"; implies --mode matcap")
    g.add_argument("--env", metavar="PRESET|FILE", help="lighting: a built-in preset (Studio Soft, Overcast, Midday Sun, Golden Hour, "
                   "Blue Hour, Dramatic Rim, Neutral Grey, Photo Studio) or a saved environment preset .json")
    g.add_argument("--hdri", metavar="FILE", help="a panorama (.hdr, JPG or PNG; not EXR) for the lighting and sky; the lighting is fitted to it")
    g.add_argument("--skybox", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the panorama as the sky")
    g.add_argument("--exposure", type=float, metavar="STOPS", help="exposure in stops, -3 to 3")
    g.add_argument("--background", metavar="COLOR", help="a colour (#rrggbb), a name (dark-gradient, mid-grey, light-grey, white, black) "
                   "or 'transparent' (PNG output only)")
    g.add_argument("--axes", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the axes gizmo")
    g.add_argument("--grid", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the ground grid")
    g.add_argument("--floor", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the ground floor (turns the lighting on)")
    g.add_argument("--shadow", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the blob shadow (turns the lighting on)")
    g.add_argument("--up", choices=["Y", "Z", "y", "z"], help="which axis is up for this model (default: as the app remembers or guesses)")
    r = p.add_argument_group("Path tracing (NVIDIA RTX; needs the Mitsuba package)")
    r.add_argument("--raytrace", action="store_true", help="make screenshots, turntables and contact sheets with the path tracer")
    r.add_argument("--samples", type=int, metavar="N", help="samples per pixel (1-4096; default 256 for pictures, 128 for turntables)")
    r.add_argument("--no-denoise", action="store_true", help="path tracing: leave the grain, do not use the OptiX denoiser")


def _slug(text: str) -> str:
    return "".join(ch for ch in str(text).lower() if ch.isalnum())


def parse_color(text: str):
    """'#ff8800' / 'ff8800' / '#f80' -> (r, g, b) in 0..1. Raises ValueError."""
    t = text.strip().lstrip("#")
    if len(t) == 3:
        t = "".join(c * 2 for c in t)
    if len(t) != 6:
        raise ValueError(f"'{text}' is not a colour (use #rrggbb)")
    try:
        return tuple(int(t[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        raise ValueError(f"'{text}' is not a colour (use #rrggbb)")


def parse_look(args) -> dict:
    """Check the look options and turn them into a plain dict. Raises ValueError with a message for the user."""
    from environment import ENV_BUILTIN_PRESETS
    from viewer_helpers import BACKGROUNDS
    from matcap import MATCAPS
    look = {}
    mode = args.mode
    if args.matcap:
        names = {_slug(n): n for n, _c in MATCAPS}
        hit = names.get(_slug(args.matcap))
        if hit is None:
            raise ValueError("unknown --matcap '%s'; choose from: %s" % (args.matcap, ", ".join(n for n, _c in MATCAPS)))
        if mode not in (None, "matcap"):
            raise ValueError("--matcap goes with --mode matcap")
        look["matcap"] = hit
        mode = "matcap"
    if mode == "matcap" and "matcap" not in look:
        look["matcap"] = None                                  # the first one
    if mode:
        look["mode"] = mode
    if args.env and args.hdri:
        raise ValueError("use --env or --hdri, not both (--hdri brings its own lighting)")
    if args.env:
        presets = {_slug(n): n for n in ENV_BUILTIN_PRESETS}
        if _slug(args.env) in presets:
            look["env_preset"] = presets[_slug(args.env)]
        elif os.path.isfile(args.env):
            look["env_file"] = os.path.abspath(args.env)
        else:
            raise ValueError("--env '%s' is neither a built-in preset (%s) nor an existing .json file"
                             % (args.env, ", ".join(ENV_BUILTIN_PRESETS)))
    if args.hdri:
        if not os.path.isfile(args.hdri):
            raise ValueError(f"--hdri '{args.hdri}' does not exist")
        look["hdri"] = os.path.abspath(args.hdri)
    if args.exposure is not None:
        if not (-3.0 <= args.exposure <= 3.0):
            raise ValueError("--exposure must be between -3 and 3")
        look["exposure"] = float(args.exposure)
    if args.skybox is not None:
        look["skybox"] = bool(args.skybox)
    if args.background:
        b = args.background.strip()
        if _slug(b) == "transparent":
            look["transparent"] = True
        else:
            names = {_slug(n): i for i, (n, _a, _b) in enumerate(BACKGROUNDS)}
            if _slug(b) in names:
                look["bg_index"] = names[_slug(b)]
            else:
                look["bg_color"] = parse_color(b)
    for key in ("axes", "grid", "floor", "shadow"):
        val = getattr(args, key)
        if val is not None:
            look[key] = bool(val)
    if args.up:
        look["up"] = args.up.upper()
    if args.raytrace:
        look["raytrace"] = True
        if args.samples is not None and not (SAMPLE_RANGE[0] <= args.samples <= SAMPLE_RANGE[1]):
            raise ValueError("--samples must be between %d and %d" % SAMPLE_RANGE)
        look["samples"] = int(args.samples) if args.samples else 0
        look["denoise"] = not args.no_denoise
    elif args.samples is not None or args.no_denoise:
        raise ValueError("--samples and --no-denoise need --raytrace")
    return look


def uses_environment(look: dict) -> bool:
    return any(k in look for k in ("env_preset", "env_file", "hdri", "exposure", "skybox", "floor", "shadow"))


def apply_look(v, look: dict):
    """Set the viewer up as the look says. Called for each model after it has been shown and before the picture is taken.
    Raises RuntimeError for something that cannot be done (a panorama that will not load, a preset file that is not one)."""
    if "up" in look and v.up_axis != look["up"]:
        v.toggle_up_axis()
    if "env_preset" in look:
        v.apply_builtin_preset(look["env_preset"])
    if "env_file" in look:
        import json
        from environment import preset_to_env
        try:
            with open(look["env_file"], "r", encoding="utf-8") as fh:
                env, _missing, name = preset_to_env(json.load(fh), os.path.dirname(look["env_file"]))
        except (OSError, ValueError) as e:
            raise RuntimeError(f"could not use the environment preset: {e}")
        v.apply_environment_preset(env, _missing, name or "Environment")
    if "hdri" in look:
        v.load_panorama(look["hdri"])
        if v._pano is None or getattr(v, "_pano_path", "") != look["hdri"]:
            raise RuntimeError("the panorama could not be loaded")
    if uses_environment(look):
        v.env["enabled"] = True
        for key in ("skybox", "floor", "shadow"):
            if key in look:
                v.env[key] = bool(look[key])
        if "exposure" in look:
            v.env["exposure"] = look["exposure"]
        v._sync_env_action()
        v._save_env()
        v._env_refresh()
    if "bg_index" in look:
        v.set_background(look["bg_index"])
    if "bg_color" in look:
        from PySide6.QtGui import QColor
        from viewer_helpers import CUSTOM_BG
        r, g, b = look["bg_color"]
        v.settings.setValue("bg_custom", QColor.fromRgbF(r, g, b).name())
        v.set_background(CUSTOM_BG)
    v.shot_transparent = bool(look.get("transparent", False))
    if "axes" in look:
        v.set_axes(look["axes"])
    if "grid" in look:
        v.set_grid(look["grid"])
    if "mode" in look:
        if look["mode"] == "matcap":
            entries = v._matcaps()
            idx = 0
            if look.get("matcap"):
                idx = next((i for i, e in enumerate(entries) if e[0] == look["matcap"]), 0)
            v.matcap_idx = idx
        v.set_mode(look["mode"], force=True)
    v.rw.Render()


def enable_raytrace(v, look: dict):
    """Switch the path-traced view on for the current model (the pictures are then rendered by the path tracer)."""
    seen = []

    def note(text):
        seen.append(text)
    v.message.connect(note)
    try:
        v.pt_denoise = bool(look.get("denoise", True))
        v.set_pathtrace(True)
    finally:
        try:
            v.message.disconnect(note)
        except Exception:
            pass
    if not getattr(v, "pt_on", False):
        raise RuntimeError("the path tracer could not start" + (": " + seen[-1] if seen else ""))
    try:
        v._pt_timer.stop()                     # pictures are rendered on request, not by the live loop
    except Exception:
        pass


def leave_raytrace(v):
    if getattr(v, "pt_on", False):
        v.set_pathtrace(False)


def shot(v, look: dict, size: int = 0):
    """A picture of the current view: path-traced when asked for, else the 3D view as it is."""
    if look.get("raytrace") and getattr(v, "pt_on", False):
        img = v.grab_pathtraced(int(size or 0), look.get("samples") or None)
        if img is None:
            raise RuntimeError("the path-traced picture could not be made")
        return img
    return v.grab_image()
