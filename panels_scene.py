"""Gleek3Deek side panels: the model info panel, the scene and display options panel and the parts list.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget
from PySide6.QtWidgets import QAbstractItemView
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator, QVBoxLayout, QWidget
from PySide6.QtCore import Signal
from analysis import _fmt_len


def part_tree_plan(paths: list) -> list:
    """Where each part sits in the Parts tree: for part number i, (groups, label) where `groups` is the tuple of node names
    it hangs under and `label` is the node name to show for it (None keeps the part's own name). `paths` has, per part, the
    names of the file's nodes from the top down to the node that holds it (an empty or missing path means no hierarchy).
    A node holding one part is shown as that part; a node holding several becomes a group of its own."""
    paths = [tuple(p) if p else () for p in paths]
    held = {}
    for p in paths:
        if p:
            held[p] = held.get(p, 0) + 1
    plan = []
    for p in paths:
        if not p:
            plan.append(((), None))
        elif held[p] == 1:
            plan.append((p[:-1], p[-1]))
        else:
            plan.append((p, None))
    return plan


class PartsList(QTreeWidget):
    """The parts tree. Parts the file keeps under named nodes hang under groups (a car under its wheels, doors, ...); a
    file without a hierarchy is a plain list. Shift/Ctrl-click select several parts or whole groups; Space (or Enter) shows
    or hides all the selected parts; a group's tick box shows or hides everything under it."""
    toggle_selected = Signal()
    ROLE_PART = Qt.UserRole
    ROLE_KEY = Qt.UserRole + 1

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHeaderHidden(True)
        self.setIndentation(16)
        self.setUniformRowHeights(True)
        self._leaf: list = []

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter) and self.selected_rows():
            self.toggle_selected.emit()
            return
        super().keyPressEvent(e)

    # ----- building
    def set_parts(self, entries: list):
        """entries: one dict per part, in actor order: name (may be empty), info, icon (QIcon or None), checked, path."""
        was_open = set()
        it = QTreeWidgetItemIterator(self)
        while it.value():
            n = it.value()
            if n.data(0, self.ROLE_PART) == -1 and n.isExpanded():
                was_open.add(n.data(0, self.ROLE_KEY))
            it += 1
        first = not self.topLevelItemCount()
        self.clear()
        self._leaf = [None] * len(entries)
        plan = part_tree_plan([e.get("path") for e in entries])
        groups = {}
        for i, (e, (chain, label)) in enumerate(zip(entries, plan)):
            parent = self.invisibleRootItem()
            for d in range(len(chain)):
                key = tuple(chain[:d + 1])
                g = groups.get(key)
                if g is None:
                    g = QTreeWidgetItem(parent)
                    g.setText(0, chain[d])
                    g.setData(0, self.ROLE_PART, -1)
                    g.setData(0, self.ROLE_KEY, key)
                    g.setFlags(g.flags() | Qt.ItemIsUserCheckable)
                    g.setCheckState(0, Qt.Checked)
                    groups[key] = g
                parent = g
            leaf = QTreeWidgetItem(parent)
            text = f"{label or e.get('name') or 'Part %d' % (i + 1)}  \u00b7  {e['info']}"
            leaf.setText(0, text)
            if e.get("icon") is not None:
                leaf.setIcon(0, e["icon"])
            leaf.setData(0, self.ROLE_PART, i)
            leaf.setFlags(leaf.flags() | Qt.ItemIsUserCheckable)
            leaf.setCheckState(0, Qt.Checked if e.get("checked", True) else Qt.Unchecked)
            self._leaf[i] = leaf
        self._group_labels()
        self.sync_groups()
        if groups:
            if first:
                self.expandToDepth(0)
            for key, g in groups.items():
                if key in was_open:
                    g.setExpanded(True)

    def _group_labels(self):
        for g in self._groups():
            n = len(self.leaves(g))
            g.setText(0, f"{g.data(0, self.ROLE_KEY)[-1]}  \u00b7  {n} part{'s' if n != 1 else ''}")

    def _groups(self) -> list:
        out, it = [], QTreeWidgetItemIterator(self)
        while it.value():
            if it.value().data(0, self.ROLE_PART) == -1:
                out.append(it.value())
            it += 1
        return out

    # ----- the list-like interface the panel uses
    def count(self) -> int:
        return len(self._leaf)

    def item(self, row: int):
        return self._leaf[row] if 0 <= row < len(self._leaf) else None

    def row(self, item) -> int:
        v = item.data(0, self.ROLE_PART)
        return -1 if v is None else int(v)

    def currentRow(self) -> int:
        c = self.currentItem()
        return -1 if c is None else self.row(c)

    def setCurrentRow(self, row: int):
        it = self.item(row)
        if it is not None:
            self.setCurrentItem(it)

    def leaves(self, item) -> list:
        if item.data(0, self.ROLE_PART) != -1:
            return [item]
        out = []
        for i in range(item.childCount()):
            out += self.leaves(item.child(i))
        return out

    def selected_rows(self) -> list:
        """The parts that are selected, counting every part under a selected group."""
        rows = set()
        for it in self.selectedItems():
            rows.update(self.row(x) for x in self.leaves(it))
        return sorted(rows)

    def reveal(self, item):
        p = item.parent()
        while p is not None:
            p.setExpanded(True)
            p = p.parent()

    def set_filter(self, text: str):
        """Hide leaves (and groups with no matching leaf left) whose name doesn't contain text. A matching
        group is expanded so the match doesn't need a manual click to reveal; an empty text restores everything
        without touching expand state, so filtering never collapses a group the user had opened on purpose."""
        q = text.strip().lower()
        it = QTreeWidgetItemIterator(self)
        while it.value():
            n = it.value()
            if n.data(0, self.ROLE_PART) != -1:
                n.setHidden(bool(q) and q not in n.text(0).lower())
            it += 1
        for g in self._groups():
            visible = any(not leaf.isHidden() for leaf in self.leaves(g))
            g.setHidden(bool(q) and not visible)
            if q and visible:
                g.setExpanded(True)

    def sync_groups(self):
        """Give every group the tick state of what is under it (ticked, unticked or partly)."""
        was = self.blockSignals(True)
        try:
            for g in reversed(self._groups()):                  # deepest first
                states = {g.child(i).checkState(0) for i in range(g.childCount())}
                g.setCheckState(0, Qt.Checked if states == {Qt.Checked} else
                                Qt.Unchecked if states <= {Qt.Unchecked} else Qt.PartiallyChecked)
        finally:
            self.blockSignals(was)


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
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()                       # View: today's controls. Animation: explode/turn animation, preview and export
        outer.addWidget(self.tabs)
        page = QWidget()
        root = QVBoxLayout(page)
        root.setSpacing(8)
        vsa = QScrollArea()                          # scrolls itself on a short dock instead of pushing the Ground/
        vsa.setWidgetResizable(True)                  # Camera/Display/Screenshot controls (and the tab bar itself,
        vsa.setFrameShape(QFrame.NoFrame)             # since the whole ScenePanel is itself inside a dock-level
        vsa.setWidget(page)                           # scroll area) out of reach -- same fix as the Materials UV tab
        self.tabs.addTab(vsa, "View")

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
        row = QHBoxLayout()
        self.sharp_fade_cb = QCheckBox("Fade with distance")
        self.sharp_fade_cb.setToolTip("Draw the outline darker the farther it is from the camera (the nearest edges keep the full colour).")
        self.sharp_fade_cb.toggled.connect(viewer.set_sharp_fade)
        self.sharp_fade_k = QSlider(Qt.Horizontal)
        self.sharp_fade_k.setRange(5, 95)
        self.sharp_fade_k.setToolTip("How dark the farthest edges get.")
        self.sharp_fade_k.valueChanged.connect(lambda k: (self.sharp_fade_label.setText(f"{k} %"), viewer.set_sharp_fade_strength(k)))
        self.sharp_fade_label = QLabel("60 %")
        self.sharp_fade_label.setMinimumWidth(36)
        row.addWidget(self.sharp_fade_cb)
        row.addWidget(self.sharp_fade_k, 1)
        row.addWidget(self.sharp_fade_label)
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
        import turntable as T
        sh = QGridLayout()
        sh.addWidget(QLabel("Shape"), 0, 0)
        self.shot_shape = QComboBox()
        for key, label, _r in T.ASPECTS:
            self.shot_shape.addItem("Whole viewport" if key == "view" else label, key)
        self.shot_shape.setToolTip("The shape a screenshot is cut to (the middle of the viewport). An outline over the viewport shows what is kept. "
                                   "The Animation tab uses the same shape.")
        self.shot_shape.currentIndexChanged.connect(self._shot_changed)
        sh.addWidget(self.shot_shape, 0, 1)
        self.shot_dim_cb = QCheckBox("Dim outside the outline")
        self.shot_dim_cb.setToolTip("Darken the part of the viewport a screenshot leaves out. It is only a guide: it never appears in a picture.")
        self.shot_dim_cb.toggled.connect(self._shot_changed)
        sh.addWidget(self.shot_dim_cb, 1, 1)
        sh.addWidget(QLabel("Long side"), 2, 0)
        self.shot_long = QSpinBox()
        self.shot_long.setRange(0, 8192)
        self.shot_long.setSingleStep(120)
        self.shot_long.setSuffix(" px")
        self.shot_long.setSpecialValueText("as drawn (uses Size above)")
        self.shot_long.setToolTip("The longer side of the finished picture. 0 keeps the size the Size setting gives.")
        self.shot_long.valueChanged.connect(self._shot_changed)
        sh.addWidget(self.shot_long, 2, 1)
        self.shot_pt_cb = QCheckBox("Path-traced view  (F9)")
        self.shot_pt_cb.setToolTip("The same switch as F9 and the View menu: screenshots are path-traced while it is on.")
        self.shot_pt_cb.toggled.connect(self._shot_pt_toggled)
        sh.addWidget(self.shot_pt_cb, 3, 1)
        sh.addWidget(QLabel("Samples"), 4, 0)
        self.shot_spp_box = QComboBox()
        for n in T.SHOT_SAMPLES:
            self.shot_spp_box.addItem("Automatic (256, 512 with glass)" if n == 0 else f"{n} samples", n)
        self.shot_spp_box.setToolTip("How many path-traced samples per pixel a screenshot is rendered with. More is smoother and slower. "
                                     "It does not change the live view's quality setting.")
        self.shot_spp_box.currentIndexChanged.connect(self._shot_changed)
        sh.addWidget(self.shot_spp_box, 4, 1)
        root.addLayout(sh)
        row = QHBoxLayout()
        for text, fn in (("Save screenshot…  (F12)", viewer.save_screenshot),
                         ("Copy to clipboard  (Ctrl+C)", viewer.copy_screenshot)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        root.addLayout(row)

        root.addStretch(1)
        from panels_animation import AnimationPanel
        self.anim = AnimationPanel(viewer)
        self.tabs.addTab(self.anim, "Animation")
        for act in (viewer.act_grid, viewer.act_edges, viewer.act_sharp, viewer.act_ortho, viewer.act_turntable):
            act.toggled.connect(self.sync)             # keep in step when a key is used instead
        self.sync()
        viewer._shot_listeners.append(self._shot_sync)
        act_pt = getattr(viewer, "act_pt", None)
        if act_pt is not None:
            from PySide6.QtCore import QTimer
            act_pt.toggled.connect(lambda *_: QTimer.singleShot(0, self._shot_sync))       # after the view has finished switching
        self._shot_sync()

    def _shot_sync(self):
        v = self.viewer
        for w, val in ((self.shot_shape, v.shot_aspect), (self.shot_spp_box, v.shot_spp)):
            w.blockSignals(True)
            w.setCurrentIndex(max(0, w.findData(val)))
            w.blockSignals(False)
        self.shot_dim_cb.blockSignals(True)
        self.shot_dim_cb.setChecked(bool(v.shot_dim))
        self.shot_dim_cb.blockSignals(False)
        self.shot_long.blockSignals(True)
        self.shot_long.setValue(int(v.shot_long))
        self.shot_long.blockSignals(False)
        on = bool(getattr(v, "pt_on", False))
        self.shot_pt_cb.blockSignals(True)
        self.shot_pt_cb.setChecked(on)
        self.shot_pt_cb.blockSignals(False)
        self.shot_spp_box.setEnabled(on)                       # samples only matter for a path-traced picture
        self.shot_spp_box.setToolTip("How many path-traced samples per pixel a screenshot is rendered with. More is smoother and slower. "
                                     "It does not change the live view's quality setting."
                                     + ("" if on else "\nTurn on the path-traced view (F9) to use this."))

    def _shot_pt_toggled(self, on: bool):
        act = getattr(self.viewer, "act_pt", None)
        if act is not None:
            act.setChecked(bool(on))                           # the view's own switch: it says why if it cannot turn on

    def _shot_changed(self, *_):
        self.viewer.set_shot_options(aspect=self.shot_shape.currentData(), dim=self.shot_dim_cb.isChecked(),
                                     long_side=self.shot_long.value(), spp=self.shot_spp_box.currentData())

    def show_animation(self):
        self.tabs.setCurrentWidget(self.anim)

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
        for w, val in ((self.sharp_fade_cb, v.sharp_fade()), (self.sharp_fade_k, v.sharp_fade_strength())):
            w.blockSignals(True)
            w.setChecked(val) if hasattr(w, "setChecked") else w.setValue(val)
            w.blockSignals(False)
        self.sharp_fade_label.setText(f"{v.sharp_fade_strength()} %")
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
