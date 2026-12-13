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
    g.add_argument("--white-backdrop", action="store_true", help="a plain white background with no sky and no floor (the same as --no-skybox --no-floor "
                   "--background white); anything you give for those yourself still wins")
    g.add_argument("--ground-material", metavar="NAME", help="the ground floor's material: matte, satin, glossy-white, polished-black or mirror "
                   "(turns the floor on unless --no-floor). Reflections show with --raytrace; the normal view shows the colour only")
    g.add_argument("--ground-roughness", type=float, metavar="0-1", help="the ground's roughness on top of --ground-material (0 sharp, 1 matte)")
    g.add_argument("--ground-reflectivity", type=float, metavar="0-1", help="the ground's reflectivity on top of --ground-material (0 none, 1 mirror)")
    g.add_argument("--ground-colour", "--ground-color", dest="ground_colour", metavar="COLOR", help="the ground's colour (#rrggbb), instead of the panorama's floor colour")
    g.add_argument("--axes", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the axes gizmo")
    g.add_argument("--grid", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the ground grid")
    g.add_argument("--floor", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the ground floor (turns the lighting on)")
    g.add_argument("--shadow", action=argparse.BooleanOptionalAction, default=None, help="show (or hide) the blob shadow (turns the lighting on)")
    g.add_argument("--up", choices=["Y", "Z", "y", "z"], help="which axis is up for this model (default: as the app remembers or guesses)")
    x = p.add_argument_group("Cut and explode")
    x.add_argument("--section", metavar="AXIS[:POS]", help="cut the model open along x, y or z at POS (0 to 1 across the model, default 0.5), "
                   "as the Measure panel's cross-section does; e.g. y:0.4")
    x.add_argument("--section-flip", action="store_true", help="keep the other side of the cut")
    x.add_argument("--explode", type=float, metavar="X", help="move the parts apart, 0 (together) to 1 (fully apart)")
    x.add_argument("--explode-style", choices=["radial", "x", "y", "z"], help="explode direction (default: as the app remembers, radial)")
    c = p.add_argument_group("Camera (after --view)")
    c.add_argument("--azimuth", type=float, metavar="DEG", help="turn the camera around the model about the up axis (positive = counter-clockwise seen from above)")
    c.add_argument("--elevation", type=float, metavar="DEG", help="raise (+) or lower (-) the camera, up to 88 degrees from the horizon")
    c.add_argument("--zoom", type=float, metavar="X", help="closer (>1) or further (<1) after the framing, e.g. 1.3")
    c.add_argument("--frame", choices=["fit", "tight"], default="fit",
                   help="fit = the model's bounding sphere (as in the viewer); tight = as large as the picture allows, with a small margin")
    c.add_argument("--camera-position", metavar="X,Y,Z", help="put the camera here (model units), looking at --target; replaces --view")
    c.add_argument("--target", metavar="X,Y,Z", help="the point the camera looks at (default: the centre of the model); needs --camera-position")
    c.add_argument("--focus", metavar="LIST", help="frame these parts (numbers, ranges or names, as --show-parts) as large as the picture "
                   "allows, keeping the view direction; the rest of the model stays in the picture. --zoom still applies after it")
    c.add_argument("--camera", metavar="FILE", help="use the camera saved in FILE by --save-camera (replaces --view, --azimuth, "
                   "--elevation, --frame, --zoom, --focus and --camera-position); its window size is used unless --window is given")
    c.add_argument("--save-camera", metavar="FILE", help="write the camera of this render to FILE (JSON) for --camera, and for a "
                   "glTF model also as a Blender camera (location, target, up); an existing file is replaced only with --force")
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


def parse_xyz(text: str, what: str):
    try:
        v = [float(x) for x in text.replace(";", ",").split(",")]
    except ValueError:
        v = []
    if len(v) != 3:
        raise ValueError(f"{what} must look like 1.5,2,-3")
    return tuple(v)


def parse_look(args) -> dict:
    """Check the look options and turn them into a plain dict. Raises ValueError with a message for the user."""
    from environment import ENV_BUILTIN_PRESETS
    from viewer_helpers import BACKGROUNDS
    from matcap import MATCAPS
    look = {}
    ground = {}
    if getattr(args, "ground_material", None):
        import ground_material
        ground["material"] = ground_material.resolve(args.ground_material)
    for flag, key in (("ground_roughness", "rough"), ("ground_reflectivity", "reflect")):
        val = getattr(args, flag, None)
        if val is not None:
            if not (0.0 <= val <= 1.0):
                raise ValueError(f"--{flag.replace('_', '-')} must be between 0 and 1")
            ground[key] = float(val)
    if getattr(args, "ground_colour", None):
        ground["color"] = list(parse_color(args.ground_colour))
    if ground:
        look["ground"] = ground
        if args.floor is None:                                 # a ground material is for a floor that shows
            args.floor = True
    if getattr(args, "white_backdrop", False):                 # only fills in what was not asked for: an explicit option wins
        if args.skybox is None:
            args.skybox = False
        if args.floor is None:
            args.floor = False
        if not args.background:
            args.background = "white"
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
    if args.section:
        head, _sep, tail = args.section.partition(":")
        if head.lower() not in ("x", "y", "z"):
            raise ValueError("--section must start with x, y or z (for example y:0.4)")
        try:
            pos = float(tail) if tail else 0.5
        except ValueError:
            pos = -1.0
        if not (0.0 <= pos <= 1.0):
            raise ValueError("--section position must be a number from 0 to 1 (for example y:0.4)")
        look["section"] = ("xyz".index(head.lower()), pos)
        if args.section_flip:
            look["section_flip"] = True
    elif args.section_flip:
        raise ValueError("--section-flip needs --section")
    for flag in ("explode_from", "explode_to"):
        val = getattr(args, flag, None)
        if val is not None and not (0.0 <= val <= 1.0):
            raise ValueError(f"--{flag.replace('_', '-')} must be between 0 and 1")
    if args.explode is not None:
        if not (0.0 <= args.explode <= 1.0):
            raise ValueError("--explode must be between 0 and 1")
        look["explode"] = float(args.explode)
    if args.explode_style:
        if args.explode is None and not getattr(args, "animate", None):
            raise ValueError("--explode-style needs --explode (or --animate)")
        if args.explode is not None:
            look["explode_style"] = args.explode_style
    if args.azimuth is not None:
        look["azimuth"] = float(args.azimuth)
    if args.elevation is not None:
        if not (-88.0 <= args.elevation <= 88.0):
            raise ValueError("--elevation must be between -88 and 88")
        look["elevation"] = float(args.elevation)
    if args.zoom is not None:
        if not (0.05 <= args.zoom <= 50.0):
            raise ValueError("--zoom must be between 0.05 and 50")
        look["zoom"] = float(args.zoom)
    if args.frame == "tight":
        look["frame"] = "tight"
    if args.camera_position:
        look["camera_position"] = parse_xyz(args.camera_position, "--camera-position")
        if args.target:
            look["target"] = parse_xyz(args.target, "--target")
        if any(k in look for k in ("azimuth", "elevation", "frame")):
            raise ValueError("--camera-position replaces --view, --azimuth, --elevation and --frame")
    elif args.target:
        raise ValueError("--target needs --camera-position")
    if getattr(args, "focus", None) is not None:
        from part_select import parse_spec
        try:
            parse_spec(args.focus)
        except ValueError as e:
            raise ValueError(f"--focus: {e}")
        if "camera_position" in look:
            raise ValueError("--focus and --camera-position cannot be used together")
        look["focus"] = args.focus
    if getattr(args, "camera", None):
        if any(k in look for k in ("azimuth", "elevation", "frame", "zoom", "focus", "camera_position")):
            raise ValueError("--camera replaces --azimuth, --elevation, --frame, --zoom, --focus and --camera-position")
        look["camera_file"] = read_camera(args.camera)
    if getattr(args, "save_camera", None):
        if os.path.exists(args.save_camera) and not getattr(args, "force", False):
            raise ValueError(f"--save-camera: {args.save_camera} already exists (add --force to replace it)")
        look["save_camera"] = args.save_camera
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
    return any(k in look for k in ("env_preset", "env_file", "hdri", "exposure", "skybox", "floor", "shadow", "ground"))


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
        if "ground" in look:
            g = look["ground"]
            v.set_ground_material(g.get("material"), g.get("rough"), g.get("reflect"), g.get("color"))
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
    if "explode" in look:                                       # first: it changes where the parts are, and so the cut and the framing
        if look.get("explode_style"):
            v.set_explode_style(look["explode_style"])
        if look["explode"] > 0 and not v.can_explode():
            raise RuntimeError("this model has one piece, so there is nothing to explode")
        v.set_explode(look["explode"])
    if "section" in look:
        ax, pos = look["section"]
        v.set_section_axis(ax)
        v.set_section_pos(pos)
        v.set_section_flip(bool(look.get("section_flip")))
        v.set_section(True)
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


# ----- camera
def _model_points(v, cap: int = 20000, actors=None):
    """World-space points of the visible parts (or of `actors`), a sample of them on a big model, for fitting the view."""
    import numpy as np
    from vtkmodules.util import numpy_support
    from formats import _mapper_data
    vis = list(actors) if actors else ([a for a in v.actors if a.GetVisibility()] or v.actors)
    per = max(200, cap // max(1, len(vis)))
    out = []
    for a in vis:
        m = a.GetMapper()
        pd = _mapper_data(m) if m is not None else None
        if pd is None or pd.GetPoints() is None:
            continue
        pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float64)
        if len(pts) > per:
            pts = pts[::int(np.ceil(len(pts) / per))]
        mat = a.GetMatrix()
        M = np.array([[mat.GetElement(i, j) for j in range(4)] for i in range(4)])
        out.append(pts @ M[:3, :3].T + M[:3, 3])
    if not out:
        lo, hi = v._model_bounds()
        return np.array([lo, hi], float)
    return np.vstack(out)


def _max_ndc(cam, pts, aspect: float) -> float:
    """How far from the middle of the picture the farthest point lies (1 = the edge); large if a point is behind the camera."""
    import numpy as np
    mat = cam.GetCompositeProjectionTransformMatrix(aspect, -1.0, 1.0)
    M = np.array([[mat.GetElement(i, j) for j in range(4)] for i in range(4)])
    h = np.c_[pts, np.ones(len(pts))] @ M.T
    w = h[:, 3]
    if np.any(w <= 1e-12):
        return 1e9
    ndc = h[:, :2] / w[:, None]
    return float(np.abs(ndc).max())


def frame_tight(v, margin: float = 0.06, actors=None):
    """Fill the picture with the model (or with `actors`): keep the viewing direction, centre it and move in (or scale) until
    its farthest point is `margin` from the edge. Better than the bounding sphere for a long, low model seen end-on."""
    import numpy as np
    pts = _model_points(v, actors=actors)
    lo, hi = pts.min(0), pts.max(0)
    centre = (lo + hi) / 2.0
    cam = v.renderer.GetActiveCamera()
    d = np.array(cam.GetDirectionOfProjection())
    w, h = v.rw.GetSize()
    aspect = float(w) / max(float(h), 1.0)
    target = 1.0 - margin
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    if cam.GetParallelProjection():
        dist = max(cam.GetDistance(), diag * 2.0)
        cam.SetFocalPoint(*centre)
        cam.SetPosition(*(centre - d * dist))
        a, b = diag * 1e-4, diag * 4.0
        for _ in range(40):
            mid = (a + b) / 2.0
            cam.SetParallelScale(mid)
            if _max_ndc(cam, pts, aspect) > target:
                a = mid
            else:
                b = mid
        cam.SetParallelScale(b)
    else:
        a, b = diag * 0.05, diag * 60.0
        cam.SetFocalPoint(*centre)
        for _ in range(48):
            mid = (a + b) / 2.0
            cam.SetPosition(*(centre - d * mid))
            if _max_ndc(cam, pts, aspect) > target:
                a = mid
            else:
                b = mid
        cam.SetPosition(*(centre - d * b))
    v.renderer.ResetCameraClippingRange()


def apply_camera(v, look: dict):
    """After the view has been set: turn, tilt, frame, zoom, or place the camera exactly."""
    import math
    import numpy as np
    from viewer_helpers import turntable_rel
    cam = v.renderer.GetActiveCamera()
    if "camera_file" in look:
        set_camera(v, look["camera_file"])
        if look.get("save_camera"):
            write_camera(v, look["save_camera"], look.get("_window"))
        return
    if "camera_position" in look:
        lo, hi = v._model_bounds()
        tgt = np.array(look.get("target", (np.asarray(lo, float) + np.asarray(hi, float)) / 2.0), float)
        cam.SetFocalPoint(*tgt)
        cam.SetPosition(*look["camera_position"])
        v._level_horizon()
        if cam.GetParallelProjection():
            cam.SetParallelScale(max(cam.GetDistance(), 1e-6) * math.tan(math.radians(cam.GetViewAngle() / 2.0)))
    if "azimuth" in look or "elevation" in look:
        u = np.array(v._axes_vectors()[0], float)
        fp = np.array(cam.GetFocalPoint(), float)
        rel = turntable_rel(np.array(cam.GetPosition(), float) - fp, u, np.array(cam.GetViewUp(), float),
                            math.radians(look.get("azimuth", 0.0)), math.radians(look.get("elevation", 0.0)))
        cam.SetPosition(*(fp + rel))
        v._level_horizon()
    if look.get("focus"):
        from part_select import parse_spec, resolve
        parts = [(getattr(a, "_name", "") or "", getattr(a, "_path", None)) for a in v.actors]
        try:
            idx = resolve(parse_spec(look["focus"]), parts)
        except ValueError as e:
            raise ValueError(f"--focus: {e}")
        frame_tight(v, actors=[v.actors[i] for i in idx])
    elif look.get("frame") == "tight":
        frame_tight(v)
    z = look.get("zoom")
    if z:
        if cam.GetParallelProjection():
            cam.SetParallelScale(cam.GetParallelScale() / z)
        else:
            fp = np.array(cam.GetFocalPoint(), float)
            cam.SetPosition(*(fp + (np.array(cam.GetPosition(), float) - fp) / z))
    v.renderer.ResetCameraClippingRange()
    v.rw.Render()
    if look.get("save_camera"):
        write_camera(v, look["save_camera"], look.get("_window"))


CAMERA_KIND = "gleek3deek-camera"


def camera_dict(cam_values: dict, window, up_axis: str, model_path: str | None, image=None) -> dict:
    """The saved form of a camera: position, target, view up, vertical field of view, projection and window, in the scene's
    coordinates (the file's own: Gleek3Deek does not move a model when it loads it). For a glTF model it also says where the
    camera goes in Blender, whose glTF importer turns Y-up into Z-up: (x, y, z) -> (x, -z, y)."""
    d = {"kind": CAMERA_KIND, "version": 1, "position": [float(x) for x in cam_values["position"]],
         "target": [float(x) for x in cam_values["target"]], "view_up": [float(x) for x in cam_values["view_up"]],
         "fov_y": float(cam_values["fov_y"]), "parallel": bool(cam_values["parallel"]),
         "parallel_scale": float(cam_values["parallel_scale"]), "window": [int(window[0]), int(window[1])],
         "image": [int(x) for x in (image or window)],
         "up_axis": up_axis, "model": os.path.basename(model_path) if model_path else None}
    if model_path and os.path.splitext(model_path)[1].lower() in (".gltf", ".glb"):
        b = lambda p: [round(float(p[0]), 6), round(-float(p[2]), 6), round(float(p[1]), 6)]
        d["blender"] = {"location": b(d["position"]), "target": b(d["target"]), "up": b(d["view_up"]),
                        "fov_y_degrees": d["fov_y"], "orthographic": d["parallel"],
                        "ortho_scale": 2.0 * d["parallel_scale"] * max(d["image"][0] / max(1, d["image"][1]), 1.0),
                        "resolution": d["image"],
                        "how": "point the camera from location at target with up as its up direction; sensor fit vertical "
                               "with this field of view (or orthographic with ortho_scale), at this resolution"}
    return d


def read_camera(path: str) -> dict:
    """A camera saved by --save-camera, checked. Raises ValueError in words a user can act on."""
    import json
    import math
    try:
        with open(path, "r", encoding="utf-8") as fh:
            d = json.load(fh)
    except OSError as e:
        raise ValueError(f"--camera: cannot read {path}: {e.strerror or e}")
    except ValueError:
        raise ValueError(f"--camera: {path} is not a saved camera (not JSON)")
    if not isinstance(d, dict) or d.get("kind") != CAMERA_KIND:
        raise ValueError(f"--camera: {path} is not a camera saved by Gleek3Deek")
    try:
        out = {k: [float(x) for x in d[k]] for k in ("position", "target", "view_up")}
        if any(len(out[k]) != 3 or not all(math.isfinite(x) for x in out[k]) for k in out):
            raise ValueError
        out["fov_y"] = min(max(float(d.get("fov_y", 30.0)), 1.0), 120.0)
        out["parallel"] = bool(d.get("parallel", False))
        out["parallel_scale"] = max(float(d.get("parallel_scale", 1.0)), 1e-9)
        w, h = (int(x) for x in d.get("window", (1024, 768)))
        out["window"] = (min(max(w, 64), 8192), min(max(h, 64), 8192))
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"--camera: {path} is damaged (position, target or view_up missing or not numbers)")
    if out["position"] == out["target"]:
        raise ValueError(f"--camera: {path} has the camera at the point it looks at")
    return out


def set_camera(v, c: dict):
    """Put the viewer's camera exactly where a saved camera was."""
    cam = v.renderer.GetActiveCamera()
    cam.SetParallelProjection(bool(c["parallel"]))
    cam.SetFocalPoint(*c["target"])
    cam.SetPosition(*c["position"])
    cam.SetViewUp(*c["view_up"])
    cam.SetViewAngle(float(c["fov_y"]))
    if c["parallel"]:
        cam.SetParallelScale(float(c["parallel_scale"]))
    cam.OrthogonalizeViewUp()
    v.renderer.ResetCameraClippingRange()
    v.rw.Render()


def write_camera(v, path: str, window=None):
    """Save the viewer's current camera (see camera_dict). `window` is the window size asked for (--window); the picture's
    own size is saved as well."""
    import json
    cam = v.renderer.GetActiveCamera()
    vals = {"position": cam.GetPosition(), "target": cam.GetFocalPoint(), "view_up": cam.GetViewUp(),
            "fov_y": cam.GetViewAngle(), "parallel": cam.GetParallelProjection(), "parallel_scale": cam.GetParallelScale()}
    d = camera_dict(vals, window or v.rw.GetSize(), getattr(v, "up_axis", "Y"), getattr(v, "path", None) or None, v.rw.GetSize())
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=2)
