"""A small, dependency-free reader for VRML 2.0 (VRML97) files.

VTK's own importer is fragile (it can crash, it ignores many nodes and it behaves differently from one VTK build to the
next), so Gleek3Deek reads the file itself. Only geometry is read: Shape nodes with IndexedFaceSet, IndexedLineSet,
PointSet, Box, Sphere, Cylinder and Cone, placed by the Transform nodes around them, with the Material colour,
transparency and any Color node. Everything it does not understand (Viewpoint, sensors, scripts, Text ...) is skipped.

parse(path) -> list of shape dicts:
    {"points": (N,3) float array, "polys": [[i, ...], ...], "lines": [[i, ...], ...], "colors": (N,3) uint8 or None,
     "color": (r,g,b), "emissive": (r,g,b), "opacity": float, "name": str, "texture": str or ""}
Points are already in world space.
"""
from __future__ import annotations

import math
import re

import numpy as np

_STRIP = re.compile(r'("(?:[^"\\]|\\.)*")|#[^\n]*')
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{}]|[^\s\[\]{},"]+')


class VrmlError(Exception):
    pass


def _tokens(text: str) -> list:
    text = _STRIP.sub(lambda m: m.group(1) or " ", text)
    return _TOKEN.findall(text)


def _num(tok):
    try:
        return float(tok)
    except ValueError:
        try:
            return float(int(tok, 16))
        except ValueError:
            return None


class _Node:
    __slots__ = ("type", "fields")

    def __init__(self, type_):
        self.type = type_
        self.fields = {}


class _Parser:
    def __init__(self, toks):
        self.t = toks
        self.i = 0
        self.defs = {}

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def top(self) -> list:
        out = []
        while self.peek() is not None:
            tok = self.peek()
            if tok == "ROUTE":
                self.i += 4                                   # ROUTE a.b TO c.d
            elif tok in ("PROTO", "EXTERNPROTO"):
                self.skip_proto()
            elif tok in ("import", "export", "IMPORT", "EXPORT"):
                self.i += 2
            else:
                n = self.node()
                if n is not None:
                    out.append(n)
        return out

    def skip_proto(self):
        self.next()
        self.next()
        depth = 0
        started = False
        while self.peek() is not None:
            tok = self.next()
            if tok in ("[", "{"):
                depth += 1
                started = True
            elif tok in ("]", "}"):
                depth -= 1
                if started and depth == 0 and self.peek() != "{" and self.peek() != "[" and self.t[self.i - 1] == "}":
                    return
            if started and depth == 0 and tok == "]" and self.peek() not in ("{", "["):
                return

    def node(self):
        tok = self.next()
        if tok == "DEF":
            name = self.next()
            n = self.node()
            self.defs[name] = n
            return n
        if tok == "USE":
            return self.defs.get(self.next())
        if tok == "NULL":
            return None
        if self.peek() != "{":
            return None
        self.next()
        n = _Node(tok)
        while self.peek() not in ("}", None):
            f = self.next()
            if f == "ROUTE":
                self.i += 3
                continue
            n.fields[f] = self.value()
        self.next()
        return n

    def value(self):
        tok = self.peek()
        if tok == "[":
            self.next()
            items = []
            while self.peek() not in ("]", None):
                v = self.value()
                if isinstance(v, list):
                    items.extend(v)
                elif v is not None:
                    items.append(v)
            self.next()
            return items
        if tok in ("DEF", "USE"):
            return self.node()
        if tok == "NULL":
            self.next()
            return None
        if tok == "TRUE":
            self.next()
            return True
        if tok == "FALSE":
            self.next()
            return False
        if tok is not None and tok.startswith('"'):
            self.next()
            return tok[1:-1]
        if tok is not None and _num(tok) is not None:
            nums = []
            while self.peek() is not None and _num(self.peek()) is not None:
                nums.append(_num(self.next()))
            return nums
        if self.i + 1 < len(self.t) and self.t[self.i + 1] == "{":
            return self.node()
        self.next()
        return tok


# ---------------------------------------------------------------------------------------------- transforms
def _mat_translate(v):
    m = np.eye(4)
    m[:3, 3] = v
    return m


def _mat_scale(s):
    return np.diag([s[0], s[1], s[2], 1.0])


def _mat_rot(r):
    x, y, z, a = r
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12 or abs(a) < 1e-12:
        return np.eye(4)
    x, y, z = x / n, y / n, z / n
    c, s = math.cos(a), math.sin(a)
    t = 1 - c
    m = np.eye(4)
    m[:3, :3] = [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
                 [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
                 [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]
    return m


def _vec(v, n, default):
    if isinstance(v, list) and len(v) >= n and all(isinstance(k, float) for k in v[:n]):
        return [float(k) for k in v[:n]]
    return list(default)


def _transform_matrix(node) -> np.ndarray:
    f = node.fields
    t = _vec(f.get("translation"), 3, (0, 0, 0))
    r = _vec(f.get("rotation"), 4, (0, 0, 1, 0))
    s = _vec(f.get("scale"), 3, (1, 1, 1))
    so = _vec(f.get("scaleOrientation"), 4, (0, 0, 1, 0))
    c = _vec(f.get("center"), 3, (0, 0, 0))
    sor = _mat_rot(so)
    sor_inv = _mat_rot([so[0], so[1], so[2], -so[3]])
    return (_mat_translate(t) @ _mat_translate(c) @ _mat_rot(r) @ sor @ _mat_scale(s) @ sor_inv
            @ _mat_translate([-c[0], -c[1], -c[2]]))


# ---------------------------------------------------------------------------------------------- geometry
def _box(f):
    sx, sy, sz = [k / 2 for k in _vec(f.get("size"), 3, (2, 2, 2))]
    p = np.array([[-sx, -sy, -sz], [sx, -sy, -sz], [sx, sy, -sz], [-sx, sy, -sz],
                  [-sx, -sy, sz], [sx, -sy, sz], [sx, sy, sz], [-sx, sy, sz]], float)
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (3, 7, 6, 2), (0, 4, 7, 3), (1, 2, 6, 5)]   # outward, counter-clockwise
    return p, [list(q) for q in quads], []


def _ring(r, y, seg):
    return [[r * math.cos(2 * math.pi * k / seg), y, -r * math.sin(2 * math.pi * k / seg)] for k in range(seg)]


def _cylinder(f):
    r = float((f.get("radius") or [1.0])[0]) if isinstance(f.get("radius"), list) else 1.0
    h = float((f.get("height") or [2.0])[0]) if isinstance(f.get("height"), list) else 2.0
    seg = 24
    pts = _ring(r, h / 2, seg) + _ring(r, -h / 2, seg)
    polys = []
    if f.get("side", True) is not False:
        for k in range(seg):
            a, b = k, (k + 1) % seg
            polys.append([a, a + seg, b + seg, b])
    if f.get("top", True) is not False:
        polys.append(list(range(seg)))
    if f.get("bottom", True) is not False:
        polys.append(list(range(2 * seg - 1, seg - 1, -1)))
    return np.array(pts, float), polys, []


def _cone(f):
    r = float(f["bottomRadius"][0]) if isinstance(f.get("bottomRadius"), list) else 1.0
    h = float(f["height"][0]) if isinstance(f.get("height"), list) else 2.0
    seg = 24
    pts = _ring(r, -h / 2, seg) + [[0.0, h / 2, 0.0]]
    polys = []
    if f.get("side", True) is not False:
        for k in range(seg):
            polys.append([k, (k + 1) % seg, seg])
    if f.get("bottom", True) is not False:
        polys.append(list(range(seg - 1, -1, -1)))
    return np.array(pts, float), polys, []


def _sphere(f):
    r = float(f["radius"][0]) if isinstance(f.get("radius"), list) else 1.0
    seg, rings = 32, 16
    pts = [[0.0, r, 0.0]]
    for i in range(1, rings):
        phi = math.pi * i / rings
        pts += _ring(r * math.sin(phi), r * math.cos(phi), seg)
    pts.append([0.0, -r, 0.0])
    polys = []
    for k in range(seg):
        polys.append([0, 1 + (k + 1) % seg, 1 + k])
    for i in range(rings - 2):
        a = 1 + i * seg
        b = a + seg
        for k in range(seg):
            k2 = (k + 1) % seg
            polys.append([a + k, b + k, b + k2, a + k2])
    last = len(pts) - 1
    base = 1 + (rings - 2) * seg
    for k in range(seg):
        polys.append([last, base + k, base + (k + 1) % seg])
    return np.array(pts, float), polys, []


def _outward(pts, polys):
    """Wind a closed primitive so its faces point outwards (the signed volume must be positive)."""
    vol = 0.0
    for p in polys:
        for k in range(1, len(p) - 1):
            vol += float(np.dot(pts[p[0]], np.cross(pts[p[k]], pts[p[k + 1]])))
    return [q[::-1] for q in polys] if vol < 0 else polys


def _split(idx: list) -> list:
    out, cur = [], []
    for v in idx:
        v = int(v)
        if v < 0:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(v)
    if cur:
        out.append(cur)
    return out


def _flat3(v):
    a = np.array(v, float) if v else np.zeros(0)
    n = len(a) // 3
    return a[: n * 3].reshape(n, 3)


def _coords(node):
    if isinstance(node, _Node) and node.type == "Coordinate":
        return _flat3(node.fields.get("point"))
    return np.zeros((0, 3))


def _colors(node):
    if isinstance(node, _Node) and node.type in ("Color", "ColorRGBA"):
        v = node.fields.get("color")
        if not v:
            return None
        k = 4 if node.type == "ColorRGBA" else 3
        a = np.array(v, float)
        a = a[: (len(a) // k) * k].reshape(-1, k)[:, :3]
        return np.clip(a, 0, 1)
    return None


def _indexed(f, face: bool):
    pts = _coords(f.get("coord"))
    ci = _split(f.get("coordIndex") or [])
    ci = [c for c in ci if max(c) < len(pts) and len(c) >= (3 if face else 2)]
    if face and f.get("ccw") is False:
        ci = [c[::-1] for c in ci]
    cols = _colors(f.get("color"))
    colors = None
    if cols is not None and len(pts) and ci:
        per_vertex = f.get("colorPerVertex", True) is not False
        cidx = [int(v) for v in (f.get("colorIndex") or [])]
        try:
            if per_vertex:
                raw = _split(cidx) if cidx else ci
                raw = [r if len(r) == len(c) else c for r, c in zip(raw, ci)] if len(raw) >= len(ci) else ci
                new_pts, new_ci, new_cols = [], [], []
                for c, r in zip(ci, raw):
                    base = len(new_pts)
                    for v, cv in zip(c, r):
                        new_pts.append(pts[v])
                        new_cols.append(cols[min(cv, len(cols) - 1)])
                    new_ci.append(list(range(base, base + len(c))))
            else:
                flat = [v for v in cidx if v >= 0] if cidx else list(range(len(ci)))
                new_pts, new_ci, new_cols = [], [], []
                for fi, c in enumerate(ci):
                    cv = flat[fi] if fi < len(flat) else 0
                    base = len(new_pts)
                    for v in c:
                        new_pts.append(pts[v])
                        new_cols.append(cols[min(cv, len(cols) - 1)])
                    new_ci.append(list(range(base, base + len(c))))
            pts = np.array(new_pts, float)
            ci = new_ci
            colors = (np.array(new_cols) * 255 + 0.5).astype(np.uint8)
        except Exception:
            colors = None
    return pts, (ci if face else []), ([] if face else ci), colors


def _point_set(f):
    pts = _coords(f.get("coord"))
    cols = _colors(f.get("color"))
    colors = (cols[: len(pts)] * 255 + 0.5).astype(np.uint8) if cols is not None and len(cols) >= len(pts) else None
    return pts, [], [[i] for i in range(len(pts))], colors


def _geometry(node):
    if not isinstance(node, _Node):
        return None
    f, t = node.fields, node.type
    if t in ("Box", "Cylinder", "Cone", "Sphere"):
        p, q, ln = {"Box": _box, "Cylinder": _cylinder, "Cone": _cone, "Sphere": _sphere}[t](f)
        r = (p, _outward(p, q), ln, None)
    elif t == "IndexedFaceSet":
        r = _indexed(f, True)
    elif t == "IndexedLineSet":
        r = _indexed(f, False)
    elif t == "PointSet":
        r = _point_set(f)
    else:
        return None
    return r


def _material(app):
    out = {"color": (0.8, 0.8, 0.8), "emissive": (0.0, 0.0, 0.0), "opacity": 1.0, "texture": ""}
    if not isinstance(app, _Node):
        return out
    m = app.fields.get("material")
    if isinstance(m, _Node):
        mf = m.fields
        out["color"] = tuple(_vec(mf.get("diffuseColor"), 3, (0.8, 0.8, 0.8)))
        out["emissive"] = tuple(_vec(mf.get("emissiveColor"), 3, (0, 0, 0)))
        tr = mf.get("transparency")
        if isinstance(tr, list) and tr:
            out["opacity"] = max(0.0, min(1.0, 1.0 - float(tr[0])))
    tex = app.fields.get("texture")
    if isinstance(tex, _Node) and tex.type == "ImageTexture":
        url = tex.fields.get("url")
        if isinstance(url, str):
            out["texture"] = url
        elif isinstance(url, list):
            out["texture"] = next((u for u in url if isinstance(u, str)), "")
    return out


def _walk(node, mat, out, depth=0):
    if not isinstance(node, _Node) or depth > 64:
        return
    t, f = node.type, node.fields
    if t == "Shape":
        g = _geometry(f.get("geometry"))
        if g is None:
            return
        pts, polys, lines, colors = g
        if len(pts) == 0:
            return
        h = np.c_[pts, np.ones(len(pts))] @ mat.T
        sh = {"points": h[:, :3], "polys": polys, "lines": lines, "colors": colors}
        sh.update(_material(f.get("appearance")))
        out.append(sh)
        return
    if t == "Transform":
        mat = mat @ _transform_matrix(node)
    if t == "Switch":
        ch = f.get("choice") or []
        w = f.get("whichChoice")
        k = int(w[0]) if isinstance(w, list) and w else -1
        if 0 <= k < len(ch):
            _walk(ch[k], mat, out, depth + 1)
        return
    if t == "LOD":
        lv = f.get("level") or f.get("children") or []
        if lv:
            _walk(lv[0], mat, out, depth + 1)
        return
    kids = f.get("children")
    if isinstance(kids, _Node):
        kids = [kids]
    for k in kids or []:
        _walk(k, mat, out, depth + 1)


def parse_text(text: str) -> list:
    toks = _tokens(text)
    p = _Parser(toks)
    roots = p.top()
    out = []
    for n in roots:
        _walk(n, np.eye(4), out)
    return out


def parse(path: str) -> list:
    with open(path, "rb") as fh:
        raw = fh.read()
    head = raw[:64].decode("latin-1", "replace").lstrip("﻿").lower()
    if not head.startswith("#vrml v2"):
        raise VrmlError("This is not a VRML 2.0 (VRML97) file.")
    return parse_text(raw.decode("utf-8", "replace"))
