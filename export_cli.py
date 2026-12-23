#!/usr/bin/env python3
"""
Gleek3Deek export mode: convert a model to STL, OBJ, glTF binary (GLB) or PLY from the command line, no clicking.

    python main.py export model.glb --out converted --format glb
    python main.py export model.glb --out converted --format stl --simplify 50
    python main.py export model.glb --out converted --format obj --parts "1,15-17,\"Bezel Frame\""

Loads the model exactly as the viewer does (companion textures and materials included), then writes it in the chosen
format, the same way the app's own Export / convert dialog does: GLB and OBJ carry materials and textures (full
fidelity) unless --no-materials is given; STL and PLY are geometry only. --simplify (reduce the triangle count) works
on plain geometry, so it is not available for GLB (there is no decimated glTF writer here) and, for OBJ, drops
materials the same way the app's own dialog does when simplifying. It never changes, moves or deletes the source
model. The output file is written to --out (created if needed) and an existing file is never replaced unless you
pass --force.

Exit codes:  0 = done (including "kept existing file")   2 = bad usage   3 = could not be exported
"""
from __future__ import annotations

import argparse
import json
import os
import sys

FORMATS = {
    "stl": ("stl", True), "stl-ascii": ("stl", False),
    "obj": ("obj", True),
    "glb": ("glb", True),
    "ply": ("ply", True), "ply-ascii": ("ply", False),
}
EXT = {"stl": ".stl", "obj": ".obj", "glb": ".glb", "ply": ".ply"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gleek3deek export", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Convert a model to STL, OBJ, GLB or PLY without opening the app's interface.",
        epilog="Formats: " + ", ".join(sorted(FORMATS)) + ".\n"
               "Prints one JSON line of the result (path, size and counts) on success.")
    p.add_argument("path", help="the model file to export")
    p.add_argument("--out", required=True, metavar="DIR", help="folder for the exported file (created if needed)")
    p.add_argument("--format", required=True, choices=sorted(FORMATS), help="output format")
    p.add_argument("--name", metavar="NAME",
                   help="output file stem (default: the source file's own name, with '_simplified' added when --simplify is given)")
    p.add_argument("--parts", metavar="SPEC",
                   help="only these parts, e.g. '1,15-17,\"Bezel Frame\"' (numbers from 1, as in gleek_inspect); default: every part")
    p.add_argument("--simplify", type=float, metavar="PCT",
                   help="keep this percent of triangles (1-100); omit for no simplification. Not available for --format glb")
    p.add_argument("--no-materials", action="store_true", help="geometry only, even for GLB/OBJ (smaller file, no textures)")
    p.add_argument("--origin", choices=["keep", "centre", "base"], default="keep",
                   help="move the exported geometry so this point is at the origin (default: keep where it is in the model)")
    p.add_argument("--force", action="store_true", help="replace an existing output file")
    return p


def run(argv: list) -> int:
    args = build_parser().parse_args(argv)
    if not os.path.isfile(args.path):
        print(f"error: no such file: {args.path}", file=sys.stderr)
        return 2
    if args.simplify is not None and not (1.0 <= args.simplify <= 100.0):
        print("error: --simplify must be from 1 to 100", file=sys.stderr)
        return 2
    kind, binary = FORMATS[args.format]
    keep = None if args.simplify is None else args.simplify / 100.0
    if kind == "glb" and keep is not None:
        print("error: --format glb does not support --simplify (no decimated glTF writer here); "
              "drop --simplify, or choose --format obj, stl or ply", file=sys.stderr)
        return 2
    stem = args.name or (os.path.splitext(os.path.basename(args.path))[0] + ("_simplified" if keep is not None else ""))
    try:
        os.makedirs(args.out, exist_ok=True)
    except OSError as e:
        print(f"error: could not create {args.out}: {e}", file=sys.stderr)
        return 2
    out_path = os.path.join(args.out, stem + EXT[kind])
    if args.force and os.path.exists(out_path) and os.path.samefile(out_path, args.path):       # the source is never changed, not even with --force
        print("error: the exported file would replace the model it is made from; choose another --out folder or --name", file=sys.stderr)
        return 2
    if os.path.exists(out_path) and not args.force:
        print(f"kept existing {os.path.basename(out_path)} (use --force to replace)")
        print(json.dumps({"ok": True, "skipped": True, "path": out_path}))
        return 0

    from formats import load_scene
    try:
        actors = load_scene(args.path)
    except Exception as e:
        print(f"error: could not load {args.path}: {e}", file=sys.stderr)
        return 3
    if not actors:
        print("error: this model has no parts to export", file=sys.stderr)
        return 3

    only = None
    if args.parts:
        import part_select as ps
        try:
            parts_meta = [(getattr(a, "_name", "") or "", getattr(a, "_path", None)) for a in actors]
            only = set(ps.resolve(ps.parse_spec(args.parts), parts_meta))
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2

    want_mats = not args.no_materials
    up = 2 if actors and all(getattr(a, "_cad", False) for a in actors) else 1  # as the viewer's own export dialog decides it

    existed = os.path.exists(out_path)

    def stopped(why) -> int:
        """Report a failed export. A half-written new file goes: the next run would take it for a finished one and keep it."""
        if not existed and os.path.isfile(out_path):
            try:
                os.remove(out_path)
            except OSError:
                pass
        print(f"error: {why}", file=sys.stderr)
        return 3

    try:
        if kind in ("obj", "glb") and keep is None:
            from exporters import snapshot_export_scene, write_glb_scene, write_obj_scene
            parts, materials = snapshot_export_scene(actors, only=only, origin=args.origin, up=up)
            if not parts:
                print("error: there is no mesh data to export" + (" in the chosen parts" if only is not None else ""),
                      file=sys.stderr)
                return 3
            writer = write_glb_scene if kind == "glb" else write_obj_scene
            stats = writer(parts, materials, out_path, want_mats)
        else:
            from analysis_model import build_export_polydata, snapshot_export_parts, write_mesh
            mesh_parts = snapshot_export_parts(actors, only=only, origin=args.origin, up=up)
            if not mesh_parts:
                print("error: there is no mesh data to export" + (" in the chosen parts" if only is not None else ""),
                      file=sys.stderr)
                return 3
            mesh, n_in, n_out = build_export_polydata(mesh_parts, keep, normals=(kind == "obj"), keep_layout=(kind == "ply"))
            write_mesh(mesh, out_path, kind, binary)
            stats = {"objects": len(mesh_parts), "faces": n_out, "materials": 0, "textures": 0, "uvs": False, "colors": False}
            if n_out != n_in:
                stats["faces_before"] = n_in
    except ValueError as e:
        return stopped(e)
    except Exception as e:
        return stopped(f"could not export: {e}")

    if not os.path.isfile(out_path) or os.path.getsize(out_path) == 0:
        return stopped("the file could not be written (check the folder is writable)")
    result = {"ok": True, "skipped": False, "path": out_path, "format": args.format, "size": os.path.getsize(out_path)}
    result.update(stats)
    bits = [f"{result.get('objects', 0)} objects", f"{result.get('faces', 0):,} faces"]
    if result.get("materials"):
        bits.append(f"{result['materials']} materials, {result.get('textures', 0)} textures")
    print(f"Exported {', '.join(bits)} to {out_path}")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
