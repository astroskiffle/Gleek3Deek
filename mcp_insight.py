"""What an AI assistant needs to judge pictures and audits without squinting: compare two renders, lay several views out in
one picture, and boil an audit down to a short ranked list of problems. No windows and no Qt or VTK; Pillow and numpy only,
and only when a function is called. The MCP server (mcp_server.py) is the only caller.
"""
from __future__ import annotations

import os
from pathlib import Path

from cad_materials import no_volume_reason
from mcp_core import ToolError

MAX_PIXELS = 40_000_000
FITS = ("error", "resize")


# ----- comparing two pictures

def _load(path: str):
    """(rgb uint8 array, alpha uint8 array) of a picture's first frame, flattened over mid grey so see-through pixels compare fairly."""
    import numpy as np
    from PIL import Image
    try:
        with Image.open(path) as im:
            im.seek(0)
            if im.width * im.height > MAX_PIXELS:
                raise ToolError(f"{os.path.basename(path)} is larger than {MAX_PIXELS // 1_000_000} megapixels")
            rgba = im.convert("RGBA")
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(f"{os.path.basename(path)} could not be read as a picture: {type(e).__name__}") from None
    flat = Image.alpha_composite(Image.new("RGBA", rgba.size, (128, 128, 128, 255)), rgba).convert("RGB")
    return np.asarray(flat, dtype=np.uint8), np.asarray(rgba.getchannel("A"), dtype=np.uint8)


def _cell_name(col: int, row: int) -> str:
    return f"{'ABCD'[col]}{row + 1}"


NOTICE = 12.0                   # a blurred difference above this (of 255) is one a person would notice


def _box_blur(a, r: int):
    """Mean over a (2r+1) x (2r+1) square around each pixel (edges repeat), by summed-area tables."""
    import numpy as np
    k = 2 * r + 1
    p = np.pad(a, r, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s / (k * k)


def compare_pictures(path_a: str, path_b: str, threshold: int = 8, fit: str = "error"):
    """How different two pictures are, and where. `a` is the reference ("before"), `b` the new one ("after"). A pixel counts as
    changed when any colour channel (or see-through amount) differs by more than `threshold` of 255; `noticeable_pct` and
    `noticeable_verdict` judge the difference after a slight blur, which ignores noise and aliasing. Returns (numbers, picture):
    the picture is the second one dimmed, with changed pixels in red, for the caller to save. Pictures of different sizes are
    refused unless fit="resize", which scales the second to the first."""
    import numpy as np
    from PIL import Image
    if fit not in FITS:
        raise ToolError("fit must be one of: " + ", ".join(FITS))
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold <= 255:
        raise ToolError("threshold must be a whole number from 0 to 255")
    ra, aa = _load(path_a)
    rb, ab = _load(path_b)
    resized = False
    if ra.shape != rb.shape:
        if fit != "resize":
            raise ToolError(f"the pictures differ in size ({ra.shape[1]}x{ra.shape[0]} and {rb.shape[1]}x{rb.shape[0]}); "
                            "render them at the same size, or pass fit='resize' to scale the second to the first")
        size = (ra.shape[1], ra.shape[0])
        rb = np.asarray(Image.fromarray(rb).resize(size, Image.LANCZOS), dtype=np.uint8)
        ab = np.asarray(Image.fromarray(ab).resize(size, Image.LANCZOS), dtype=np.uint8)
        resized = True
    h, w = ra.shape[:2]
    drgb = np.abs(ra.astype(np.int16) - rb.astype(np.int16))
    dalpha = np.abs(aa.astype(np.int16) - ab.astype(np.int16))
    d = np.maximum(drgb.max(axis=2), dalpha)
    changed = d > threshold
    n_changed = int(changed.sum())
    total = h * w
    out = {"width": w, "height": h, "threshold": threshold, "resized_second_to_first": resized,
           "max_difference": int(d.max()),
           "mean_difference_pct": round(float(drgb.mean()) / 255.0 * 100.0, 4),
           "rmse": round(float(np.sqrt((drgb.astype(np.float64) ** 2).mean())), 3),
           "changed_pixels": n_changed, "changed_pct": round(n_changed / total * 100.0, 4)}
    if n_changed:
        ys, xs = np.where(changed)
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        out["changed_box"] = {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0,
                              "of_picture_pct": round((x1 - x0) * (y1 - y0) / total * 100.0, 2)}
        cells = []
        for r in range(4):
            for c in range(4):
                blk = changed[r * h // 4:(r + 1) * h // 4, c * w // 4:(c + 1) * w // 4]
                if blk.size:
                    cells.append((float(blk.mean()) * 100.0, _cell_name(c, r)))
        cells.sort(reverse=True)
        out["most_changed_areas"] = [f"{name} ({pct:.1f}% of that area)" for pct, name in cells[:3] if pct >= 0.1]
        out["areas_note"] = "the picture is split into a 4x4 grid: A to D left to right, 1 to 4 top to bottom"
    # What a person would notice: the difference after a small blur (5x5 texels), so render noise, single-pixel aliasing and the
    # faint grain of a texture do not count, while a changed shape, colour or highlight still does.
    soft = _box_blur(drgb.max(axis=2).astype(np.float32), 2)
    seen = soft > NOTICE
    out["noticeable_pct"] = round(float(seen.mean()) * 100.0, 4)
    np_ = out["noticeable_pct"]
    out["noticeable_verdict"] = ("no visible difference" if np_ < 0.05 else "barely visible differences" if np_ < 0.5
                                 else "visible differences" if np_ < 3.0 else "large visible differences")
    pct = out["changed_pct"]
    if out["max_difference"] == 0:
        out["verdict"] = "identical"
    elif n_changed == 0 or pct < 0.05:
        out["verdict"] = "visually identical (tiny differences only)"
    elif pct < 1.0:
        out["verdict"] = "small differences"
    elif pct < 10.0:
        out["verdict"] = "clear differences"
    else:
        out["verdict"] = "very different"
    grey = (rb.astype(np.float32) @ np.array([0.299, 0.587, 0.114], dtype=np.float32)) * 0.45 + 90.0
    img = np.repeat(grey[:, :, None], 3, axis=2)
    strength = np.clip(d.astype(np.float32) / 64.0, 0.45, 1.0)[:, :, None]
    red = np.array([255.0, 30.0, 30.0], dtype=np.float32)
    img = np.where(changed[:, :, None], img * (1.0 - strength) + red * strength, img)
    out["picture"] = "the second picture dimmed, with changed pixels in red"
    return out, Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


# ----- several views in one picture

def contact_grid(tiles: list, out_png: str, cols: int = 3, pad: int = 10) -> dict:
    """Lay [(label, picture path), ...] out in a grid with each label above its tile. Every tile is scaled to fit the size of the
    biggest one, on a white background. Writes `out_png` and returns its size."""
    from PIL import Image, ImageDraw, ImageFont
    if not tiles:
        raise ToolError("nothing to lay out")
    cols = max(1, min(int(cols), len(tiles)))
    rows = -(-len(tiles) // cols)
    ims = []
    for label, p in tiles:
        with Image.open(p) as im:
            ims.append((label, im.convert("RGBA")))
    tw = max(i.width for _l, i in ims)
    th = max(i.height for _l, i in ims)
    try:
        font = ImageFont.load_default(size=max(14, tw // 28))
    except TypeError:
        font = ImageFont.load_default()
    label_h = max(20, tw // 22)
    sheet = Image.new("RGBA", (cols * tw + (cols + 1) * pad, rows * (th + label_h) + (rows + 1) * pad), (255, 255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    for n, (label, im) in enumerate(ims):
        r, c = divmod(n, cols)
        x = pad + c * (tw + pad)
        y = pad + r * (th + label_h + pad)
        draw.text((x + 2, y), label, fill=(40, 40, 40, 255), font=font)
        s = min(tw / im.width, th / im.height)
        if s != 1.0:
            im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
        sheet.alpha_composite(im, (x + (tw - im.width) // 2, y + label_h + (th - im.height) // 2))
    sheet.convert("RGB").save(out_png, "PNG")
    return {"width": sheet.width, "height": sheet.height, "columns": cols, "rows": rows}


# ----- an audit boiled down to what to fix

SEVERITY = {"high": 0, "medium": 1, "low": 2}

_MESH = {   # key in the audit's mesh "tests", severity, what it is, why it matters, what to do
    "nonman": ("high", "Non-manifold edges", "three or more triangles share an edge, which breaks booleans, bakes and 3D printing",
               "remove internal faces and fins, or split the geometry at the junction"),
    "winding": ("high", "Inconsistent winding", "triangles face the opposite way to their neighbours, so they shade black or vanish from one side",
                "recalculate or flip the normals"),
    "inverted": ("high", "Inside-out pieces", "a whole closed piece faces inwards", "flip that piece's normals"),
    "dupface": ("high", "Duplicate faces", "triangles lie exactly on top of each other (flicker and double cost)", "delete the duplicates"),
    "degen": ("medium", "Zero-area triangles", "triangles squashed to a line or point render nothing and upset normals and bakes",
              "dissolve or merge those vertices"),
    "boundary": ("medium", "Open (boundary) edges", "triangles with an edge only one triangle uses: holes or gaps. Expected for single-sided "
                 "surfaces such as cloth or a shell, a problem for solids", "close the holes if the part should be solid"),
}
_UV = {
    "oob": ("medium", "Out-of-bounds UVs", "they sample outside the 0 to 1 square (a repeated or empty texture)",
            "move the islands inside the square unless the texture is meant to tile"),
    "zero": ("medium", "Zero-area UVs", "triangles with no texture of their own", "unwrap those faces again"),
    "flip": ("medium", "Flipped UVs", "stray triangles whose texture reads mirrored", "flip those UV faces"),
    "overlap": ("medium", "Overlapping islands", "islands share texture pixels by accident, which ruins baked maps",
                "separate them (unless the overlap is deliberate for a tiling or mirrored layout)"),
    "stack": ("low", "Stacked islands", "islands sit on top of each other; fine for repeated parts, wrong for unique detail",
              "offset them if each needs its own texture"),
    "mirror": ("low", "Mirrored islands", "whole islands are laid out the opposite way round, so text on them reads backwards",
               "un-mirror islands that carry text or direction"),
}


def _up(text: str) -> str:
    return text[:1].upper() + text[1:]


def _cad_mesh_finding(key, sev, what):
    """Severity, label, reason and advice for a mesh test on a mesh generated from CAD surfaces. Never above "low": a gap or a flipped
    triangle here usually means two surfaces of the file do not meet exactly (common with IGES) or were cut into triangles a little
    differently, which says little about the part. Zero-area triangles and duplicate faces stay as hints at "low" too."""
    why = ("this mesh was generated from the CAD surfaces, so this describes how they were cut into triangles; it is often a hairline "
           "gap between surfaces that do not meet exactly (common with IGES), not a fault in the part")
    fix = ("if you need a watertight solid, sew or heal the shells in the CAD program, or export STEP solids; for viewing or rendering "
           "it can be ignored")
    return "low", "Generated mesh: " + what[0].lower() + what[1:], why, fix


def _finding(sev, what, count, of, why, fix, unit):
    f = {"severity": sev, "what": what, "count": int(count), "why": why, "fix": fix}
    if of:
        f["of"] = int(of)
        f["share_pct"] = round(count / of * 100.0, 2)
        f["detail"] = f"{int(count):,} of {int(of):,} {unit}"
    else:
        f["detail"] = f"{int(count):,} {unit}"
    return f


_LINT = {"jpeg_chroma": "Colour JPEG at half colour resolution", "uv_padding": "UV islands without padding",
         "emissive_unused": "Parts that never glow use an emissive map", "node_scale": "Positions stored at an odd scale",
         "uv_degenerate": "Triangles with collapsed UVs"}


def issues_digest(audit_file: dict, limit: int = 12) -> dict:
    """A ranked list of what is wrong with a model, from one file's entry in the audit (the sections textures, mesh, uv and
    measure are used when present). The ranking is a rule of thumb, not a verdict: high means it breaks shading, baking or
    printing, medium means check it, low usually means nothing is wrong. The audit counts triangles for the whole model, so
    findings name no single part; use gleek_inspect with parts, or the parts map, to find where."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ToolError("limit must be a whole number from 1 to 50")
    info = audit_file.get("info") or {}
    cad = audit_file.get("cad")
    mesh, uv, tex = audit_file.get("mesh") or {}, audit_file.get("uv") or {}, audit_file.get("textures") or {}
    found, checked = [], []
    tris = mesh.get("tris") or info.get("tris") or 0
    if mesh:
        checked.append("mesh (generated from the CAD surfaces)" if cad else "mesh")
        for key, (sev, what, why, fix) in _MESH.items():
            n = (mesh.get("tests") or {}).get(key, 0)
            if n:
                if cad:     # the mesh is a by-product of cutting exact surfaces into triangles: a hint about the file, never a high-ranked fault
                    sev, what, why, fix = _cad_mesh_finding(key, sev, what)
                found.append(_finding(sev, what, n, tris, why, fix, "triangles"))
        if mesh.get("inverted_pieces") and not (mesh.get("tests") or {}).get("inverted"):
            sev, what, why, fix = ("high", "Inside-out pieces", _MESH["inverted"][2], _MESH["inverted"][3])
            if cad:
                sev, what, why, fix = _cad_mesh_finding("inverted", sev, what)
            found.append(_finding(sev, what, mesh["inverted_pieces"], 0, why, fix, "pieces"))
    if uv:
        checked.append("uv")
        utris = uv.get("tris") or 0
        if not uv.get("has_uv") and (tex.get("entries") or info.get("texs")):
            found.append(_finding("high", "Textures but no UVs", info.get("texs") or len(tex.get("entries") or []), 0,
                                  "the model has textures but nothing to map them onto", "unwrap the model", "textures"))
        for key, (sev, what, why, fix) in _UV.items():
            n = (uv.get("tests") or {}).get(key, 0)
            if n:
                found.append(_finding(sev, what, n, utris, why, fix, "triangles"))
        for key, what in (("density_low", "Texel density far below the median"), ("density_high", "Texel density far above the median"),
                          ("stretched", "Stretched UVs")):
            n = uv.get(key, 0)
            if n:
                found.append(_finding("low", what, n, utris, "uneven texture sharpness across the model" if key != "stretched"
                                      else "the texture is smeared on these triangles",
                                      "rescale those islands to match" if key != "stretched" else "relax the UVs", "triangles"))
        if uv.get("island_tests_ran") is False:
            checked.append("uv island tests were skipped (too large)")
    if tex:
        checked.append("textures")
        ents = tex.get("entries") or []
        big = [e for e in ents if e.get("very_large") and not e.get("repeat_of_earlier_entry")]
        npot = [e for e in ents if e.get("non_power_of_two") and not e.get("repeat_of_earlier_entry")]
        rep = [e for e in ents if e.get("repeat_of_earlier_entry")]
        if big:
            found.append(_finding("high", "Very large textures", len(big), len(ents), "they use a lot of graphics memory (largest side "
                                  f"{tex.get('largest_side')} px)", "downscale or compress them", "texture entries"))
        if npot:
            found.append(_finding("medium", "Textures that are not a power of two", len(npot), len(ents),
                                  "some engines and compression formats need 2^n sizes", "resize to the next power of two", "texture entries"))
        if rep:
            found.append(_finding("low", "Repeated textures", len(rep), len(ents), "the same image is stored more than once",
                                  "share one image between the materials", "texture entries"))
    meas = audit_file.get("measure") or {}
    if meas:
        checked.append("measure")
        if cad and meas.get("exact") and "volume" in meas and meas["volume"] is None:
            found.append(_finding("low", "CAD file has no volume", meas.get("open_parts") or 1, info.get("parts") or 1,
                                  _up(no_volume_reason(meas.get("cad_faces"), meas.get("cad_sewn"), meas.get("cad_solids", 0)))
                                  + ", so there is no volume or centre of mass of a solid (the area is exact)",
                                  "sew the surfaces into a solid in the CAD program, or export STEP solids, if you need a volume", "parts"))
        if meas.get("open_parts") and not meas.get("exact"):
            found.append(_finding("low", "Open parts have no volume", meas["open_parts"], (meas.get("open_parts") or 0) + (meas.get("closed_parts") or 0),
                                  "volume and centre of mass are only exact for closed parts", "close the holes if you need a volume", "parts"))
    lint = audit_file.get("lint") or {}
    if lint and not lint.get("skipped"):
        checked.append("delivery checks")
        for f in lint.get("findings") or []:
            # one finding per problem (not a triangle count): a warning shows on screen, information is tidying up
            row = {"severity": "medium" if f.get("level") == "warn" else "low", "what": _LINT.get(f.get("check"), f.get("check")),
                   "count": 1, "why": f.get("message", ""), "fix": "see why"}
            found.append(row)
    found.sort(key=lambda f: (SEVERITY[f["severity"]], -(f.get("share_pct") or 0.0), -f["count"]))
    counts = {s: sum(1 for f in found if f["severity"] == s) for s in SEVERITY}
    out = {"checked": checked or ["nothing: ask for the textures, mesh, uv or measure sections"],
           "counts": counts, "triangles": tris,
           "verdict": ("no problems found in " + ", ".join(checked)) if checked and not found else
                      (f"{counts['high']} high, {counts['medium']} medium, {counts['low']} low" if found else "nothing to judge"),
           "issues": found[:limit]}
    if cad:
        out["cad"] = cad.get("note")
    if len(found) > limit:
        n = len(found) - limit
        out["more"] = f"{n} lower-ranked finding{'' if n == 1 else 's'} left out; raise limit"
    return out
