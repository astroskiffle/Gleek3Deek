#!/usr/bin/env python3
"""
Gleek3Deek memory check: opens models in the real viewer again and again, does the usual things to each one (shading
modes, a lighting preset, a screenshot), and measures how much memory the program holds after every round. A program
that frees what it no longer needs levels off after the first few rounds; one that keeps something grows steadily.

    python main.py memcheck                         uses the built-in test scene
    python main.py memcheck model.glb other.obj     alternates between these models (a folder works too)
    python main.py memcheck ./assets --cycles 20 --limit 3

It then does the same with gallery thumbnails (the offscreen renderer the gallery uses). The result for each part is
the growth per round after a warm-up, in megabytes. Nothing is written except the report in --out (default memcheck_out);
your settings and model files are not touched.

Exit codes:  0 = no steady growth   3 = growth above --limit in at least one part   2 = bad usage
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import tempfile
import time

WARMUP = 3                # rounds ignored at the start: caches, shader programs and the first GPU upload settle here


def rss_mb() -> float:
    """The memory this program holds right now, in MB (private bytes on Windows, resident set on Linux and macOS)."""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                            ("PrivateUsage", ctypes.c_size_t)]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            if ctypes.windll.psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return pmc.PrivateUsage / 1048576.0
        with open("/proc/self/statm") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576.0
    except Exception:
        pass
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / (1048576.0 if sys.platform == "darwin" else 1024.0)
    except Exception:
        return 0.0


def growth_per_round(samples: list, warmup: int = WARMUP) -> float:
    """Average MB gained per round after the warm-up. It is the median of the slopes between every pair of rounds
    (Theil-Sen), so a short spike while the system hands memory back and forth does not decide the result."""
    s = [float(x) for x in samples[warmup:]]
    n = len(s)
    if n < 3:
        return 0.0
    slopes = sorted((s[j] - s[i]) / (j - i) for i in range(n) for j in range(i + 1, n))
    m = len(slopes)
    return slopes[m // 2] if m % 2 else (slopes[m // 2 - 1] + slopes[m // 2]) / 2.0


def verdict(slope: float, limit: float) -> str:
    return "GROWING" if slope > limit else "STEADY"


def build_parser():
    p = argparse.ArgumentParser(prog="gleek3deek memcheck", description="Open models repeatedly and measure whether memory keeps growing.")
    p.add_argument("paths", nargs="*", help="model files or folders (default: the built-in test scene)")
    p.add_argument("--cycles", type=int, default=0, metavar="N", help="rounds per part (default 15 for one model, 7 for several; "
                   "the first 3 are warm-up). With several models a round opens every one of them once")
    p.add_argument("--max-models", type=int, default=12, metavar="N", help="with more models than this, an evenly spaced N of them are used (default 12), "
                   "so the run stays short")
    p.add_argument("--limit", type=float, default=3.0, metavar="MB", help="growth per round that counts as a leak (default 3)")
    p.add_argument("--out", default="memcheck_out", metavar="DIR", help="folder for the report (default memcheck_out)")
    return p


def _gather(paths: list) -> list:
    from formats import asset_ext, NATIVE, CAD, ASSIMP
    exts = NATIVE | CAD | set(ASSIMP)
    found = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                f = os.path.join(p, name)
                if os.path.isfile(f) and asset_ext(f) in exts:
                    found.append(f)
        elif os.path.isfile(p):
            found.append(p)
    return found


def run(argv: list) -> int:
    from cli import _setup_streams
    _setup_streams()
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    files = _gather(args.paths)
    if args.paths and not files:
        print("error: no model files found in the given paths", file=sys.stderr)
        return 2
    if args.max_models > 0 and len(files) > args.max_models:
        step = len(files) / args.max_models
        files = [files[int(i * step)] for i in range(args.max_models)]
    if not args.cycles:
        args.cycles = 7 if len(files) > 1 else 15
    if args.cycles < WARMUP + 3:
        print(f"error: --cycles must be at least {WARMUP + 3}", file=sys.stderr)
        return 2
    os.makedirs(args.out, exist_ok=True)

    from PySide6.QtCore import QSettings, Qt
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, tempfile.mkdtemp(prefix="gleek_memcheck_"))
    from PySide6.QtWidgets import QApplication
    import gpucheck
    from formats import load_scene
    from viewer import Viewer
    from gallery import ThumbnailManager

    app = QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(*gpucheck.WINDOW)
    v.move(0, 0)
    v.show()
    v.shot_scale = 1
    gpucheck._wait(app, 0.3)

    lines, parts = [], []

    def say(t=""):
        print(t)
        lines.append(t)

    def scene(i):
        if files:
            path = files[i % len(files)]
            return load_scene(path), os.path.basename(path), path
        return gpucheck.build_scene(), "test scene", ""

    def settle():
        gpucheck._wait(app, 0.25)
        gc.collect()

    def measure(title, one_round):
        samples = []
        for _r in range(args.cycles):
            for i in range(max(1, len(files))):      # every round does the same work: each model once
                one_round(i)
                settle()
            samples.append(rss_mb())
        slope = growth_per_round(samples)
        res = {"part": title, "start_mb": round(samples[0], 1), "end_mb": round(samples[-1], 1),
               "peak_mb": round(max(samples), 1), "growth_per_round_mb": round(slope, 2), "verdict": verdict(slope, args.limit),
               "samples_mb": [round(x, 1) for x in samples]}
        parts.append(res)
        say(f"  [{res['verdict']}] {title}: {res['start_mb']:.0f} -> {res['end_mb']:.0f} MB (peak {res['peak_mb']:.0f}), "
            f"{slope:+.2f} MB per round")

    say(f"Gleek3Deek memory check, {time.strftime('%Y-%m-%d %H:%M')}")
    say(("Models: " + (f"{len(files)} files, every one opened once per round" if len(files) > 1 else os.path.basename(files[0]))
         if files else "Models: the built-in test scene")
        + f"; {args.cycles} rounds per part, the first {WARMUP} are warm-up, limit {args.limit:g} MB per round")
    say("")

    def open_round(i):
        actors, name, path = scene(i)
        v.show_model(actors, name, path)
        v.set_view("iso")

    def work_round(i):
        open_round(i)
        gpucheck._wait(app, 0.1)
        for m in ("wire", "points", "matcap", "surface"):
            v.set_mode(m)
            v.rw.Render()
        v.apply_builtin_preset("Photo Studio")
        gpucheck._wait(app, 0.3)
        v.rw.Render()
        v.grab_image()
        v.set_environment_enabled(False)

    def thumb_round_factory():
        m = ThumbnailManager()
        m.configure(True, "", True)

        def go(i):
            actors, _n, _p = scene(i)
            m._render(actors, "Y")
        return m, go

    measure("open and close models", open_round)
    measure("open, shade, light, screenshot", work_round)
    tm, go = thumb_round_factory()
    measure("gallery thumbnails", go)
    try:
        tm._release_env()
        v.shutdown()
    except Exception:
        pass
    v.close()

    bad = [p for p in parts if p["verdict"] == "GROWING"]
    say("")
    if bad:
        say(f"{len(bad)} part(s) kept growing by more than {args.limit:g} MB per round: " + ", ".join(p["part"] for p in bad)
            + ". Run again with more --cycles to be sure; a real leak keeps climbing, a one-off cache levels off.")
    else:
        say("Memory levelled off in every part.")
    with open(os.path.join(args.out, "memcheck_report.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(args.out, "memcheck_report.json"), "w", encoding="utf-8") as fh:
        json.dump({"limit_mb": args.limit, "cycles": args.cycles, "parts": parts}, fh, indent=1)
    return 3 if bad else 0
