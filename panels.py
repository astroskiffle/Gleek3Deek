"""Gleek3Deek side panels and dialogs: materials and parts (textures, UV, mesh, measure, LOD), model info, scene and display options, export."""
from __future__ import annotations

import html
import os
import numpy as np
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QLineEdit, QPushButton, QSlider,
    QTabWidget)
from PySide6.QtWidgets import QScrollArea, QDoubleSpinBox, QFileDialog, QMessageBox, QSpinBox
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget
from PySide6.QtWidgets import QMenu, QProgressBar
from PySide6.QtCore import Signal
from formats import _cells, human_size
from analysis import (
    EXPORT_FORMATS, LOD_LEVELS, MESH_TESTS, UNITS, UV_HEAT_DEFAULTS, UV_HEAT_MODES, UV_ISLAND_TESTS,
    UV_ISLAND_MAX_TRIS, UV_TESTS, _fmt_len, collect_textures, fmt_num, material_summary, texture_channel_rgb, texture_facts,
    texture_fingerprint, texture_to_array, unit_scale)


class PartsList(QListWidget):
    """The parts list: Shift/Ctrl-click select several parts; Space (or Enter) shows or hides all the selected ones."""
    toggle_selected = Signal()

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and self.selectedItems():
            self.toggle_selected.emit()
            return
        super().keyPressEvent(e)


class InfoPanel(QFrame):
    """Small read-only card of facts about the open model (native child, like the HUD)."""
    ROWS = [("format", "Format"), ("size", "File size"), ("parts", "Parts"), ("verts", "Vertices"),
            ("faces", "Faces"), ("x", "Width (X)"), ("y", "Height (Y)"), ("z", "Depth (Z)"),
            ("mats", "Materials"), ("texs", "Textures"), ("has", "Has")]

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setObjectName("hud")
        grid = QGridLayout(self)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        self.title = QLabel("")
        self.title.setObjectName("infoTitle")
        grid.addWidget(self.title, 0, 0, 1, 2)
        self._keys: dict = {}
        self._vals: dict = {}
        for i, (key, label) in enumerate(self.ROWS, 1):
            k, v = QLabel(label), QLabel("")
            k.setObjectName("infoKey")
            v.setObjectName("infoVal")
            grid.addWidget(k, i, 0)
            grid.addWidget(v, i, 1)
            self._keys[key], self._vals[key] = k, v
        note = QLabel("Sizes are in the file's own units.")
        note.setObjectName("infoKey")
        grid.addWidget(note, len(self.ROWS) + 1, 0, 1, 2)

    def set_info(self, d: dict):
        fm = self.title.fontMetrics()
        self.title.setText(fm.elidedText(d["name"], Qt.ElideMiddle, 260))
        self.title.setToolTip(d["name"])
        v = self._vals
        v["format"].setText(d["format"])
        v["size"].setText(d["size"])
        v["parts"].setText(f"{d['parts']:,}" + (f"  ({d['hidden']} hidden)" if d.get("hidden") else ""))
        v["verts"].setText(f"{d['verts']:,}")
        v["faces"].setText(f"{d['faces']:,}" + (f"  ({d['tris']:,} triangles)" if d["tris"] != d["faces"] else ""))
        names = ("Width (X)", "Height (Y)", "Depth (Z)") if d["up"] != "Z" else ("Width (X)", "Depth (Y)", "Height (Z)")
        for i, key in enumerate(("x", "y", "z")):
            self._keys[key].setText(names[i])
            v[key].setText(_fmt_len(d["dims"][i]) if d["dims"] else "—")
        v["mats"].setText("none (plain mesh)" if d["mats"] is None else f"{d['mats']:,}")
        v["texs"].setText(f"{d['texs']:,}")
        extras = [n for n, on in (("vertex colours", d["colors"]), ("UV coordinates", d["uvs"])) if on]
        v["has"].setText(", ".join(extras) if extras else "—")
        self.adjustSize()


class ExportDialog(QDialog):
    def __init__(self, parent, name: str, tris: int, fmt_idx: int, simplify: bool, keep_pct: int,
                 materials: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Export / convert")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.tris = tris
        root = QVBoxLayout(self)
        root.setSpacing(10)
        head = QLabel(f"<b>{html.escape(name)}</b><br>{tris:,} triangles")
        head.setTextFormat(Qt.RichText)
        root.addWidget(head)
        form = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItems([f[0] for f in EXPORT_FORMATS])
        self.fmt.setCurrentIndex(max(0, min(fmt_idx, len(EXPORT_FORMATS) - 1)))
        form.addRow("Format", self.fmt)
        root.addLayout(form)
        self.mats = QCheckBox("Write materials and textures (.mtl and PNG images)")
        self.mats.setChecked(materials)
        root.addWidget(self.mats)
        self.fmt.currentIndexChanged.connect(self._refresh)
        self.simp = QCheckBox("Simplify mesh (reduce the number of faces)")
        self.simp.setChecked(simplify)
        self.simp.toggled.connect(self._refresh)
        self.mats.toggled.connect(self._refresh)
        root.addWidget(self.simp)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(1, 100)
        self.slider.setValue(max(1, min(keep_pct, 100)))
        self.slider.valueChanged.connect(self._refresh)
        self.keep_label = QLabel("")
        self.keep_label.setMinimumWidth(190)
        row.addWidget(self.slider, 1)
        row.addWidget(self.keep_label)
        root.addLayout(row)
        self.warn = QLabel("")
        self.warn.setObjectName("barLabel")
        self.warn.setWordWrap(True)
        root.addWidget(self.warn)
        self.note = note = QLabel("")
        note.setObjectName("barLabel")
        note.setWordWrap(True)
        root.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        go = QPushButton("Export…")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(go)
        root.addLayout(buttons)
        self._refresh()

    def _refresh(self, *_):
        on, pct = self.simp.isChecked(), self.slider.value()
        self.slider.setEnabled(on and EXPORT_FORMATS[self.fmt.currentIndex()][2] != "glb")
        self.keep_label.setText(f"Keep {pct}%  (about {int(self.tris * pct / 100):,} triangles)"
                                if on else "Keeps every face")
        kind = EXPORT_FORMATS[self.fmt.currentIndex()][2]
        is_glb = kind == "glb"
        is_obj = kind == "obj"
        self.simp.setEnabled(not is_glb)
        if is_glb and self.simp.isChecked():
            self.simp.setChecked(False)
            return
        on = on and not is_glb
        is_ply = EXPORT_FORMATS[self.fmt.currentIndex()][2] == "ply"
        self.mats.setEnabled((is_obj or is_glb) and not on)
        self.mats.setText("Write materials and textures (embedded in the file)" if is_glb
                          else "Write materials and textures (.mtl and PNG images)")
        if is_glb:
            txt = ("GLB keeps each part as its own mesh with UVs, normals and vertex colours, and embeds "
                   "the textures (Base Color, Metallic-Roughness, Normal, Emissive). Polygons are split into "
                   "triangles and loose edges are left out. Vertex groups are not stored, because the viewer "
                   "does not load skinning data.")
        elif is_obj and not on:
            txt = ("OBJ keeps each part as its own object, with quads and n-gons, UVs, normals and vertex colours. "
                   + ("The .mtl file and a textures folder (Base Color, Roughness, Metallic, Normal, Emissive) "
                      "are written beside it. " if self.mats.isChecked() else "")
                   + "Vertex groups cannot be stored in OBJ.")
        elif is_obj:
            txt = "Simplifying merges everything into one triangle mesh, so parts, materials and UVs seams are not kept."
        elif is_ply:
            txt = "PLY keeps vertex colours and the face layout without simplifying. Materials are not stored in PLY."
        else:
            txt = "STL stores triangle geometry only (no colours, UVs or materials)."
        self.note.setText("Exports the geometry as it is shown, including its placement; hidden parts are left out. " + txt)
        msgs = []
        if on and self.tris > 500_000:
            msgs.append("This is a large model, so simplifying may take a while.")
        if on and pct < 10:
            msgs.append("Very strong simplification can change the shape noticeably.")
        self.warn.setText(" ".join(msgs))

    def values(self):
        """(format index, fraction of faces to keep or None)."""
        return self.fmt.currentIndex(), (self.slider.value() / 100.0 if self.simp.isChecked() else None)

    def write_materials(self) -> bool:
        return self.mats.isEnabled() and self.mats.isChecked()


class UVGenDialog(QDialog):
    """Options for making UVs on parts that have none."""

    def __init__(self, parent, parts: int, without: int, have_xatlas: bool, size: int = 2048, padding: int = 4,
                 method: str = "auto", replace: bool = False, shared: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Generate UVs")
        self.setModal(True)
        self.setMinimumWidth(440)
        root = QVBoxLayout(self)
        root.setSpacing(10)
        head = QLabel(f"{without} of {parts} part{'s' if parts != 1 else ''} "
                      f"{'has' if without == 1 else 'have'} no UVs.")
        root.addWidget(head)
        form = QFormLayout()
        self.method = QComboBox()
        self.method.addItem("Automatic (xatlas if installed)" if have_xatlas else "Automatic (built-in box method)", "auto")
        self.method.addItem("xatlas (better islands)" + ("" if have_xatlas else " – not installed"), "xatlas")
        self.method.addItem("Built-in box method (fast)", "box")
        self.method.setCurrentIndex(max(0, self.method.findData(method)))
        form.addRow("Method", self.method)
        self.size = QComboBox()
        for s in (512, 1024, 2048, 4096, 8192):
            self.size.addItem(f"{s} × {s}", s)
        self.size.setCurrentIndex(max(0, self.size.findData(size)))
        self.size.setToolTip("The texture size the layout is packed for. It only sets how wide the gaps between "
                             "islands are; any texture size can be used later.")
        form.addRow("Texture size", self.size)
        self.pad = QSpinBox()
        self.pad.setRange(0, 64)
        self.pad.setValue(padding)
        self.pad.setSuffix(" px")
        self.pad.setToolTip("Gap between islands, so colour does not bleed across seams. 4 px suits 2048; use more for 4096+.")
        form.addRow("Gap between islands", self.pad)
        root.addLayout(form)
        self.shared = QCheckBox("One shared texture for all parts (a single layout)")
        self.shared.setChecked(shared and parts > 1)
        self.shared.setEnabled(parts > 1)
        self.shared.setToolTip("All parts are packed into one 0–1 layout, with the same texel density, so one picture "
                               "can cover the whole model. Without it every part gets its own full layout and needs its own texture.")
        root.addWidget(self.shared)
        self.replace = QCheckBox("Also replace the UVs of parts that already have them")
        self.replace.setChecked(replace)
        root.addWidget(self.replace)
        note = QLabel("Parts are changed in the viewer only and can be put back with “Revert generated UVs”. "
                      "Export / convert writes the new UVs (OBJ, GLB or PLY) as a new file; your original file is "
                      "never changed. Polygons become triangles and vertices are split along the new seams. Existing "
                      "textures only look right on the UVs they were made for, so parts that have textures are best left alone.")
        note.setObjectName("barLabel")
        note.setWordWrap(True)
        root.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        go = QPushButton("Generate")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(go)
        root.addLayout(buttons)

    def values(self) -> dict:
        return {"method": self.method.currentData(), "size": int(self.size.currentData()),
                "padding": int(self.pad.value()), "replace": self.replace.isChecked(),
                "shared": self.shared.isChecked() and self.shared.isEnabled()}


class BakeDialog(QDialog):
    """Options for painting colours onto the UV layout as a texture."""

    def __init__(self, parent, size: int = 2048, parts: int = 1, sources=(), source: str = "auto",
                 atlas_parts: int = 0):
        super().__init__(parent)
        self.setWindowTitle("Bake colours to texture")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.parts = max(1, parts)
        root = QVBoxLayout(self)
        root.setSpacing(10)
        form = QFormLayout()
        self.src = QComboBox()
        for key, label in sources:
            self.src.addItem(label, key)
        self.src.setCurrentIndex(max(0, self.src.findData(source)))
        form.addRow("Colour from", self.src)
        self.size = QComboBox()
        for s in (256, 512, 1024, 2048, 4096, 8192):
            self.size.addItem(f"{s} × {s}", s)
        self.size.setCurrentIndex(max(0, self.size.findData(size)))
        self.size.currentIndexChanged.connect(self._mem)
        form.addRow("Texture size", self.size)
        root.addLayout(form)
        self.atlas_parts = atlas_parts
        self.share = QCheckBox(f"One shared picture for the {atlas_parts} parts that share a layout")
        self.share.setChecked(True)
        self.share.setVisible(atlas_parts >= 2)
        self.share.toggled.connect(self._mem)
        root.addWidget(self.share)
        self.mem = QLabel("")
        self.mem.setObjectName("barLabel")
        self.mem.setWordWrap(True)
        root.addWidget(self.mem)
        note = QLabel("Paints each part's colours onto its UVs and puts the result on the model as its colour "
                      "texture. Every part with UVs gets its own picture. Vertex colours are blended smoothly "
                      "between vertices; face colours stay flat and sharp; part colour fills each part with its "
                      "material colour (useful as a starting point for painting or AI editing, because the "
                      "material colour alone cannot be edited). The picture is kept in the viewer: use Export / "
                      "convert (OBJ or GLB) to write it to a file. “Revert baked textures” puts the previous look back.")
        note.setObjectName("barLabel")
        note.setWordWrap(True)
        root.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        go = QPushButton("Bake")
        go.setDefault(True)
        go.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(go)
        root.addLayout(buttons)
        self._mem()

    def _mem(self, *_):
        s = int(self.size.currentData())
        n = self.parts - self.atlas_parts + 1 if (self.atlas_parts >= 2 and self.share.isChecked()) else self.parts
        mb = n * s * s * 3 / 1048576.0
        txt = f"{n} picture{'s' if n != 1 else ''} × {s} × {s}: about {mb:,.0f} MB"
        if mb > 600:
            txt += ". That is a lot for a graphics card; choose a smaller size."
        self.mem.setText(txt)

    def value(self) -> int:
        return int(self.size.currentData())

    def source(self) -> str:
        return self.src.currentData()

    def shared(self) -> bool:
        return self.atlas_parts >= 2 and self.share.isChecked()


SHOT_SCALES = [1, 2, 4]


class ScenePanel(QWidget):
    """Floating panel for ground, camera, display and screenshot options. It talks to the
    viewer directly; every control has a matching menu item or key as well."""

    def __init__(self, parent, viewer):
        super().__init__(parent)
        self.viewer = viewer
        self.setWindowTitle("Scene")
        self.setMinimumWidth(300)
        root = QVBoxLayout(self)
        root.setSpacing(8)

        def heading(text):
            lab = QLabel(text)
            lab.setObjectName("aboutHeading")
            root.addWidget(lab)

        heading("Ground")
        self.grid_cb = QCheckBox("Ground grid  (G)")
        self.grid_cb.toggled.connect(viewer.act_grid.setChecked)
        root.addWidget(self.grid_cb)
        row = QHBoxLayout()
        for text, fn in (("Move to ground", viewer.move_to_ground), ("Move to origin", viewer.move_to_origin),
                         ("Reset position", viewer.reset_position)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        root.addLayout(row)
        note = QLabel("The grid sits at the model's lowest point. Moving the model changes where it "
                      "sits in the world, and in files you export.")
        note.setObjectName("barLabel")
        note.setWordWrap(True)
        root.addWidget(note)

        heading("Camera")
        row = QHBoxLayout()
        row.addWidget(QLabel("Field of view"))
        self.fov = QSlider(Qt.Horizontal)
        self.fov.setRange(10, 90)
        self.fov.valueChanged.connect(self._fov_changed)
        self.fov_label = QLabel("")
        self.fov_label.setFixedWidth(40)
        row.addWidget(self.fov, 1)
        row.addWidget(self.fov_label)
        root.addLayout(row)
        self.turn_cb = QCheckBox("Lock horizon: turntable rotation  (H)")
        self.turn_cb.toggled.connect(viewer.act_turntable.setChecked)
        root.addWidget(self.turn_cb)
        row = QHBoxLayout()
        self.ortho_cb = QCheckBox("Orthographic  (C)")
        self.ortho_cb.toggled.connect(viewer.act_ortho.setChecked)
        row.addWidget(self.ortho_cb)
        fit = QPushButton("Fit view  (F)")
        fit.clicked.connect(viewer.fit_view)
        row.addWidget(fit)
        root.addLayout(row)
        grid = QGridLayout()
        grid.addWidget(QLabel("Saved views"), 0, 0)
        for n in (1, 2, 3):
            save, go = QPushButton(f"Save {n}"), QPushButton(f"Go {n}")
            save.setToolTip(f"Ctrl+Shift+{n}")
            go.setToolTip(f"Alt+{n}")
            save.clicked.connect(lambda _=False, n=n: viewer.save_bookmark(n))
            go.clicked.connect(lambda _=False, n=n: viewer.go_bookmark(n))
            grid.addWidget(save, 1, n - 1)
            grid.addWidget(go, 2, n - 1)
        root.addLayout(grid)

        heading("Display")
        self.edges_cb = QCheckBox("Edges over shaded  (Shift+W)")
        self.edges_cb.toggled.connect(viewer.act_edges.setChecked)
        root.addWidget(self.edges_cb)

        heading("Screenshot")
        row = QHBoxLayout()
        row.addWidget(QLabel("Size"))
        self.scale_box = QComboBox()
        self.scale_box.addItems(["1×  (window size)", "2×", "4×"])
        self.scale_box.currentIndexChanged.connect(self._scale_changed)
        row.addWidget(self.scale_box, 1)
        self.trans_cb = QCheckBox("Transparent background")
        self.trans_cb.toggled.connect(self._trans_changed)
        row.addWidget(self.trans_cb)
        root.addLayout(row)
        row = QHBoxLayout()
        for text, fn in (("Save screenshot…  (F12)", viewer.save_screenshot),
                         ("Copy to clipboard  (Ctrl+C)", viewer.copy_screenshot)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        root.addLayout(row)

        root.addStretch(1)
        for act in (viewer.act_grid, viewer.act_edges, viewer.act_ortho, viewer.act_turntable):
            act.toggled.connect(self.sync)             # keep in step when a key is used instead
        self.sync()

    def showEvent(self, e):
        self.sync()
        super().showEvent(e)

    def sync(self, *_):
        v = self.viewer
        for cb, on in ((self.grid_cb, v.grid_on), (self.edges_cb, v.edges_on),
                       (self.ortho_cb, v.act_ortho.isChecked()), (self.trans_cb, v.shot_transparent),
                       (self.turn_cb, v.turntable)):
            cb.blockSignals(True)
            cb.setChecked(bool(on))
            cb.blockSignals(False)
        self.fov.blockSignals(True)
        self.fov.setValue(int(round(v.fov)))
        self.fov.blockSignals(False)
        self.fov_label.setText(f"{int(round(v.fov))}°")
        self.scale_box.blockSignals(True)
        self.scale_box.setCurrentIndex(SHOT_SCALES.index(v.shot_scale) if v.shot_scale in SHOT_SCALES else 1)
        self.scale_box.blockSignals(False)

    def _fov_changed(self, deg: int):
        self.fov_label.setText(f"{deg}°")
        self.viewer.set_fov(deg)

    def _scale_changed(self, idx: int):
        self.viewer.shot_scale = SHOT_SCALES[idx]
        self.viewer.settings.setValue("shot_scale", self.viewer.shot_scale)

    def _trans_changed(self, on: bool):
        self.viewer.shot_transparent = bool(on)
        self.viewer.settings.setValue("shot_transparent", "true" if on else "false")


VIEW_CHANNELS = [("surface", "Shaded"), ("albedo", "Albedo (no lighting)"),
                 ("normals", "Normals (red = back faces)"), ("emissive", "Emissive (glow map)")]


def _rgb_to_qimage(rgb: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(rgb)
    h, w, _ = rgb.shape
    return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()


class TexturePreview(QDialog):
    """Large preview of one texture, with buttons to look at a single colour channel."""

    def __init__(self, parent, title: str, arr: np.ndarray, subtitle: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.arr = arr
        root = QVBoxLayout(self)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(360, 360)
        root.addWidget(self.view, 1)
        row = QHBoxLayout()
        for ch, label in (("rgb", "RGB"), ("r", "R"), ("g", "G"), ("b", "B"), ("a", "A")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=ch: self._show(c))
            row.addWidget(b)
        root.addLayout(row)
        sub = QLabel(subtitle)
        sub.setObjectName("barLabel")
        sub.setWordWrap(True)
        root.addWidget(sub)
        self._show("rgb")

    def _show(self, channel: str):
        pm = QPixmap.fromImage(_rgb_to_qimage(texture_channel_rgb(self.arr, channel)))
        self.view.setPixmap(pm.scaled(720, 720, Qt.KeepAspectRatio, Qt.SmoothTransformation))


def _px(n: int) -> str:
    """A square map size the way texture tools write it: 2048 × 2048."""
    return f"{int(n)} × {int(n)}"


def uv_need_text(r) -> str:
    """The texture-size readout for uv_texture_estimate() (empty without one)."""
    if not r:
        return ""
    t = f"For {r['target']:g} px per cm you need about {_px(r['typical_px'])} for most of the surface"
    if r["worst_px"] > r["typical_px"]:
        t += f" and {_px(r['worst_px'])} to cover the thinnest 10% of it"
    t += "."
    if r["typical_px"] > r["ideal_px"]:
        t += f" Stretch costs {r['typical_px'] // r['ideal_px']}× the size on a side; without it {_px(r['ideal_px'])} would do."
    t += f" The triangles fill {min(r['coverage'], 1.0) * 100:.0f}% of the 0–1 square"
    if r["coverage"] < 0.6:
        t += " (a tighter pack could use a smaller map)"
    t += "."
    if r.get("current_px"):
        t += (f" Your {_px(r['current_px'])} map gives about {r['current_typ']:.1f} px per cm for most of it and "
              f"{r['current_low']:.1f} at the low end.")
    if r["valid_share"] < 0.99:
        t += f" ({(1 - r['valid_share']) * 100:.0f}% of triangles have unusable UVs and are left out.)"
    return t


class MaterialsPanel(QWidget):
    """Floating panel: pick a material view, hide or isolate parts, inspect textures."""

    def __init__(self, parent, viewer):
        super().__init__(parent)
        self.viewer = viewer
        self._textures: list = []
        self.setWindowTitle("Materials & parts")
        self.setMinimumSize(300, 300)
        root = QVBoxLayout(self)
        root.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(QLabel("View"))
        self.view_box = QComboBox()
        self.view_box.addItems([label for _k, label in VIEW_CHANNELS])
        self.view_box.currentIndexChanged.connect(lambda i: viewer.set_view_channel(VIEW_CHANNELS[i][0]))
        row.addWidget(self.view_box, 1)
        root.addLayout(row)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        pw = QWidget()
        pl = QVBoxLayout(pw)
        self.parts = PartsList()
        self.parts.itemChanged.connect(self._part_toggled)
        self.parts.itemSelectionChanged.connect(lambda: viewer.highlight_parts(self._selected_rows()))
        viewer.part_picked.connect(self._on_part_picked)
        self.parts.toggle_selected.connect(self._toggle_selected)
        self.parts.setContextMenuPolicy(Qt.CustomContextMenu)
        self.parts.customContextMenuRequested.connect(self._parts_menu)
        pl.addWidget(self.parts, 1)
        for buttons in ((("Show all", self._show_all), ("Invert", self._invert), ("Isolate selected", self._isolate)),
                        (("Show selected", lambda: self._set_selected(True)),
                         ("Hide selected", lambda: self._set_selected(False)))):
            row = QHBoxLayout()
            for text, fn in buttons:
                b = QPushButton(text)
                b.clicked.connect(fn)
                row.addWidget(b)
            pl.addLayout(row)
        hint = QLabel("Untick a part to hide it. Click a part to outline it in the view; Shift-click or Ctrl-click "
                      "selects several (Ctrl+A selects all), and Space or the buttons show or hide the whole "
                      "selection. Hidden parts are left out of exports.")
        hint.setObjectName("barLabel")
        hint.setWordWrap(True)
        pl.addWidget(hint)
        self.tabs.addTab(pw, "Parts")

        tw = QWidget()
        tl = QVBoxLayout(tw)
        self.tex_list = QListWidget()
        self.tex_list.setIconSize(QSize(64, 64))
        self.tex_list.itemDoubleClicked.connect(self._open_texture)
        tl.addWidget(self.tex_list, 1)
        self.tex_total = QLabel("")
        self.tex_total.setWordWrap(True)
        tl.addWidget(self.tex_total)
        self.tex_ai = QPushButton("Edit with AI…")
        self.tex_ai.setToolTip("Send the selected texture to ComfyUI: edit it with a prompt, upscale it, or run one of "
                               "your own saved workflows. Your texture file is never changed.")
        self.tex_ai.setEnabled(False)
        self.tex_ai.clicked.connect(self._edit_texture_ai)

        def _tex_selected():
            self.tex_ai.setEnabled(0 <= self.tex_list.currentRow() < len(self._textures))
        self.tex_list.itemSelectionChanged.connect(_tex_selected)
        tl.addWidget(self.tex_ai)
        self.tex_up = QPushButton("Upscale textures…")
        self.tex_up.setToolTip("Upscale several of this model's textures with an upscale model from ComfyUI. "
                               "Results are saved as new files; your originals are never changed.")
        self.tex_up.clicked.connect(self._upscale_textures)
        tl.addWidget(self.tex_up)
        self.tex_trellis = QPushButton("Texture with TRELLIS.2…")
        self.tex_trellis.setToolTip("Paint a base colour map and a metallic / roughness map on a part that has UVs but no "
                                    "texture (or a poor one), from a reference image, with TRELLIS.2 in ComfyUI. The UVs "
                                    "are kept. Needs the ComfyUI-Trellis2 nodes.")
        self.tex_trellis.clicked.connect(self._texture_trellis)
        tl.addWidget(self.tex_trellis)
        thint = QLabel("Double-click a texture to preview it and look at its channels. Memory figures are "
                       "estimates for a graphics card: 3-channel images are stored as 4, and mipmaps add a "
                       "third. “Compressed” assumes a typical block format (BC7). Colour space is inferred "
                       "from the texture's role, because image pixels do not say which they are.")
        thint.setObjectName("barLabel")
        thint.setWordWrap(True)
        tl.addWidget(thint)
        self.tabs.addTab(tw, "Textures")

        uw = QWidget()
        ul = QVBoxLayout(uw)
        self.uv_show = QCheckBox("Show the UV layout beside the model  (Shift+U)")
        self.uv_show.toggled.connect(viewer.set_uv_view)
        ul.addWidget(self.uv_show)
        self.uv_run = QPushButton("Run UV tests")
        self.uv_run.setToolTip("Analyse the UVs (tests, islands, texel density and stretch). This is not done "
                               "automatically, so models open quickly. It runs in the background and can be cancelled.")
        self.uv_run.clicked.connect(lambda: viewer.uv_run_or_cancel())
        ul.addWidget(self.uv_run)
        grow = QHBoxLayout()
        self.uv_gen = QPushButton("Generate UVs…")
        self.uv_gen.setToolTip("Make UVs for parts that have none (STL, PLY, scans, CAD). The result can be checked "
                               "with the UV tests and exported.")
        self.uv_gen.clicked.connect(lambda: viewer.open_uvgen_dialog())
        self.uv_gen_revert = QPushButton("Revert generated UVs")
        self.uv_gen_revert.clicked.connect(lambda: viewer.uvgen_revert())
        grow.addWidget(self.uv_gen)
        grow.addWidget(self.uv_gen_revert)
        ul.addLayout(grow)
        brow = QHBoxLayout()
        self.uv_bake = QPushButton("Bake colours to texture…")
        self.uv_bake.setToolTip("Paint the vertex colours onto the UV layout as a texture (parts with UVs and colours).")
        self.uv_bake.clicked.connect(lambda: viewer.open_bake_dialog())
        self.uv_bake_revert = QPushButton("Revert baked textures")
        self.uv_bake_revert.clicked.connect(lambda: viewer.bake_revert())
        brow.addWidget(self.uv_bake)
        brow.addWidget(self.uv_bake_revert)
        ul.addLayout(brow)
        self.uv_gen_note = QLabel("")
        self.uv_gen_note.setObjectName("barLabel")
        self.uv_gen_note.setWordWrap(True)
        ul.addWidget(self.uv_gen_note)
        self.uv_gen_bar = QProgressBar()
        self.uv_gen_bar.setTextVisible(False)
        self.uv_gen_bar.setFixedHeight(8)
        self.uv_gen_bar.hide()
        ul.addWidget(self.uv_gen_bar)
        viewer.uvgen_tick.connect(self._uvgen_time_sync)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Part"))
        self.uv_part_box = QComboBox()
        self.uv_part_box.currentIndexChanged.connect(lambda i: viewer.set_uv_part(i - 1))
        prow.addWidget(self.uv_part_box, 1)
        ul.addLayout(prow)
        hrow = QHBoxLayout()
        hrow.addWidget(QLabel("Heatmap"))
        self.uv_heat_box = QComboBox()
        for key, label in UV_HEAT_MODES:
            self.uv_heat_box.addItem(label, key)
        self.uv_heat_box.setToolTip("Texel density: how much texture resolution each part of the surface gets, "
                                    "relative to the model's median. Stretch: how much the UVs distort the "
                                    "surface (1 = none; scale and rotation do not count).")
        self.uv_heat_box.currentIndexChanged.connect(lambda _i: viewer.set_uv_heat(self.uv_heat_box.currentData()))
        hrow.addWidget(self.uv_heat_box, 1)
        ul.addLayout(hrow)
        self.uv_spins = {}
        for key, label, lo, hi, step, tip in (
                ("dens_low", "Density is too low below ×", 0.05, 0.95, 0.05, "Triangles with less than this share of the median density turn blue"),
                ("dens_high", "Density is too high above ×", 1.05, 20.0, 0.25, "Triangles with more than this multiple of the median density turn red"),
                ("stretch", "Stretch warning above", 1.05, 20.0, 0.1, "Triangles distorted more than this turn red (1 = undistorted)")):
            r = QHBoxLayout()
            r.addWidget(QLabel(label))
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(step)
            sp.setDecimals(2)
            sp.setValue(UV_HEAT_DEFAULTS[key])
            sp.setToolTip(tip)
            sp.valueChanged.connect(lambda val, k=key: viewer.set_uv_threshold(k, val))
            r.addStretch(1)
            r.addWidget(sp)
            ul.addLayout(r)
            self.uv_spins[key] = sp
        self.uv_heat_stats = QLabel("")
        self.uv_heat_stats.setObjectName("barLabel")
        self.uv_heat_stats.setWordWrap(True)
        ul.addWidget(self.uv_heat_stats)
        trow = QHBoxLayout()
        trow.addWidget(QLabel("Texture size for"))
        self.uv_target_sp = QDoubleSpinBox()
        self.uv_target_sp.setRange(0.1, 2000.0)
        self.uv_target_sp.setDecimals(1)
        self.uv_target_sp.setSingleStep(1.0)
        self.uv_target_sp.setSuffix(" px per cm")
        self.uv_target_sp.setValue(float(getattr(viewer, "uv_target", 10.0)))
        self.uv_target_sp.setToolTip("How sharp the texture should be on the surface. The estimate below gives the "
                                     "map size that reaches it. It uses the model's units (set on the Measure tab), "
                                     "so check those are right. Each step up in map size (1024, 2048, 4096) "
                                     "has four times the pixels, so four times the memory.")
        self.uv_target_sp.valueChanged.connect(viewer.set_uv_target)
        trow.addStretch(1)
        trow.addWidget(self.uv_target_sp)
        ul.addLayout(trow)
        vrow = QHBoxLayout()
        self.uv_view_res = QComboBox()
        for label, h in (("720p", 720), ("1080p", 1080), ("1440p", 1440), ("4K", 2160)):
            self.uv_view_res.addItem(label, h)
        self.uv_view_res.setCurrentIndex(1)
        self.uv_view_res.setToolTip("The height of the final render, in pixels (not your monitor).")
        self.uv_view_sharp = QComboBox()
        self.uv_view_sharp.addItem("1 texel per pixel", 1.0)
        self.uv_view_sharp.addItem("2 texels per pixel (sharper)", 2.0)
        self.uv_view_sharp.setToolTip("1 is enough when the camera never gets closer than this view; 2 leaves room "
                                      "for close-ups, cropping and a sharper look.")
        self.uv_view_btn = QPushButton("Set from view")
        self.uv_view_btn.setToolTip("Orbit to the closest the object will come to the camera in your final render, "
                                    "then press this: the target above is set to the pixels per cm the chosen parts "
                                    "cover at their closest point in this view. It is a snapshot, not live.")
        self.uv_view_btn.clicked.connect(self._uv_target_from_view)
        vrow.addWidget(self.uv_view_res)
        vrow.addWidget(self.uv_view_sharp, 1)
        vrow.addWidget(self.uv_view_btn)
        ul.addLayout(vrow)
        self.uv_view_note = QLabel("")
        self.uv_view_note.setObjectName("barLabel")
        self.uv_view_note.setWordWrap(True)
        ul.addWidget(self.uv_view_note)
        self.uv_need = QLabel("")
        self.uv_need.setObjectName("barLabel")
        self.uv_need.setWordWrap(True)
        ul.addWidget(self.uv_need)
        ul.addWidget(QLabel("Tests (they colour the model and the layout)"))
        self.uv_checks, self.uv_count_labels = {}, {}
        for key, label, tip, col in UV_TESTS:
            row = QHBoxLayout()
            sw = QLabel()
            pix = QPixmap(14, 14)
            pix.fill(QColor(*col))
            sw.setPixmap(pix)
            cb = QCheckBox(label)
            cb.setToolTip(tip)
            cb.toggled.connect(lambda on, k=key: viewer.set_uv_test(k, on))
            cnt = QLabel("")
            cnt.setObjectName("barLabel")
            row.addWidget(sw)
            row.addWidget(cb, 1)
            row.addWidget(cnt)
            ul.addLayout(row)
            self.uv_checks[key], self.uv_count_labels[key] = cb, cnt
        self.uv_tex_cb = QCheckBox("Show the texture behind the layout")
        self.uv_tex_cb.setChecked(True)
        self.uv_tex_cb.toggled.connect(viewer.set_uv_backdrop)
        self.uv_tile_cb = QCheckBox("Repeat the texture across the layout (tiled / wrapped UVs)")
        self.uv_tile_cb.setChecked(bool(getattr(viewer, "uv_tile_on", False)))
        self.uv_tile_cb.toggled.connect(viewer.set_uv_tile)
        self.uv_wire_cb = QCheckBox("Show the chosen part as a wireframe in the 3D view (Q); click a part to choose it")
        self.uv_wire_cb.setChecked(bool(getattr(viewer, "part_wire_on", False)))
        self.uv_wire_cb.toggled.connect(viewer.set_part_wire)
        self.uv_below_cb = QCheckBox("Put the layout below the model instead of beside it")
        self.uv_below_cb.toggled.connect(viewer.set_uv_below)
        ul.addWidget(self.uv_tex_cb)
        ul.addWidget(self.uv_tile_cb)
        ul.addWidget(self.uv_wire_cb)
        ul.addWidget(self.uv_below_cb)
        self.uv_note = QLabel("")
        self.uv_note.setObjectName("barLabel")
        self.uv_note.setWordWrap(True)
        ul.addWidget(self.uv_note)
        uhint = QLabel("In the layout: mouse wheel zooms, drag pans, double-click fits. Grey is fine; a test colour "
                       "marks a failing triangle, and magenta means it fails more than one. “Flipped” means the "
                       "opposite winding to most of the model, so a deliberately mirrored half is reported too.")
        uhint.setObjectName("barLabel")
        uhint.setWordWrap(True)
        ul.addWidget(uhint)
        ul.addStretch(1)
        self._uv_tab = uw
        self.tabs.addTab(uw, "UV")

        mw = QWidget()
        ml = QVBoxLayout(mw)
        self.mesh_stats = QLabel("")
        self.mesh_stats.setWordWrap(True)
        self.mesh_stats.setTextFormat(Qt.RichText)
        self.mesh_stats.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ml.addWidget(self.mesh_stats)
        self.mesh_run = QPushButton("Run integrity tests")
        self.mesh_run.setToolTip("Analyse the geometry for holes, bad edges, flipped faces and more. "
                                 "This is not done automatically, so models open quickly. It runs in the background and can be cancelled.")
        self.mesh_run.clicked.connect(lambda: viewer.mesh_run_or_cancel())
        ml.addWidget(self.mesh_run)
        ml.addWidget(QLabel("Integrity tests (they colour the model)"))
        self.mesh_checks, self.mesh_count_labels = {}, {}
        for key, label, tip, col in MESH_TESTS:
            row = QHBoxLayout()
            sw = QLabel()
            pix = QPixmap(14, 14)
            pix.fill(QColor(*col))
            sw.setPixmap(pix)
            cb = QCheckBox(label)
            cb.setToolTip(tip)
            cb.toggled.connect(lambda on, k=key: viewer.set_mesh_test(k, on))
            cnt = QLabel("")
            cnt.setObjectName("barLabel")
            row.addWidget(sw)
            row.addWidget(cb, 1)
            row.addWidget(cnt)
            ml.addLayout(row)
            self.mesh_checks[key], self.mesh_count_labels[key] = cb, cnt
        self.mesh_note = QLabel("")
        self.mesh_note.setObjectName("barLabel")
        self.mesh_note.setWordWrap(True)
        ml.addWidget(self.mesh_note)
        mhint = QLabel("Counts are triangles. Vertices at the same position count as joined, so seams made for "
                       "UVs or hard edges are not reported as holes. Failing triangles are coloured, grey is fine, "
                       "white fails more than one test. A colour test replaces the texture on the model while it is on.")
        mhint.setObjectName("barLabel")
        mhint.setWordWrap(True)
        ml.addWidget(mhint)
        ml.addStretch(1)
        self._mesh_tab = self.tabs.addTab(mw, "Mesh")

        # ---- Measure tab: size and volume, point-to-point tool, cross-section
        ms_inner = QWidget()
        sl = QVBoxLayout(ms_inner)
        urow = QHBoxLayout()
        urow.addWidget(QLabel("Model units"))
        self.ms_src = QComboBox()
        self.ms_disp = QComboBox()
        for k, label, _f in UNITS:
            self.ms_src.addItem(f"{label} ({k})", k)
            self.ms_disp.addItem(f"{label} ({k})", k)
        self.ms_src.setToolTip("What one unit in the file means. Most formats do not say: glTF/GLB is metres by "
                               "convention, STL and OBJ files are often millimetres.")
        self.ms_disp.setToolTip("The unit the results are shown in")
        urow.addWidget(self.ms_src, 1)
        urow.addWidget(QLabel("show in"))
        urow.addWidget(self.ms_disp, 1)
        sl.addLayout(urow)
        self.ms_src.currentIndexChanged.connect(lambda _i: viewer.set_units(self.ms_src.currentData(), self.ms_disp.currentData()))
        self.ms_disp.currentIndexChanged.connect(lambda _i: viewer.set_units(self.ms_src.currentData(), self.ms_disp.currentData()))
        self.ms_calc = QPushButton("Calculate size, volume and centre of mass")
        self.ms_calc.setToolTip("Measures the visible parts. Not done automatically, so models open quickly.")
        self.ms_calc.clicked.connect(lambda: viewer.measure_calculate())
        sl.addWidget(self.ms_calc)
        self.ms_result = QLabel("")
        self.ms_result.setWordWrap(True)
        self.ms_result.setTextFormat(Qt.RichText)
        self.ms_result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sl.addWidget(self.ms_result)

        self.ms_dims = QCheckBox("Show the size (X, Y, Z) on the model")
        self.ms_dims.setChecked(bool(getattr(viewer, "show_dims", False)))
        self.ms_dims.toggled.connect(viewer.set_show_dims)
        sl.addWidget(self.ms_dims)
        sl.addWidget(QLabel("Measure between points"))
        self.ms_mode = QCheckBox("Measure mode  (Shift+R): click 2 or 3 points on the model")
        self.ms_mode.toggled.connect(viewer.set_measure_mode)
        sl.addWidget(self.ms_mode)
        self.ms_snap = QCheckBox("Snap to the nearest corner of the triangle when close")
        self.ms_snap.setChecked(bool(getattr(viewer, "measure_snap", True)))
        self.ms_snap.toggled.connect(viewer.set_measure_snap)
        sl.addWidget(self.ms_snap)
        self.ms_clear = QPushButton("Clear points")
        self.ms_clear.clicked.connect(lambda: viewer.measure_clear_points())
        sl.addWidget(self.ms_clear)
        self.ms_readout = QLabel("")
        self.ms_readout.setWordWrap(True)
        self.ms_readout.setTextFormat(Qt.RichText)
        sl.addWidget(self.ms_readout)

        sl.addWidget(QLabel("Cross-section"))
        self.sec_on = QCheckBox("Cut the model with a plane")
        self.sec_on.toggled.connect(viewer.set_section)
        sl.addWidget(self.sec_on)
        srow = QHBoxLayout()
        self.sec_axis = QComboBox()
        self.sec_axis.addItems(["X", "Y", "Z"])
        self.sec_axis.setCurrentIndex(viewer.section_axis)
        self.sec_axis.currentIndexChanged.connect(viewer.set_section_axis)
        srow.addWidget(QLabel("Axis"))
        srow.addWidget(self.sec_axis)
        self.sec_slider = QSlider(Qt.Horizontal)
        self.sec_slider.setRange(0, 1000)
        self.sec_slider.setValue(int(viewer.section_pos * 1000))
        self.sec_slider.valueChanged.connect(lambda v: viewer.set_section_pos(v / 1000.0))
        srow.addWidget(self.sec_slider, 1)
        sl.addLayout(srow)
        self.sec_flip = QCheckBox("Keep the other side")
        self.sec_flip.toggled.connect(viewer.set_section_flip)
        sl.addWidget(self.sec_flip)
        mshint = QLabel("Size and volume use the parts that are visible. Volume and the centre of mass need closed "
                        "parts; open parts are left out of the volume (the Mesh tab shows which are open). The "
                        "oriented box is the smallest box, turned to fit, that holds the model. Measure mode: a click "
                        "that does not move picks a point; dragging still orbits. The cross-section hides one side "
                        "of the plane and outlines the cut in yellow; it is left out of reference sheets.")
        mshint.setObjectName("barLabel")
        mshint.setWordWrap(True)
        sl.addWidget(mshint)
        sl.addStretch(1)
        msa = QScrollArea()
        msa.setWidgetResizable(True)
        msa.setFrameShape(QFrame.NoFrame)
        msa.setWidget(ms_inner)
        self.tabs.addTab(msa, "Measure")

        lw = QWidget()
        ll = QVBoxLayout(lw)
        intro = QLabel("Preview how the model looks with fewer triangles. Levels are made from the original, one "
                       "part at a time, in the background.")
        intro.setWordWrap(True)
        ll.addWidget(intro)
        self.lod_btn = QPushButton("Generate LOD previews (50%, 25%, 10%)")
        self.lod_btn.setToolTip("Not done automatically: simplifying a large model takes a while")
        self.lod_btn.clicked.connect(lambda: viewer.lod_generate())
        ll.addWidget(self.lod_btn)
        self.lod_state = QLabel("")
        self.lod_state.setWordWrap(True)
        self.lod_state.setObjectName("barLabel")
        ll.addWidget(self.lod_state)
        lrow = QHBoxLayout()
        lrow.addWidget(QLabel("Show"))
        self.lod_box = QComboBox()
        self.lod_box.currentIndexChanged.connect(lambda _i: viewer.set_lod(self.lod_box.currentData() or 0))
        lrow.addWidget(self.lod_box, 1)
        ll.addLayout(lrow)
        self.lod_table = QLabel("")
        self.lod_table.setWordWrap(True)
        self.lod_table.setTextFormat(Qt.RichText)
        ll.addWidget(self.lod_table)
        lhint = QLabel("A level shows the model as it would look after simplifying; it does not change your file. "
                       "Texture seams are kept as borders, so UVs hold up, but very low levels can still stretch "
                       "textures. Exports always use the original geometry. Switching level clears the UV, mesh and "
                       "measurement results, because they describe the geometry that was showing.")
        lhint.setObjectName("barLabel")
        lhint.setWordWrap(True)
        ll.addWidget(lhint)
        ll.addStretch(1)
        self.tabs.addTab(lw, "LOD")
        viewer.uv_changed.connect(self._uv_sync)
        viewer.uv_changed.connect(self._parts_tex_sync)
        viewer.mesh_changed.connect(self._mesh_sync)
        viewer.analysis_progress.connect(self._analysis_progress)
        viewer.measure_changed.connect(self._measure_sync)
        viewer.lod_changed.connect(self._lod_sync)
        self.tabs.currentChanged.connect(lambda _i: self._clear_part_selection())
        self.tabs.currentChanged.connect(lambda _i: self._pick_sync())
        self.tabs.currentChanged.connect(lambda _i: self._mesh_sync())

        self.parts.setMinimumHeight(180)
        self.tex_list.setMinimumHeight(180)
        self.refresh()

    def _clear_part_selection(self):
        """Changing tab (or hiding the panel) drops the Parts selection and the UV tab's wireframe."""
        self.parts.clearSelection()
        self.viewer.highlight_part(None)
        if self.viewer.part_wire_on:                     # the UV tab's wireframe (Q) goes too
            self.viewer.set_part_wire(False)

    def hideEvent(self, e):
        self._clear_part_selection()
        self._pick_sync()
        super().hideEvent(e)

    def showEvent(self, e):
        self.refresh()
        self._pick_sync()
        super().showEvent(e)

    def _pick_sync(self):
        """Clicking a part in the 3D view selects it in the Parts list while the Parts tab is showing."""
        self.viewer.parts_pick_on = bool(self.isVisible() and self.tabs.currentIndex() == 0)
        self.viewer.uv_tab_active = bool(self.isVisible() and self.tabs.currentWidget() is self._uv_tab)

    def _on_part_picked(self, idx: int, add: bool):
        item = self.parts.item(idx)
        if item is None:
            return
        if add:
            item.setSelected(not item.isSelected())
        else:
            self.parts.clearSelection()
            item.setSelected(True)
        self.parts.scrollToItem(item)

    def refresh(self):
        v = self.viewer
        self.view_box.blockSignals(True)
        keys = [k for k, _l in VIEW_CHANNELS]
        self.view_box.setCurrentIndex(keys.index(v.mode) if v.mode in keys else 0)
        self.view_box.blockSignals(False)

        self._parts_tex_sync()
        self._uv_sync()
        self._mesh_sync()
        self._measure_sync()
        self._lod_sync()

    def _parts_tex_sync(self):
        """Rebuild the parts list and the Textures tab (also after Generate UVs or a bake changes what a part shows)."""
        v = self.viewer
        row = self.parts.currentRow()
        self.parts.blockSignals(True)
        self.parts.clear()
        for i, a in enumerate(v.actors):
            name = getattr(a, "_name", "") or f"Part {i + 1}"
            tag = "  ·  textured" if (a.GetTexture() is not None or id(a) in getattr(v, "_uv_saved", {})
                                       and v._uv_saved[id(a)].get("tex") is not None) else ""
            it = QListWidgetItem(f"{name}  ·  {_cells(a):,} faces{tag}")
            pix = QPixmap(14, 14)
            pix.fill(QColor.fromRgbF(*a.GetProperty().GetColor()))
            it.setIcon(QIcon(pix))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if a.GetVisibility() else Qt.Unchecked)
            self.parts.addItem(it)
        if 0 <= row < self.parts.count():
            self.parts.setCurrentRow(row)
        self.parts.blockSignals(False)
        if self.tabs.currentIndex() != 0 or not self.isVisible():
            self.parts.clearSelection()                  # only the Parts tab keeps a selection
        v.highlight_parts(self._selected_rows())         # the rebuilt list may have lost its selection

        self.tex_list.clear()
        held = {k: st["tex"] for k, st in getattr(v, "_uv_saved", {}).items() if st.get("tex") is not None}
        self._textures = collect_textures(v.actors, held)
        tot_raw = tot_comp = 0
        seen = set()                                # an image counts toward memory once, however often it is used
        for e in self._textures:
            arr = texture_to_array(e["tex"], 128)
            icon = QIcon(QPixmap.fromImage(_rgb_to_qimage(texture_channel_rgb(arr)))) if arr is not None else QIcon()
            n = len(e["parts"])
            f = texture_facts(e["tex"], e["role"])
            if f is None:
                text = f"{e['role']}\nsize unknown  ·  used by {n} part{'s' if n != 1 else ''}"
            else:
                fp = texture_fingerprint(e["tex"])
                dup = fp in seen
                seen.add(fp)
                if not dup:
                    tot_raw += f["vram"]
                    tot_comp += f["vram_comp"]
                ch = f"{f['channels']} channel{'s' if f['channels'] != 1 else ''}"
                notes = (["not a power of two"] if f["npot"] else []) + (["very large"] if f["large"] else [])
                text = (f"{e['role']}\n{f['w']}×{f['h']}  ·  {f['bits']}-bit, {ch}  ·  {f['space']} (inferred)  ·  "
                        f"used by {n} part{'s' if n != 1 else ''}\n"
                        f"≈ {human_size(f['vram'])} in GPU memory  ·  ≈ {human_size(f['vram_comp'])} compressed"
                        + ("".join("  ·  " + t for t in notes))
                        + ("\nsame image as an entry above: counted once in the total" if dup else ""))
            self.tex_list.addItem(QListWidgetItem(icon, text))
        if not self._textures:
            self.tex_list.addItem(QListWidgetItem("This model has no textures (colours only)."))
        if self._textures:
            nu = len(seen)
            self.tex_total.setText(f"{nu} unique image{'s' if nu != 1 else ''}  ·  "
                                   f"≈ {human_size(tot_raw)} in GPU memory  ·  ≈ {human_size(tot_comp)} compressed")
        else:
            self.tex_total.setText("")

    def _uvgen_time_sync(self):
        """The generate-UVs note and bar (cheap, so it can run every second while a run is going)."""
        if not hasattr(self, "uv_gen_bar"):
            return
        v = self.viewer
        self.uv_gen_note.setText(v.uvgen_note())
        t = v.uvgen_timing()
        if t is None:
            self.uv_gen_bar.hide()
            return
        frac = t[2]
        if frac is None:
            self.uv_gen_bar.setRange(0, 0)                   # no estimate yet: a moving bar says "busy"
        else:
            self.uv_gen_bar.setRange(0, 100)
            self.uv_gen_bar.setValue(int(round(frac * 100)))
        self.uv_gen_bar.show()

    def _uv_target_from_view(self):
        self.uv_view_note.setText(self.viewer.target_from_view(float(self.uv_view_res.currentData()),
                                                               float(self.uv_view_sharp.currentData())))

    def _uv_sync(self):
        v = self.viewer
        if not hasattr(self, "uv_part_box"):
            return
        self.uv_part_box.blockSignals(True)
        self.uv_part_box.clear()
        self.uv_part_box.addItem("All parts")
        for i, a in enumerate(v.actors):
            self.uv_part_box.addItem(getattr(a, "_name", "") or f"Part {i + 1}")
        chosen = v._uv_chosen()
        if len(chosen) > 1:                                  # several parts: an entry that says so (choosing it changes nothing)
            self.uv_part_box.addItem(f"{len(chosen)} selected parts")
            self.uv_part_box.setCurrentIndex(self.uv_part_box.count() - 1)
        else:
            self.uv_part_box.setCurrentIndex(chosen[0] + 1 if chosen else 0)
        self.uv_part_box.blockSignals(False)
        self.uv_wire_cb.blockSignals(True)
        self.uv_wire_cb.setChecked(bool(v.part_wire_on))
        self.uv_wire_cb.blockSignals(False)
        for w, state in ((self.uv_show, v.uv_on), *[(self.uv_checks[k], k in v.uv_tests) for k in self.uv_checks]):
            w.blockSignals(True)
            w.setChecked(bool(state))
            w.blockSignals(False)
        ready = v._uv_ready
        running = v._uv_task is not None
        cancelling = running and v._uv_task.cancelled
        self.uv_run.setEnabled(bool(v.actors) and not cancelling and (running or not ready))
        self.uv_run.setText("Cancelling …" if cancelling else "Cancel" if running else
                            "UV tests done" if ready else "Run UV tests")
        for w in (self.uv_heat_box, *self.uv_checks.values()):
            w.setEnabled(ready)
        gen = v.uvgen_state()
        self.uv_gen.setEnabled(bool(v.actors))
        self.uv_gen.setText("Cancel UV generation" if gen["running"] else "Generate UVs…")
        self.uv_gen_revert.setEnabled(gen["generated"] > 0 and not gen["running"])
        self._uvgen_time_sync()
        self.uv_bake.setEnabled(bool(v.actors))
        self.uv_bake_revert.setEnabled(any(hasattr(a, "_bake_orig") for a in v.actors))
        c = v.uv_counts()
        for k, lab in self.uv_count_labels.items():
            if not c["has_uv"]:
                lab.setText("")
            elif k in UV_ISLAND_TESTS:
                lab.setText(f"{c['inv_' + k]:,} islands" if c["isl_ok"] else "not run")
            else:
                lab.setText(f"{c[k]:,}")
        self.uv_heat_box.blockSignals(True)
        self.uv_heat_box.setCurrentIndex(max(0, self.uv_heat_box.findData(v.uv_heat)))
        self.uv_heat_box.blockSignals(False)
        for k, sp in self.uv_spins.items():
            sp.blockSignals(True)
            sp.setValue(v.uv_th[k])
            sp.blockSignals(False)
            sp.setEnabled(ready and v.uv_heat == ("stretch" if k == "stretch" else "density"))
        st = v.uv_heat_stats()
        if v.uv_heat == "density" and st["n"]:
            self.uv_heat_stats.setText(f"{100.0 * st['low'] / st['n']:.1f}% of triangles are too low (blue), "
                                       f"{100.0 * st['high'] / st['n']:.1f}% too high (red) against the median.")
        elif v.uv_heat == "stretch" and st["n"]:
            self.uv_heat_stats.setText(f"{100.0 * st['bad'] / st['n']:.1f}% of triangles are stretched past "
                                       f"{v.uv_th['stretch']:g} (red).")
        else:
            self.uv_heat_stats.setText("")
        self.uv_target_sp.blockSignals(True)
        self.uv_target_sp.setValue(float(v.uv_target))
        self.uv_target_sp.blockSignals(False)
        self.uv_need.setText(uv_need_text(v.uv_texture_estimate()) if ready else "")
        if not v.actors:
            self.uv_note.setText("Open a model to analyse its UVs.")
        elif running:
            self.uv_note.setText(v.uv_status)
        elif v.uv_status and not ready:
            self.uv_note.setText(v.uv_status)        # the last run failed
        elif not ready:
            self.uv_note.setText("Press “Run UV tests” to analyse the UVs. Nothing is calculated until you do, "
                                 "so models open quickly.")
        elif not c["has_uv"]:
            self.uv_note.setText("This model (or part) has no UV coordinates, so there is nothing to test. "
                                 "STL, PLY and most CAD files carry no UVs. “Generate UVs…” can make some.")
        else:
            extra = f", {c['islands']:,} islands" if c["isl_ok"] else (
                f". Island tests were skipped because the model has more than {UV_ISLAND_MAX_TRIS:,} triangles")
            self.uv_note.setText(f"{c['tris']:,} triangles analysed{extra}.")

    def _analysis_progress(self, kind: str, text: str):
        """Progress text while an analysis runs in the background (kept light: no full refresh of the tab)."""
        label = getattr(self, "uv_note" if kind == "uv" else "mesh_note", None)
        if label is not None:
            label.setText(text)

    def _mesh_sync(self):
        if not hasattr(self, "mesh_stats"):
            return
        v = self.viewer
        analysed = v._mesh_data is not None
        for k, cb in self.mesh_checks.items():
            cb.blockSignals(True)
            cb.setChecked(k in v.mesh_tests)
            cb.blockSignals(False)
            cb.setEnabled(analysed)
        running = v._mesh_task is not None
        cancelling = running and v._mesh_task.cancelled
        self.mesh_run.setEnabled(bool(v.actors) and not cancelling and (running or not analysed))
        self.mesh_run.setText("Cancelling …" if cancelling else "Cancel" if running else
                              "Integrity tests done" if analysed else "Run integrity tests")
        if not v.actors:
            self.mesh_stats.setText("Open a model to analyse its mesh.")
            self.mesh_note.setText("")
            for lab in self.mesh_count_labels.values():
                lab.setText("")
            return
        if not analysed:
            ms = material_summary(v.actors)
            tris = sum(_cells(a) for a in v.actors)
            self.mesh_stats.setText(
                f"<table><tr><td style='padding-right:10px'>Polygons</td><td><b>{tris:,}</b></td></tr>"
                f"<tr><td>Parts (draw calls here)</td><td><b>{ms['parts']:,}</b></td></tr>"
                f"<tr><td>Distinct materials</td><td><b>{ms['materials']:,}</b></td></tr></table>")
            self.mesh_note.setText(
                v.mesh_status if (running or v.mesh_status) else
                "Press “Run integrity tests” for the full mesh statistics and the colour tests. "
                "Nothing is calculated until you do, so models open quickly.")
            for lab in self.mesh_count_labels.values():
                lab.setText("")
            return
        t = v.mesh_summary()
        ms = material_summary(v.actors)
        if not t or not t["parts"]:
            self.mesh_stats.setText("This model has no polygon surfaces to analyse (points or lines only).")
            return
        rows = [("Triangles", f"{t['tris']:,}"),
                ("Vertices", f"{t['verts']:,}  ({t['unique_pos']:,} at unique positions)"),
                ("Parts (draw calls here)", f"{ms['parts']:,}"
                 + (f"  ({ms['visible']:,} visible)" if ms["visible"] != ms["parts"] else "")),
                ("Distinct materials", f"{ms['materials']:,}  (an engine needs at least this many draw calls)"),
                ("Loose vertices", f"{t['loose']:,}  (used by no triangle)"),
                ("Vertices sharing a position", f"{t['dup_verts']:,}  (normal and UV seams count)"),
                ("Separate pieces", f"{t['pieces']:,}"),
                ("Open edges", f"{t['boundary_edges']:,}"),
                ("Non-manifold edges", f"{t['nonman_edges']:,}")]
        html_rows = "".join(f"<tr><td style='padding-right:10px'>{a}</td><td><b>{b}</b></td></tr>" for a, b in rows)
        verdict = ("Closed and consistent (watertight)." if t["watertight"] else
                   "Not watertight: it has open or non-manifold edges, or inconsistent winding.")
        self.mesh_stats.setText(f"<table>{html_rows}</table>")
        for k, lab in self.mesh_count_labels.items():
            lab.setText(f"{t['n_' + k]:,}")
        self.mesh_note.setText(verdict + (f" {t['inverted_pieces']} closed piece(s) face inwards." if t["inverted_pieces"] else ""))

    def _measure_sync(self):
        if not hasattr(self, "ms_result"):
            return
        v = self.viewer
        for w, val in ((self.ms_src, v.unit_src), (self.ms_disp, v.unit_disp)):
            w.blockSignals(True)
            w.setCurrentIndex(max(0, w.findData(val)))
            w.blockSignals(False)
        for w, val in ((self.ms_mode, v.measure_on), (self.sec_on, v.section_on),
                       (self.ms_dims, v.show_dims), (self.ms_snap, v.measure_snap)):
            w.blockSignals(True)
            w.setChecked(bool(val))
            w.blockSignals(False)
        has = bool(v.actors)
        self.ms_calc.setEnabled(has)
        self.ms_clear.setEnabled(has and bool(v._meas_pts))
        k = unit_scale(v.unit_src, v.unit_disp)
        u = v.unit_disp
        r = v._measure_result
        if not has:
            self.ms_result.setText("Open a model to measure it.")
        elif r is None:
            self.ms_result.setText("Press the button above to measure the visible parts.")
        else:
            d = (np.asarray(r["aabb_max"]) - np.asarray(r["aabb_min"])) * k
            o = np.asarray(r["obb"]) * k
            f = {kk: ff for kk, _l, ff in UNITS}
            if r["volume"] is not None:
                m3 = r["volume"] * f.get(v.unit_src, 1.0) ** 3
                vol = f"{fmt_num(r['volume'] * k ** 3)} {u}³  (≈ {fmt_num(m3 * 1000.0)} litres)"
                if r["open_parts"]:
                    vol += f"<br><i>{r['open_parts']} open part(s) are not counted</i>"
            else:
                vol = "not available: no part is closed (watertight)"
            c = np.asarray(r["com"]) * k
            rows = [("Size (x × y × z)", f"{fmt_num(d[0])} × {fmt_num(d[1])} × {fmt_num(d[2])} {u}"),
                    ("Oriented box", f"{fmt_num(o[0])} × {fmt_num(o[1])} × {fmt_num(o[2])} {u}"),
                    ("Surface area", f"{fmt_num(r['area'] * k * k)} {u}²"),
                    ("Volume", vol),
                    ("Centre of mass" + ("" if r["com_kind"] == "volume" else " (of the surface)"),
                     f"{fmt_num(c[0])}, {fmt_num(c[1])}, {fmt_num(c[2])} {u}")]
            self.ms_result.setText("<table>" + "".join(
                f"<tr><td style='padding-right:10px'>{a}</td><td><b>{b}</b></td></tr>" for a, b in rows) + "</table>")
        ro = v.measure_readout()
        if not ro:
            self.ms_readout.setText("Turn on measure mode, then click points on the model." if not v.measure_on
                                    else "Click a point on the model.")
        elif ro["n"] == 1:
            self.ms_readout.setText("Point A set. Click a second point.")
        else:
            dl = np.abs(ro["delta"]) * k
            t = (f"A → B: <b>{fmt_num(ro['ab'] * k)} {u}</b><br>"
                 f"Δx {fmt_num(dl[0])}  ·  Δy {fmt_num(dl[1])}  ·  Δz {fmt_num(dl[2])} {u}")
            if "angle" in ro:
                t += (f"<br>B → C: <b>{fmt_num(ro['bc'] * k)} {u}</b>"
                      f"<br>Angle at B (A–B–C): <b>{ro['angle']:.1f}°</b>")
            self.ms_readout.setText(t)

    def _lod_sync(self):
        if not hasattr(self, "lod_box"):
            return
        v = self.viewer
        busy = v._lod_task is not None
        self.lod_btn.setEnabled(bool(v.actors) and not busy and v._lod_sets is None)
        self.lod_state.setText(v.lod_status if v.actors else "Open a model to preview its levels of detail.")
        self.lod_box.blockSignals(True)
        self.lod_box.clear()
        self.lod_box.addItem("Original", 0)
        if v._lod_sets:
            for lvl, _r in LOD_LEVELS:
                if lvl in v._lod_sets:
                    self.lod_box.addItem(f"{lvl}% of the triangles", lvl)
        self.lod_box.setCurrentIndex(max(0, self.lod_box.findData(v._lod_level)))
        self.lod_box.blockSignals(False)
        self.lod_box.setEnabled(bool(v._lod_sets) and not busy)
        if v._lod_sets and v._lod_orig_counts[0]:
            t0, v0 = v._lod_orig_counts
            rows = [("Original", f"{t0:,}", f"{v0:,}", "100%")]
            note = ""
            for lvl, _r in LOD_LEVELS:
                inf = v._lod_info.get(lvl)
                if inf:
                    rows.append((f"{lvl}% level", f"{inf['tris']:,}", f"{inf['verts']:,}", f"{100.0 * inf['tris'] / t0:.0f}%"))
                    if not inf["tcoords"]:
                        note = "<br><i>Some parts lost their UVs in simplification.</i>"
            self.lod_table.setText("<table><tr><td style='padding-right:12px'></td><td style='padding-right:12px'><b>Triangles</b></td>"
                                   "<td style='padding-right:12px'><b>Vertices</b></td><td><b>Kept</b></td></tr>"
                                   + "".join(f"<tr><td style='padding-right:12px'>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>"
                                             for a, b, c, d in rows) + "</table>" + note)
        else:
            self.lod_table.setText("")

    def _selected_rows(self) -> list:
        return sorted(self.parts.row(i) for i in self.parts.selectedItems())

    def _part_toggled(self, item):
        on = item.checkState() == Qt.Checked
        rows = self._selected_rows()
        if len(rows) > 1 and self.parts.row(item) in rows:     # ticking one of several selected parts ticks them all
            self._set_selected(on)
            return
        self.viewer.set_part_visible(self.parts.row(item), on)

    def _set_selected(self, on: bool):
        rows = self._selected_rows()
        if not rows:
            self.viewer.message.emit("Select one or more parts first (Shift-click or Ctrl-click)")
            return
        self.parts.blockSignals(True)
        for r in rows:
            self.parts.item(r).setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.parts.blockSignals(False)
        self.viewer.set_parts_visible(rows, on)

    def _toggle_selected(self):
        """Space: if every selected part is showing, hide them; otherwise show them all."""
        rows = self._selected_rows()
        self._set_selected(not all(self.parts.item(r).checkState() == Qt.Checked for r in rows))

    def _parts_menu(self, pos):
        if not self.parts.count():
            return
        menu = QMenu(self.parts)
        menu.addAction("Select all", self.parts.selectAll)
        menu.addSeparator()
        menu.addAction("Show selected", lambda: self._set_selected(True))
        menu.addAction("Hide selected", lambda: self._set_selected(False))
        menu.addAction("Isolate selected", self._isolate)
        menu.exec(self.parts.viewport().mapToGlobal(pos))

    def _show_all(self):
        self.viewer.show_all_parts()
        self.refresh()

    def _invert(self):
        self.viewer.invert_parts()
        self.refresh()

    def _isolate(self):
        rows = self._selected_rows()
        if not rows:
            self.viewer.message.emit("Select a part first")
            return
        self.viewer.isolate_parts(rows)
        self.refresh()
        for r in rows:
            self.parts.item(r).setSelected(True)

    def _edit_texture_ai(self):
        row = self.tex_list.currentRow()
        if not (0 <= row < len(self._textures)):
            return
        from texture_ai import TextureAIDialog
        dlg = TextureAIDialog(self, self.viewer, self._textures[row])
        dlg.setAttribute(Qt.WA_DeleteOnClose)               # Qt owns it (parent = this panel); it stays open while you work
        dlg.show()

    def _texture_trellis(self):
        if not self.viewer.actors:
            self.viewer.message.emit("Open a model first")
            return
        from texture_ai import TrellisTextureDialog
        dlg = TrellisTextureDialog(self, self.viewer)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.show()

    def _upscale_textures(self):
        if not self._textures:
            self.viewer.message.emit("This model has no textures to upscale")
            return
        from texture_ai import BatchUpscaleDialog
        dlg = BatchUpscaleDialog(self, self.viewer, list(self._textures))
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.show()

    def _open_texture(self, item):
        row = self.tex_list.row(item)
        if not (0 <= row < len(self._textures)):
            return
        e = self._textures[row]
        arr = texture_to_array(e["tex"], 1024)
        if arr is None:
            self.viewer.message.emit("That texture's pixels can't be read")
            return
        size = f"{e['size'][0]}×{e['size'][1]}" if e["size"] else ""
        TexturePreview(self, e["role"], arr, f"{e['role']}  ·  {size}  ·  {arr.shape[2]} channel(s)").exec()


class TagsDialog(QDialog):
    """Edit the tags of one or several files. Shows the tags every selected file shares; files keep their own extra tags."""

    def __init__(self, parent, count: int, shared: list, known: list):
        super().__init__(parent)
        self.setWindowTitle("Tags")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        what = "this file" if count == 1 else f"all {count} selected files"
        lay.addWidget(QLabel(f"Tags for {what} (separate with commas):"))
        self.edit = QLineEdit(", ".join(shared))
        self.edit.setPlaceholderText("rock, hard surface, wip …")
        self.edit.setClearButtonEnabled(True)
        lay.addWidget(self.edit)
        if count > 1:
            note = QLabel("Only tags shared by every selected file are shown. Other tags on each file are kept.")
            note.setWordWrap(True)
            note.setObjectName("barLabel")
            lay.addWidget(note)
        if known:
            lay.addWidget(QLabel("Existing tags (double-click to add):"))
            self.known = QListWidget()
            self.known.setMaximumHeight(120)
            for t, n in known:
                self.known.addItem(f"{t}   ({n})")
                self.known.item(self.known.count() - 1).setData(Qt.UserRole, t)
            self.known.itemDoubleClicked.connect(self._add_known)
            lay.addWidget(self.known)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.edit.setFocus()

    def _add_known(self, item):
        t = item.data(Qt.UserRole)
        have = [x.strip() for x in self.edit.text().split(",") if x.strip()]
        if t.lower() not in [h.lower() for h in have]:
            have.append(t)
        self.edit.setText(", ".join(have))

    def tags(self) -> list:
        return [x for x in self.edit.text().split(",")]



class TransferDialog(QDialog):
    """Choose the folder to copy or move files to: type or browse, or pick one of the folders used last."""

    def __init__(self, parent, move: bool, count: int, recent: list, start: str, companions: bool):
        super().__init__(parent)
        verb = "Move" if move else "Copy"
        self.setWindowTitle(f"{verb} to")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        what = "the selected file" if count == 1 else f"the {count} selected files"
        lay.addWidget(QLabel(f"{verb} {what} to this folder:"))
        row = QHBoxLayout()
        self.edit = QLineEdit(start)
        self.edit.setClearButtonEnabled(True)
        row.addWidget(self.edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        lay.addLayout(row)
        self.recent = QListWidget()
        if recent:
            lay.addWidget(QLabel("Folders used before (double-click to choose):"))
            self.recent.setMaximumHeight(130)
            for p in recent:
                self.recent.addItem(p)
            self.recent.itemClicked.connect(lambda it: self.edit.setText(it.text()))
            self.recent.itemDoubleClicked.connect(lambda it: (self.edit.setText(it.text()), self._ok()))
            lay.addWidget(self.recent)
        self.companions_box = QCheckBox("Include the files a model needs (an OBJ's .mtl and textures, a glTF's .bin and images)")
        self.companions_box.setChecked(companions)
        lay.addWidget(self.companions_box)
        note = QLabel("Nothing is overwritten: a model whose name is taken gets a number. "
                      "Files that other models also use are copied, not moved away from them. Local drives only.")
        note.setWordWrap(True)
        note.setObjectName("barLabel")
        lay.addWidget(note)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText(verb)
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.edit.setFocus()
        self.edit.selectAll()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", self.edit.text().strip() or "")
        if d:
            self.edit.setText(d)

    def _ok(self):
        if not os.path.isdir(self.folder()):
            QMessageBox.warning(self, self.windowTitle(), "That folder does not exist.")
            return
        self.accept()

    def folder(self) -> str:
        return os.path.normpath(self.edit.text().strip().strip('"')) if self.edit.text().strip() else ""

    def include_companions(self) -> bool:
        return self.companions_box.isChecked()


class BatchRenameDialog(QDialog):
    """Rename several files with a pattern. Every old and new name is listed; the Rename button stays off
    while any name has a problem."""

    def __init__(self, parent, paths: list, pattern: str = "[name]_###"):
        super().__init__(parent)
        import fileops
        self._fileops = fileops
        self.paths = list(paths)
        self.items: list = []
        self.setWindowTitle("Batch rename")
        self.setMinimumSize(620, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Rename the {len(paths)} selected files, in the order shown in the gallery."))
        form = QFormLayout()
        self.pattern = QLineEdit(pattern)
        self.pattern.setClearButtonEnabled(True)
        form.addRow("Pattern", self.pattern)
        self.first = QSpinBox()
        self.first.setRange(0, 999999)
        self.first.setValue(1)
        form.addRow("Start at", self.first)
        lay.addLayout(form)
        hint = QLabel("# is a number: ### gives 001, 002 …   [name] is the file's current name.   "
                      "Extensions are kept.   Example: chair_## or [name]_final")
        hint.setWordWrap(True)
        hint.setObjectName("barLabel")
        lay.addWidget(hint)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Current name", "New name", "Problem"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.box.button(QDialogButtonBox.Ok).setText("Rename")
        self.box.accepted.connect(self.accept)
        self.box.rejected.connect(self.reject)
        lay.addWidget(self.box)
        self.pattern.textChanged.connect(self._update)
        self.first.valueChanged.connect(self._update)
        self._update()
        self.pattern.setFocus()
        self.pattern.selectAll()

    def _update(self):
        self.items = self._fileops.plan_batch_rename(self.paths, self.pattern.text(), self.first.value())
        self.table.setRowCount(len(self.items))
        bad = changed = 0
        for r, it in enumerate(self.items):
            cells = (os.path.basename(it.src), it.name if it.changed or it.problem else "(unchanged)", it.problem)
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if it.problem:
                    cell.setForeground(QColor("#e8913a"))
                elif not it.changed:
                    cell.setForeground(QColor("#808080"))
                self.table.setItem(r, c, cell)
            bad += bool(it.problem)
            changed += bool(it.changed) and not it.problem
        if bad:
            self.status.setText(f"{bad} name{'s' if bad != 1 else ''} can't be used. Fix the pattern to continue.")
        elif not changed:
            self.status.setText("No file would change name.")
        else:
            self.status.setText(f"{changed} file{'s' if changed != 1 else ''} will be renamed.")
        self.box.button(QDialogButtonBox.Ok).setEnabled(not bad and bool(changed))

    def pattern_text(self) -> str:
        return self.pattern.text()

    def pairs(self) -> list:
        return [(it.src, it.dst) for it in self.items if it.changed and not it.problem]
