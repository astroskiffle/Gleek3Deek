"""Starts Mitsuba in a separate process and writes each step to a report file, so a crash while loading it (the packaged
program, with Mitsuba from the `extras` folder) shows where it stopped instead of closing the whole program.

    Gleek3Deek.exe mitsuba-probe REPORT.txt        (the program runs this itself before turning the path-traced view on)
"""
from __future__ import annotations

import sys


def main(argv: list) -> int:
    path = argv[0] if argv else "mitsuba_probe.txt"
    f = open(path, "w", buffering=1, encoding="utf-8")
    try:
        import faulthandler
        faulthandler.enable(f, all_threads=True)
    except Exception:
        pass

    def step(text: str) -> None:
        f.write(text + "\n")
        f.flush()

    mode = argv[1] if len(argv) > 1 else ""
    try:
        step("python " + sys.version.split()[0] + (" (packaged)" if getattr(sys, "frozen", False) else ""))
        if mode in ("qt", "app", "gl"):                  # the same libraries the program has loaded by the time it turns the ray tracer on
            import PySide6.QtCore, PySide6.QtGui, PySide6.QtWidgets
            step("qt modules")
            import vtkmodules.vtkRenderingOpenGL2, vtkmodules.vtkInteractionStyle, vtkmodules.vtkRenderingFreeType
            step("vtk modules")
        if mode in ("app", "gl"):
            from PySide6.QtWidgets import QApplication
            _app = QApplication.instance() or QApplication([])
            step("QApplication")
        if mode == "gl":
            from PySide6.QtWidgets import QMainWindow
            from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
            _w = QMainWindow(); _v = QVTKRenderWindowInteractor(_w); _w.setCentralWidget(_v); _w.show(); _app.processEvents()
            _v.GetRenderWindow().Render()
            step("window with a VTK view shown")
        import numpy
        step("numpy " + numpy.__version__)
        import drjit
        step("drjit " + getattr(drjit, "__version__", "?"))
        import mitsuba as mi
        step("mitsuba " + getattr(mi, "__version__", "?"))
        mi.set_variant("cuda_ad_rgb")
        step("variant cuda_ad_rgb")
        scene = mi.load_dict({"type": "scene", "integrator": {"type": "path"},
                              "sensor": {"type": "perspective", "film": {"type": "hdrfilm", "width": 16, "height": 16}},
                              "shape": {"type": "sphere"}})
        step("scene loaded")
        mi.render(scene, spp=1)
        step("render ok")
    except BaseException as e:                       # a Python error: report it. A crash ends the process with no further line.
        step(f"error {type(e).__name__}: {e}")
        f.close()
        return 1
    f.write("ok\n")
    f.close()
    return 0


def diag(argv: list) -> int:
    """`Gleek3Deek.exe mitsuba-diag`: runs the start-up test in four set-ups, each in its own process, and writes what happened to
    gleek3deek_mitsuba_diag.txt in the temp folder: bare, after the Qt and VTK modules are loaded, with a QApplication, and
    with a window showing a VTK view."""
    import os
    import subprocess
    import tempfile
    out = os.path.join(tempfile.gettempdir(), "gleek3deek_mitsuba_diag.txt")
    exe = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(sys.argv[0])]
    with open(out, "w", encoding="utf-8") as f:
        for mode in ("", "qt", "app", "gl"):
            rep = os.path.join(tempfile.gettempdir(), "gleek3deek_mitsuba_diag_part.txt")
            try:
                r = subprocess.run(exe + ["mitsuba-probe", rep] + ([mode] if mode else []), capture_output=True, timeout=300,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                code = f"exit code {r.returncode & 0xFFFFFFFF:#x}"
            except Exception as e:
                code = f"could not run: {e}"
            try:
                lines = [ln.rstrip() for ln in open(rep, encoding="utf-8", errors="replace").read().splitlines() if ln.strip()]
            except OSError:
                lines = []
            f.write(f"=== set-up: {mode or 'bare'}: {code}\n")
            f.write("\n".join(ln for ln in lines if not ln.startswith(("  File ", "Extension"))) + "\n\n")
            f.flush()
    return 0
