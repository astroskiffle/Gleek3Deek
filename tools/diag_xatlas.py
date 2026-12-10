#!/usr/bin/env python3
"""Shows what xatlas reports while it runs in its own process, so we can see whether the progress bar in Generate UVs
can use it: every line xatlas prints, when it arrived, and how the program read it.

    diag_xatlas.bat [triangles]        (default 150000; use more for a longer run)

It makes a test sphere, runs the same code path as Generate UVs (separate process, progress watcher) and prints a
timeline. 'streamed' means the lines arrived while xatlas was working; 'at the end' means they were held back until
it finished, and the bar then falls back to the time-based guess."""
from __future__ import annotations

import os
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def sphere(tri_target: int):
    n = max(8, int((tri_target / 4) ** 0.5))
    m = 2 * n
    th = np.linspace(0, np.pi, n + 1)
    ph = np.linspace(0, 2 * np.pi, m, endpoint=False)
    pts = [(0, 0, 1)] + [(np.sin(t) * np.cos(p), np.sin(t) * np.sin(p), np.cos(t)) for t in th[1:-1] for p in ph] + [(0, 0, -1)]
    pts = np.array(pts, np.float32)
    tris = []
    for j in range(m):
        tris.append((0, 1 + j, 1 + (j + 1) % m))
    for i in range(n - 2):
        for j in range(m):
            a, b = 1 + i * m + j, 1 + i * m + (j + 1) % m
            c, d = a + m, b + m
            tris += [(a, c, b), (b, c, d)]
    last = len(pts) - 1
    for j in range(m):
        tris.append((last, 1 + (n - 2) * m + (j + 1) % m, 1 + (n - 2) * m + j))
    return pts, np.array(tris, np.uint32)


def main():
    tris = int(sys.argv[1]) if len(sys.argv) > 1 else 150000
    import uvgen
    if not uvgen.have_xatlas():
        print("xatlas is not installed for this Python.")
        return 1
    # First a small mesh under each combination of the two optional tricks, to see which (if any) crashes the worker.
    sp, si = sphere(20000)
    print("Part 1: a 20,000-triangle sphere under each setting (a worker that crashes shows its exit code)")
    for verbose in ("1", "0"):
        for unbuf in ("0", "1"):
            if verbose == "0" and unbuf == "1":
                continue
            t0 = time.monotonic()
            try:
                uvgen.reset_progress()
                res = uvgen._run_worker(__import__("xatlas_worker"), [(sp, si)], 2048, 4, None,
                                        {"GLEEK_XATLAS_VERBOSE": verbose, "GLEEK_XATLAS_UNBUFFER": unbuf})
                out = f"ok, {res['charts']:,} charts"
            except Exception as e:
                out = f"FAILED: {e}"
            print(f"  progress output {'on ' if verbose == '1' else 'off'}, unbuffered C output {'on ' if unbuf == '1' else 'off'}: "
                  f"{out} ({time.monotonic() - t0:.1f} s)")
    pts, idx = sphere(tris)
    print(f"\nPart 2: the program's normal path on a {len(idx):,}-triangle sphere")
    uvgen.RAW_LOG = []
    seen = []
    stop = threading.Event()

    def watch():
        last = None
        while not stop.is_set():
            cur = (uvgen.PROGRESS["stage"], uvgen.PROGRESS["frac"])
            if cur != last:
                seen.append((time.monotonic(), cur))
                last = cur
            time.sleep(0.05)
    threading.Thread(target=watch, daemon=True).start()
    t0 = time.monotonic()
    try:
        res = uvgen.run_xatlas([(pts, idx)], 2048, 4)
    except Exception as e:
        stop.set()
        print(f"FAILED: {e}")
        return 1
    total = time.monotonic() - t0
    stop.set()
    print(f"Done in {total:.1f} s, {res['charts']:,} charts" + (" (the first try crashed; the retry without progress output worked)" if res.get("retried_quiet") else "") + ".\n")
    print("Lines xatlas printed (seconds after the start):")
    for t, line in uvgen.RAW_LOG[:80]:
        print(f"  {t - t0:7.2f}  {line}")
    if len(uvgen.RAW_LOG) > 80:
        print(f"  ... {len(uvgen.RAW_LOG) - 80} more")
    print("\nWhat the program read from them:")
    for t, (stage, frac) in seen[:60]:
        print(f"  {t - t0:7.2f}  {stage!r}  {'' if frac is None else f'{frac * 100:.0f}% of the run'}")
    if not uvgen.RAW_LOG:
        print("\nVerdict: xatlas printed nothing, so the progress bar uses the time-based guess.")
    else:
        first = uvgen.RAW_LOG[0][0] - t0
        print(f"\nVerdict: the first line arrived {first:.1f} s into a {total:.1f} s run: "
              + ("streamed while it worked." if first < 0.6 * total else "held back until near the end, so the bar uses the time-based guess."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
