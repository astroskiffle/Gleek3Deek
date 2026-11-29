#!/usr/bin/env python3
"""
Gleek3Deek self-test: drives the real viewer (no clicking) and writes a report plus screenshots.

    python main.py selftest model.glb [more models or folders ...] [--out selftest_out] [--regenerate]

For every model it loads it, notes the parts, UVs and textures, and (for parts without UVs) runs Generate UVs with the
built-in box method and with xatlas if installed, one layout per part and one shared layout, checks the result,
bakes colours into a texture, takes screenshots of the viewport before and after, and puts everything back
(Revert) while checking that the original geometry returns. With --regenerate it also replaces the UVs of parts
that already have them. Nothing in your model files is changed. The report is written to <out>/selftest_report_<model>.txt
and .json, the pictures next to it. Your viewer settings are not touched.

Exit codes:  0 = everything passed   3 = at least one check failed   2 = bad usage
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import traceback


class Report:
    def __init__(self):
        self.lines, self.items = [], []
        self.counts = {"PASS": 0, "WARN": 0, "FAIL": 0}

    def note(self, text: str = ""):
        print(text)
        self.lines.append(text)

    def check(self, status: str, what: str, detail: str = ""):
        self.counts[status] += 1
        self.items.append({"status": status, "check": what, "detail": detail})
        self.note(f"  [{status}] {what}" + (f": {detail}" if detail else ""))


def build_parser():
    p = argparse.ArgumentParser(prog="gleek3deek selftest", description="Check Generate UVs and Bake on real models "
                                "through the real viewer and write a report with screenshots.")
    p.add_argument("paths", nargs="+", help="model files, or folders of models")
    p.add_argument("--out", default="selftest_out", metavar="DIR", help="folder for the report and pictures (default selftest_out)")
    p.add_argument("--size", type=int, default=1024, help="texture size used for the UV layouts and bakes (default 1024)")
    p.add_argument("--regenerate", action="store_true", help="also replace the UVs of parts that already have them")
    p.add_argument("--max-files", type=int, default=12, help="most models taken from a folder (default 12)")
    p.add_argument("--window", default="1024x768", metavar="WxH", help="viewer size for the screenshots")
    p.add_argument("--timeout", type=int, default=600, help="seconds allowed for one step (default 600)")
    return p


def run(argv: list) -> int:
    from cli import _setup_streams
    _setup_streams()
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    try:
        win = tuple(int(x) for x in args.window.lower().split("x"))
        assert len(win) == 2
    except Exception:
        print("error: --window must look like 1024x768", file=sys.stderr)
        return 2
    from render_cli import _models, unique_stems
    models = []
    for p in args.paths:
        if not os.path.exists(p):
            print(f"error: '{p}' does not exist", file=sys.stderr)
            return 2
        models += _models(p, False, args.max_files)
    if not models:
        print("error: no models found", file=sys.stderr)
        return 2
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)

    from PySide6.QtCore import QSettings, Qt
    tmp = tempfile.mkdtemp(prefix="gleek_selftest_")
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tmp)
    from PySide6.QtWidgets import QApplication
    from formats import load_scene
    from viewer import Viewer
    import uvgen

    app = QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(*win)
    v.move(0, 0)
    v.show()
    v.shot_scale = 1
    rep = Report()
    rep.note(f"Gleek3Deek self-test, {time.strftime('%Y-%m-%d %H:%M')}")
    rep.note(f"xatlas: {'installed' if uvgen.have_xatlas() else 'NOT installed (box method only)'}")
    for stem, path in zip(unique_stems(models), models):
        rep.note("")
        rep.note(f"=== {os.path.basename(path)} ===")
        try:
            check_model(v, app, load_scene, uvgen, rep, path, stem, out_dir, args)
        except Exception:
            rep.check("FAIL", "model run", traceback.format_exc(limit=6).strip().splitlines()[-1])
            rep.note(traceback.format_exc())
    try:
        v.shutdown()
    except Exception:
        pass
    v.close()
    c = rep.counts
    rep.note("")
    rep.note(f"Result: {c['PASS']} passed, {c['WARN']} warnings, {c['FAIL']} failed. Pictures are in {out_dir}")
    # one report per model set, so running the models one at a time keeps every report
    tag = "_".join(unique_stems(models))[:80] or "run"
    with open(os.path.join(out_dir, f"selftest_report_{tag}.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(rep.lines) + "\n")
    with open(os.path.join(out_dir, f"selftest_report_{tag}.json"), "w", encoding="utf-8") as fh:
        json.dump({"counts": c, "checks": rep.items}, fh, indent=1)
    return 3 if c["FAIL"] else 0


def _wait(app, busy, timeout):
    """Keep the window alive until busy() turns False (the background jobs report back through the event loop)."""
    t0 = time.time()
    while busy() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return not busy()


def _parts(v):
    """(index, mesh) of every part that has faces."""
    from formats import _mapper_data
    from vtkmodules.vtkCommonDataModel import vtkPolyData
    out = []
    for i, a in enumerate(v.actors):
        ds = _mapper_data(a.GetMapper())
        if isinstance(ds, vtkPolyData) and ds.GetNumberOfPolys():
            out.append((i, ds))
    return out


def _state(v):
    """What the geometry looks like now: per part (points, polys, has UVs)."""
    return [(i, ds.GetNumberOfPoints(), ds.GetNumberOfPolys(), ds.GetPointData().GetTCoords() is not None)
            for i, ds in _parts(v)]


def _shot(v, out_dir, stem, name, pump):
    pump()
    v.rw.Render()
    img = v.grab_image()
    if img is None or img.isNull():
        return False
    fn = os.path.join(out_dir, f"{stem}_{name}.png")
    return bool(img.save(fn, "PNG"))


def check_model(v, app, load_scene, uvgen, rep, path, stem, out_dir, args):
    import numpy as np
    from analysis import collect_textures, texture_to_array, uv_part_triangles
    from PySide6.QtGui import QImage

    def pump(n=6):
        for _ in range(n):
            app.processEvents()

    t0 = time.time()
    actors = load_scene(path)
    v.show_model(actors, os.path.basename(path), path)
    pump()
    v.set_view("iso")
    pump()
    st = _state(v)
    tri_total = sum(p for _i, _pt, p, _u in st)
    rep.note(f"  loaded in {time.time() - t0:.1f}s: {len(v.actors)} parts, {len(st)} meshes, {tri_total:,} polygons")
    with_uv = [i for i, _pt, _p, u in st if u]
    without = [i for i, _pt, _p, u in st if not u]
    rep.note(f"  UVs: {len(with_uv)} parts have them, {len(without)} do not")
    texs = collect_textures(v.actors)
    for e in texs:
        rep.note(f"  texture: {e['role']} {e['size']} used by {len(e['parts'])} part(s)")
    _shot(v, out_dir, stem, "before", pump)
    if with_uv:
        try:
            check_heatmaps(v, app, rep, path, stem, out_dir, args, pump)
        except Exception:
            rep.check("FAIL", "heatmap checks", traceback.format_exc(limit=6).strip().splitlines()[-1])
            rep.note(traceback.format_exc())
    configs = []
    if without:
        configs = [("box", False), ("box", True)]
        if uvgen.have_xatlas():
            configs += [("xatlas", False), ("xatlas", True)]
    elif args.regenerate:
        configs = [("box", False)] + ([("xatlas", False)] if uvgen.have_xatlas() else [])
    if not configs:
        rep.note("  nothing to generate (every part already has UVs; use --regenerate to test replacing them)")
        return
    for method, shared in configs:
        label = f"{method}-{'shared' if shared else 'perpart'}"
        if shared and len(without) < 2 and not args.regenerate:
            rep.note(f"  [{label}] skipped: fewer than two parts without UVs")
            continue
        rep.note(f"  --- {label} ---")
        before = _state(v)
        t1 = time.time()
        v.uvgen_start(method=method, size=args.size, padding=4, replace=not without, shared=shared)
        ok = _wait(app, lambda: v._uvgen_task is not None, args.timeout)
        dt = time.time() - t1
        status = v.uvgen_status
        rep.note(f"  status: {status}")
        if not ok:
            rep.check("FAIL", f"{label}: Generate UVs finished", f"still running after {args.timeout}s")
            continue
        rep.check("PASS", f"{label}: Generate UVs finished", f"{dt:.1f}s")
        if method == "xatlas":
            used_x = "xatlas" in status and "box projection" not in status
            rep.check("PASS" if used_x else "FAIL", f"{label}: xatlas was really used", "" if used_x else status)
        gen = v.uvgen_state()["generated"]
        rep.check("PASS" if gen else "FAIL", f"{label}: parts changed", f"{gen} part(s)")
        check_uvs(rep, label, v, uvgen, np, uv_part_triangles, shared)
        _shot(v, out_dir, stem, f"{label}_uvs", pump)
        # bake
        t2 = time.time()
        v.bake_start(args.size, "auto", shared)
        ok = _wait(app, lambda: v._bake_task is not None, args.timeout)
        rep.note(f"  status: {v.uvgen_status}")
        baked = sum(1 for a in v.actors if hasattr(a, "_bake_orig"))
        rep.check("PASS" if ok and baked else "WARN", f"{label}: Bake colours", f"{baked} part(s), {time.time() - t2:.1f}s")
        if baked:
            _shot(v, out_dir, stem, f"{label}_baked", pump)
            seen = set()
            for e in collect_textures(v.actors):
                if id(e["tex"]) in seen or e["role"] != "Base colour":
                    continue
                seen.add(id(e["tex"]))
                arr = texture_to_array(e["tex"], 1024)
                if arr is not None and len(seen) <= 3:
                    h, w, c = arr.shape
                    q = QImage(np.ascontiguousarray(arr[:, :, :3]).data, w, h, 3 * w, QImage.Format_RGB888).copy()
                    q.save(os.path.join(out_dir, f"{stem}_{label}_texture{len(seen)}.png"), "PNG")
            if shared:
                n_tex = len({id(e["tex"]) for e in collect_textures(v.actors) if e["role"] == "Base colour"})
                rep.check("PASS" if n_tex == 1 else "WARN", f"{label}: one shared picture", f"{n_tex} base texture(s) in use")
        # revert
        v.bake_revert()
        v.uvgen_revert()
        pump()
        after = _state(v)
        rep.check("PASS" if after == before else "FAIL", f"{label}: Revert restores the geometry",
                  "" if after == before else "geometry differs after revert")
        left = sum(1 for a in v.actors if hasattr(a, "_bake_orig") or hasattr(a, "_uvgen_orig"))
        rep.check("PASS" if not left else "FAIL", f"{label}: nothing left over after Revert", f"{left} part(s) still marked")



def _obj_corner_uvs(path):
    """(faces as 3 corners each, uv per corner) read straight from an .obj file: fan-triangulated like the viewer."""
    import numpy as np
    vt, faces = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for ln in fh:
            if ln.startswith("vt "):
                p = ln.split()
                vt.append((float(p[1]), float(p[2])))
            elif ln.startswith("f "):
                c = []
                for tok in ln.split()[1:]:
                    q = tok.split("/")
                    c.append(int(q[1]) - 1 if len(q) > 1 and q[1] else -1)
                for k in range(1, len(c) - 1):
                    faces.append((c[0], c[k], c[k + 1]))
    if not vt or not faces:
        return None
    vt = np.asarray(vt, np.float64)
    f = np.asarray(faces, np.int64)
    if (f < 0).any():
        return None
    return vt[f]                                           # (T, 3, 2)


def check_heatmaps(v, app, rep, path, stem, out_dir, args, pump):
    """The density and stretch heatmaps on the model against the numbers behind them, and (for an .obj) the UVs the
    viewer loaded against the ones in the file."""
    import numpy as np
    from formats import _mapper_data
    from analysis import uv_heat_density, uv_heat_stretch
    v.uv_ensure()
    if not _wait(app, lambda: v._uv_task is not None, args.timeout) or not v._uv_ready:
        rep.check("WARN", "heatmap: UV analysis finished", "not finished in time")
        return
    rep.check("PASS", "heatmap: UV analysis finished")
    if path.lower().endswith(".obj"):
        ref = _obj_corner_uvs(path)
        got = [d for d in v._uv_data if d is not None]
        if ref is not None and got:
            uv = np.concatenate([d["uv"][d["tris"]] for d in got])           # (T, 3, 2) as the viewer holds them
            if len(uv) != len(ref):
                rep.check("FAIL", "heatmap: viewer UVs match the .obj file", f"{len(uv):,} triangles in the viewer, {len(ref):,} in the file")
            else:
                diff = np.abs(uv - ref).max(axis=(1, 2))
                same = float((diff < 1e-4).mean())
                flip = float((np.abs(np.stack([uv[..., 0], 1 - uv[..., 1]], -1) - ref).max(axis=(1, 2)) < 1e-4).mean())
                a = np.sort(uv.reshape(-1, 2).round(4), axis=0)
                b = np.sort(ref.reshape(-1, 2).round(4), axis=0)
                rep.check("PASS" if same > 0.999 else "FAIL", "heatmap: viewer UVs match the .obj file",
                          f"{same * 100:.1f}% of triangles identical, {flip * 100:.1f}% identical with V flipped, "
                          f"same set of coordinates: {bool(np.allclose(a, b, atol=2e-4))}")
    v.set_uv_view(True)
    pump()
    for mode in ("density", "stretch"):
        v.set_uv_heat(mode)
        pump()
        bad = tot = 0
        for i, a in enumerate(v.actors):
            d = v._uv_data[i] if i < len(v._uv_data) else None
            if d is None:
                continue
            pd = _mapper_data(a.GetMapper())
            arr = pd.GetCellData().GetArray("gk_uvdiag")
            if arr is None:
                rep.check("FAIL", f"heatmap {mode}: colours are on the model", f"part {i + 1} has none")
                continue
            from vtkmodules.util import numpy_support
            cols = numpy_support.vtk_to_numpy(arr)
            want = v._uv_heat_colors(i)
            cell_of_tri = d["first"] + np.asarray(d["parent"])
            got = cols[cell_of_tri]
            bad += int((np.abs(got.astype(int) - np.asarray(want).astype(int)).max(axis=1) > 1).sum())
            tot += len(want)
            m = d["m"]
            rel = m["dens"][m["valid"]] / max(v._uv_ref, 1e-12)
            rep.note(f"  heatmap {mode}, part {i + 1}: density vs median 5/50/95%: "
                     + "/".join(f"{x:.2f}" for x in np.percentile(rel, [5, 50, 95]))
                     + f"; stretch 50/95/99%: " + "/".join(f"{x:.2f}" for x in np.percentile(m["stretch"][m["valid"]], [50, 95, 99])))
        rep.check("PASS" if tot and not bad else "FAIL", f"heatmap {mode}: model colours equal the computed ones",
                  f"{bad:,} of {tot:,} triangles differ")
        _shot(v, out_dir, stem, f"heat_{mode}", pump)
        try:
            v.uv_view.grab().save(os.path.join(out_dir, f"{stem}_heat_{mode}_layout.png"), "PNG")
        except Exception:
            pass
    v.set_uv_heat("off")
    v.set_uv_view(False)
    pump()


def check_uvs(rep, label, v, uvgen, np, uv_part_triangles, shared):
    """Numbers about the new UVs of every part that has them."""
    total, flipped, outside, tris_all, uv_all = 0.0, 0, 0, 0, []
    missing = []
    for i, ds in _parts(v):
        r = uv_part_triangles(ds)
        if r is None:
            missing.append(i)
            continue
        uv, tris = r
        a, b, c = uv[tris[:, 0]], uv[tris[:, 1]], uv[tris[:, 2]]
        area = 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))
        total += float(np.abs(area).sum())
        flipped += int((area < -1e-12).sum())
        outside += int(((uv < -1e-3) | (uv > 1.001)).any(1).sum())
        tris_all += len(tris)
        uv_all.append((uv, tris))
    if missing:
        rep.check("FAIL", f"{label}: every part has UVs", f"{len(missing)} part(s) without")
    else:
        rep.check("PASS", f"{label}: every part has UVs")
    rep.check("PASS" if not outside else "FAIL", f"{label}: UVs inside 0..1", f"{outside} outside" if outside else "")
    share = flipped / max(tris_all, 1)
    rep.check("PASS" if share < 0.01 else "WARN", f"{label}: mirrored triangles in UV space", f"{share * 100:.2f}%")
    note = f"{total * 100:.0f}% of the square covered"
    if not shared:
        n_parts = max(len(uv_all), 1)
        note = f"{total / n_parts * 100:.0f}% of each part's square covered on average"
    if shared:
        if total > 1.0 + 1e-6:
            rep.check("FAIL", f"{label}: shared layout fits the square", note)
        else:
            rep.check("PASS", f"{label}: shared layout fits the square", note)
        # overlap: paint every triangle into one mask and compare with the sum of areas
        size = 512
        canvas = None
        sel_area = 0.0
        for uv, tris in uv_all:
            ar = np.abs(0.5 * ((uv[tris[:, 1], 0] - uv[tris[:, 0], 0]) * (uv[tris[:, 2], 1] - uv[tris[:, 0], 1])
                               - (uv[tris[:, 1], 1] - uv[tris[:, 0], 1]) * (uv[tris[:, 2], 0] - uv[tris[:, 0], 0])))
            big = ar * size * size >= 4.0                           # ignore triangles smaller than a few texels
            if not big.any():
                continue
            sel_area += float(ar[big].sum())
            canvas = uvgen.bake_colors(uv, tris[big], tcol=np.ones((int(big.sum()), 3), np.float32) * 255,
                                       size=size, canvas=canvas, finish=False)
        if canvas is not None and sel_area > 0:
            ratio = sel_area / max(float(canvas[1].mean()), 1e-9)
            rep.check("PASS" if ratio < 1.25 else "WARN", f"{label}: islands do not overlap",
                      f"area ratio {ratio:.2f} (1.00 = no overlap)")
    else:
        rep.note(f"  {note}")
