"""Gleek3Deek side panels: the model info panel, the scene and display options panel and the parts list.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QPushButton, QSlider
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QListWidget, QVBoxLayout, QWidget
from PySide6.QtCore import Signal
from analysis import _fmt_len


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
        self.sharp_cb = QCheckBox("Sharp edges (outline of creases and borders)")
        self.sharp_cb.toggled.connect(viewer.act_sharp.setChecked)
        root.addWidget(self.sharp_cb)
        row = QHBoxLayout()
        row.addWidget(QLabel("Crease angle"))
        self.sharp_angle = QSlider(Qt.Horizontal)
        self.sharp_angle.setRange(5, 85)
        self.sharp_angle.setToolTip("An edge is drawn where the surface bends by more than this many degrees.\n"
                                    "Lower: more edges (curved surfaces get outlined too). Higher: only the sharpest corners.")
        self.sharp_angle.valueChanged.connect(self._sharp_angle_changed)
        self.sharp_angle_label = QLabel("30°")
        self.sharp_angle_label.setMinimumWidth(36)
        self.sharp_color_btn = QPushButton("Colour…")
        self.sharp_color_btn.clicked.connect(self._pick_sharp_color)
        row.addWidget(self.sharp_angle, 1)
        row.addWidget(self.sharp_angle_label)
        row.addWidget(self.sharp_color_btn)
        root.addLayout(row)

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
        for act in (viewer.act_grid, viewer.act_edges, viewer.act_sharp, viewer.act_ortho, viewer.act_turntable):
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
        self.sharp_cb.blockSignals(True)
        self.sharp_cb.setChecked(v.sharp_on())
        self.sharp_cb.blockSignals(False)
        self.sharp_angle.blockSignals(True)
        self.sharp_angle.setValue(v.sharp_angle())
        self.sharp_angle.blockSignals(False)
        self.sharp_angle_label.setText(f"{v.sharp_angle()}°")
        self.sharp_color_btn.setStyleSheet(f"border-left: 14px solid {v.sharp_color()};")
        self.fov.blockSignals(True)
        self.fov.setValue(int(round(v.fov)))
        self.fov.blockSignals(False)
        self.fov_label.setText(f"{int(round(v.fov))}°")
        self.scale_box.blockSignals(True)
        self.scale_box.setCurrentIndex(SHOT_SCALES.index(v.shot_scale) if v.shot_scale in SHOT_SCALES else 1)
        self.scale_box.blockSignals(False)

    def _sharp_angle_changed(self, deg: int):
        self.sharp_angle_label.setText(f"{deg}°")
        self.viewer.set_sharp_angle(deg)

    def _pick_sharp_color(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog
        c = QColorDialog.getColor(QColor(self.viewer.sharp_color()), self, "Colour of the sharp edges")
        if c.isValid():
            self.viewer.set_sharp_color(c.name())
            self.sync()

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
                 ("normals", "Normals (red = back faces)"), ("emissive", "Emissive (glow map)"),
                 ("lines_see", "Outline only (see-through)"), ("lines_fill", "Outline only (hidden lines)")]
OUTLINE_MODES = ("lines_see", "lines_fill")
