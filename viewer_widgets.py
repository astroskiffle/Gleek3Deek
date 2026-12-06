"""Dialogs, small widgets and background tasks the viewer uses: the overlay label, analysis / LOD / export tasks,
the reference-sheet and control-map dialogs and the UV layout view."""

from __future__ import annotations

import math
import numpy as np
import os
import time
from PySide6.QtCore import QLineF, QObject, QPointF, QRectF, QRunnable, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget)
from analysis import (build_export_polydata, Cancelled, CANNY_SENSITIVITY, CONTROL_MAPS, CONTROL_SIZES, LINE_DETAIL,
    lod_decimate, LOD_LEVELS, run_parts, SHEET_BACKGROUNDS, SHEET_CELLS, SHEET_LAYOUTS, UV_TESTS, write_mesh)
from exporters import part_file_stems, write_glb_scene, write_obj_scene, write_parts_separately
from formats import human_size


# ---------------------------------------------------------------------------
# Viewer
# ---------------------------------------------------------------------------
class Overlay(QLabel):
    """Native-window label so it stays above the VTK GL surface."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.hide()

    def show_text(self, text: str, error: bool):
        color = "#ff8a80" if error else "#e0e6ed"
        border = "#c62828" if error else "#3a4656"
        self.setStyleSheet(f"background:#1b2028;color:{color};border:1px solid {border};"
                           "border-radius:8px;padding:16px;font-size:13px;")
        self.setText(text)
        self.setFixedWidth(min(560, max(260, self.parent().width() - 80)))
        self.adjustSize()
        self.setFixedWidth(min(560, max(260, self.parent().width() - 80)))
        self.reposition()
        self.show()
        self.raise_()

    def reposition(self):
        p = self.parent()
        self.move((p.width() - self.width()) // 2, (p.height() - self.height()) // 2)


class _AnalysisSignals(QObject):
    progress = Signal(str)
    done = Signal(int, object)
    failed = Signal(int, str)


class AnalysisTask(QRunnable):
    """Runs one per-part analysis (UV tests or integrity tests) on a worker thread. It only ever sees read-only
    copies of the geometry. Cancelling is checked between parts and between the stages of a part, so it takes
    effect within a moment, not instantly."""

    def __init__(self, token: int, func, inputs: list, label: str):
        super().__init__()
        self.token, self.func, self.inputs, self.label = token, func, inputs, label
        self.cancelled = False
        self.signals = _AnalysisSignals()
        self._last = 0.0

    def _progress(self, text: str):
        now = time.monotonic()
        if now - self._last >= 0.15:                 # a model with thousands of parts must not flood the window
            self._last = now
            self.signals.progress.emit(text)

    def run(self):
        try:
            res = run_parts(self.func, self.inputs, self.label, lambda: self.cancelled, self._progress)
            self.signals.done.emit(self.token, res)
        except Cancelled:
            self.signals.failed.emit(self.token, "cancelled")
        except Exception as e:
            self.signals.failed.emit(self.token, str(e) or type(e).__name__)


class _LodSignals(QObject):
    progress = Signal(str)
    done = Signal(int, object)
    failed = Signal(int, str)


class LodTask(QRunnable):
    """Builds the LOD levels for every part in the background."""

    def __init__(self, token: int, inputs: list):
        super().__init__()
        self.token, self.inputs = token, inputs
        self.cancelled = False
        self.signals = _LodSignals()

    def run(self):
        try:
            res = {}
            n = len(self.inputs)
            for lvl, red in LOD_LEVELS:
                outs = []
                for i, pd in enumerate(self.inputs):
                    if self.cancelled:
                        self.signals.failed.emit(self.token, "cancelled")
                        return
                    self.signals.progress.emit(f"Simplifying to {lvl}%: part {i + 1} of {n} …")
                    try:
                        outs.append(lod_decimate(pd, red))
                    except Exception:
                        outs.append(None)
                res[lvl] = outs
            self.signals.done.emit(self.token, res)
        except Exception as e:
            self.signals.failed.emit(self.token, str(e) or type(e).__name__)


class _ExportSignals(QObject):
    done = Signal(str)
    failed = Signal(str)
    progress = Signal(str)


class SeparateExportTask(QRunnable):
    """Every part to its own file (OBJ or GLB with materials and textures; STL or PLY as geometry)."""

    def __init__(self, scene, mesh_parts, names, folder, stem, kind, binary, write_materials=True):
        super().__init__()
        self.scene, self.mesh_parts, self.names = scene, mesh_parts, names
        self.folder, self.stem, self.kind, self.binary, self.write_materials = folder, stem, kind, binary, write_materials
        self.signals = _ExportSignals()

    def run(self):
        try:
            if self.scene is not None:
                sp, sm = self.scene
                done = write_parts_separately(sp, sm, self.folder, self.stem, self.kind, self.write_materials,
                                              progress=self.signals.progress.emit)
                faces = sum(st["faces"] for _p, st in done)
                tex = sum(st["textures"] for _p, st in done)
                bits = [f"{len(done)} files", f"{faces:,} faces"] + ([f"{tex} textures"] if tex else [])
            else:
                ext = ".ply" if self.kind == "ply" else ".stl"
                stems = part_file_stems(self.stem, self.names)
                for i, (part, s) in enumerate(zip(self.mesh_parts, stems)):
                    self.signals.progress.emit(f"Writing part {i + 1} of {len(stems)}: {s}{ext}")
                    mesh, _n_in, _n_out = build_export_polydata([part], None, normals=False, keep_layout=(self.kind == "ply"))
                    write_mesh(mesh, os.path.join(self.folder, s + ext), self.kind, self.binary)
                bits = [f"{len(stems)} files"]
            self.signals.done.emit(f"Exported {', '.join(bits)} to {self.folder}")
        except Exception as e:
            self.signals.failed.emit(str(e) or type(e).__name__)


class ExportTask(QRunnable):
    def __init__(self, parts, path, kind, binary, keep, scene=None, write_materials=True):
        super().__init__()
        self.parts, self.path, self.kind, self.binary, self.keep = parts, path, kind, binary, keep
        self.scene, self.write_materials = scene, write_materials     # (parts, materials) for the full OBJ writer
        self.signals = _ExportSignals()

    def run(self):
        try:
            if self.scene is not None:
                sp, sm = self.scene
                writer = write_glb_scene if self.kind == "glb" else write_obj_scene
                st = writer(sp, sm, self.path, self.write_materials)
                size = human_size(os.path.getsize(self.path))
                bits = [f"{st['objects']} objects", f"{st['faces']:,} faces"]
                if st["materials"]:
                    bits.append(f"{st['materials']} materials, {st['textures']} textures")
                if st["uvs"]:
                    bits.append("UVs")
                if st["colors"]:
                    bits.append("vertex colours")
                self.signals.done.emit(f"Exported {', '.join(bits)} to {self.path}  [{size}]")
                return
            mesh, n_in, n_out = build_export_polydata(self.parts, self.keep, normals=(self.kind == "obj"),
                                                      keep_layout=(self.kind == "ply"))
            write_mesh(mesh, self.path, self.kind, self.binary)
            size = human_size(os.path.getsize(self.path))
            change = f" (from {n_in:,})" if n_out != n_in else ""
            self.signals.done.emit(f"Exported {n_out:,} triangles{change} to {self.path}  [{size}]")
        except Exception as e:
            self.signals.failed.emit(str(e) or type(e).__name__)


class ReferenceSheetDialog(QDialog):
    """Options for the AI reference sheet."""

    def __init__(self, parent, settings: QSettings):
        super().__init__(parent)
        self.setWindowTitle("Reference sheet for AI 3D tools")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        intro = QLabel("Renders the model from several angles on one image, for Meshy, Tripo, Rodin, Luma and "
                       "similar tools. While capturing, the viewer temporarily switches to orthographic "
                       "projection, flat even lighting and a plain background with no grid, sky or edges, "
                       "then puts everything back.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.layout_box = QComboBox()
        for key, label in SHEET_LAYOUTS:
            self.layout_box.addItem(label, key)
        self.bg_box = QComboBox()
        for key, label, _c in SHEET_BACKGROUNDS:
            self.bg_box.addItem(label, key)
        self.cell_box = QComboBox()
        for c in SHEET_CELLS:
            self.cell_box.addItem(f"{c} × {c} px per view", c)
        self.labels_cb = QCheckBox("Write the view names under each view (off is best for AI tools)")
        self.single_cb = QCheckBox("Also save each view as its own PNG")
        form.addRow("Layout", self.layout_box)
        form.addRow("Background", self.bg_box)
        form.addRow("Size", self.cell_box)
        form.addRow("", self.labels_cb)
        form.addRow("", self.single_cb)
        lay.addLayout(form)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#8a96a6;")
        lay.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        ok = QPushButton("Render and save…")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        try:                                          # last choices
            self.layout_box.setCurrentIndex(max(0, self.layout_box.findData(str(settings.value("sheet_layout", "ortho4")))))
            self.bg_box.setCurrentIndex(max(0, self.bg_box.findData(str(settings.value("sheet_bg", "white")))))
            self.cell_box.setCurrentIndex(max(0, self.cell_box.findData(int(settings.value("sheet_cell", 1024)))))
            self.labels_cb.setChecked(str(settings.value("sheet_labels", "false")).lower() in ("1", "true"))
            self.single_cb.setChecked(str(settings.value("sheet_single", "false")).lower() in ("1", "true"))
        except Exception:
            pass
        self.cell_box.currentIndexChanged.connect(self._note)
        self._note()

    def _note(self):
        c = int(self.cell_box.currentData())
        self.note.setText(f"The sheet will be {4 * c} × {c} px. Views are rendered from the live viewport, so a "
                          f"larger window gives a sharper result at big sizes.")

    def values(self) -> dict:
        return {"layout": self.layout_box.currentData(), "bg": self.bg_box.currentData(),
                "cell": int(self.cell_box.currentData()), "labels": self.labels_cb.isChecked(),
                "single": self.single_cb.isChecked()}


class ControlMapsDialog(QDialog):
    """Options for the depth / normal / Canny maps used as ControlNet-style inputs by image generators."""

    def __init__(self, parent, settings: QSettings):
        super().__init__(parent)
        self.setWindowTitle("Control maps for AI image tools")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        intro = QLabel("Saves depth, normal and edge images of the current view, at the same size and angle as a "
                       "screenshot (F12), for ControlNet-style inputs in Stable Diffusion, ComfyUI and similar tools. "
                       "They are calculated from the 3D model, not guessed by an AI, so they are exact. The viewer "
                       "temporarily switches to flat, unlit output and then puts everything back.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        saved = str(settings.value("ctl_maps", "depth,normal,canny")).split(",")
        self.boxes = {}
        for key, label in CONTROL_MAPS:
            cb = QCheckBox(label)
            cb.setChecked(key in saved)
            self.boxes[key] = cb
            lay.addWidget(cb)
        form = QFormLayout()
        self.canny_box = QComboBox()
        for key, label, _v in CANNY_SENSITIVITY:
            self.canny_box.addItem(label, key)
        self.canny_box.setCurrentIndex(max(0, self.canny_box.findData(str(settings.value("ctl_canny", "mid")))))
        form.addRow("Canny lines", self.canny_box)
        self.line_box = QComboBox()
        for key, label, _v in LINE_DETAIL:
            self.line_box.addItem(label, key)
        self.line_box.setCurrentIndex(max(0, self.line_box.findData(str(settings.value("ctl_lines", "mid")))))
        form.addRow("Line map detail", self.line_box)
        self.cut_cb = QCheckBox("Keep cut-outs and hide see-through parts (leaves, fences, glass)")
        self.cut_cb.setToolTip("Skips see-through texture pixels, and leaves out parts that are more than half transparent "
                               "(glass) when Respect transparency is on, so the maps show what is behind them")
        self.cut_cb.setChecked(str(settings.value("ctl_cutout", "true")).lower() in ("1", "true"))
        form.addRow("", self.cut_cb)
        self.size_box = QComboBox()
        for c in CONTROL_SIZES:
            self.size_box.addItem("Same as a screenshot (F12)" if c == 0 else f"{c} px on the long side", c)
        try:
            self.size_box.setCurrentIndex(max(0, self.size_box.findData(int(settings.value("ctl_size", 0)))))
        except Exception:
            pass
        form.addRow("Output size", self.size_box)
        lay.addLayout(form)
        self.note = QLabel("Your camera, zoom and field of view are used exactly as set in the viewer. Choosing a "
                           "size keeps the same framing and only changes the resolution; use the same view for your "
                           "F12 screenshot so everything lines up.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#8a96a6;")
        lay.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        ok = QPushButton("Render and save…")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def values(self) -> dict:
        return {"maps": [k for k, cb in self.boxes.items() if cb.isChecked()], "canny": self.canny_box.currentData(),
                "lines": self.line_box.currentData(), "size": int(self.size_box.currentData()), "cutout": self.cut_cb.isChecked()}


def uv_tight_bounds(uvs: list, pad: float = 0.04, min_span: float = 0.02):
    """(lo, hi) of the UV coordinates of the chosen parts with a small margin, or None when none has any.
    A part squeezed into a point or a line still gets a usable span, and wild values are clipped to +-8 like the rest."""
    lo = hi = None
    for uv in uvs:
        if uv is None or not len(uv):
            continue
        a, b = np.clip(uv.min(0), -8, 8), np.clip(uv.max(0), -8, 8)
        lo = a if lo is None else np.minimum(lo, a)
        hi = b if hi is None else np.maximum(hi, b)
    if lo is None:
        return None
    span = np.maximum(hi - lo, min_span)
    mid = (lo + hi) / 2.0
    half = span / 2.0 * (1.0 + 2.0 * pad)
    return mid - half, mid + half


def uv_tile_cells(lo, hi, limit: int = 16) -> list:
    """The whole UV tiles (column, row) a layout reaches, from floor(lo) up to ceil(hi), at most `limit` in each direction."""
    x0, y0 = int(math.floor(lo[0])), int(math.floor(lo[1]))
    x1, y1 = max(int(math.ceil(hi[0])), x0 + 1), max(int(math.ceil(hi[1])), y0 + 1)
    return [(gx, gy) for gy in range(y0, min(y1, y0 + limit)) for gx in range(x0, min(x1, x0 + limit))]


class UVLayoutView(QWidget):
    """The UV layout beside the 3D view: island edges over an optional texture, failing triangles filled.
    Wheel = zoom, drag = pan, double-click = fit. The drawing is cached and only redrawn after the view stops
    moving, so big meshes stay responsive."""
    MAX_EDGES = 300000
    MAX_FILL = 120000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 160)
        self.setMouseTracking(True)
        self.parts: list = []                 # dicts: uv, tris, flags (dict of bool arrays)
        self.active: list = []                # test keys currently on
        self.backdrop = None                  # QImage or None
        self.tile_backdrop = False            # repeat the backdrop over every whole tile the UVs reach, not just 0..1
        self.title = ""
        self.summary = ""
        self.legend = None                    # {"title", "stops": [(pos, rgb)], "labels": [(pos, text)]}
        self.scale = 300.0                    # pixels per UV unit
        self.off = [30.0, 330.0]              # screen position of UV (0, 0)
        self._drag = None
        self._pm = None
        self._base = (self.scale, (self.off[0], self.off[1]))
        self._fit_pending = True
        self.tight = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._redraw)

    # ----- data
    def set_data(self, parts: list, active: list, backdrop, title: str, summary: str, legend=None, tight: bool = False):
        self.parts, self.active, self.backdrop, self.title, self.summary = parts, list(active), backdrop, title, summary
        self.legend = legend
        self.tight = bool(tight)              # zoom to the parts' own extent (a chosen selection) instead of the 0..1 tile
        self.fit()

    def set_tiling(self, on: bool):
        """Show the texture repeated across the layout (a wrapped texture) or only over the 0..1 tile; keeps the zoom."""
        self.tile_backdrop = bool(on)
        self._redraw()

    def _bounds(self):
        lo, hi = np.array([0.0, 0.0]), np.array([1.0, 1.0])
        for part in self.parts:
            uv = part["uv"]
            if len(uv):
                lo = np.minimum(lo, np.clip(uv.min(0), -8, 8))
                hi = np.maximum(hi, np.clip(uv.max(0), -8, 8))
        return lo, hi

    def _fit_bounds(self):
        if self.tight:
            tb = uv_tight_bounds([p["uv"] for p in self.parts])
            if tb is not None:
                return tb
        return self._bounds()

    def fit(self):
        lo, hi = self._fit_bounds()
        w, h = max(self.width(), 50), max(self.height(), 50)
        pad = 26.0
        sc = min((w - 2 * pad) / max(hi[0] - lo[0], 1e-6), (h - 2 * pad - 18) / max(hi[1] - lo[1], 1e-6))
        self.scale = max(sc, 1.0)
        self.off = [pad + (w - 2 * pad - (hi[0] - lo[0]) * self.scale) / 2 - lo[0] * self.scale,
                    h - pad - 18 - (h - 2 * pad - 18 - (hi[1] - lo[1]) * self.scale) / 2 + lo[1] * self.scale]
        self._fit_pending = False
        self._redraw()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit_pending or self._pm is None:
            self.fit()
        else:
            self._timer.start(80)

    # ----- interaction
    def wheelEvent(self, e):
        k = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        p = e.position()
        self.off[0] = p.x() - (p.x() - self.off[0]) * k
        self.off[1] = p.y() - (p.y() - self.off[1]) * k
        self.scale *= k
        self.update()
        self._timer.start(90)

    def mousePressEvent(self, e):
        if e.button() in (Qt.LeftButton, Qt.MiddleButton):
            self._drag = (e.position().x(), e.position().y(), self.off[0], self.off[1])

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            x0, y0, ox, oy = self._drag
            self.off = [ox + e.position().x() - x0, oy + e.position().y() - y0]
            self.update()
            self._timer.start(90)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.fit()

    # ----- drawing
    def _redraw(self):
        if self.width() < 4 or self.height() < 4:
            return
        pm = QPixmap(self.size())
        pm.fill(QColor(18, 21, 27))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        sc, ox, oy = self.scale, self.off[0], self.off[1]
        lo, hi = self._bounds()
        # texture tile and tile grid
        x0, y0, x1, y1 = ox, oy - sc, ox + sc, oy
        if self.backdrop is not None:
            if self.tile_backdrop:                                   # the repeats, a little dimmer than the 0..1 tile
                p.setOpacity(0.38)
                for gx, gy in uv_tile_cells(lo, hi):
                    if (gx, gy) != (0, 0):
                        p.drawImage(QRectF(ox + gx * sc, oy - (gy + 1) * sc, sc, sc), self.backdrop)
            p.setOpacity(0.55)
            p.drawImage(QRectF(x0, y0, sc, sc), self.backdrop)
            p.setOpacity(1.0)
        else:
            p.fillRect(QRectF(x0, y0, sc, sc), QColor(30, 35, 43))
        p.setPen(QPen(QColor(60, 70, 84), 1))
        for gx in range(int(math.floor(lo[0])), int(math.ceil(hi[0])) + 1):
            p.drawLine(QPointF(ox + gx * sc, oy - hi[1] * sc - sc), QPointF(ox + gx * sc, oy - lo[1] * sc + sc))
        for gy in range(int(math.floor(lo[1])), int(math.ceil(hi[1])) + 1):
            p.drawLine(QPointF(ox + lo[0] * sc - sc, oy - gy * sc), QPointF(ox + hi[0] * sc + sc, oy - gy * sc))
        p.setPen(QPen(QColor(120, 140, 165), 1.5))
        p.drawRect(QRectF(x0, y0, sc, sc))
        colors = {k: QColor(*c) for k, _l, _t, c in UV_TESTS}
        # density / stretch heat: every triangle filled with its colour (grouped into a few shades)
        for part in self.parts:
            heat = part.get("heat")
            if heat is None:
                continue
            n = len(heat)
            idx = np.arange(n)
            if n > self.MAX_FILL:
                idx = idx[np.linspace(0, n - 1, self.MAX_FILL).astype(int)]
            q = (heat[idx].astype(np.int32) // 24)
            code = q[:, 0] * 10000 + q[:, 1] * 100 + q[:, 2]
            for c in np.unique(code):
                sel = idx[code == c]
                path = QPainterPath()
                pts = part["uv"][part["tris"][sel]]
                sx, sy = (ox + pts[..., 0] * sc).tolist(), (oy - pts[..., 1] * sc).tolist()
                for a_x, a_y in zip(sx, sy):
                    path.moveTo(a_x[0], a_y[0])
                    path.lineTo(a_x[1], a_y[1])
                    path.lineTo(a_x[2], a_y[2])
                    path.closeSubpath()
                rgb = heat[sel].mean(0)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]), 190))
                p.drawPath(path)
        # failing triangles, filled
        for part in self.parts:
            uv, tris = part["uv"], part["tris"]
            for key in self.active:
                flag = part["flags"].get(key)
                if flag is None:
                    continue
                idx = np.nonzero(flag)[0]
                if len(idx) > self.MAX_FILL:
                    idx = idx[np.linspace(0, len(idx) - 1, self.MAX_FILL).astype(int)]
                if not len(idx):
                    continue
                path = QPainterPath()
                pts = uv[tris[idx]]                                 # (n, 3, 2)
                sx = ox + pts[..., 0] * sc
                sy = oy - pts[..., 1] * sc
                for a_x, a_y in zip(sx.tolist(), sy.tolist()):
                    path.moveTo(a_x[0], a_y[0])
                    path.lineTo(a_x[1], a_y[1])
                    path.lineTo(a_x[2], a_y[2])
                    path.closeSubpath()
                col = QColor(colors[key])
                col.setAlpha(150)
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawPath(path)
        # all edges
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(120, 165, 215, 170), 1))
        for part in self.parts:
            e = part.get("edges")
            if e is None:
                t = part["tris"]
                e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
                e.sort(1)
                e = np.unique(e, axis=0)
                part["edges"] = e
            if len(e) > self.MAX_EDGES:
                e = e[np.linspace(0, len(e) - 1, self.MAX_EDGES).astype(int)]
            a, b = part["uv"][e[:, 0]], part["uv"][e[:, 1]]
            arr = np.stack([ox + a[:, 0] * sc, oy - a[:, 1] * sc, ox + b[:, 0] * sc, oy - b[:, 1] * sc], 1)
            p.drawLines([QLineF(x0_, y0_, x1_, y1_) for x0_, y0_, x1_, y1_ in arr.tolist()])
        if self.legend and self.parts:
            lg = self.legend
            bw, bx, by = 150, self.width() - 166, 24
            grad = QLinearGradient(bx, 0, bx + bw, 0)
            for pos, rgb in lg["stops"]:
                grad.setColorAt(pos, QColor(*rgb))
            p.setPen(QPen(QColor(10, 12, 16), 1))
            p.setBrush(grad)
            p.drawRect(QRectF(bx, by, bw, 10))
            p.setPen(QColor(190, 198, 210))
            p.drawText(QPointF(bx, by - 5), lg["title"])
            for pos, text in lg["labels"]:
                tw = p.fontMetrics().horizontalAdvance(text)
                p.drawText(QPointF(min(max(bx + pos * bw - tw / 2, 4), self.width() - tw - 4), by + 24), text)
        p.setPen(QColor(150, 160, 175))
        if not self.parts:
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.summary or "No UV data")
        else:
            p.drawText(QPointF(10, 16), self.title)
            p.drawText(QPointF(10, self.height() - 8), self.summary)
        p.end()
        self._pm = pm
        self._base = (self.scale, (self.off[0], self.off[1]))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        if self._pm is None:
            p.fillRect(self.rect(), QColor(18, 21, 27))
            return
        s0, (o0x, o0y) = self._base
        k = self.scale / s0
        if abs(k - 1.0) < 1e-6 and abs(self.off[0] - o0x) < 0.5 and abs(self.off[1] - o0y) < 0.5:
            p.drawPixmap(0, 0, self._pm)
        else:                                  # moving: reuse the last drawing until the timer redraws
            p.fillRect(self.rect(), QColor(18, 21, 27))
            p.translate(self.off[0], self.off[1])
            p.scale(k, k)
            p.translate(-o0x, -o0y)
            p.drawPixmap(0, 0, self._pm)
