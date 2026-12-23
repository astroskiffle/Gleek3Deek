#!/usr/bin/env python3
"""
Gleek3Deek render mode: make images from the command line, no clicking.

    python main.py render model.glb --out renders                       (depth, normal and Canny maps)
    python main.py render model.glb --out renders --maps all --view iso --fov 35 --size 1024
    python main.py render ./assets -r --out renders --maps depth,lines --view front
    python main.py render model.glb --out renders --sheet ortho4 --screenshot
    python main.py render model.glb --out renders --view iso --comfy "a red concept car, studio photo"
    python main.py render model.glb --out renders --turntable gif --frames 72        (the camera turns once around it)
    python main.py render ./assets --out renders --contact-sheet --cols 6            (one picture with every model)

    python main.py render model.glb --out renders --screenshot --env "Golden Hour" --background white --raytrace --samples 256
    python main.py render model.glb --out renders --turntable mp4 --hdri studio.hdr --skybox --raytrace

Maps are the same ones as Ctrl+F12 in the viewer (depth, normal, canny, lines); --sheet makes the Shift+F12
reference sheet; --screenshot makes a plain screenshot. A window is opened briefly off to the side while it renders.

It never changes or deletes a model. Images are written to --out (created if needed) and an existing image is never
replaced unless you pass --force. Your viewer settings are not touched.

Exit codes:  0 = done   2 = bad usage   3 = some files could not be rendered
"""
from __future__ import annotations

import argparse
import json
import os
import sys

MAP_KEYS = ["depth", "normal", "canny", "lines", "parts"]
VIEWS = ["front", "back", "left", "right", "top", "bottom", "iso"]
LEVELS = ["low", "mid", "high"]
SHEETS = ["ortho4", "hybrid4"]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gleek3deek render", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Render depth / normal / Canny / line maps, a reference sheet or a screenshot of a model "
                    "(or every model in a folder) without opening the app's interface.",
        epilog="Maps: " + ", ".join(MAP_KEYS) + ", or 'all'. Views: " + ", ".join(VIEWS) + ".\n"
               "With none of --maps, --sheet or --screenshot given, depth, normal and canny are made.\n"
               "Files are named <model>_<map>.png. Existing files are kept (use --force to replace them).\n"
               "Exit codes: 0 done, 2 bad usage, 3 some files could not be rendered.")
    p.add_argument("path", help="a model file, or a folder of models")
    p.add_argument("--out", required=True, metavar="DIR", help="folder for the images (created if needed)")
    p.add_argument("-r", "--recursive", action="store_true", help="include sub-folders (symbolic links are never followed)")
    p.add_argument("--maps", default="", metavar="LIST", help="comma-separated: depth,normal,canny,lines,parts or all")
    p.add_argument("--sheet", choices=SHEETS, help="also make the reference sheet (ortho4 or hybrid4 layout)")
    p.add_argument("--sheet-cell", type=int, default=1024, metavar="PX", help="reference sheet: size of each view (default 1024)")
    p.add_argument("--sheet-bg", choices=["white", "grey"], default="white", help="reference sheet background")
    p.add_argument("--screenshot", action="store_true", help="also make a plain screenshot")
    p.add_argument("--view", choices=VIEWS, default="front", help="camera direction (default front)")
    p.add_argument("--views", default=None, metavar="LIST", help="with --screenshot: several camera directions in one run, comma-separated, e.g. "
                   "front,left,iso. The model is loaded once; each picture goes in a folder of its own in --out, named after the view. "
                   "--camera and --save-camera then need {view} in the file name, e.g. camera_{view}.json")
    p.add_argument("--fov", type=float, metavar="DEG", help="field of view in degrees (10-90, default 30)")
    p.add_argument("--ortho", action="store_true", help="orthographic projection instead of perspective")
    p.add_argument("--size", type=int, default=0, metavar="PX", help="long side of the maps in pixels (default: the window size)")
    p.add_argument("--window", default="1024x768", metavar="WxH", help="render window size (default 1024x768)")
    p.add_argument("--canny", choices=LEVELS, default="mid", help="Canny sensitivity: low = fewer lines")
    p.add_argument("--detail", choices=LEVELS, default="mid", help="line map: low = only sharp creases, high = soft creases too")
    p.add_argument("--no-cutout", action="store_true", help="do not skip see-through texture pixels in depth and normal maps")
    p.add_argument("--force", action="store_true", help="replace images that already exist")
    g = p.add_argument_group("AI render (needs a running ComfyUI server)")
    g.add_argument("--comfy", metavar="PROMPT", nargs="?", const="", default=None,
                   help="also send control map(s) to ComfyUI with this prompt; saves <model>_ai.png. With --comfy-workflow "
                        "the prompt may be left out to use the one saved in the workflow")
    g.add_argument("--comfy-url", default="http://127.0.0.1:8188", metavar="URL", help="ComfyUI address (default http://127.0.0.1:8188)")
    g.add_argument("--comfy-map", default="depth", metavar="MAPS",
                   help="which map(s) to send, comma-separated, in the order the workflow uses them (ref_image_0, "
                        "ref_image_1, ...): depth, normal, canny, lines, parts, screenshot (default depth)")
    g.add_argument("--comfy-negative", default="text, watermark, blurry, low quality", metavar="TEXT", help="what to avoid")
    g.add_argument("--comfy-quality", choices=["fast", "balanced", "best"], default="balanced",
                   help="fast = few-step Turbo checkpoint at 512 px; balanced = full steps, 768 px, detail pass (default); "
                        "best = 1024 px")
    g.add_argument("--comfy-strength", type=float, default=0.7, metavar="X", help="ControlNet strength (default 0.7)")
    g.add_argument("--comfy-end", type=float, default=0.85, metavar="X", help="ControlNet stops at this fraction of the steps (default 0.85)")
    g.add_argument("--comfy-steps", type=int, default=0, metavar="N", help="sampling steps (default: automatic)")
    g.add_argument("--no-detail-pass", action="store_true", help="skip the extra 1.5x detail pass")
    g.add_argument("--comfy-seed", type=int, default=1, metavar="N", help="seed (default 1, so a run can be repeated)")
    g.add_argument("--comfy-size", type=int, default=0, metavar="PX", help="long side of the AI picture (default: set by the quality)")
    g.add_argument("--comfy-checkpoint", metavar="NAME", help="checkpoint file name (default: a Turbo one if installed)")
    g.add_argument("--comfy-controlnet", metavar="NAME", help="ControlNet file name (default: chosen for the checkpoint)")
    g.add_argument("--comfy-set-size", action="store_true", help="apply --comfy-size to your own workflow (otherwise its saved size is used)")
    g.add_argument("--comfy-workflow", metavar="FILE", help="your own workflow saved with ComfyUI's 'Save (API Format)'")
    t = p.add_argument_group("Turntable and contact sheet")
    t.add_argument("--turntable", choices=["gif", "mp4", "png"], help="also make a turntable: the camera turns once around the model "
                   "(gif, mp4 needs ffmpeg, or png = a folder of frames); saves <model>_turntable.<ext>. The view defaults to iso")
    t.add_argument("--frames", type=int, default=72, metavar="N", help="turntable: number of pictures (default 72)")
    t.add_argument("--fps", type=float, default=24.0, metavar="N", help="turntable: frames per second (default 24)")
    t.add_argument("--turn-size", type=int, default=720, metavar="PX", help="turntable: long side of the pictures (default 720)")
    t.add_argument("--no-follow-light", action="store_true", help="turntable: keep the lighting fixed in the world instead of turning with the camera")
    t.add_argument("--animate", choices=["gif", "webp", "mp4", "png"], help="also make an animation of the camera turning and/or the parts moving apart "
                   "(use with --explode-from/--explode-to and --turn); saves <model>_animation.<ext>. Uses --frames, --fps, --turn-size")
    t.add_argument("--duration", type=float, default=None, metavar="SEC", help="animation: length in seconds (sets the number of frames from --fps; overrides --frames)")
    t.add_argument("--explode-from", type=float, default=None, metavar="X", help="animation: explode amount at the start, 0 to 1")
    t.add_argument("--explode-to", type=float, default=None, metavar="X", help="animation: explode amount at the end, 0 to 1")
    t.add_argument("--turn", type=float, default=None, metavar="DEG", help="animation: degrees the camera turns (0-360; default 360, or 0 when exploding)")
    t.add_argument("--hold", type=int, default=0, metavar="N", help="animation: still frames at each end of the explode")
    t.add_argument("--pingpong", action="store_true", help="animation: explode out and come back together")
    t.add_argument("--ease", choices=["smooth", "linear", "in", "out"], default="smooth", help="animation: explode motion (default smooth)")
    t.add_argument("--default-material", choices=["auto", "none", "aluminium", "abs", "powder", "enamel"], default=None, metavar="MATERIAL",
                   help="material for parts that came with none (CAD, STL, PLY, plain OBJ): auto (aluminium for CAD; the default), none "
                        "(the plain grey-blue), aluminium, abs, powder or enamel")
    t.add_argument("--default-material-colour", default="", metavar="#RRGGBB", help="colour for abs, powder or enamel")
    t.add_argument("--show-parts", default=None, metavar="LIST",
                   help="show only these parts (the rest are hidden): numbers as in the Parts tab (from 1), ranges and names, e.g. 1,15-17,\"Bezel Frame\". "
                        "A name matches every part with it, and every part in a folder of that name. Applies to every picture and animation")
    t.add_argument("--hide-parts", default=None, metavar="LIST", help="hide these parts (same list format; applied after --show-parts)")
    t.add_argument("--explode-visible-only", action="store_true",
                   help="with --show-parts / --hide-parts: work the explode out from the parts that are shown, so they open up around their own "
                        "middle (default: they move as in the full explode, which is centred on the whole model)")
    t.add_argument("--aspect", choices=["16:9", "4:3", "1:1", "4:5", "9:16"], default=None,
                   help="animation: cut the pictures to this shape from the middle of the view (default: the view's own shape)")
    t.add_argument("--zoom-out", action="store_true", help="animation: start as framed (--view/--zoom) and pull the camera back to show the fully exploded model")
    t.add_argument("--stagger", type=float, default=0.0, metavar="PCT", help="animation: parts set off one after another, 0 (together) to 90 (default 0)")
    t.add_argument("--stagger-order", choices=["outer", "inner"], default="outer", help="animation: which parts go first when staggered (default outer)")
    t.add_argument("--moving-ground", action="store_true", help="animation: let the floor follow the lowest part (default: it stays at its starting level)")
    t.add_argument("--no-fit-exploded", action="store_true", help="animation: keep the camera as it is instead of framing the fully exploded model")
    t.add_argument("--contact-sheet", action="store_true", help="also make one picture with every model (contact_sheet.png in --out). The view defaults to iso")
    t.add_argument("--cols", type=int, default=0, metavar="N", help="contact sheet: columns (default automatic)")
    t.add_argument("--cell", type=int, default=384, metavar="PX", help="contact sheet: size of each picture (default 384)")
    from render_look import add_look_arguments
    add_look_arguments(p)
    p.add_argument("--audit", metavar="FILE", help="also write the model's counts, size and textures to FILE (JSON, as --info --textures gives them; one model "
                   "only). It is made from the model already loaded for the pictures")
    p.add_argument("--dry-run", action="store_true", help="show the settings and the files that would be written or kept, then stop without rendering")
    p.add_argument("--watch", action="store_true", help="after rendering, keep running and render a model again whenever its file changes (Ctrl+C to stop)")
    p.add_argument("--watch-interval", type=float, default=1.0, metavar="SEC", help="--watch: how often to look for changes (default 1)")
    p.add_argument("--max-files", type=int, default=500, metavar="N", help="stop after this many models in a folder (default 500)")
    p.add_argument("--verbose", action="store_true", help="print more detail (versions, graphics card, timings, the graphics log) to the error stream")
    p.add_argument("-q", "--quiet", action="store_true", help="print nothing except errors")
    return p


def parse_window(text: str):
    """'1024x768' -> (1024, 768). Raises ValueError for anything else or sizes outside 64..4096."""
    try:
        w, h = [int(x) for x in text.lower().replace("×", "x").split("x")]
    except Exception:
        raise ValueError("--window must look like 1024x768")
    if not (64 <= w <= 4096 and 64 <= h <= 4096):
        raise ValueError("--window sides must be between 64 and 4096")
    return w, h


def parse_views(args, argv) -> list:
    """The directions of --views, or [] when it was not given. Raises ValueError."""
    if args.views is None:
        return []
    views = [v.strip().lower() for v in args.views.split(",") if v.strip()]
    bad = [v for v in views if v not in VIEWS]
    if bad or not views or len(set(views)) != len(views):
        raise ValueError("--views must be a comma-separated list of different views from: " + ", ".join(VIEWS))
    if not args.screenshot or args.maps or args.sheet or args.turntable or args.animate or args.contact_sheet or args.comfy is not None \
            or args.comfy_workflow:
        raise ValueError("--views goes with --screenshot and no other kind of picture")
    if any(a.split("=")[0] == "--view" for a in argv) or args.camera_position:
        raise ValueError("--views replaces --view and --camera-position")
    for flag, path in (("--camera", args.camera), ("--save-camera", args.save_camera)):
        if path and "{view}" not in os.path.basename(path):
            raise ValueError(f"with --views, {flag} needs {{view}} in the file name, for example camera_{{view}}.json")
    return views


def args_for_view(args, name: str):
    """The options for one view of --views: {view} in the camera files' names stands for the view."""
    one = argparse.Namespace(**vars(args))
    for key in ("camera", "save_camera"):
        path = getattr(one, key)
        if path:
            folder, base = os.path.split(path)
            setattr(one, key, os.path.join(folder, base.replace("{view}", name)))
    return one


def parse_maps(text: str):
    """'depth,lines' -> ['depth', 'lines'] in a fixed order; 'all' -> every map. Raises ValueError for unknown names."""
    names = [x.strip().lower() for x in text.split(",") if x.strip()]
    if "all" in names:
        return list(MAP_KEYS)
    bad = [n for n in names if n not in MAP_KEYS]
    if bad:
        raise ValueError("unknown map(s): " + ", ".join(bad) + "; choose from " + ", ".join(MAP_KEYS + ["all"]))
    return [k for k in MAP_KEYS if k in names]


def target_path(folder: str, stem: str, suffix: str, force: bool):
    """Where to write <stem>_<suffix>.png, or None when it already exists and --force was not given."""
    fn = os.path.join(folder, f"{stem}_{suffix}.png")
    return fn if (force or not os.path.exists(fn)) else None


def unique_stems(paths):
    """A file-name stem per model; two models with the same name get _2, _3 ... so their images never collide."""
    seen, out = {}, []
    for p in paths:
        stem = os.path.splitext(os.path.basename(p))[0]
        n = seen.get(stem, 0) + 1
        seen[stem] = n
        out.append(stem if n == 1 else f"{stem}_{n}")
    return out


def write_audit(actors, path: str, target: str) -> bool:
    """--audit. A problem here is told, but never costs the pictures."""
    try:
        from analysis_tasks import audit_model
        text = json.dumps(audit_model(actors, path, {"info", "textures"}), ensure_ascii=False)
        with open(target + ".part", "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(target + ".part", target)
        return True
    except Exception as e:
        print(f"  the audit could not be made: {e}", file=sys.stderr)
        return False


def plan_outputs(args, models, maps, look, use_comfy, out_dir):
    """The files a run would produce: [(path, exists, action)] where action is 'write' or 'keep'. Pure; touches nothing."""
    stems = unique_stems(models)
    names = []
    for stem in stems:
        for k in maps:
            names.append(f"{stem}_{k}.png")
            if k == "parts":
                names.append(f"{stem}_parts.json")
        if use_comfy:
            names.append(f"{stem}_ai.png")
        if args.sheet:
            names.append(f"{stem}_sheet.png")
        if args.views:
            names += [os.path.join(v, f"{stem}_screenshot.png") for v in parse_views(args, [])]
        elif args.screenshot:
            names.append(f"{stem}_screenshot.png")
        if args.turntable:
            names.append(f"{stem}_turntable" + ("" if args.turntable == "png" else "." + args.turntable))
        if args.animate:
            names.append(f"{stem}_animation" + ("" if args.animate == "png" else "." + args.animate))
    if args.contact_sheet:
        names.append("contact_sheet.png")
    out = []
    for n in names:
        fp = os.path.join(out_dir, n)
        ex = os.path.exists(fp)
        out.append((fp, ex, "keep" if (ex and not args.force) else "write"))
    return out


def pt_state_line(tracer):
    """One line for --verbose about the ray tracer: where it runs and whether the denoisers worked."""
    if tracer is None:
        return "ray tracer: not running"
    where = "helper process" if type(tracer).__name__ == "RemotePathTracer" else "in this process"
    den = "denoiser ok" if getattr(tracer, "denoise_ok", False) else "denoiser unavailable: " + (getattr(tracer, "denoise_error", "") or "unknown")
    g = getattr(tracer, "guided_ok", None)
    guided = "" if g is None else ("; guided denoise: no error" if g else "; guided denoise failed, plain one used: " + (getattr(tracer, "guided_error", "") or "unknown"))
    return f"ray tracer ({where}): {den}{guided}"


def snapshot(models):
    """{path: (mtime, size)} for the files that exist; used by --watch to spot changes."""
    snap = {}
    for p in models:
        try:
            st = os.stat(p)
            snap[p] = (st.st_mtime, st.st_size)
        except OSError:
            pass
    return snap


def changed_models(old, new):
    """Paths that are new or whose time/size differ between two snapshots (sorted)."""
    return sorted(p for p, sig in new.items() if old.get(p) != sig)


def watch_loop(models_fn, render_fn, sleep, interval, should_stop, say=print, settle=0.5):
    """Poll models_fn() and call render_fn(path) for each changed model. A file is rendered only once it has stopped
    changing for one more poll (so half-saved files are skipped). should_stop() ends the loop."""
    last = snapshot(models_fn())
    while not should_stop():
        sleep(interval)
        cur = snapshot(models_fn())
        ch = changed_models(last, cur)
        if not ch:
            continue
        sleep(settle)
        again = snapshot(models_fn())
        stable = [p for p in ch if again.get(p) == cur.get(p)]
        for p in stable:
            say(f"changed: {os.path.basename(p)}")
            render_fn(p)
        last = {**again, **{p: last[p] for p in ch if p not in stable and p in last}}
        for p in ch:
            if p not in stable:
                last.pop(p, None)


def _strip_watch(argv):
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == "--watch":
            continue
        elif a == "--watch-interval":
            skip = True
        elif a.startswith("--watch-interval="):
            continue
        else:
            out.append(a)
    return out


def view_name(args, argv):
    return args.view if "--view" in argv else ("iso" if (args.turntable or args.animate or args.contact_sheet) else args.view)


def _say(args, text):
    if not args.quiet:
        print(text)


def _once():
    """A progress printer that only speaks when the message changes."""
    last = [None]

    def say(t):
        if t != last[0]:
            last[0] = t
            print("  " + t)
    return say


def _models(path: str, recursive: bool, limit: int):
    if os.path.isfile(path):
        return [path]
    from gallery import scan_assets
    found = []
    if recursive:
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
            found += scan_assets(root)
            if len(found) >= limit:
                break
    else:
        found = scan_assets(path)
    return [p for p in found if not os.path.islink(p)][:limit]


def run(argv: list) -> int:
    from cli import _setup_streams
    _setup_streams()
    import cli_info
    if cli_info.handle_info_flags(argv):
        return 0
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    try:
        win = parse_window(args.window)
        maps = parse_maps(args.maps)
        views = parse_views(args, argv)
        from part_select import parse_spec
        for flag, text in (("--show-parts", args.show_parts), ("--hide-parts", args.hide_parts)):
            if text is not None:
                try:
                    parse_spec(text)
                except ValueError as e:
                    raise ValueError(f"{flag}: {e}")
    except ValueError as e:
        print("error: " + str(e), file=sys.stderr)
        return 2
    from render_look import parse_look, apply_look, apply_camera, enable_raytrace, leave_raytrace, shot
    try:
        looks = {name: parse_look(args_for_view(args, name)) for name in views}
        look = looks[views[0]] if views else parse_look(args)
        sizes = {lk["camera_file"]["window"] for lk in looks.values() if "camera_file" in lk}
        if len(sizes) > 1 and "--window" not in argv:
            raise ValueError("the saved cameras have different window sizes: give --window")
    except ValueError as e:
        print("error: " + str(e), file=sys.stderr)
        return 2
    if "camera_file" in look and "--window" not in argv:
        win = look["camera_file"]["window"]                       # the saved camera's own window: the same picture again
    for lk in (look, *looks.values()):
        lk["_window"] = win
    if look.get("raytrace"):
        import pt_backend
        ok, why = pt_backend.probe()
        if not ok:
            print("error: --raytrace is not available: " + why, file=sys.stderr)
            return 2
    use_comfy = args.comfy is not None or bool(args.comfy_workflow)
    if not maps and not args.sheet and not args.screenshot and not use_comfy and not args.turntable and not args.animate and not args.contact_sheet:
        maps = ["depth", "normal", "canny"]
    comfy = None
    if use_comfy:
        import comfy_client as cc
        cmaps = [k.strip() for k in args.comfy_map.split(",") if k.strip()]
        bad = [k for k in cmaps if k not in cc.MAP_LABELS]
        if bad or not cmaps:
            print("error: --comfy-map must be a comma-separated list of: " + ", ".join(cc.MAP_LABELS), file=sys.stderr)
            return 2
        if not args.comfy_workflow:
            if not (args.comfy or "").strip():
                print("error: --comfy needs a prompt (or use --comfy-workflow with a prompt saved in it)", file=sys.stderr)
                return 2
            cmaps = cmaps[:1]
        try:
            base = cc.normalize_url(args.comfy_url)
            info = cc.server_info(base)
            template = cc.load_template(args.comfy_workflow) if args.comfy_workflow else None
        except cc.ComfyError as e:
            print("error: " + str(e), file=sys.stderr)
            return 2
        ckpt = args.comfy_checkpoint or cc.pick_checkpoint(info["checkpoints"], args.comfy_quality)
        cnet = args.comfy_controlnet or cc.pick_controlnet(info["controlnets"], cmaps[0], ckpt)
        if template is None and (not ckpt or not cnet):
            print("error: the server has no checkpoint or ControlNet to use; name them with --comfy-checkpoint / --comfy-controlnet",
                  file=sys.stderr)
            return 2
        qual = cc.QUALITY[args.comfy_quality]
        comfy = {"cc": cc, "base": base, "template": template, "checkpoint": ckpt, "controlnet": cnet, "maps": cmaps,
                 "size": args.comfy_size or qual["size"], "hires": qual["hires"] and not args.no_detail_pass}
        _say(args, f"ComfyUI {info['version']} at {base}: {ckpt} + {cnet}")
    if args.fov is not None and not (10.0 <= args.fov <= 90.0):
        print("error: --fov must be between 10 and 90", file=sys.stderr)
        return 2
    if not os.path.exists(args.path):
        print(f"error: '{args.path}' does not exist", file=sys.stderr)
        return 2
    out_dir = os.path.abspath(args.out)
    if os.path.exists(out_dir) and not os.path.isdir(out_dir):
        print("error: --out is not a folder", file=sys.stderr)
        return 2
    models = _models(args.path, args.recursive, args.max_files)
    if not models:
        print("error: no models found", file=sys.stderr)
        return 2
    if args.audit and (len(models) != 1 or (os.path.exists(args.audit) and not args.force)):
        print("error: --audit " + ("is for one model, not a folder of them" if len(models) != 1 else
                                   f"{args.audit} already exists (add --force to replace it)"), file=sys.stderr)
        return 2
    if args.dry_run:
        print(f"dry run: {len(models)} model(s), output folder {out_dir}")
        print("  view: " + (", ".join(views) or view_name(args, argv)) + (", orthographic" if args.ortho else "") + f", window {win[0]}x{win[1]}"
              + (f", fov {args.fov:g}" if args.fov is not None else ""))
        print("  look: " + (", ".join(f"{k}={look[k]}" for k in look) if look else "defaults"))
        for fp, ex, action in plan_outputs(args, models, maps, look, use_comfy, out_dir):
            print(f"  {action:5} {fp}" + ("  (exists)" if ex else ""))
        print("nothing was rendered.")
        return 0
    if args.watch:
        import time
        base_argv = _strip_watch(argv)
        code = run(base_argv)
        single = [a for a in base_argv if a != "--contact-sheet"]
        pi = single.index(args.path)
        if "--force" not in single:
            single.append("--force")
        print("watching for changes (Ctrl+C to stop)")
        try:
            watch_loop(lambda: _models(args.path, args.recursive, args.max_files),
                       lambda p: run(single[:pi] + [p] + single[pi + 1:]),
                       time.sleep, max(0.2, args.watch_interval), lambda: False)
        except KeyboardInterrupt:
            print("stopped.")
        return code
    os.makedirs(out_dir, exist_ok=True)

    # the viewer remembers things in QSettings; keep a throw-away copy so this mode never changes the user's settings
    from settings_isolation import isolate_settings
    isolate_settings("gleek_render_")
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    import numpy as np
    from formats import load_scene
    from viewer import Viewer

    import time
    import cli_info
    vb = cli_info.Verbose(args.verbose)
    # --watch and `visual-index` call run() again in the same process, and Qt refuses to make a second application
    app = QApplication.instance() or QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(*win)
    v.move(0, 0)
    v.show()
    v.shot_scale = 1
    vb.header(f"graphics: {v._perf_gpu()}", f"window {win[0]}x{win[1]}, output {out_dir}", f"{len(models)} model(s)",
              "look: " + (", ".join(f"{k}={look[k]}" for k in look) if look else "defaults"))

    def pump(n=6):
        for _ in range(n):
            app.processEvents()

    def save(img, stem, suffix):
        fn = target_path(out_dir, stem, suffix, args.force)
        if fn is None:
            _say(args, f"  kept existing {stem}_{suffix}.png (use --force to replace)")
            return False
        ok = img.save(fn, "PNG")
        _say(args, f"  wrote {os.path.basename(fn)}" if ok else f"  could not write {fn}")
        return bool(ok)

    def to_qimage(arr):
        h, w, _ = arr.shape
        return QImage(np.ascontiguousarray(arr).data, w, h, 3 * w, QImage.Format_RGB888).copy()

    def aim(name, look):
        v.set_view(name)
        if args.ortho:
            v.set_ortho(True)
        pump()
        apply_camera(v, look)
        pump()
        v.rw.Render()

    def shoot_views(stem):
        """--views: a screenshot from each direction. Every one starts from the same camera (set_view builds on the one before it) and
        with the path tracer started afresh, so the pictures are the ones that separate runs make. Returns how many failed."""
        from vtkmodules.vtkRenderingCore import vtkCamera
        cam, start, bad = v.renderer.GetActiveCamera(), vtkCamera(), 0
        start.DeepCopy(cam)
        for name in views:
            try:
                leave_raytrace(v)
                cam.DeepCopy(start)
                aim(name, looks[name])
                if look.get("raytrace"):
                    enable_raytrace(v, look)
                pic = shot(v, look, args.size)
                if pic is None or pic.isNull():
                    raise RuntimeError("the viewport could not be captured")
                folder = os.path.join(out_dir, name)
                os.makedirs(folder, exist_ok=True)
                fn = target_path(folder, stem, "screenshot", args.force)
                if fn is None:
                    _say(args, f"  kept existing {name}/{stem}_screenshot.png (use --force to replace)")
                    continue
                if not pic.save(fn + ".part", "PNG"):              # whole or not at all: a run that is stopped leaves no half picture
                    raise RuntimeError(f"could not write {fn}")
                os.replace(fn + ".part", fn)
                _say(args, f"  wrote {name}/{os.path.basename(fn)}")
            except Exception as e:
                bad += 1
                print(f"  failed: {name}: {e}", file=sys.stderr)
        return bad

    # the turntable and the contact sheet look best from an angle, so they start from iso unless --view was given
    view = view_name(args, argv)
    sheet_items = []
    failed = 0
    for path, stem in zip(models, unique_stems(models)):
        _say(args, os.path.basename(path))
        t_model = time.monotonic()
        try:
            actors = load_scene(path)
            vb.say(f"loaded {os.path.basename(path)}: {len(actors)} part(s) in {time.monotonic() - t_model:.1f}s")
            if args.audit:                                         # before the viewer has done anything to the parts
                write_audit(actors, path, args.audit)
            v.show_model(actors, os.path.basename(path), path)
            pump()
            apply_look(v, look)
            pump()
            if args.default_material:
                v.set_default_material(args.default_material, args.default_material_colour)
                pump()
            if args.show_parts or args.hide_parts:
                from part_select import apply_to_viewer
                _say(args, "  " + apply_to_viewer(v, args.show_parts, args.hide_parts))
                pump()
            if args.explode_visible_only:
                v.set_explode_visible_only(True)
                pump()
            if args.fov is not None:
                v.set_fov(args.fov)
            if views:
                failed += 1 if shoot_views(stem) else 0
                continue
            aim(view, look)
            if maps:
                made = v.render_control_maps({"maps": maps, "canny": args.canny, "lines": args.detail,
                                              "size": args.size, "cutout": not args.no_cutout})
                for key, arr in made.items():
                    wrote = save(to_qimage(arr), stem, key)
                    if key == "parts" and wrote and getattr(v, "last_parts_legend", None):
                        with open(os.path.join(out_dir, f"{stem}_parts.json"), "w", encoding="utf-8") as fh:
                            json.dump(v.last_parts_legend, fh, indent=2)
                        _say(args, f"  wrote {stem}_parts.json")
            if comfy:
                cc, keys = comfy["cc"], comfy["maps"]
                wanted = [k for k in keys if k != "screenshot"]
                arrs = (v.render_control_maps({"maps": wanted, "canny": args.canny, "lines": args.detail,
                                               "size": comfy["size"], "cutout": not args.no_cutout}) if wanted else {})
                images, dims = [], None
                for k in keys:
                    if k == "screenshot":
                        qi = shot(v, look, args.size)
                        if qi is None or qi.isNull():
                            raise RuntimeError("the viewport could not be captured")
                        dims = dims or (qi.width(), qi.height())
                    else:
                        qi = to_qimage(arrs[k])
                        dims = dims or (qi.width(), qi.height())
                    buf = QBuffer()
                    buf.open(QIODevice.WriteOnly)
                    qi.save(buf, "PNG")
                    images.append((k, bytes(buf.data())))
                fw, fh = cc.fit_size(dims[0], dims[1], comfy["size"])
                opt = {"checkpoint": comfy["checkpoint"], "controlnet": comfy["controlnet"], "map": keys[0],
                       "prompt": args.comfy or "", "negative": args.comfy_negative, "seed": args.comfy_seed,
                       "width": fw, "height": fh, "strength": args.comfy_strength, "end_percent": args.comfy_end,
                       "steps": args.comfy_steps, "hires": comfy["hires"]}
                png = cc.generate(comfy["base"], images, opt, comfy["template"],
                                  None if args.quiet else _once(), args.comfy_set_size)
                ai = QImage.fromData(QByteArray(png))
                if ai.isNull():
                    raise RuntimeError("ComfyUI returned something that is not an image")
                save(ai, stem, "ai")
            if args.sheet:
                sheet, _cells = v.render_reference_sheet({"layout": args.sheet, "bg": args.sheet_bg,
                                                          "cell": args.sheet_cell, "labels": False, "single": False})
                save(sheet, stem, "sheet")
            if look.get("raytrace") and (args.screenshot or args.contact_sheet or args.turntable or args.animate or
                                         (comfy and "screenshot" in comfy["maps"])):
                enable_raytrace(v, look)
            if args.screenshot:
                pic = shot(v, look, args.size)
                if pic is None:
                    raise RuntimeError("the viewport could not be captured")
                save(pic, stem, "screenshot")
                if look.get("raytrace"):
                    vb.say(pt_state_line(getattr(v, "_pt", None)))
            if args.contact_sheet:
                pic = shot(v, look, args.cell * 2 if look.get("raytrace") else 0)
                if pic is None:
                    raise RuntimeError("the viewport could not be captured")
                sheet_items.append((os.path.basename(path), pic))
            if args.turntable:
                from media_export import export_turntable
                dest = os.path.join(out_dir, f"{stem}_turntable" + ("" if args.turntable == "png" else "." + args.turntable))
                if os.path.exists(dest) and not args.force:
                    _say(args, f"  kept existing {os.path.basename(dest)} (use --force to replace)")
                else:
                    export_turntable(v, {"fmt": args.turntable, "frames": args.frames, "fps": args.fps,
                                         "long_side": args.turn_size, "follow_light": not args.no_follow_light,
                                         "pt_spp": look.get("samples") or 128, "transparent": bool(look.get("transparent")),
                                         "denoise": "off" if look.get("denoise") is False else ("full" if (look.get("samples") or 128) <= 64 else "light")}, dest,
                                     None if args.quiet else (lambda i, n: print(f"  turntable {i}/{n}", end="\r", flush=True)))
                    _say(args, f"  wrote {os.path.basename(dest)}")
            if args.animate:
                from media_export import export_animation
                from turntable import frames_for as T_frames_for
                dest = os.path.join(out_dir, f"{stem}_animation" + ("" if args.animate == "png" else "." + args.animate))
                if os.path.exists(dest) and not args.force:
                    _say(args, f"  kept existing {os.path.basename(dest)} (use --force to replace)")
                else:
                    exploding = args.explode_from is not None or args.explode_to is not None
                    opts = {"fmt": args.animate, "frames": (T_frames_for(args.duration, args.fps) if args.duration else args.frames), "fps": args.fps, "long_side": args.turn_size,
                            "follow_light": not args.no_follow_light, "pt_spp": look.get("samples") or 128,
                            "transparent": bool(look.get("transparent")),
                            "denoise": "off" if look.get("denoise") is False else ("full" if (look.get("samples") or 128) <= 64 else "light"),
                            "turn": args.turn if args.turn is not None else (0.0 if exploding else 360.0),
                            "explode_from": (args.explode_from or 0.0) if exploding else None,
                            "explode_to": (1.0 if args.explode_to is None else args.explode_to) if exploding else None,
                            "explode_style": args.explode_style, "ease": args.ease, "hold": args.hold,
                            "pingpong": args.pingpong, "fit_exploded": not args.no_fit_exploded, "zoom_out": args.zoom_out,
                            "stagger": max(0.0, min(90.0, args.stagger)) / 100.0, "stagger_order": args.stagger_order,
                            "ground_fixed": not args.moving_ground, "aspect": args.aspect}
                    export_animation(v, opts, dest, None if args.quiet else (lambda i, n: print(f"  animation {i}/{n}", end="\r", flush=True)))
                    _say(args, f"  wrote {os.path.basename(dest)}")
                    if args.animate == "gif":
                        try:
                            mb = os.path.getsize(dest) / 1.0e6
                        except OSError:
                            mb = 0.0
                        if mb >= 25:
                            print(f"  note: this GIF is {mb:.0f} MB. A GIF keeps every frame in full; --animate webp or mp4 would be much smaller, "
                                  "or lower --turn-size or --frames.", file=sys.stderr)
        except Exception as e:
            failed += 1
            print(f"  failed: {e}", file=sys.stderr)
            vb.say(f"failed after {time.monotonic() - t_model:.1f}s: {e!r}")
        finally:
            leave_raytrace(v)
            vb.say(f"{os.path.basename(path)} done in {time.monotonic() - t_model:.1f}s")
    if args.contact_sheet and sheet_items:
        from media_export import contact_sheet_image
        fn = os.path.join(out_dir, "contact_sheet.png")
        if os.path.exists(fn) and not args.force:
            _say(args, "kept existing contact_sheet.png (use --force to replace)")
        else:
            sheet = contact_sheet_image(sheet_items, args.cols, args.cell, True, True, os.path.basename(os.path.normpath(args.path)))
            _say(args, "wrote contact_sheet.png" if sheet.save(fn, "PNG") else "could not write contact_sheet.png")
    try:
        v.shutdown()
    except Exception:
        pass
    v.close()
    vb.finish()
    return 3 if failed else 0
