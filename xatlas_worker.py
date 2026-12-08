"""xatlas in its own process, so Generate UVs can be cancelled for real and can show xatlas's own progress.

The viewer starts `main.py xatlas-worker <job.npz> <result.npz>` (the packaged exe is started with the same two words);
this module reads the job, runs xatlas and writes the result. It imports nothing but numpy and xatlas, so it starts
quickly. The one blocking xatlas call used to freeze Cancel until it returned; killing a process is immediate.

pack_job / unpack_job / pack_result / unpack_result are plain numpy, so they are tested without xatlas."""
from __future__ import annotations

import os
import sys

import numpy as np


def pack_job(meshes: list, size: int, padding: int) -> dict:
    """meshes: [(float32 positions (N,3), uint32 triangle indices (M,3))] -> arrays for np.savez."""
    d = {"count": np.array(len(meshes)), "size": np.array(int(size)), "padding": np.array(int(padding))}
    for i, (pos, idx) in enumerate(meshes):
        d[f"pos{i}"] = np.asarray(pos, np.float32)
        d[f"idx{i}"] = np.asarray(idx, np.uint32)
    return d


def unpack_job(z) -> tuple:
    n = int(z["count"])
    return [(z[f"pos{i}"], z[f"idx{i}"]) for i in range(n)], int(z["size"]), int(z["padding"])


def pack_result(result: dict) -> dict:
    """result: {"meshes": [(vmapping, indices, uvs)], "width", "height", "charts"} -> arrays for np.savez."""
    d = {"count": np.array(len(result["meshes"])), "width": np.array(float(result["width"])),
         "height": np.array(float(result["height"])), "charts": np.array(int(result["charts"]))}
    for i, (vm, idx, uv) in enumerate(result["meshes"]):
        d[f"vm{i}"], d[f"idx{i}"], d[f"uv{i}"] = np.asarray(vm), np.asarray(idx), np.asarray(uv)
    return d


def unpack_result(z) -> dict:
    n = int(z["count"])
    return {"meshes": [(z[f"vm{i}"], z[f"idx{i}"], z[f"uv{i}"]) for i in range(n)],
            "width": float(z["width"]), "height": float(z["height"]), "charts": int(z["charts"])}


def run_job(meshes: list, size: int, padding: int, verbose: bool = False, fast: bool = False) -> dict:
    """Run xatlas on the meshes (one atlas) and return the result dict of pack_result()."""
    import xatlas
    atlas = xatlas.Atlas()
    for pos, idx in meshes:
        atlas.add_mesh(pos, idx)
    chart_opt = xatlas.ChartOptions()
    pack_opt = xatlas.PackOptions()
    for k, v in (("resolution", int(size)), ("padding", int(padding)), ("bilinear", True),
                 ("rotate_charts", not fast), ("create_image", False)):
        if hasattr(pack_opt, k):
            setattr(pack_opt, k, v)
    atlas.generate(chart_options=chart_opt, pack_options=pack_opt, verbose=verbose)
    out = [atlas.get_mesh(i) for i in range(len(meshes))]
    return {"meshes": out, "width": float(getattr(atlas, "width", 0) or 0),
            "height": float(getattr(atlas, "height", 0) or 0), "charts": int(getattr(atlas, "chart_count", 0) or 0)}


def _unbuffer_c_stdout() -> bool:
    """xatlas prints its progress from C. Through a pipe the C library holds that text back until the end, which
    would make the progress useless, so ask it not to. Returns whether it worked (it is only a courtesy)."""
    try:
        import ctypes
        if os.name == "nt":
            lib = ctypes.CDLL("ucrtbase")
            lib.__acrt_iob_func.restype = ctypes.c_void_p
            lib.setvbuf.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_size_t]
            return lib.setvbuf(lib.__acrt_iob_func(1), None, 0x0004, 0) == 0     # _IONBF
        lib = ctypes.CDLL(None)
        lib.setvbuf.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_size_t]
        return lib.setvbuf(ctypes.c_void_p.in_dll(lib, "stdout"), None, 2, 0) == 0   # _IONBF
    except Exception:
        return False


def main(argv: list) -> int:
    """`xatlas-worker <job.npz> <result.npz>`: exit code 0 and the result file on success, else a message on stderr."""
    if len(argv) != 2:
        print("usage: xatlas-worker <job.npz> <result.npz>", file=sys.stderr)
        return 2
    try:
        if os.environ.get("GLEEK_XATLAS_UNBUFFER") == "1":      # off unless asked: it is the riskier of the two tricks
            _unbuffer_c_stdout()
        with np.load(argv[0]) as z:
            meshes, size, padding = unpack_job(z)
        print("@stage generate", flush=True)
        res = run_job(meshes, size, padding, verbose=os.environ.get("GLEEK_XATLAS_VERBOSE", "0") == "1",
                      fast=os.environ.get("GLEEK_XATLAS_FAST") == "1")
        print("@stage done", flush=True)
        np.savez(argv[1], **pack_result(res))
        return 0
    except Exception as e:                                  # the parent shows this text
        print(f"{type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return 1
