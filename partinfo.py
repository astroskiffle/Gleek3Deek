"""Properties of the selected part(s) for the Parts tab: what the file says about them (name, place in the file's hierarchy,
size, counts, material, maps), as (label, value) rows. Sizes are in the file's own units."""
from __future__ import annotations

import numpy as np

from analysis_audit import material_summary
from analysis_model import OTHER_TEXTURE_SLOTS, _fmt_len
from formats import _cells, _mapper_data


def _data(a):
    try:
        return _mapper_data(a.GetMapper())
    except Exception:
        return None


def _verts(a) -> int:
    n = getattr(a, "_verts", None)
    if n:
        return int(n)
    ds = _data(a)
    return int(ds.GetNumberOfPoints()) if ds is not None else 0


def _bounds(actors):
    bb = []
    for a in actors:
        try:
            b = a.GetBounds()
        except Exception:
            continue
        if b is not None and b[0] <= b[1]:
            bb.append(b)
    if not bb:
        return None
    arr = np.array(bb, float).reshape(-1, 3, 2)
    return arr[:, :, 0].min(0), arr[:, :, 1].max(0)


def _size_rows(actors, up: str) -> list:
    bd = _bounds(actors)
    if bd is None:
        return []
    lo, hi = bd
    names = ("Width (X)", "Height (Y)", "Depth (Z)") if up != "Z" else ("Width (X)", "Depth (Y)", "Height (Z)")
    c = (lo + hi) / 2.0
    return [(names[i], _fmt_len(hi[i] - lo[i])) for i in range(3)] + \
           [("Centre", "  ".join(f"{v:.3g}" for v in c))]


def _colour(a) -> str:
    try:
        r, g, b = (int(round(float(x) * 255)) for x in a.GetProperty().GetColor())
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return "—"


def _maps(a) -> list:
    out = []
    try:
        if a.GetTexture() is not None:
            out.append("colour")
        for slot, label in OTHER_TEXTURE_SLOTS:
            if a.GetProperty().GetTexture(slot) is not None:
                out.append({"materialTex": "occlusion/roughness/metal", "normalTex": "normal",
                            "emissiveTex": "emissive"}.get(slot, label))
    except Exception:
        pass
    return out


def _flags(a) -> list:
    ds = _data(a)
    out = []
    if ds is not None:
        pd = ds.GetPointData()
        if pd.GetTCoords() is not None:
            out.append("UV coordinates")
        if pd.GetNormals() is not None:
            out.append("normals")
        sc = pd.GetScalars()
        if sc is not None and sc.GetNumberOfComponents() in (3, 4) and sc.GetName() in ("Colors", None, ""):
            out.append("vertex colours")
    return out


def part_facts(actors: list, rows: list, up: str = "Y") -> list:
    """(label, value) rows for the parts numbered `rows`. One part: its own details; several: the totals."""
    sel = [actors[r] for r in rows if 0 <= r < len(actors)]
    if not sel:
        return []
    if len(sel) == 1:
        a = sel[0]
        i = rows[0]
        name = getattr(a, "_name", "") or ""
        path = getattr(a, "_path", None)
        facts = [("Part", f"{i + 1} of {len(actors)}"), ("Name", name or (path[-1] if path else f"Part {i + 1}"))]
        if path:
            facts.append(("Place in file", "  ▸  ".join(path)))
        facts += [("Faces", f"{_cells(a):,}"), ("Vertices", f"{_verts(a):,}")]
        facts += _size_rows([a], up)
        prop = a.GetProperty()
        facts.append(("Colour", _colour(a)))
        op = float(prop.GetOpacity())
        if op < 0.999:
            facts.append(("Opacity", f"{op:.2f}"))
        maps = _maps(a)
        facts.append(("Maps", ", ".join(maps) if maps else "none (plain colour)"))
        flags = _flags(a)
        if flags:
            facts.append(("Has", ", ".join(flags)))
        facts.append(("Shown", "yes" if a.GetVisibility() else "hidden"))
        return facts
    ms = material_summary(sel)
    facts = [("Parts selected", f"{len(sel):,} of {len(actors):,}"),
             ("Faces", f"{sum(_cells(a) for a in sel):,}"), ("Vertices", f"{sum(_verts(a) for a in sel):,}")]
    facts += _size_rows(sel, up)
    facts.append(("Materials", f"{ms['materials']:,}"))
    hidden = len(sel) - ms["visible"]
    if hidden:
        facts.append(("Hidden", f"{hidden:,}"))
    return facts


def facts_html(facts: list) -> str:
    from html import escape
    return "<table cellspacing='0' cellpadding='1'>" + "".join(
        f"<tr><td style='padding-right:10px;color:#9aa0aa'>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in facts) + "</table>"
