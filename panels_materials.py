"""Gleek3Deek Materials & parts panel (textures, UV, mesh, measure, LOD) and the texture preview.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QPushButton, QSlider, QTabWidget
from PySide6.QtWidgets import QScrollArea, QDoubleSpinBox, QSpinBox
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget
from PySide6.QtWidgets import QColorDialog, QMenu, QProgressBar
import cad_materials as CM
from formats import _cells, human_size
from analysis import DENSITIES, LOD_LEVELS, MESH_TESTS, UNITS, mass_g, UV_HEAT_DEFAULTS, UV_HEAT_MODES, UV_ISLAND_TESTS, UV_ISLAND_MAX_TRIS, UV_TESTS, collect_textures, fmt_num, material_summary, texture_channel_rgb, texture_facts, texture_fingerprint, texture_to_array, unit_scale
from panels_scene import PartsList, VIEW_CHANNELS
from viewer_explode import STYLES as EXPLODE_STYLES
from panels_widgets import CollapsibleSection, NoteLabel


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


class ImportTexturePreviewDialog(QDialog):
    """Before/after check before committing 'Import texture…': the part's current look next to the picked picture,
    so a wrong pick (or a picture with the wrong orientation or scale) is caught before it's applied to the model."""

    def __init__(self, parent, role: str, current: np.ndarray | None, new: np.ndarray, filename: str):
        super().__init__(parent)
        self.setWindowTitle(f"Import texture: {role}")
        self.setMinimumSize(560, 420)
        root = QVBoxLayout(self)
        info = QLabel(f"{role}  ·  replacing with {filename}  ({new.shape[1]} × {new.shape[0]})")
        info.setObjectName("barLabel")
        info.setWordWrap(True)
        root.addWidget(info)
        pics = QHBoxLayout()
        for title, arr in (("Current", current), ("New", new)):
            col = QVBoxLayout()
            lab = QLabel(title)
            lab.setAlignment(Qt.AlignCenter)
            col.addWidget(lab)
            view = QLabel()
            view.setAlignment(Qt.AlignCenter)
            view.setMinimumSize(240, 240)
            if arr is not None:
                pm = QPixmap.fromImage(_rgb_to_qimage(texture_channel_rgb(arr, "rgb")))
                view.setPixmap(pm.scaled(420, 420, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            else:
                view.setText("(no current texture)")
                view.setObjectName("barLabel")
            col.addWidget(view, 1)
            pics.addLayout(col, 1)
        root.addLayout(pics, 1)
        btns = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("Apply")
        apply_btn.setDefault(True)
        apply_btn.clicked.connect(self.accept)
        btns.addStretch(1)
        btns.addWidget(cancel_btn)
        btns.addWidget(apply_btn)
        root.addLayout(btns)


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
        self._tex_import_applied: list = []          # undo list for "Import texture…" (see texture_ai.apply_texture)
        self._tex_import_actors_id = None             # id(viewer.actors) the undo list above applies to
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
        self.parts_filter = QLineEdit()
        self.parts_filter.setPlaceholderText("Filter parts by name…")
        self.parts_filter.setClearButtonEnabled(True)
        self.parts_filter.setToolTip("Show only parts (and the groups holding them) whose name matches")
        pl.addWidget(self.parts_filter)
        self.parts = PartsList()
        self.parts_filter.textChanged.connect(self.parts.set_filter)
        self.parts.itemChanged.connect(self._part_toggled)
        self.parts.itemSelectionChanged.connect(self._parts_selected)
        viewer.part_picked.connect(self._on_part_picked)
        self.parts.toggle_selected.connect(self._toggle_selected)
        self.parts.setContextMenuPolicy(Qt.CustomContextMenu)
        self.parts.customContextMenuRequested.connect(self._parts_menu)
        pl.addWidget(self.parts, 1)
        self.part_props = QLabel("")
        self.part_props.setObjectName("barLabel")
        self.part_props.setWordWrap(True)
        self.part_props.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.part_props.setMinimumHeight(60)
        self.part_props.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        pl.addWidget(self.part_props)
        self._parts_props_sync()
        for buttons in ((("Show all", self._show_all), ("Invert", self._invert), ("Isolate selected", self._isolate)),
                        (("Show selected", lambda: self._set_selected(True)),
                         ("Hide selected", lambda: self._set_selected(False)))):
            row = QHBoxLayout()
            for text, fn in buttons:
                b = QPushButton(text)
                b.clicked.connect(fn)
                row.addWidget(b)
            pl.addLayout(row)
        sec_mat = CollapsibleSection('Default material', 'parts_defmat', viewer.settings, expanded=True,
                                     tip="The material used for parts that came with none")
        mrow = QHBoxLayout()
        self.defmat = QComboBox()
        self.defmat.addItem("Automatic (aluminium for CAD)", "auto")
        self.defmat.addItem("As loaded (plain grey-blue)", "none")
        for p_ in CM.PRESETS:
            self.defmat.addItem(p_.label, p_.key)
        self.defmat.setToolTip("The material for parts that came with none: CAD files (STEP, IGES, BREP), STL, PLY and plain OBJ. "
                               "Chosen for clear highlights and clean edges, and for the path tracer's denoiser. "
                               "Parts that have their own material are not changed.")
        self.defmat.currentIndexChanged.connect(self._defmat_changed)
        self.defmat_colour = QPushButton("Colour…")
        self.defmat_colour.setMaximumWidth(80)
        self.defmat_colour.setToolTip("The colour of the paint or plastic. Pure black and white are avoided, as they flatten the shading.")
        self.defmat_colour.clicked.connect(self._defmat_pick_colour)
        mrow.addWidget(self.defmat, 1)
        mrow.addWidget(self.defmat_colour)
        sec_mat.body_layout.addLayout(mrow)
        pl.addWidget(sec_mat)

        sec_pmat = CollapsibleSection('Material (selected part)', 'parts_matedit', viewer.settings, expanded=False,
                                      tip="Override the colour, metallic and roughness of the selected part(s) by hand")
        pmc = sec_pmat.body_layout
        self.mat_hint = QLabel("Select one or more parts above to edit their material.")
        self.mat_hint.setObjectName("barLabel")
        self.mat_hint.setWordWrap(True)
        pmc.addWidget(self.mat_hint)
        mcrow = QHBoxLayout()
        mcrow.addWidget(QLabel("Colour"))
        mcrow.addStretch(1)
        self.mat_colour = QPushButton("Colour…")
        self.mat_colour.setMaximumWidth(80)
        self.mat_colour.setToolTip("The part's base colour (tints its texture too, if it has one).")
        self.mat_colour.clicked.connect(self._mat_pick_colour)
        mcrow.addWidget(self.mat_colour)
        pmc.addLayout(mcrow)
        mrow_metal = QHBoxLayout()
        mrow_metal.addWidget(QLabel("Metallic"))
        self.mat_metal = QSlider(Qt.Horizontal)
        self.mat_metal.setRange(0, 100)
        self.mat_metal.setToolTip("0 = dielectric (plastic, paint, wood…), 100 = bare metal.")
        self.mat_metal_label = QLabel("0 %")
        self.mat_metal_label.setMinimumWidth(40)
        self.mat_metal.valueChanged.connect(self._mat_slider_changed)
        mrow_metal.addWidget(self.mat_metal, 1)
        mrow_metal.addWidget(self.mat_metal_label)
        pmc.addLayout(mrow_metal)
        mrow_rough = QHBoxLayout()
        mrow_rough.addWidget(QLabel("Roughness"))
        self.mat_rough = QSlider(Qt.Horizontal)
        self.mat_rough.setRange(0, 100)
        self.mat_rough.setToolTip("0 = mirror-smooth, 100 = fully matte.")
        self.mat_rough_label = QLabel("0 %")
        self.mat_rough_label.setMinimumWidth(40)
        self.mat_rough.valueChanged.connect(self._mat_slider_changed)
        mrow_rough.addWidget(self.mat_rough, 1)
        mrow_rough.addWidget(self.mat_rough_label)
        pmc.addLayout(mrow_rough)
        self.mat_reset = QPushButton("Reset to loaded")
        self.mat_reset.setToolTip("Put back the colour, metallic and roughness the selected part(s) had before you changed them here.")
        self.mat_reset.setEnabled(False)
        self.mat_reset.clicked.connect(self._mat_reset)
        pmc.addWidget(self.mat_reset)
        pmat_hint = QLabel("Applies to every selected part. Always affects path-traced renders; affects the shaded "
                           "view only when Environment → Surface lighting is set to “PBR materials”. Changing the "
                           "Default material above replaces this on a part that came with no material of its own.")
        pmat_hint.setObjectName("barLabel")
        pmat_hint.setWordWrap(True)
        pmc.addWidget(pmat_hint)
        pl.addWidget(sec_pmat)
        self._mat_timer = QTimer(self)
        self._mat_timer.setSingleShot(True)
        self._mat_timer.timeout.connect(self._mat_apply)

        sec_exp = CollapsibleSection('Explode', 'parts_explode', viewer.settings, expanded=True,
                                     tip="Move the parts apart from the centre of the model, to look inside an assembly")
        erow = QHBoxLayout()
        erow.addWidget(QLabel("Amount"))
        self.explode_slider = QSlider(Qt.Horizontal)
        self.explode_slider.setRange(0, 100)
        self.explode_slider.setToolTip("Move the parts apart from the centre of the model, to look inside an assembly.\n"
                                       "Hidden parts move too. Measure is turned off while the parts are apart.")
        self.explode_label = QLabel("0 %")
        self.explode_label.setMinimumWidth(40)
        self.explode_slider.valueChanged.connect(self._explode_changed)
        erow.addWidget(self.explode_slider, 1)
        erow.addWidget(self.explode_label)
        sec_exp.body_layout.addLayout(erow)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Style"))
        self.explode_style = QComboBox()
        for key, label in EXPLODE_STYLES:
            self.explode_style.addItem(label, key)
        self.explode_style.setToolTip("Radial: every part moves away from the centre of the model.\n"
                                      "Along X / Y / Z: parts move only along that axis, like a technical drawing.")
        self.explode_style.currentIndexChanged.connect(lambda _i: viewer.set_explode_style(self.explode_style.currentData()))
        srow.addWidget(self.explode_style, 1)
        sec_exp.body_layout.addLayout(srow)
        self.explode_avoid = QCheckBox("Keep parts from overlapping")
        self.explode_avoid.setToolTip("After moving the parts, push apart any whose boxes still overlap, so a small part comes\n"
                                      "out of the shell around it. Skipped for models with more than 500 parts.")
        self.explode_avoid.toggled.connect(lambda on: viewer.set_explode_avoid(on))
        sec_exp.body_layout.addWidget(self.explode_avoid)
        self.explode_split = QCheckBox("Split parts into pieces")
        self.explode_split.setToolTip("For a model whose parts are each one big mesh (a whole car body, wheels and interior in a few objects):\n"
                                      "every separate piece inside a part is moved on its own, grouped by which side of the part it lies on.\n"
                                      "Ticked automatically for models with fewer than 30 parts. Tick or untick it to choose for this model.")
        self.explode_split.toggled.connect(lambda on: viewer.set_explode_split("on" if on else "off"))
        sec_exp.body_layout.addWidget(self.explode_split)
        pl.addWidget(sec_exp)
        hint = QLabel("Untick a part (or a whole group) to hide it. Click a part to outline it in the view; Shift-click or Ctrl-click "
                      "selects several (Ctrl+A selects all), and Space or the buttons show or hide the whole "
                      "selection. Hidden parts are left out of exports.")
        hint.setObjectName("barLabel")
        hint.setWordWrap(True)
        pl.addWidget(hint)
        self._parts_tab = pw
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

        imp_row = QHBoxLayout()
        self.tex_import = QPushButton("Import texture…")
        self.tex_import.setToolTip("Replace the selected texture with a picture from disk, on every part that uses it. "
                                   "Your model file is never changed; this only changes what Gleek3Deek shows (and what "
                                   "a later export of the model would include).")
        self.tex_import.setEnabled(False)
        self.tex_import.clicked.connect(self._import_texture)
        self.tex_import_revert = QPushButton("Revert import")
        self.tex_import_revert.setToolTip("Put back the texture(s) the last import replaced.")
        self.tex_import_revert.setEnabled(False)
        self.tex_import_revert.clicked.connect(self._revert_import)
        imp_row.addWidget(self.tex_import, 1)
        imp_row.addWidget(self.tex_import_revert)

        def _tex_selected():
            sel = 0 <= self.tex_list.currentRow() < len(self._textures)
            self.tex_ai.setEnabled(sel)
            self.tex_import.setEnabled(sel)
        self.tex_list.itemSelectionChanged.connect(_tex_selected)
        tl.addWidget(self.tex_ai)
        tl.addLayout(imp_row)
        self.tex_up = QPushButton("Upscale textures…")
        self.tex_up.setToolTip("Upscale several of this model's textures with an upscale model from ComfyUI. "
                               "Results are saved as new files; your originals are never changed.")
        self.tex_up.clicked.connect(self._upscale_textures)
        tl.addWidget(self.tex_up)
        self.tex_export = QPushButton("Export textures…")
        self.tex_export.setToolTip("Save every texture in the list above as a full-resolution PNG file in a folder "
                                   "you choose, named by its role. Nothing already there is ever overwritten.")
        self.tex_export.clicked.connect(self._export_textures)
        tl.addWidget(self.tex_export)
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
        sec_gen = CollapsibleSection('Generate UVs and bake colours', 'uv_gen', viewer.settings, expanded=False)
        gl = sec_gen.body_layout
        grow = QHBoxLayout()
        self.uv_gen = QPushButton("Generate UVs…")
        self.uv_gen.setToolTip("Make UVs for parts that have none (STL, PLY, scans, CAD). The result can be checked "
                               "with the UV tests and exported.")
        self.uv_gen.clicked.connect(lambda: viewer.open_uvgen_dialog())
        self.uv_gen_revert = QPushButton("Revert generated UVs")
        self.uv_gen_revert.clicked.connect(lambda: viewer.uvgen_revert())
        grow.addWidget(self.uv_gen)
        grow.addWidget(self.uv_gen_revert)
        gl.addLayout(grow)
        brow = QHBoxLayout()
        self.uv_bake = QPushButton("Bake colours to texture…")
        self.uv_bake.setToolTip("Paint the vertex colours onto the UV layout as a texture (parts with UVs and colours).")
        self.uv_bake.clicked.connect(lambda: viewer.open_bake_dialog())
        self.uv_bake_revert = QPushButton("Revert baked textures")
        self.uv_bake_revert.clicked.connect(lambda: viewer.bake_revert())
        brow.addWidget(self.uv_bake)
        brow.addWidget(self.uv_bake_revert)
        gl.addLayout(brow)
        ul.addWidget(sec_gen)
        self.uv_gen_note = NoteLabel()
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
        sec_heat = CollapsibleSection('Heatmap', 'uv_heat', viewer.settings, expanded=True)
        hl = sec_heat.body_layout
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
        hl.addLayout(hrow)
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
            hl.addLayout(r)
            self.uv_spins[key] = sp
        grow = QHBoxLayout()
        grow.addWidget(QLabel("Grid squares across UV 0–1"))
        self.uv_grid_n = QSpinBox()
        self.uv_grid_n.setRange(1, 64)
        self.uv_grid_n.setValue(8)
        self.uv_grid_n.setToolTip("How many squares the test grid has across one UV tile. Fewer, bigger squares show shape "
                                  "distortion; more, smaller ones show fine detail (letters and numbers appear up to 16).")
        self.uv_grid_n.valueChanged.connect(lambda val: viewer.set_uv_grid(n=val))
        grow.addStretch(1)
        grow.addWidget(self.uv_grid_n)
        hl.addLayout(grow)
        self.uv_grid_equal = QCheckBox("Equal physical size on every part")
        self.uv_grid_equal.setToolTip("Off: every part gets the same grid in UV space, so squares of different sizes mean different "
                                      "texel density. On: each part's grid is scaled so its squares are the same real size on "
                                      "average, which makes the density differences between parts disappear (needs the UV tests run).")
        self.uv_grid_equal.toggled.connect(lambda on: viewer.set_uv_grid(equal=on))
        hl.addWidget(self.uv_grid_equal)
        self.uv_heat_stats = NoteLabel()
        hl.addWidget(self.uv_heat_stats)
        ul.addWidget(sec_heat)
        sec_size = CollapsibleSection('Texture size estimate', 'uv_size', viewer.settings, expanded=True, tip='How big the texture map needs to be for the sharpness you want')
        tl = sec_size.body_layout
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
        tl.addLayout(trow)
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
        tl.addLayout(vrow)
        self.uv_view_note = NoteLabel()
        tl.addWidget(self.uv_view_note)
        self.uv_need = NoteLabel()
        tl.addWidget(self.uv_need)
        ul.addWidget(sec_size)
        sec_tests = CollapsibleSection('Tests (they colour the model and the layout)', 'uv_tests', viewer.settings, expanded=True)
        sl = sec_tests.body_layout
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
            sl.addLayout(row)
            self.uv_checks[key], self.uv_count_labels[key] = cb, cnt
        ul.addWidget(sec_tests)
        sec_disp = CollapsibleSection('Layout display', 'uv_display', viewer.settings, expanded=False)
        dl = sec_disp.body_layout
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
        dl.addWidget(self.uv_tex_cb)
        dl.addWidget(self.uv_tile_cb)
        dl.addWidget(self.uv_wire_cb)
        dl.addWidget(self.uv_below_cb)
        ul.addWidget(sec_disp)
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
        usa = QScrollArea()                          # the tallest tab: scrolls itself, so it no longer sets the height of the
        usa.setWidgetResizable(True)                 # whole panel (which pushed the Parts and Notes buttons off screen)
        usa.setFrameShape(QFrame.NoFrame)
        usa.setWidget(uw)
        self._uv_tab = usa
        self.tabs.addTab(usa, "UV")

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

        sec_lod = CollapsibleSection('Level of detail', 'lod', viewer.settings, expanded=False,
                                     tip="Preview how the model looks with fewer triangles")
        ll = sec_lod.body_layout
        lod_intro = QLabel("Preview how the model looks with fewer triangles. Levels are made from the original, "
                           "one part at a time, in the background.")
        lod_intro.setWordWrap(True)
        ll.addWidget(lod_intro)
        self.lod_ignore_uv = QCheckBox("Ignore UV seams (untextured)")
        self.lod_ignore_uv.setToolTip("Let the simplifier collapse straight through texture seams instead of "
                                     "protecting them, for a cleaner, more even result -- for a collision mesh, a "
                                     "distant LOD or a silhouette level where texture alignment does not matter, "
                                     "or to see how much of this model's trouble under simplification is the seams "
                                     "rather than its topology. These levels come back with no texture mapping.")
        ll.addWidget(self.lod_ignore_uv)
        self.lod_btn = QPushButton("Generate LOD previews (50%, 25%, 10%)")
        self.lod_btn.setToolTip("Not done automatically: simplifying a large model takes a while")
        self.lod_btn.clicked.connect(lambda: viewer.lod_generate(ignore_uv=self.lod_ignore_uv.isChecked()))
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
        lod_hint = QLabel("A level shows the model as it would look after simplifying; it does not change your "
                          "file. Texture seams are kept as borders, so UVs hold up, but very low levels can still "
                          "stretch textures, and a model with a lot of small UV islands can come apart unevenly "
                          "right at those seams. Turn on 'Ignore UV seams' above to let the simplifier collapse "
                          "through them instead; those levels come back untextured. Exports always use the "
                          "original geometry. Switching level clears the UV, mesh and measurement results above, "
                          "because they describe the geometry that was showing.")
        lod_hint.setObjectName("barLabel")
        lod_hint.setWordWrap(True)
        ll.addWidget(lod_hint)
        ml.addWidget(sec_lod)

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
        drow = QHBoxLayout()
        drow.addWidget(QLabel("Density"))
        self.ms_density = QDoubleSpinBox()
        self.ms_density.setRange(0.0, 30.0)
        self.ms_density.setDecimals(3)
        self.ms_density.setSingleStep(0.05)
        self.ms_density.setSuffix(" g/cm³")
        self.ms_density.setSpecialValueText("not set")
        self.ms_density.setToolTip("Gives the mass of a closed part: volume × density. A starting point only: the real part depends on the "
                                   "alloy, the print settings or the infill.")
        self.ms_preset = QComboBox()
        self.ms_preset.addItem("Material…", 0.0)
        for name, d in DENSITIES:
            self.ms_preset.addItem(f"{name} ({d:g})", d)
        self.ms_preset.setToolTip("Typical densities, g/cm³. Choosing one fills in the density.")
        drow.addWidget(self.ms_density, 1)
        drow.addWidget(self.ms_preset, 1)
        sl.addLayout(drow)
        self.ms_density.valueChanged.connect(lambda x: viewer.set_density(x))
        self.ms_preset.activated.connect(lambda i: self.ms_density.setValue(float(self.ms_preset.itemData(i) or 0.0)) if i > 0 else None)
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

        from panels_notes import NotesTab
        self.notes_tab = NotesTab(viewer, lambda: getattr(viewer, "notes_fallback_dir", "") or "")
        self.tabs.addTab(self.notes_tab, "Notes")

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
        self.viewer.parts_pick_on = bool(self.isVisible() and self.tabs.currentWidget() in (self._parts_tab, self.notes_tab))
        self.viewer.uv_tab_active = bool(self.isVisible() and self.tabs.currentWidget() is self._uv_tab)

    def _sync_list_to_view(self):
        """The Parts list's selection is what a Ctrl+click toggles, but the view's selection can be set without it (clicking a
        pinned note selects its part). Make the list match the view first, so Ctrl+click on a selected part deselects it."""
        want = {i for i in getattr(self.viewer, "sel_parts", []) if 0 <= i < len(self.viewer.actors)}
        if want == set(self._selected_rows()):
            return
        self.parts.blockSignals(True)
        self.parts.clearSelection()
        for i in want:
            it = self.parts.item(i)
            if it is not None:
                it.setSelected(True)
        self.parts.blockSignals(False)

    def _on_part_picked(self, idx: int, add: bool):
        if idx < 0:                                      # Ctrl+click on empty space
            self.parts.clearSelection()
            self.viewer.highlight_parts([])              # the view may hold a selection the list does not (set by a note)
            return
        self._sync_list_to_view()
        item = self.parts.item(idx)
        if item is None:
            return
        if add:
            item.setSelected(not item.isSelected())
        else:
            self.parts.clearSelection()
            item.setSelected(True)
        self.parts.reveal(item)
        self.parts.scrollToItem(item)

    def _explode_changed(self, value: int):
        self.explode_label.setText(f"{value} %")
        self.viewer.set_explode(value / 100.0)

    def _explode_sync(self):
        v = self.viewer
        self.explode_slider.blockSignals(True)
        self.explode_slider.setValue(int(round(getattr(v, "explode", 0.0) * 100)))
        self.explode_slider.blockSignals(False)
        self.explode_label.setText(f"{self.explode_slider.value()} %")
        self.explode_slider.setEnabled(v.can_explode())
        for w in (self.explode_style, self.explode_avoid):
            w.setEnabled(v.can_explode())
            w.blockSignals(True)
        self.explode_style.setCurrentIndex(max(0, self.explode_style.findData(v._explode_style())))
        self.explode_avoid.setChecked(v._explode_avoid())
        self.explode_split.blockSignals(True)
        self.explode_split.setEnabled(bool(v.actors))
        self.explode_split.setChecked(bool(v.actors) and v._explode_splitting())      # shows what is happening, whether chosen or automatic
        self.explode_split.blockSignals(False)
        for w in (self.explode_style, self.explode_avoid):
            w.blockSignals(False)

    def _defmat_changed(self, *_):
        if getattr(self, "_defmat_sync_busy", False):
            return
        self.viewer.set_default_material(self.defmat.currentData(), "")
        self._defmat_sync()

    def _defmat_pick_colour(self):
        v = self.viewer
        cur = QColor(v.default_material_colour() or CM.BY_KEY.get(v.default_material_key(), CM.PRESETS[1]).hex)
        c = QColorDialog.getColor(cur, self, "Default material colour")
        if c.isValid():
            v.set_default_material(self.defmat.currentData(), c.name().upper())
            self._defmat_sync()

    def _defmat_sync(self):
        """Show the viewer's choice; the choices only matter for a model that has parts with no material of their own."""
        v = self.viewer
        have = bool(v.plain_parts())
        self._defmat_sync_busy = True
        self.defmat.setCurrentIndex(max(0, self.defmat.findData(v.default_material_setting())))
        self._defmat_sync_busy = False
        self.defmat.setEnabled(have)
        key = v.default_material_key() if have else "none"
        self.defmat_colour.setEnabled(have and key in CM.BY_KEY and CM.BY_KEY[key].tintable)

    def refresh(self):
        v = self.viewer
        self.parts_filter.clear()                    # a filter from the previous model shouldn't hide the new one
        self._defmat_sync()
        self._explode_sync()
        self.view_box.blockSignals(True)
        keys = [k for k, _l in VIEW_CHANNELS]
        self.view_box.setCurrentIndex(keys.index(v.mode) if v.mode in keys else 0)
        self.view_box.blockSignals(False)

        self._parts_tex_sync()
        self._uv_sync()
        self._mesh_sync()
        self._measure_sync()
        self._lod_sync()
        self.notes_tab.sync()

    def _parts_tex_sync(self):
        """Rebuild the parts list and the Textures tab (also after Generate UVs or a bake changes what a part shows)."""
        v = self.viewer
        if self._tex_import_applied and getattr(self, "_tex_import_actors_id", None) != id(v.actors):
            self._tex_import_applied = []             # a different model is showing now: the old undo no longer applies
            self.tex_import_revert.setEnabled(False)
        row = self.parts.currentRow()
        self.parts.blockSignals(True)
        entries = []
        for i, a in enumerate(v.actors):
            tag = "  \u00b7  textured" if (a.GetTexture() is not None or id(a) in getattr(v, "_uv_saved", {})
                                       and v._uv_saved[id(a)].get("tex") is not None) else ""
            pix = QPixmap(14, 14)
            pix.fill(QColor.fromRgbF(*a.GetProperty().GetColor()))
            entries.append({"name": getattr(a, "_name", "") or "", "info": f"{_cells(a):,} faces{tag}", "icon": QIcon(pix),
                            "checked": bool(a.GetVisibility()), "path": getattr(a, "_path", None)})
        self.parts.set_parts(entries)
        if 0 <= row < self.parts.count():
            self.parts.setCurrentRow(row)
        self.parts.blockSignals(False)
        if self.tabs.currentIndex() != 0 or not self.isVisible():
            self.parts.clearSelection()                  # only the Parts tab keeps a selection
        v.highlight_parts(self._selected_rows())         # the rebuilt list may have lost its selection
        self._parts_props_sync()
        self._mat_sync()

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
        for w in self.uv_checks.values():
            w.setEnabled(ready)
        self.uv_heat_box.setEnabled(bool(v.actors))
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
        grid = v.uv_heat == "grid"
        self.uv_grid_n.setEnabled(grid)
        self.uv_grid_equal.setEnabled(grid and ready)
        self.uv_grid_n.blockSignals(True)
        self.uv_grid_n.setValue(v.uv_grid_n)
        self.uv_grid_n.blockSignals(False)
        self.uv_grid_equal.blockSignals(True)
        self.uv_grid_equal.setChecked(v.uv_grid_equal)
        self.uv_grid_equal.blockSignals(False)
        if grid:
            self.uv_heat_stats.setText("Square cells should stay square and all the same size. Rectangles or diamonds are "
                                       "stretch or shear; bigger or smaller squares are uneven texel density; letters that "
                                       "read backwards or upside down are flipped or rotated islands; broken lines are seams.")
        elif v.uv_heat == "density" and st["n"]:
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
        elif not c["has_uv"] and v.actors and all(getattr(a, "_cad", False) for a in v.actors):
            self.uv_note.setText("A CAD file holds exact surfaces and has no UVs, so there is nothing to test. "
                                 "“Generate UVs…” can make some for the generated mesh if you need to texture it.")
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
        if v.actors and all(getattr(a, "_cad", False) for a in v.actors):          # a mesh cut from exact CAD surfaces
            verdict = ("This mesh was generated from the CAD surfaces and is closed and consistent." if t["watertight"] else
                       "This mesh was generated from the CAD surfaces. It has open edges or inconsistent winding, which usually means "
                       "surfaces in the file that do not meet exactly (common with IGES), not a fault in the part. The area and volume on "
                       "the Measure tab are exact, taken from the CAD surfaces themselves.")
        else:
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
        self.ms_density.blockSignals(True)
        self.ms_density.setValue(float(getattr(v, "density", 0.0) or 0.0))
        self.ms_density.blockSignals(False)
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
                vol = ("not available: " + CM.no_volume_reason(r.get("cad_faces"), r.get("cad_sewn"), r.get("cad_solids", 0)) if r.get("exact")
                       else "not available: no part is closed (watertight)")
            c = np.asarray(r["com"]) * k
            rows = [("Size (x × y × z)", f"{fmt_num(d[0])} × {fmt_num(d[1])} × {fmt_num(d[2])} {u}"),
                    ("Oriented box", f"{fmt_num(o[0])} × {fmt_num(o[1])} × {fmt_num(o[2])} {u}"),
                    ("Surface area", f"{fmt_num(r['area'] * k * k)} {u}²" + (" (exact, from the CAD surfaces)" if r.get("exact") else "")),
                    ("Volume", vol + (" (exact)" if r.get("exact") and r["volume"] is not None else ""))]
            dens = float(getattr(v, "density", 0.0) or 0.0)
            if dens > 0 and r["volume"] is not None:
                g = mass_g(r["volume"] * f.get(v.unit_src, 1.0) ** 3 * 1000.0, dens)
                rows.append(("Mass", f"{g / 1000.0:,.3f} kg" if g >= 1000.0 else f"{g:,.2f} g"))
                rows[-1] = (rows[-1][0], rows[-1][1] + f"  at {dens:g} g/cm³" + ("  (closed parts only)" if r["open_parts"] else ""))
            vols = r.get("volumes") or []
            if len(vols) > 1:                                              # each closed part's own volume, the biggest first
                names = [getattr(v.actors[i], "_name", "") or f"Part {i + 1}" for i in r.get("part_idx", [])]
                per = sorted(((vv, n, i) for vv, n, i in zip(vols, names, r.get("part_idx", [])) if vv is not None), key=lambda t: -t[0])
                if per:
                    lines = [f"#{i + 1} {n[:24]}: {fmt_num(vv * k ** 3)} {u}³" for vv, n, i in per[:8]]
                    more = f"<br>… and {len(per) - 8} more closed parts" if len(per) > 8 else ""
                    rows.append((f"Per part ({len(per)} closed of {len(vols)})", "<br>".join(lines) + more))
            rows += [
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
        self.lod_ignore_uv.setEnabled(bool(v.actors) and not busy and v._lod_sets is None)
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
                        note = ("<br><i>UV seams were ignored, so these levels have no texture mapping.</i>" if v._lod_ignore_uv
                                else "<br><i>Some parts lost their UVs in simplification.</i>")
            self.lod_table.setText("<table><tr><td style='padding-right:12px'></td><td style='padding-right:12px'><b>Triangles</b></td>"
                                   "<td style='padding-right:12px'><b>Vertices</b></td><td><b>Kept</b></td></tr>"
                                   + "".join(f"<tr><td style='padding-right:12px'>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>"
                                             for a, b, c, d in rows) + "</table>" + note)
        else:
            self.lod_table.setText("")

    def _parts_selected(self):
        self.viewer.highlight_parts(self._selected_rows())
        self._parts_props_sync()
        self._mat_sync()

    def _parts_props_sync(self):
        """The properties card under the Parts tree: the clicked part, or the totals of the selection."""
        from partinfo import facts_html, part_facts
        v = self.viewer
        facts = part_facts(v.actors, self._selected_rows(), v.up_axis) if v.actors else []
        self.part_props.setText(facts_html(facts) if facts else
                                "Click a part (in the list or in the 3D view) to see its properties.")

    def _selected_rows(self) -> list:
        return self.parts.selected_rows()

    # ----- Material (selected part): colour, metallic and roughness by hand --------------------------------
    def _mat_sync(self):
        if not hasattr(self, "mat_metal"):
            return
        rows = self._selected_rows()
        have = bool(rows)
        for w in (self.mat_colour, self.mat_metal, self.mat_rough):
            w.setEnabled(have)
        if not have:
            self.mat_hint.setText("Select one or more parts above to edit their material.")
            self.mat_reset.setEnabled(False)
            return
        vals = self.viewer.part_material_values(rows[0])
        self._mat_sync_busy = True
        self.mat_metal.setValue(int(round(vals["metal"] * 100)))
        self.mat_rough.setValue(int(round(vals["rough"] * 100)))
        self._mat_sync_busy = False
        self.mat_metal_label.setText(f"{self.mat_metal.value()} %")
        self.mat_rough_label.setText(f"{self.mat_rough.value()} %")
        n = len(rows)
        self.mat_hint.setText(f"Editing {n} selected parts (shows the first one's values)." if n > 1 else "Editing the selected part.")
        self.mat_reset.setEnabled(self.viewer.parts_material_edited(rows))

    def _mat_slider_changed(self, _value):
        if getattr(self, "_mat_sync_busy", False):
            return
        self.mat_metal_label.setText(f"{self.mat_metal.value()} %")
        self.mat_rough_label.setText(f"{self.mat_rough.value()} %")
        self._mat_timer.start(150)                       # debounced: dragging a slider shouldn't rebuild the shader every pixel

    def _mat_apply(self):
        rows = self._selected_rows()
        if not rows:
            return
        self.viewer.set_parts_material(rows, metal=self.mat_metal.value() / 100.0, rough=self.mat_rough.value() / 100.0)
        self.mat_reset.setEnabled(True)

    def _mat_pick_colour(self):
        rows = self._selected_rows()
        if not rows:
            return
        cur = QColor(self.viewer.part_material_values(rows[0])["colour"])
        c = QColorDialog.getColor(cur, self, "Part colour")
        if c.isValid():
            self.viewer.set_parts_material(rows, colour=c.name().upper())
            self.mat_reset.setEnabled(True)

    def _mat_reset(self):
        rows = self._selected_rows()
        if not rows:
            return
        self.viewer.reset_parts_material(rows)
        self._mat_sync()

    def _part_toggled(self, item, _col=0):
        on = item.checkState(0) == Qt.Checked
        if self.parts.row(item) < 0:                           # a group: everything under it follows
            leaves = self.parts.leaves(item)
            self.parts.blockSignals(True)
            for lf in leaves:
                lf.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self.parts.blockSignals(False)
            self.viewer.set_parts_visible([self.parts.row(lf) for lf in leaves], on)
            self.parts.sync_groups()
            return
        rows = self._selected_rows()
        if len(rows) > 1 and self.parts.row(item) in rows:     # ticking one of several selected parts ticks them all
            self._set_selected(on)
            return
        self.viewer.set_part_visible(self.parts.row(item), on)
        self.parts.sync_groups()

    def _set_selected(self, on: bool):
        rows = self._selected_rows()
        if not rows:
            self.viewer.message.emit("Select one or more parts first (Shift-click or Ctrl-click)")
            return
        self.parts.blockSignals(True)
        for r in rows:
            self.parts.item(r).setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.parts.blockSignals(False)
        self.parts.sync_groups()
        self.viewer.set_parts_visible(rows, on)

    def _toggle_selected(self):
        """Space: if every selected part is showing, hide them; otherwise show them all."""
        rows = self._selected_rows()
        self._set_selected(not all(self.parts.item(r).checkState(0) == Qt.Checked for r in rows))

    def _parts_menu(self, pos):
        if not self.parts.count():
            return
        menu = QMenu(self.parts)
        menu.addAction("Select all", self.parts.selectAll)
        if any(g for g in self.parts._groups()):
            menu.addAction("Expand all", self.parts.expandAll)
            menu.addAction("Collapse all", self.parts.collapseAll)
        menu.addSeparator()
        menu.addAction("Show selected", lambda: self._set_selected(True))
        menu.addAction("Hide selected", lambda: self._set_selected(False))
        menu.addAction("Isolate selected", self._isolate)
        menu.addSeparator()
        menu.addAction("Export selected parts…", self._export_selected)
        menu.exec(self.parts.viewport().mapToGlobal(pos))

    def _export_selected(self):
        rows = self._selected_rows()
        if not rows:
            self.viewer.message.emit("Select a part first")
            return
        self.viewer.open_export_dialog(only=rows)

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

    def _import_texture(self):
        row = self.tex_list.currentRow()
        if not (0 <= row < len(self._textures)):
            return
        e = self._textures[row]
        folder = os.path.dirname(getattr(self.viewer, "path", "") or "") or str(Path.home())
        fn, _f = QFileDialog.getOpenFileName(self, f"Picture to use for {e['role']}", folder,
                                             "Images (*.png *.jpg *.jpeg *.bmp *.tga *.webp *.tif *.tiff)")
        if not fn:
            return
        from texture_ai import apply_texture, image_file_to_array
        arr = image_file_to_array(fn)
        if arr is None:
            self.viewer.message.emit(f"Could not read {os.path.basename(fn)} as a picture")
            return
        current = texture_to_array(e["tex"], 1 << 30) if e.get("tex") is not None else None
        dlg = ImportTexturePreviewDialog(self, e["role"], current, arr, os.path.basename(fn))
        if dlg.exec() != QDialog.Accepted:
            return
        self._tex_import_applied.extend(apply_texture(self.viewer, e, arr))
        self._tex_import_actors_id = id(self.viewer.actors)
        self.tex_import_revert.setEnabled(True)
        self.refresh()
        self.viewer.message.emit(f"{e['role']}: replaced with {os.path.basename(fn)} ({arr.shape[1]}×{arr.shape[0]})")

    def _revert_import(self):
        if not self._tex_import_applied:
            return
        from texture_ai import revert_texture
        revert_texture(self.viewer, self._tex_import_applied)
        self._tex_import_applied = []
        self.tex_import_revert.setEnabled(False)
        self.refresh()
        self.viewer.message.emit("Imported texture(s) reverted")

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

    def _export_textures(self):
        if not self._textures:
            self.viewer.message.emit("This model has no textures to export")
            return
        path = getattr(self.viewer, "path", None)
        stem = Path(path).stem if path else "model"
        default = os.path.join(os.path.dirname(path), stem + "_textures") if path else os.path.join(
            QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home()), "textures")
        folder = QFileDialog.getExistingDirectory(self, "Folder for the exported textures", default)
        if not folder:
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as ex:
            self.viewer.message.emit(f"Could not use that folder: {ex}")
            return
        from texture_ai import export_textures
        saved, failed = export_textures(self._textures, folder)
        msg = f"Saved {len(saved)} texture{'s' if len(saved) != 1 else ''} to {folder}" if saved else "No textures were saved"
        if failed:
            msg += ". Problems: " + "; ".join(failed)
        self.viewer.message.emit(msg)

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
