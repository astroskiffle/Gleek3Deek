#!/usr/bin/env python3
"""
Gleek3Deek GPU check: draws a fixed test scene in the real viewer with your graphics card and compares each picture
with a saved reference picture, so a change that breaks or alters the rendering shows up before a release.

    python main.py gpucheck                   compare every case with its reference (gpu_reference/)
    python main.py gpucheck --update          save the current pictures as the references (first run, or after a
                                              change you have looked at and accept)
    python main.py gpucheck --only shaded,matcap --list

The test scene is built in code (a gold metal sphere, a rough red cube, a glass cylinder on a checkered floor), so no
model files are needed. The cases cover the shading modes, MatCap, edges, split compare, four lighting presets and the
control maps. Each case also fails if the graphics driver rejected a shader (the app would then quietly use a plainer look).

References are made on YOUR graphics card and driver, so they are only valid for that setup; after a driver update some
cases may differ slightly (the tolerance allows for small differences) and the references can be renewed with --update.
Pictures from the last run, and a side-by-side "reference | now | difference" image for every failure, are written to
--out (default gpucheck_out). Nothing in your settings or model files is changed.

Exit codes:  0 = all matched (new cases are listed and do not fail)   3 = at least one case failed   2 = bad usage
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import traceback

import numpy as np

WINDOW = (800, 600)
MEAN_MAX = 1.5            # average difference per colour channel (0-255) allowed
FRAC_MAX = 0.005          # share of pixels that may differ by more than TOL
TOL = 24                  # a pixel counts as different when any channel differs by more than this
SETTLE = 0.6              # seconds the event loop runs after a change, so background work (panorama, AO) finishes


# ---------------------------------------------------------------------------
# The comparison: numpy only, so it is tested on CI without a graphics card
# ---------------------------------------------------------------------------
def is_blank(arr: np.ndarray) -> bool:
    """A picture of one flat colour: nothing was drawn (or the window was not shown)."""
    return arr.size == 0 or float(np.asarray(arr, dtype=np.float32).std()) < 1.0


def compare_images(ref: np.ndarray, new: np.ndarray, mean_max: float = MEAN_MAX, frac_max: float = FRAC_MAX,
                   tol: int = TOL) -> dict:
    """Compare two RGB uint8 pictures. Returns {ok, reason, mean, frac}."""
    if ref.shape != new.shape:
        return {"ok": False, "mean": None, "frac": None,
                "reason": f"size differs: reference {ref.shape[1]}x{ref.shape[0]}, now {new.shape[1]}x{new.shape[0]} "
                          f"(a different window size or display scaling?)"}
    d = np.abs(ref.astype(np.int16) - new.astype(np.int16))
    mean = float(d.mean())
    frac = float((d.max(axis=2) > tol).mean())
    ok = mean <= mean_max and frac <= frac_max
    reason = "" if ok else f"differs: mean {mean:.2f} (limit {mean_max}), {frac * 100:.2f}% of pixels changed (limit {frac_max * 100:.2f}%)"
    return {"ok": ok, "mean": mean, "frac": frac, "reason": reason}


def diff_image(ref: np.ndarray, new: np.ndarray) -> np.ndarray:
    """reference | now | difference (x4, grey), side by side. Sizes that differ are cropped to the common area."""
    h, w = min(ref.shape[0], new.shape[0]), min(ref.shape[1], new.shape[1])
    a, b = ref[:h, :w], new[:h, :w]
    d = np.clip(np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2) * 4, 0, 255).astype(np.uint8)
    return np.concatenate([a, b, np.stack([d, d, d], axis=2)], axis=1)


# ---------------------------------------------------------------------------
# The test scene and the cases (need VTK and Qt)
# ---------------------------------------------------------------------------
def build_scene() -> list:
    from vtkmodules.vtkFiltersSources import vtkCubeSource, vtkCylinderSource, vtkPlaneSource, vtkSphereSource
    from vtkmodules.vtkRenderingCore import vtkTexture
    from vtkmodules.vtkFiltersCore import vtkTriangleFilter
    from environment import numpy_to_vtk_image
    from formats import make_actor

    def tri(src):
        t = vtkTriangleFilter()
        t.SetInputConnection(src.GetOutputPort())
        t.Update()
        return t.GetOutput()

    floor = vtkPlaneSource()
    floor.SetOrigin(-3, 0, -3)
    floor.SetPoint1(3, 0, -3)
    floor.SetPoint2(-3, 0, 3)
    floor.SetResolution(8, 8)
    fa = make_actor(tri(floor))
    ys, xs = np.mgrid[0:256, 0:256]
    chk = (((xs // 32) + (ys // 32)) % 2).astype(np.uint8)
    tex_arr = np.stack([60 + chk * 150, 70 + chk * 140, 90 + chk * 120], axis=2).astype(np.uint8)
    tex = vtkTexture()
    tex.SetInputData(numpy_to_vtk_image(tex_arr))
    tex.InterpolateOn()
    fa.SetTexture(tex)
    fa.GetProperty().SetColor(1, 1, 1)
    fa._pbr = (0.0, 0.8)

    ball = vtkSphereSource()
    ball.SetCenter(-1.2, 0.9, 0)
    ball.SetRadius(0.9)
    ball.SetThetaResolution(64)
    ball.SetPhiResolution(48)
    sa = make_actor(tri(ball))
    sa.GetProperty().SetColor(1.0, 0.77, 0.34)
    sa._pbr = (1.0, 0.2)

    box = vtkCubeSource()
    box.SetCenter(1.3, 0.6, -0.6)
    box.SetXLength(1.2)
    box.SetYLength(1.2)
    box.SetZLength(1.2)
    ca = make_actor(tri(box))
    ca.GetProperty().SetColor(0.8, 0.12, 0.1)
    ca._pbr = (0.0, 0.6)

    cyl = vtkCylinderSource()
    cyl.SetCenter(0.2, 0.7, 1.3)
    cyl.SetRadius(0.55)
    cyl.SetHeight(1.4)
    cyl.SetResolution(48)
    ga = make_actor(tri(cyl))
    ga.GetProperty().SetColor(0.3, 0.55, 0.95)
    ga.GetProperty().SetOpacity(0.35)
    ga._pbr = (0.0, 0.05)
    return [fa, sa, ca, ga]


def build_cutout_scene() -> list:
    """Two crossing 'leaf' sheets: a texture whose alpha is a hard mask (green blobs, clear and black elsewhere), loaded the
    way a glTF 'MASK' material arrives. The blobs must show with crisp edges, opaque, and sort correctly where the sheets cross."""
    from vtkmodules.vtkFiltersSources import vtkPlaneSource
    from vtkmodules.vtkFiltersCore import vtkTriangleFilter
    from vtkmodules.vtkRenderingCore import vtkTexture
    from environment import numpy_to_vtk_image
    from formats import _mapper_data, _prepare_transparency, make_actor

    n = 256
    ys, xs = np.mgrid[0:n, 0:n].astype(np.float32)
    mask = np.zeros((n, n), np.float32)
    for cx, cy, r in ((70, 80, 52), (180, 90, 44), (110, 185, 58), (205, 205, 30)):
        mask = np.maximum(mask, np.clip((r - np.hypot(xs - cx, ys - cy)) * 1.5, 0.0, 1.0))
    rgba = np.zeros((n, n, 4), np.uint8)
    rgba[..., 0] = (40 + 60 * ys / n) * (mask > 0)
    rgba[..., 1] = (120 + 100 * xs / n) * (mask > 0)
    rgba[..., 2] = 40 * (mask > 0)
    rgba[..., 3] = (mask * 255).astype(np.uint8)              # clear texels stay black, as in a real leaf texture

    actors = []
    for yaw in (0.0, 62.0):
        sheet = vtkPlaneSource()
        sheet.SetOrigin(-1.6, 0.0, 0.0)
        sheet.SetPoint1(1.6, 0.0, 0.0)
        sheet.SetPoint2(-1.6, 3.2, 0.0)
        sheet.Update()
        t = vtkTriangleFilter()
        t.SetInputConnection(sheet.GetOutputPort())
        t.Update()
        a = make_actor(t.GetOutput())
        tex = vtkTexture()
        tex.SetInputData(numpy_to_vtk_image(rgba))
        tex.InterpolateOn()
        a.SetTexture(tex)
        a.GetProperty().SetColor(1, 1, 1)
        a.RotateY(yaw)
        a._pbr = (0.0, 0.6)
        _prepare_transparency(a, _mapper_data(a.GetMapper()))
        actors.append(a)
    return actors


def _cutout_view(v):
    """Show the leaf sheets and make sure they were drawn: a cut-out test that discards everything leaves an empty picture
    that would otherwise match a reference of an empty picture."""
    v.show_model(build_cutout_scene(), "gpucheck cutout", "")
    v.set_view("front")
    v.rw.Render()


def _cutout_drawn(v):
    v.rw.Render()
    img = v.grab_image()
    arr = _to_array(img).astype(np.int16)
    green = (arr[..., 1] > arr[..., 0] + 30) & (arr[..., 1] > arr[..., 2] + 30)
    if green.mean() < 0.03:
        raise RuntimeError("the leaf sheets were not drawn (the cut-out test removed everything)")


def _wait(app, seconds: float):
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _env(name):
    def go(v):
        v.apply_builtin_preset(name)
    return go


def _map(key):
    def go(v):
        made = v.render_control_maps({"maps": [key], "canny": "mid", "lines": "mid", "size": 0, "cutout": True})
        return made[key]
    return go


def _channel(name):
    def go(v):
        v.set_view_channel(name)
    return go


def _mode(name):
    def go(v):
        v.set_mode(name)
    return go


_THUMBS = {}


def _thumb(studio: bool, transparent: bool = True, scene=None):
    """A gallery thumbnail of the test scene, drawn by the gallery's own renderer (no model file, nothing saved in the cache).
    It fails when studio lighting was asked for but the thumbnail quietly fell back to the plain look."""
    def go(v):
        from gallery import ThumbnailManager
        m = _THUMBS.get("m")
        if m is None:
            m = _THUMBS["m"] = ThumbnailManager()
        m.configure(studio, "", transparent)
        actors = (scene or build_scene)()
        from formats import _prepare_transparency
        for a in actors:                       # keep the glass's own transparency, as a loaded model does, so the
            if getattr(a, "_tr", None) is None and a.GetProperty().GetOpacity() < 0.99:   # thumbnail's "transparency" setting has something to switch
                _prepare_transparency(a, a.GetMapper().GetInput())
        img = m._render(actors, "Y")
        if studio and m._studio_broken:
            raise RuntimeError("the thumbnail fell back to the plain look (the studio shader was rejected)")
        return _to_array(img)
    return go


# (case name, what it checks, setup function; it may return a picture, else the viewport is captured, expected viewer mode)
CASES = [
    ("shaded", "plain shaded look", lambda v: None, "surface"),
    ("albedo", "albedo view (no lighting)", _channel("albedo"), None),
    ("normals", "normals view", _channel("normals"), None),
    ("wire", "wireframe", _mode("wire"), "wire"),
    ("points", "points", _mode("points"), "points"),
    ("matcap", "MatCap shading", _mode("matcap"), "matcap"),
    ("edges", "edge overlay", lambda v: v.set_edges(True), None),
    ("split", "split compare (MatCap | shaded)", lambda v: v.set_split(True), None),
    ("env_studio_soft", "environment: Studio Soft + PBR", _env("Studio Soft"), None),
    ("env_photo_studio", "environment: Photo Studio + PBR reflections", _env("Photo Studio"), None),
    ("env_midday_sun", "environment: Midday Sun (sun and shadow)", _env("Midday Sun"), None),
    ("env_dramatic_rim", "environment: Dramatic Rim", _env("Dramatic Rim"), None),
    ("thumb_studio", "gallery thumbnail with studio lighting", _thumb(True), None),
    ("thumb_plain", "gallery thumbnail, plain look (studio lighting off)", _thumb(False), None),
    ("thumb_opaque", "gallery thumbnail with studio lighting, transparency off", _thumb(True, False), None),
    ("cutout", "leaf-style cut-out texture (hard edges, no black fringe)", lambda v: (_cutout_view(v), _cutout_drawn(v))[1], None),
    ("cutout_env", "cut-out texture with Photo Studio lighting", lambda v: (_cutout_view(v), v.apply_builtin_preset("Photo Studio"), _cutout_drawn(v))[2], None),
    ("thumb_cutout", "gallery thumbnail of a cut-out texture", _thumb(True, True, build_cutout_scene), None),
    ("map_depth", "control map: depth", _map("depth"), None),
    ("map_normal", "control map: normal", _map("normal"), None),
    ("map_canny", "control map: Canny lines", _map("canny"), None),
    ("map_lines", "control map: line map", _map("lines"), None),
    ("map_parts", "control map: part IDs", _map("parts"), None),
]


def _to_array(img) -> np.ndarray:
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.bytesPerLine() * h)
    return buf.reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3).copy()


def _save_png(arr: np.ndarray, path: str) -> bool:
    from PySide6.QtGui import QImage
    a = np.ascontiguousarray(arr)
    h, w, _ = a.shape
    return bool(QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy().save(path, "PNG"))


def _load_png(path: str):
    from PySide6.QtGui import QImage
    img = QImage(path)
    return None if img.isNull() else _to_array(img)


def build_parser():
    p = argparse.ArgumentParser(prog="gleek3deek gpucheck", description="Draw a fixed test scene with your graphics card and "
                                "compare the pictures with saved references.")
    p.add_argument("--update", action="store_true", help="save the current pictures as the references (for the chosen cases)")
    p.add_argument("--only", default="", metavar="LIST", help="comma-separated case names (see --list)")
    p.add_argument("--list", action="store_true", help="list the cases and exit")
    p.add_argument("--ref", default="", metavar="DIR", help="reference folder (default gpu_reference next to the program)")
    p.add_argument("--out", default="gpucheck_out", metavar="DIR", help="folder for this run's pictures and report (default gpucheck_out)")
    return p


def run(argv: list) -> int:
    from cli import _setup_streams
    _setup_streams()
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    names = [c[0] for c in CASES]
    if args.list:
        for n, what, _f, _m in CASES:
            print(f"{n:18s} {what}")
        return 0
    chosen = [x.strip() for x in args.only.split(",") if x.strip()] or names
    bad = [x for x in chosen if x not in names]
    if bad:
        print(f"error: unknown case(s): {', '.join(bad)} (see --list)", file=sys.stderr)
        return 2
    here = os.path.dirname(os.path.abspath(__file__))
    ref_dir = os.path.abspath(args.ref or os.path.join(here, "gpu_reference"))
    out_dir = os.path.abspath(args.out)
    os.makedirs(out_dir, exist_ok=True)
    if args.update:
        os.makedirs(ref_dir, exist_ok=True)

    from PySide6.QtCore import QSettings, Qt
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp(prefix="gleek_gpucheck_"))
    from PySide6.QtWidgets import QApplication
    from formats import _log_size, _shader_error_since
    from viewer import Viewer

    app = QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(*WINDOW)
    v.move(0, 0)
    v.show()
    v.shot_scale = 1
    _wait(app, 0.3)

    results, lines = [], []

    def say(t=""):
        print(t)
        lines.append(t)

    say(f"Gleek3Deek GPU check, {time.strftime('%Y-%m-%d %H:%M')}")
    try:
        gl = v.rw.GetRenderWindow().ReportCapabilities().splitlines()
        say("Graphics: " + "; ".join(x.strip() for x in gl if x.strip().startswith(("OpenGL renderer", "OpenGL vendor", "OpenGL version")))[:300])
    except Exception:
        pass
    say(f"References: {ref_dir}")
    say("")
    for n, what, setup, mode in CASES:
        if n not in chosen:
            continue
        status, detail, arr, shader = "PASS", "", None, ""
        try:
            try:
                v.set_environment_enabled(False)      # every case starts from the same plain state
                v.set_split(False)
                v.set_edges(False)
                v.set_view_channel("surface")
            except Exception:
                pass
            pos = _log_size()
            v.show_model(build_scene(), "gpucheck", "")
            v.set_view("iso")
            _wait(app, 0.2)
            made = setup(v)
            _wait(app, SETTLE)
            v.rw.Render()
            if made is not None:
                arr = np.asarray(made)
            else:
                img = v.grab_image()
                if img is None or img.isNull():
                    raise RuntimeError("the viewport could not be captured")
                arr = _to_array(img)
            shader = _shader_error_since(pos)
            if shader:
                status, detail = "FAIL", "the graphics driver rejected a shader: " + shader.strip().splitlines()[0][:160]
            elif mode and v.mode != mode:
                status, detail = "FAIL", f"the viewer fell back from '{mode}' to '{v.mode}' (a shader problem?)"
            elif is_blank(arr):
                status, detail = "FAIL", "the picture is one flat colour (nothing was drawn)"
        except Exception:
            status, detail = "FAIL", traceback.format_exc(limit=4).strip().splitlines()[-1]
            shader = _shader_error_since(pos)
        if shader:                                # keep the driver's whole message: the report only has room for a line of it
            try:
                with open(os.path.join(out_dir, f"{n}_shader.txt"), "w", encoding="utf-8") as fh:
                    fh.write(shader)
            except OSError:
                pass
        if arr is not None:
            _save_png(arr, os.path.join(out_dir, f"{n}.png"))
        ref_path = os.path.join(ref_dir, f"{n}.png")
        if arr is not None and args.update and status != "FAIL":
            _save_png(arr, ref_path)
            status, detail = "SAVED", "reference written"
        elif status == "PASS":
            ref = _load_png(ref_path) if os.path.exists(ref_path) else None
            if ref is None:
                status, detail = "NEW", "no reference yet (run with --update to accept this picture)"
            else:
                cmp = compare_images(ref, arr)
                if cmp["ok"]:
                    detail = f"mean difference {cmp['mean']:.2f}"
                else:
                    status, detail = "FAIL", cmp["reason"]
                    _save_png(diff_image(ref, arr), os.path.join(out_dir, f"{n}_diff.png"))
        results.append({"case": n, "what": what, "status": status, "detail": detail})
        say(f"  [{status}] {n}: {what}" + (f" - {detail}" if detail else ""))
    try:
        m = _THUMBS.pop("m", None)
        if m is not None:
            m._release_env()
    except Exception:
        pass
    try:
        v.shutdown()
    except Exception:
        pass
    v.close()
    count = {s: sum(1 for r in results if r["status"] == s) for s in ("PASS", "FAIL", "NEW", "SAVED")}
    say("")
    say(f"Result: {count['PASS']} matched, {count['FAIL']} failed, {count['NEW']} new, {count['SAVED']} saved. Pictures: {out_dir}")
    if count["FAIL"]:
        say("For each failed case look at <case>_diff.png (reference | now | difference). If the change is wanted, "
            "renew that reference with: python main.py gpucheck --update --only <case>")
    with open(os.path.join(out_dir, "gpucheck_report.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(out_dir, "gpucheck_report.json"), "w", encoding="utf-8") as fh:
        json.dump({"counts": count, "cases": results}, fh, indent=1)
    return 3 if count["FAIL"] else 0
