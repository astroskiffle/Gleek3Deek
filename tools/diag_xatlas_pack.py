#!/usr/bin/env python3
"""Looks into why xatlas packed a test sphere into a 4967 x 4801 image with 17% used when 2048 was asked for.

    diag_xatlas_pack.bat

It lists the packing options this xatlas build has, then packs a sphere (and a cube) in this process with different
option settings and prints the size and fill each gives. Paste the whole output."""
from __future__ import annotations

import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from diag_xatlas import sphere


def cube():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], np.float32)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    f = []
    for q in quads:
        f += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    return v, np.array(f, np.uint32)


def attempt(label, pos, idx, opts, chart=None):
    import xatlas
    atlas = xatlas.Atlas()
    atlas.add_mesh(pos, idx)
    po = xatlas.PackOptions()
    bad = []
    for k, v in opts.items():
        if hasattr(po, k):
            setattr(po, k, v)
        else:
            bad.append(k)
    co = xatlas.ChartOptions()
    for k, v in (chart or {}).items():
        if hasattr(co, k):
            setattr(co, k, v)
        else:
            bad.append("chart." + k)
    t0 = time.monotonic()
    atlas.generate(chart_options=co, pack_options=po, verbose=False)
    w, h = getattr(atlas, "width", "?"), getattr(atlas, "height", "?")
    util = getattr(atlas, "utilization", None)
    util = f"{float(util) * 100:.1f}%" if isinstance(util, (int, float, np.floating)) else (f"{util}" if util is not None else "n/a")
    print(f"  {label:44s} size {w} x {h}  charts {getattr(atlas, 'chart_count', '?')}  used {util}  ({time.monotonic() - t0:.1f} s)"
          + (f"   [no such option here: {', '.join(bad)}]" if bad else ""))


def aspect_check(label, pos, idx):
    """Whether the UVs xatlas hands back keep the shape of the surface when the atlas is not square. A cube's faces are
    squares, so a layout that keeps their shape has a median stretch of 1.0 (the stretch heatmap's measure)."""
    import xatlas
    from analysis import uv_metrics
    atlas = xatlas.Atlas()
    atlas.add_mesh(pos, idx)
    po = xatlas.PackOptions()
    po.resolution, po.padding, po.bilinear, po.rotate_charts, po.create_image = 2048, 4, True, True, False
    atlas.generate(chart_options=xatlas.ChartOptions(), pack_options=po, verbose=False)
    vm, ni, uv = atlas.get_mesh(0)
    uv = np.asarray(uv, np.float64)
    ni = np.asarray(ni, np.int64).reshape(-1, 3)
    p = np.asarray(pos, np.float64)[np.asarray(vm, np.int64)]
    w, h = float(atlas.width), float(atlas.height)
    print(f"\n{label}: atlas {w:.0f} x {h:.0f}, returned uv range x {uv[:, 0].min():.3f}..{uv[:, 0].max():.3f}, "
          f"y {uv[:, 1].min():.3f}..{uv[:, 1].max():.3f}")
    for name, u in (("as returned", uv), ("times width and height, over the longer side", uv * [w, h] / max(w, h)),
                    ("divided by width and height (if in texels)", uv / [w, h])):
        st = float(np.median(uv_metrics(p, u, ni)["stretch"]))
        print(f"  median stretch, uv {name}: {st:.3f}")


def main():
    import xatlas
    print("xatlas", getattr(xatlas, "__version__", "?"))
    po = xatlas.PackOptions()
    print("PackOptions:", ", ".join(f"{k}={getattr(po, k)!r}" for k in dir(po) if not k.startswith("_")))
    co = xatlas.ChartOptions()
    print("ChartOptions:", ", ".join(f"{k}={getattr(co, k)!r}" for k in dir(co) if not k.startswith("_")))
    for name, (pos, idx) in (("sphere 20,000 triangles", sphere(20000)), ("cube", cube())):
        print(f"\n{name}")
        attempt("as the program asks now (2048, padding 4)", pos, idx,
                {"resolution": 2048, "padding": 4, "bilinear": True, "rotate_charts": True, "create_image": False})
        attempt("defaults (no options set)", pos, idx, {})
        attempt("resolution 2048 only", pos, idx, {"resolution": 2048})
        attempt("resolution 2048, padding 4", pos, idx, {"resolution": 2048, "padding": 4})
        attempt("resolution 2048, padding 4, bilinear", pos, idx, {"resolution": 2048, "padding": 4, "bilinear": True})
        attempt("... plus rotate_charts", pos, idx, {"resolution": 2048, "padding": 4, "bilinear": True, "rotate_charts": True})
        attempt("... plus rotate_charts_to_axis", pos, idx,
                {"resolution": 2048, "padding": 4, "bilinear": True, "rotate_charts": True, "rotate_charts_to_axis": True})
        attempt("resolution 2048, padding 4, texels_per_unit 0", pos, idx, {"resolution": 2048, "padding": 4, "texels_per_unit": 0})
        attempt("resolution 2048, padding 4, brute_force", pos, idx, {"resolution": 2048, "padding": 4, "brute_force": True})
    pos, idx = cube()
    aspect_check("cube", pos, idx)
    pos, idx = sphere(20000)
    aspect_check("sphere 20,000", pos, idx)
    pos, idx = sphere(150000)
    print("\nA 150,000-triangle sphere with the program's settings (about 20 s):")
    attempt("as the program asks now (2048, padding 4)", pos, idx,
            {"resolution": 2048, "padding": 4, "bilinear": True, "rotate_charts": True, "create_image": False})
    attempt("defaults (no options set)", pos, idx, {})
    return 0


if __name__ == "__main__":
    sys.exit(main())
