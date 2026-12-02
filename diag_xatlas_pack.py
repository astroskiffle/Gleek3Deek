#!/usr/bin/env python3
"""Looks into why xatlas packed a test sphere into a 4967 x 4801 image with 17% used when 2048 was asked for.

    diag_xatlas_pack.bat

It lists the packing options this xatlas build has, then packs a sphere (and a cube) in this process with different
option settings and prints the size and fill each gives. Paste the whole output."""
from __future__ import annotations

import sys
import time

import numpy as np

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
