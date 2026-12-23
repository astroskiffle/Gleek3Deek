#!/usr/bin/env python3
"""
Gleek3Deek command-line mode: audit 3D assets from a console and print the results as text, JSON or CSV, or write an HTML report.

    python cli.py model.glb --all
    python cli.py ./assets --recursive --mesh --textures --fail-on holes,flipped --json --report audit.json
    python main.py model.glb --info          (the same thing; any option starting with "-" selects this mode)
    python cli.py ./assets -r --all --format csv --report audit.csv      (one row per file, for a spreadsheet)
    python cli.py ./assets -r --all --report audit.html                  (one self-contained web page)

This mode is READ-ONLY. It never modifies, moves, copies or deletes an asset. The only file it can write is
the optional --report file, which will not overwrite an existing file (unless --force), will not follow
a symbolic link, and will not be written inside the folder being scanned.

Exit codes:  0 = everything passed   1 = a --fail-on / --max-* check failed
             2 = bad usage (wrong path, bad option, unsafe --report)   3 = some files could not be loaded
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import os
from cad_materials import no_volume_reason
import subprocess
import sys
import time

from formats import ALL_EXTS, NO_MESH, UNSUPPORTED_PROPRIETARY, LoadError, asset_ext, human_size, load_scene
from analysis import AUDIT_SECTIONS, DENSITIES, LOD_LEVELS, MESH_TESTS, UNITS, UV_ISLAND_MAX_TRIS, UV_TESTS, audit_model, density_from_text, fmt_num

FAIL_ON = {
    "holes": "open (boundary) edges",
    "nonmanifold": "non-manifold edges",
    "degenerate": "zero-area triangles",
    "flipped": "inconsistent winding or inside-out pieces",
    "duplicates": "duplicate faces",
    "open": "mesh is not watertight",
    "uv-missing": "a part without UVs",
    "uv-overlap": "overlapping or stacked UV islands",
    "uv-bounds": "UVs outside the 0 to 1 square",
    "uv-flipped": "flipped or mirrored UVs",
    "npot": "a texture that is not a power of two",
}


# ----- discovery --------------------------------------------------------------------------------
def find_files(root: str, recursive: bool, max_files: int):
    """(files to audit, [(path, reason it was skipped)]). Never follows symbolic links."""
    files, skipped = [], []
    if os.path.isfile(root):
        return [root], skipped
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if recursive:
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d)))
        else:
            dirnames[:] = []
        for fn in sorted(filenames, key=str.lower):
            p = os.path.join(dirpath, fn)
            ext = asset_ext(fn)
            if ext not in ALL_EXTS:
                continue
            if os.path.islink(p):
                skipped.append((p, "symbolic link"))
            elif ext in NO_MESH:
                skipped.append((p, NO_MESH[ext] + ": no surface to audit"))
            elif ext in UNSUPPORTED_PROPRIETARY:
                skipped.append((p, UNSUPPORTED_PROPRIETARY[ext] + ": proprietary format"))
            elif len(files) >= max_files:
                skipped.append((p, f"over the --max-files limit ({max_files})"))
            else:
                files.append(p)
    return files, skipped


# ----- checks -----------------------------------------------------------------------------------
def run_checks(res: dict, fail_on: set, lim: dict) -> list:
    """Reasons this file fails the requested checks (an empty list means it passed)."""
    out = []
    mesh, uv, tex = res.get("mesh") or {}, res.get("uv") or {}, res.get("textures") or {}
    t = mesh.get("tests", {})
    if "holes" in fail_on and mesh.get("boundary_edges"):
        out.append(f"holes: {mesh['boundary_edges']:,} open edges")
    if "nonmanifold" in fail_on and mesh.get("nonman_edges"):
        out.append(f"nonmanifold: {mesh['nonman_edges']:,} edges")
    if "degenerate" in fail_on and t.get("degen"):
        out.append(f"degenerate: {t['degen']:,} zero-area triangles")
    if "flipped" in fail_on and (t.get("winding") or t.get("inverted")):
        out.append(f"flipped: {t.get('winding', 0):,} triangles with inconsistent winding, "
                   f"{mesh.get('inverted_pieces', 0)} inside-out piece(s)")
    if "duplicates" in fail_on and t.get("dupface"):
        out.append(f"duplicates: {t['dupface']:,} duplicate faces")
    if "open" in fail_on and mesh and not mesh.get("watertight", True):
        out.append("open: the mesh is not watertight")
    if "uv-missing" in fail_on and uv and not uv.get("has_uv"):
        out.append("uv-missing: no UV coordinates")
    ut = uv.get("tests", {}) if uv else {}
    if "uv-overlap" in fail_on and (ut.get("overlap") or ut.get("stack")):
        out.append(f"uv-overlap: {ut.get('overlap', 0):,} overlapping and {ut.get('stack', 0):,} stacked triangles")
    if "uv-bounds" in fail_on and ut.get("oob"):
        out.append(f"uv-bounds: {ut['oob']:,} triangles outside 0 to 1")
    if "uv-flipped" in fail_on and (ut.get("flip") or ut.get("mirror")):
        out.append(f"uv-flipped: {ut.get('flip', 0):,} flipped and {ut.get('mirror', 0):,} mirrored triangles")
    if "npot" in fail_on and any(e["non_power_of_two"] for e in tex.get("entries", [])):
        out.append("npot: a texture is not a power of two")
    tris = res["info"].get("tris", 0)
    if lim.get("triangles") is not None and tris > lim["triangles"]:
        out.append(f"max-triangles: {tris:,} > {lim['triangles']:,}")
    if lim.get("texture_mb") is not None and tex and tex["vram_bytes"] / 1048576.0 > lim["texture_mb"]:
        out.append(f"max-texture-mb: {tex['vram_bytes'] / 1048576.0:.1f} > {lim['texture_mb']:g}")
    if lim.get("texture_px") is not None and tex and tex["largest_side"] > lim["texture_px"]:
        out.append(f"max-texture-px: {tex['largest_side']} > {lim['texture_px']}")
    if lim.get("materials") is not None and res["materials"]["materials"] > lim["materials"]:
        out.append(f"max-materials: {res['materials']['materials']} > {lim['materials']}")
    return out


# ----- text output ------------------------------------------------------------------------------
def _n(v) -> str:
    return f"{int(v):,}"


def _mass_text(g: float) -> str:
    return f"{g / 1000.0:,.3f} kg" if g >= 1000.0 else f"{g:,.2f} g"


def format_text(res: dict, want: set) -> str:
    u = res["units"]["report"]
    info, mats = res["info"], res["materials"]
    L = [f"{os.path.basename(res['file'])}  [{info['format']}, {info['size']}]"]

    def row(label, text):
        L.append(f"  {label:<10} {text}")

    bits = [f"{_n(info['parts'])} part{'s' if info['parts'] != 1 else ''}", f"{_n(info['tris'])} triangles",
            f"{_n(info['verts'])} vertices", f"{mats['materials']} material{'s' if mats['materials'] != 1 else ''}",
            f"{info['texs']} texture{'s' if info['texs'] != 1 else ''}", "UVs: " + ("yes" if info["uvs"] else "no")]
    row("Model", " · ".join(bits))
    if info.get("dims"):
        d = info["dims"]
        row("Size", f"{fmt_num(d[0])} × {fmt_num(d[1])} × {fmt_num(d[2])} {u}  (bounding box)")

    if res.get("cad"):
        row("CAD", res["cad"]["note"])

    tx = res.get("textures")
    if tx is not None:
        if not tx["entries"]:
            row("Textures", "none (colours only)")
        else:
            row("Textures", f"{tx['unique_images']} unique image{'s' if tx['unique_images'] != 1 else ''} · "
                            f"≈ {human_size(tx['vram_bytes'])} in GPU memory (≈ {human_size(tx['vram_compressed_bytes'])} compressed)")
            for e in tx["entries"]:
                flags = (["not a power of two"] if e["non_power_of_two"] else []) + (["very large"] if e["very_large"] else []) \
                    + (["repeat, counted once"] if e["repeat_of_earlier_entry"] else [])
                L.append(f"    {e['role']:<26} {e['width']}×{e['height']}  {e['bits']}-bit {e['channels']}ch  "
                         f"{e['colour_space_inferred']} (inferred)  ≈ {human_size(e['vram_bytes'])}"
                         + (f"  [{', '.join(flags)}]" if flags else ""))

    me = res.get("mesh")
    if me is not None:
        if not me:
            row("Mesh", "no polygon surface to analyse")
        else:
            row("Mesh", ("generated mesh: " if res.get("cad") else "") + ("watertight" if me["watertight"] else "NOT watertight") + f" · {_n(me['pieces'])} piece(s) · "
                f"{_n(me['loose'])} loose vertices · {_n(me['dup_verts'])} vertices share a position")
            found = [(lab, me["tests"][k]) for k, lab, *_r in MESH_TESTS if me["tests"].get(k)]
            L.append(f"    open edges {_n(me['boundary_edges'])} · non-manifold edges {_n(me['nonman_edges'])}")
            if found:
                L.append("    triangles failing: " + " · ".join(f"{lab.lower()} {_n(n)}" for lab, n in found))
            else:
                L.append("    no failing triangles")

    uv = res.get("uv")
    if uv is not None:
        if not uv["has_uv"]:
            row("UV", "no UV coordinates")
        else:
            row("UV", f"{_n(uv['tris'])} triangles · {_n(uv['islands'])} islands"
                      + ("" if uv["island_tests_ran"] else f" · island tests skipped (more than {UV_ISLAND_MAX_TRIS:,} triangles)"))
            found = [(lab, uv["tests"][k]) for k, lab, *_r in UV_TESTS if uv["tests"].get(k)]
            L.append("    triangles failing: " + (" · ".join(f"{lab.lower()} {_n(n)}" for lab, n in found) if found else "none"))
            th = uv["thresholds"]
            L.append(f"    texel density: {_n(uv['density_low'])} below ×{th['dens_low']:g} and {_n(uv['density_high'])} above "
                     f"×{th['dens_high']:g} of the median · {_n(uv['stretched'])} triangles stretched past {th['stretch']:g}")

    ms = res.get("measure")
    if ms is not None:
        if not ms:
            row("Measure", "no polygon surface to measure")
        else:
            b, o = ms["bounding_box_size"], ms["oriented_box_size"]
            row("Measure", f"box {fmt_num(b[0])} × {fmt_num(b[1])} × {fmt_num(b[2])} {u} · oriented "
                           f"{fmt_num(o[0])} × {fmt_num(o[1])} × {fmt_num(o[2])} {u}")
            vol = (f"{fmt_num(ms['volume'])} {u}³ (≈ {fmt_num(ms['volume_litres'])} litres)" if ms["volume"] is not None
                   else "not available (" + no_volume_reason(ms.get("cad_faces"), ms.get("cad_sewn"), ms.get("cad_solids", 0)) + ")" if ms.get("exact")
                   else "not available (no closed part)")
            c = ms["centre_of_mass"]
            if ms.get("mass_g") is not None:
                L.append(f"    mass {_mass_text(ms['mass_g'])} at {ms['density_g_cm3']:g} g/cm³ (a density you gave; the real part may differ)")
            L.append(f"    area {fmt_num(ms['surface_area'])} {u}² · volume {vol}" + (" (exact, from the CAD surfaces)" if ms.get("exact") else ""))
            L.append(f"    centre of mass {fmt_num(c[0])}, {fmt_num(c[1])}, {fmt_num(c[2])} {u}"
                     + ("" if ms["centre_of_mass_basis"] == "volume" else " (of the surface)")
                     + (f" · {ms['open_parts']} open part(s) not in the volume" if ms["open_parts"] else ""))
            pv = sorted((r for r in ms.get("part_volumes", []) if r.get("volume") is not None), key=lambda r: -r["volume"])
            if pv:
                L.append(f"    per part: {len(pv)} closed of {len(ms['part_volumes'])} · largest " + " · ".join(
                    f"#{r['part']} {fmt_num(r['volume'])} {u}³" + (f" ({_mass_text(r['mass_g'])})" if r.get("mass_g") is not None else "")
                    for r in pv[:6]))

    lo = res.get("lod")
    if lo is not None:
        t0 = lo["original_triangles"] or 1
        row("LOD", f"original {_n(lo['original_triangles'])} · " + " · ".join(
            f"{k}% target → {_n(v)} ({100.0 * v / t0:.0f}%)" for k, v in lo["levels"].items()) + " triangles")

    pl = res.get("part_list")
    if pl is not None:
        L.append(f"  Parts      {pl['listed']:,} of {pl['count']:,} listed (sizes in {u})" if pl.get("truncated")
                 else f"  Parts      {pl['count']:,} (sizes in {u})")
        for r in pl["parts"]:
            sz = " x ".join(f"{v:.4g}" for v in r["size"]) if r["size"] else "-"
            L.append(f"    {r['part']:>4}  {r['name'][:40]:<40}  {sz:<28}  {r['faces']:>9,} faces  {r['colour']}"
                     + (f"  maps: {', '.join(r['maps'])}" if r["maps"] else "") + ("" if r["shown"] else "  (hidden)"))

    li = res.get("lint")
    if li is not None:
        if li.get("skipped"):
            row("Lint", "skipped: " + li["skipped"])
        else:
            row("Lint", f"{len(li['findings'])} finding{'s' if len(li['findings']) != 1 else ''}" if li["findings"] else "nothing found")
            L.extend(f"    - [{f['level']}] {f['message']}" for f in li["findings"])

    fails = res.get("failed_checks")
    if fails is not None:
        if fails:
            row("Checks", "FAILED")
            L.extend("    - " + f for f in fails)
        else:
            row("Checks", "passed")
    return "\n".join(L)


def format_summary(results: list, skipped: list) -> str:
    L = ["", "Summary", "-------"]
    w = max([len(os.path.basename(r["file"])) for r in results] + [4])
    L.append(f"{'File':<{w}}  {'Triangles':>12}  Result")
    for r in results:
        name = os.path.basename(r["file"])
        if r["status"] != "ok":
            L.append(f"{name:<{w}}  {'':>12}  ERROR: {r['error'].splitlines()[0][:90]}")
        else:
            f = r.get("failed_checks")
            res = "ok" if not f else "FAILED: " + "; ".join(x.split(":")[0] for x in f)
            L.append(f"{name:<{w}}  {r['info']['tris']:>12,}  {res}")
    n_ok = sum(1 for r in results if r["status"] == "ok" and not r.get("failed_checks"))
    n_fail = sum(1 for r in results if r["status"] == "ok" and r.get("failed_checks"))
    n_err = sum(1 for r in results if r["status"] != "ok")
    L.append(f"{len(results)} file(s): {n_ok} passed, {n_fail} failed checks, {n_err} could not be loaded"
             + (f", {len(skipped)} skipped" if skipped else ""))
    for p, why in skipped:
        L.append(f"  skipped {os.path.basename(p)}: {why}")
    return "\n".join(L)


# ----- CSV and HTML reports ---------------------------------------------------------------------
REPORT_FORMATS = ("text", "json", "csv", "html")
EXT_FORMATS = {".csv": "csv", ".html": "html", ".htm": "html", ".json": "json", ".txt": "text"}


def _get(d, *keys):
    """d[k1][k2]... or None when anything on the way is missing."""
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def csv_columns(want: set, checking: bool) -> list:
    """(column name, function(result) -> value) in output order. The columns depend only on the sections asked
    for, so every row of a run has the same columns."""
    c = [("file", lambda r: os.path.basename(r["file"])), ("path", lambda r: r["file"]),
         ("status", lambda r: r["status"]),
         ("result", lambda r: "ERROR" if r["status"] != "ok" else ("FAILED" if r.get("failed_checks") else "ok")),
         ("failed_checks", lambda r: "; ".join(r.get("failed_checks") or [])),
         ("error", lambda r: (r.get("error") or "").replace("\r", " ").replace("\n", " ")),
         ("seconds", lambda r: r.get("seconds")),
         ("format", lambda r: _get(r, "info", "format")), ("size_bytes", lambda r: r.get("size_bytes")),
         ("parts", lambda r: _get(r, "info", "parts")), ("triangles", lambda r: _get(r, "info", "tris")),
         ("vertices", lambda r: _get(r, "info", "verts")), ("materials", lambda r: _get(r, "materials", "materials")),
         ("textures", lambda r: _get(r, "info", "texs")), ("has_uvs", lambda r: _get(r, "info", "uvs")),
         ("unit", lambda r: _get(r, "units", "report")),
         ("width_x", lambda r: (_get(r, "info", "dims") or [None] * 3)[0]),
         ("height_y", lambda r: (_get(r, "info", "dims") or [None] * 3)[1]),
         ("depth_z", lambda r: (_get(r, "info", "dims") or [None] * 3)[2])]
    if "textures" in want:
        c += [("texture_unique_images", lambda r: _get(r, "textures", "unique_images")),
              ("texture_gpu_bytes", lambda r: _get(r, "textures", "vram_bytes")),
              ("texture_gpu_bytes_compressed", lambda r: _get(r, "textures", "vram_compressed_bytes")),
              ("texture_largest_side_px", lambda r: _get(r, "textures", "largest_side")),
              ("textures_not_power_of_two",
               lambda r: None if _get(r, "textures") is None else sum(1 for e in r["textures"]["entries"] if e["non_power_of_two"]))]
    if "mesh" in want:
        c += [("watertight", lambda r: _get(r, "mesh", "watertight")), ("pieces", lambda r: _get(r, "mesh", "pieces")),
              ("open_edges", lambda r: _get(r, "mesh", "boundary_edges")),
              ("nonmanifold_edges", lambda r: _get(r, "mesh", "nonman_edges")),
              ("loose_vertices", lambda r: _get(r, "mesh", "loose")),
              ("shared_position_vertices", lambda r: _get(r, "mesh", "dup_verts")),
              ("inside_out_pieces", lambda r: _get(r, "mesh", "inverted_pieces"))]
        c += [("mesh_" + k, (lambda k: lambda r: _get(r, "mesh", "tests", k))(k)) for k, *_r in MESH_TESTS]
    if "uv" in want:
        c += [("uv_present", lambda r: _get(r, "uv", "has_uv")), ("uv_triangles", lambda r: _get(r, "uv", "tris")),
              ("uv_islands", lambda r: _get(r, "uv", "islands")),
              ("uv_island_tests_ran", lambda r: _get(r, "uv", "island_tests_ran"))]
        c += [("uv_" + k, (lambda k: lambda r: _get(r, "uv", "tests", k))(k)) for k, *_r in UV_TESTS]
        c += [("uv_density_low", lambda r: _get(r, "uv", "density_low")),
              ("uv_density_high", lambda r: _get(r, "uv", "density_high")),
              ("uv_stretched", lambda r: _get(r, "uv", "stretched"))]
    if "measure" in want:
        def vec(key, i):
            return lambda r: (_get(r, "measure", key) or [None] * 3)[i]
        c += [("box_x", vec("bounding_box_size", 0)), ("box_y", vec("bounding_box_size", 1)),
              ("box_z", vec("bounding_box_size", 2)), ("oriented_box_x", vec("oriented_box_size", 0)),
              ("oriented_box_y", vec("oriented_box_size", 1)), ("oriented_box_z", vec("oriented_box_size", 2)),
              ("surface_area", lambda r: _get(r, "measure", "surface_area")),
              ("volume", lambda r: _get(r, "measure", "volume")),
              ("volume_litres", lambda r: _get(r, "measure", "volume_litres")),
              ("centre_of_mass_x", vec("centre_of_mass", 0)), ("centre_of_mass_y", vec("centre_of_mass", 1)),
              ("centre_of_mass_z", vec("centre_of_mass", 2)),
              ("open_parts", lambda r: _get(r, "measure", "open_parts"))]
    if "lod" in want:
        c += [("lod_original_triangles", lambda r: _get(r, "lod", "original_triangles"))]
        c += [(f"lod_{lvl}pct_triangles", (lambda lvl: lambda r: _get(r, "lod", "levels", str(lvl)))(lvl))
              for lvl, _red in LOD_LEVELS]
    return c


def _csv_cell(v):
    """One cell. Text that a spreadsheet would run as a formula (it starts with = + - @) gets a leading quote."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.6g}"
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def format_csv(results: list, want: set, checking: bool) -> str:
    """One row per file, one column per figure. Failed loads get a row too (status ERROR, the rest blank)."""
    cols = csv_columns(want, checking)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([n for n, _f in cols])
    for r in results:
        w.writerow([_csv_cell(f(r)) for _n, f in cols])
    return buf.getvalue()


_HTML_CSS = """
:root{--bg:#f6f7f9;--card:#fff;--text:#1d2530;--mute:#667385;--line:#dde2e8;--accent:#2f6fd0;--ok:#1d8a4a;--bad:#c23b3b;--warn:#b7791f}
@media (prefers-color-scheme:dark){:root{--bg:#161a20;--card:#1e242c;--text:#e4e9ef;--mute:#8b97a6;--line:#2e3744;--accent:#6aa8e8;--ok:#52c27e;--bad:#ef7676;--warn:#e0b050}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 48px}h1{font-size:22px;margin:0 0 4px}.sub{color:var(--mute);margin:0 0 20px;word-break:break-word}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:18px}.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 16px;min-width:110px}
.card b{display:block;font-size:22px}.card span{color:var(--mute);font-size:12px}
.tools{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px}input,button{font:inherit;color:var(--text);background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px}
button{cursor:pointer}button.on{border-color:var(--accent);color:var(--accent)}input{flex:1;min-width:160px}
.wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:8px}table{border-collapse:collapse;width:100%}
th,td{padding:8px 12px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap;vertical-align:top}td.n,th.n{text-align:right}
th{cursor:pointer;user-select:none;color:var(--mute);font-weight:600;font-size:12px}th:hover{color:var(--accent)}tr:last-child td{border-bottom:0}
td.name{white-space:normal;overflow-wrap:break-word;min-width:200px;max-width:300px}td.issue{white-space:normal;overflow-wrap:break-word;min-width:200px;max-width:300px}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.mute{color:var(--mute)}
h2{font-size:16px;margin:26px 0 8px}details{background:var(--card);border:1px solid var(--line);border-radius:8px;margin-bottom:8px}
summary{cursor:pointer;padding:9px 14px;font-weight:600;word-break:break-all}pre{margin:0;padding:4px 14px 14px;overflow-x:auto;font:12.5px/1.5 ui-monospace,Consolas,Menlo,monospace;white-space:pre-wrap}
.skipped{color:var(--mute);margin:6px 0 0;padding-left:18px}
"""

_HTML_JS = """
(function(){
var t=document.getElementById('t'),b=t.tBodies[0],q=document.getElementById('q'),mode='all';
function show(){var s=q.value.toLowerCase();[].forEach.call(b.rows,function(r){
var ok=(mode==='all'||r.dataset.s===mode)&&(!s||r.textContent.toLowerCase().indexOf(s)>-1);r.style.display=ok?'':'none';});}
[].forEach.call(t.tHead.rows[0].cells,function(th,i){th.addEventListener('click',function(){
var asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
var rows=[].slice.call(b.rows);rows.sort(function(x,y){var a=x.cells[i].dataset.v,c=y.cells[i].dataset.v,
na=parseFloat(a),nc=parseFloat(c),r=(!isNaN(na)&&!isNaN(nc))?na-nc:String(a).localeCompare(String(c));return asc?r:-r;});
rows.forEach(function(r){b.appendChild(r);});});});
[].forEach.call(document.querySelectorAll('button[data-m]'),function(bt){bt.addEventListener('click',function(){
mode=bt.dataset.m;[].forEach.call(document.querySelectorAll('button[data-m]'),function(x){x.classList.toggle('on',x===bt);});show();});});
q.addEventListener('input',show);
})();
"""


def format_html(results: list, skipped: list, want: set, checking: bool, ctx: dict) -> str:
    """A single self-contained page (inline style and script, nothing loaded from anywhere). Everything that comes
    from a file name or an error message is escaped."""
    e = html.escape
    n_ok = sum(1 for r in results if r["status"] == "ok" and not r.get("failed_checks"))
    n_fail = sum(1 for r in results if r["status"] == "ok" and r.get("failed_checks"))
    n_err = sum(1 for r in results if r["status"] != "ok")
    tris = sum(r["info"]["tris"] for r in results if r["status"] == "ok")
    cards = [(len(results), "files"), (n_ok, "passed" if checking else "loaded"), (n_fail, "failed checks"),
             (n_err, "could not load"), (f"{tris:,}", "triangles in total")]
    if skipped:
        cards.append((len(skipped), "skipped"))
    head = "".join(f'<div class="card"><b>{e(str(v))}</b><span>{e(lab)}</span></div>' for v, lab in cards)

    rows, details = [], []
    for i, r in enumerate(results):
        name = os.path.basename(r["file"])
        if r["status"] != "ok":
            status, label, cls = "error", "ERROR", "bad"
            fmt = size = tri = mats = gpu = ""
            issue = (r.get("error") or "").splitlines()[0] if r.get("error") else ""
            issue = issue if len(issue) <= 160 else issue[:157] + "..."          # the details block has the whole message
            block = f"{name}\n  ERROR: {r.get('error', '')}"
            vals = ("", "", "", "", "")
        else:
            f = r.get("failed_checks")
            status = "failed" if f else "ok"
            label, cls = ("FAILED", "bad") if f else (("passed", "ok") if checking else ("loaded", "ok"))
            info = r["info"]
            fmt, size, tri, mats = info["format"], info["size"], f"{info['tris']:,}", str(r["materials"]["materials"])
            gpu = human_size(r["textures"]["vram_bytes"]) if r.get("textures") is not None else "–"
            issue = "; ".join(x.split(":")[0] for x in f) if f else ""
            block = format_text(r, want | ({"checks"} if checking else set()))
            vals = (fmt, r.get("size_bytes") or 0, info["tris"], r["materials"]["materials"],
                    r["textures"]["vram_bytes"] if r.get("textures") is not None else -1)
        cells = [(name, name, "name"), (fmt, fmt, ""), (size, vals[1], "n"), (tri, vals[2], "n"), (mats, vals[3], "n"),
                 (gpu, vals[4], "n"), (label, label, cls), (issue, issue, "mute issue")]
        tds = "".join(f'<td class="{c}" data-v="{e(str(v))}">' + (f'<a href="#f{i}">{e(str(t))}</a>' if k == 0 else e(str(t)))
                      + "</td>" for k, (t, v, c) in enumerate(cells))
        rows.append(f'<tr data-s="{status}">{tds}</tr>')
        details.append(f'<details id="f{i}"{" open" if status != "ok" else ""}><summary>{e(name)} '
                       f'<span class="{cls}">{e(label)}</span></summary><pre>{e(block)}</pre></details>')

    heads = "".join(f'<th class="{c}">{e(t)}</th>' for t, c in
                    (("File", ""), ("Format", ""), ("Size", "n"), ("Triangles", "n"), ("Materials", "n"),
                     ("GPU memory (est.)", "n"), ("Result", ""), ("Issues", "")))
    skip = ""
    if skipped:
        skip = "<h2>Skipped</h2><ul class=\"skipped\">" + "".join(
            f"<li>{e(os.path.basename(p))}: {e(why)}</li>" for p, why in skipped) + "</ul>"
    opts = " · ".join(x for x in (ctx.get("sections"), "units " + ctx.get("units", ""), ctx.get("checks")) if x)
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
            "script-src 'unsafe-inline'\">"
            f"<title>Gleek3Deek audit report</title><style>{_HTML_CSS}</style></head><body><main>"
            f"<h1>Gleek3Deek audit report</h1><p class=\"sub\">{e(ctx.get('scanned', ''))}<br>"
            f"{e(ctx.get('when', ''))} · {e(opts)}</p><div class=\"cards\">{head}</div>"
            "<div class=\"tools\"><input id=\"q\" type=\"search\" placeholder=\"Filter files…\">"
            "<button data-m=\"all\" class=\"on\">All</button><button data-m=\"failed\">Failed</button>"
            "<button data-m=\"error\">Errors</button></div>"
            f"<div class=\"wrap\"><table id=\"t\"><thead><tr>{heads}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
            f"{skip}<h2>Details</h2>{''.join(details)}"
            f"<script>{_HTML_JS}</script></main></body></html>\n")


def render(fmt: str, results: list, skipped: list, want: set, checking: bool, ctx: dict, batch: bool) -> str:
    if fmt == "json":
        return json.dumps({"files": results, "skipped": [{"file": p, "reason": w} for p, w in skipped]}, indent=2)
    if fmt == "csv":
        return format_csv(results, want, checking)
    if fmt == "html":
        return format_html(results, skipped, want | ({"checks"} if checking else set()), checking, ctx)
    texts = [format_text(r, want | ({"checks"} if checking else set())) if r["status"] == "ok"
             else f"{os.path.basename(r['file'])}\n  ERROR: {r['error']}" for r in results]
    return "\n\n".join(texts) + ("\n" + format_summary(results, skipped) if batch else "")


# ----- running ----------------------------------------------------------------------------------
def audit_file(path: str, want: set, units: tuple, density=None) -> dict:
    """Load one file and audit it. Never raises: problems come back as status 'error'."""
    t0 = time.time()
    try:
        size_bytes = os.path.getsize(path)
    except OSError:
        size_bytes = None
    try:
        actors = load_scene(path)
        res = audit_model(actors, path, want, units, density)
        res["status"] = "ok"
    except LoadError as e:
        res = {"file": path, "status": "error", "error": str(e)}
    except MemoryError:
        res = {"file": path, "status": "error", "error": "Out of memory while loading this asset."}
    except Exception as e:
        res = {"file": path, "status": "error", "error": f"{type(e).__name__}: {e}"}
    res["seconds"] = round(time.time() - t0, 2)
    res["size_bytes"] = size_bytes
    return res


def audit_isolated(path: str, argv_opts: list, timeout: int) -> dict:
    """Audit in a child process, so a file that crashes the loader or runs forever cannot stop the batch."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--worker", path] + argv_opts
    else:
        cmd = [sys.executable, os.path.abspath(__file__), "--worker", path] + argv_opts
    t0 = time.time()
    try:
        # the child writes UTF-8 whatever the console's code page is; an odd byte in a loader's message must not stop the batch
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"file": path, "status": "error", "error": f"Timed out after {timeout} s", "seconds": float(timeout)}
    except OSError as e:
        return {"file": path, "status": "error", "error": f"The loader could not be started: {e}", "seconds": 0.0}
    for line in reversed(p.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    why = (p.stderr or "").strip().splitlines()
    return {"file": path, "status": "error", "seconds": round(time.time() - t0, 2),
            "error": f"The loader stopped unexpectedly (exit code {p.returncode})" + (": " + why[-1][:200] if why else "")}


def parse_units(text: str):
    """(model unit, shown unit), or None for "auto": millimetres for CAD files, metres for the rest."""
    if text in ("", "auto"):
        return None
    keys = [k for k, _l, _f in UNITS]
    src, _, disp = text.partition(":")
    disp = disp or src
    if src not in keys or disp not in keys:
        raise ValueError(f"units must be one of {', '.join(keys)} (for example m or mm:cm), not '{text}'")
    return src, disp


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gleek3deek", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Audit 3D assets from the command line (read-only). Give a file or a folder.",
        epilog="Sections (default: --info only):\n"
               "  --info --textures --mesh --uv --measure --lod, or --all (everything except --lod)\n\n"
               "--fail-on takes a comma-separated list of: " + ", ".join(FAIL_ON) + "\n\n"
               "Reports: --format csv (rows for a spreadsheet) or --report audit.html (a page you can open or share).\n"
               "Exit codes: 0 passed, 1 a check failed, 2 bad usage, 3 a file could not be loaded.\n"
               "This mode never changes, moves, copies or deletes assets.")
    p.add_argument("path", help="a model file, or a folder of models")
    p.add_argument("-r", "--recursive", action="store_true", help="include sub-folders (symbolic links are never followed)")
    for s, h in (("info", "counts and size (always shown)"), ("textures", "texture sizes and estimated GPU memory"),
                 ("mesh", "mesh integrity: holes, bad edges, flipped faces, pieces"),
                 ("uv", "UV tests, texel density and stretch"), ("measure", "size, area, volume, centre of mass"),
                 ("lod", "triangle counts after simplifying to 50%%, 25%% and 10%% (slow)"),
                 ("parts", "a list of every part: number, name, size, faces, colour, maps (not part of --all)"),
                 ("lint", "delivery checks for glTF/GLB: half-resolution colour JPEGs, UV islands without padding, unused "
                          "emission, odd node scales, collapsed UVs (not part of --all)")):
        p.add_argument("--" + s, action="store_true", help=h)
    p.add_argument("--all", action="store_true", help="info, textures, mesh, uv and measure")
    p.add_argument("--units", default="auto", metavar="SRC[:SHOWN]",
                   help="what one model unit means, and the unit to report in, e.g. m, mm or mm:cm (default auto: mm for CAD files, m for the rest). "
                        "Choices: " + ", ".join(k for k, _l, _f in UNITS))
    p.add_argument("--density", default="", metavar="G/CM3|MATERIAL",
                   help="a density in g/cm3, or a material (" + ", ".join(n for n, _d in DENSITIES) + "), to add the mass of a closed solid "
                        "to the measurements. Only as good as the density you give: the real part depends on the alloy, the print settings or the infill.")
    p.add_argument("--json", action="store_true", help="print JSON instead of text (same as --format json)")
    p.add_argument("--format", choices=REPORT_FORMATS, metavar="FORMAT",
                   help="text, json, csv or html. csv is one row per file; html is a single-file report for --report "
                        "(the console shows text). The report file's format otherwise follows its extension "
                        "(.csv, .html, .json, .txt), else the console format")
    p.add_argument("--report", metavar="FILE", help="also write the output to this new file (never overwrites unless --force)")
    p.add_argument("--force", action="store_true", help="allow --report to replace an existing file")
    p.add_argument("--fail-on", default="", metavar="LIST", help="checks that make the exit code 1 (see the list below)")
    p.add_argument("--max-triangles", type=int, metavar="N", help="fail a file with more triangles than this")
    p.add_argument("--max-texture-mb", type=float, metavar="MB", help="fail a file whose textures need more estimated GPU memory")
    p.add_argument("--max-texture-px", type=int, metavar="PX", help="fail a file with a texture larger than this on either side")
    p.add_argument("--max-materials", type=int, metavar="N", help="fail a file with more distinct materials than this")
    p.add_argument("--max-files", type=int, default=2000, metavar="N", help="stop after this many files in a folder (default 2000)")
    p.add_argument("--max-size-mb", type=float, default=1024.0, metavar="MB", help="skip files larger than this (default 1024)")
    p.add_argument("--timeout", type=int, default=300, metavar="SEC", help="per-file time limit in folder mode (default 300)")
    p.add_argument("--no-isolate", action="store_true", help="folder mode: load files in this process (faster, but a crash stops the run)")
    p.add_argument("--verbose", action="store_true", help="print more detail (versions, timings, the graphics log) to the error stream; the result on stdout is unchanged")
    p.add_argument("-q", "--quiet", action="store_true", help="print nothing except errors (use with --report or the exit code)")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    return p


def _safe_report_target(report: str, scanned_root: str, force: bool):
    """Return an error message when writing the report would be unsafe, else None."""
    target = os.path.abspath(report)
    if os.path.islink(report):
        return "the report path is a symbolic link"
    if os.path.isdir(target):
        return "the report path is a folder"
    if not os.path.isdir(os.path.dirname(target)):
        return "the report's folder does not exist"
    if os.path.exists(target) and not force:
        return "that file already exists (use --force to replace it)"
    root = os.path.realpath(scanned_root)
    root_dir = root if os.path.isdir(root) else os.path.dirname(root)
    real_target = os.path.join(os.path.realpath(os.path.dirname(target)), os.path.basename(target))
    try:
        inside = os.path.commonpath([root_dir, real_target]) == root_dir
    except ValueError:                                # different drives
        inside = False
    if inside and os.path.isdir(root):
        return "the report would be written inside the folder being scanned"
    if real_target == root:
        return "the report path is the model file itself"
    return None


def _setup_streams():
    """UTF-8 output (the text uses × and ≈), and a console for a windowed Windows exe started from a terminal."""
    if sys.stdout is None and os.name == "nt":
        try:
            import ctypes
            if ctypes.windll.kernel32.AttachConsole(-1):
                sys.stdout = open("CONOUT$", "w", encoding="utf-8")
                sys.stderr = open("CONOUT$", "w", encoding="utf-8")
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def run(argv: list) -> int:
    _setup_streams()
    import cli_info
    if cli_info.handle_info_flags(argv):
        return 0
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code in (0, None) else 2
    want = {s for s in AUDIT_SECTIONS if getattr(args, s, False)}
    if args.all:
        want |= {"info", "textures", "mesh", "uv", "measure"}
    want.add("info")
    try:
        density = density_from_text(args.density)
        units = parse_units(args.units)
    except ValueError as e:
        print("error: " + str(e), file=sys.stderr)
        return 2
    fail_on = {x.strip() for x in args.fail_on.split(",") if x.strip()}
    if fail_on - set(FAIL_ON):
        print("error: unknown --fail-on value(s): " + ", ".join(sorted(fail_on - set(FAIL_ON))) +
              "\n       choose from: " + ", ".join(FAIL_ON), file=sys.stderr)
        return 2
    # checks need their data: switch the sections on automatically
    if fail_on & {"holes", "nonmanifold", "degenerate", "flipped", "duplicates", "open"}:
        want.add("mesh")
    if fail_on & {"uv-missing", "uv-overlap", "uv-bounds", "uv-flipped"}:
        want.add("uv")
    if fail_on & {"npot"} or args.max_texture_mb is not None or args.max_texture_px is not None:
        want.add("textures")
    lim = {"triangles": args.max_triangles, "texture_mb": args.max_texture_mb,
           "texture_px": args.max_texture_px, "materials": args.max_materials}
    checking = bool(fail_on) or any(v is not None for v in lim.values())

    # output formats: --format / --json choose the console format (html is for files, so the console shows text);
    # the report file follows an explicit choice, else its extension, else the console format
    if args.json and args.format not in (None, "json"):
        print("error: --json cannot be combined with --format " + args.format, file=sys.stderr)
        return 2
    explicit = args.format or ("json" if args.json else None)
    if explicit == "html" and not args.report:
        print("error: --format html makes a web page: add --report FILE (for example --report audit.html)", file=sys.stderr)
        return 2
    console_fmt = "text" if explicit in (None, "html") else explicit
    report_fmt = explicit or (EXT_FORMATS.get(os.path.splitext(args.report)[1].lower()) if args.report else None) or console_fmt

    if args.worker:                                   # child process: one file, one JSON line
        res = audit_file(args.path, want, units, density)
        sys.stdout.write(json.dumps(res) + "\n")
        return 0

    if not os.path.exists(args.path):
        print(f"error: '{args.path}' does not exist", file=sys.stderr)
        return 2
    if args.report:
        why = _safe_report_target(args.report, args.path, args.force)
        if why:
            print("error: cannot write the report: " + why, file=sys.stderr)
            return 2

    files, skipped = find_files(args.path, args.recursive, args.max_files)
    if os.path.isfile(args.path):
        pass
    elif not files:
        print("error: no supported 3D files found" + ("" if args.recursive else " (add --recursive to include sub-folders)"),
              file=sys.stderr)
        return 2
    batch = os.path.isdir(args.path)
    import cli_info
    vb = cli_info.Verbose(args.verbose and not args.worker)
    vb.header(f"{len(files)} file(s) from {os.path.abspath(args.path)}", "sections: " + ", ".join(sorted(want)),
              "folder mode: " + ("each file in its own process" if (batch and not args.no_isolate) else "in this process"))
    results = []
    # options handed to child processes: only the ones that change the audit itself
    child = ["--units", args.units] + (["--density", args.density] if args.density else []) + [f"--{s}" for s in sorted(want) if s != "info"]
    for i, f in enumerate(files):
        try:
            too_big = os.path.getsize(f) > args.max_size_mb * 1048576.0
        except OSError:
            too_big = False
        if too_big:
            res = {"file": f, "status": "error", "error": f"Skipped: larger than --max-size-mb ({args.max_size_mb:g})", "seconds": 0.0}
        elif batch and not args.no_isolate:
            res = audit_isolated(f, child, args.timeout)
        else:
            res = audit_file(f, want, units, density)
        if res["status"] == "ok" and checking:
            res["failed_checks"] = run_checks(res, fail_on, lim)
        results.append(res)
        vb.say(f"{os.path.basename(f)}: {res['status']} in {float(res.get('seconds') or 0):.1f}s"
               + (f" ({res['error']})" if res["status"] != "ok" else ""))
        if console_fmt == "text" and not args.quiet:         # text appears file by file; the others at the end
            block = format_text(res, want | ({"checks"} if checking else set())) if res["status"] == "ok" \
                else f"{os.path.basename(f)}\n  ERROR: {res['error']}"
            print(block + ("\n" if batch else ""), flush=True)

    limits = [f"{k} {v:g}" for k, v in (("max triangles", args.max_triangles), ("max texture MB", args.max_texture_mb),
                                         ("max texture px", args.max_texture_px), ("max materials", args.max_materials))
              if v is not None]
    ctx = {"scanned": os.path.abspath(args.path), "when": time.strftime("%Y-%m-%d %H:%M"),
           "sections": "sections: " + ", ".join(s for s in AUDIT_SECTIONS if s in want), "units": args.units,
           "checks": ("checks: " + ", ".join(sorted(fail_on) + limits)) if checking else ""}
    if not args.quiet:
        if console_fmt == "text":
            if batch:
                print(format_summary(results, skipped))
        else:
            print(render(console_fmt, results, skipped, want, checking, ctx, batch).rstrip("\n"))
    if args.report:
        out = render(report_fmt, results, skipped, want, checking, ctx, batch)
        try:
            # a BOM lets Excel on Windows read a UTF-8 CSV correctly
            with open(args.report, "w" if args.force else "x", encoding="utf-8-sig" if report_fmt == "csv" else "utf-8") as fh:
                fh.write(out.rstrip("\n") + "\n")
        except OSError as e:
            print(f"error: could not write the report: {e}", file=sys.stderr)
            return 2

    vb.finish()
    if any(r.get("failed_checks") for r in results):
        return 1
    if any(r["status"] != "ok" for r in results):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
