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

    try:
        step("python " + sys.version.split()[0] + (" (packaged)" if getattr(sys, "frozen", False) else ""))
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
