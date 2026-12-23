"""Gleek3Deek dialogs: export, UV generation, colour baking, tags, transfer, batch rename and library cleanup.
"""
from __future__ import annotations

import html
import os
from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPushButton, QSlider
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog, QSpinBox
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListView, QListWidget, QSizePolicy, QStyledItemDelegate, QVBoxLayout, QWidget
import theme
from analysis import EXPORT_FORMATS
from tag_pills import PillItemDelegate, TagPillEdit


class ExportDialog(QDialog):
    def __init__(self, parent, name: str, tris: int, fmt_idx: int, simplify: bool, keep_pct: int,
                 materials: bool = True, selected: int = 0, only_selected: bool = False, separate: bool = False,
                 origin: str = "keep"):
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
        self.scope = QComboBox()
        self.scope.addItem("All visible parts", "all")
        self.scope.addItem(f"Selected parts ({selected})" if selected else "Selected parts (none selected)", "selected")
        self.scope.model().item(1).setEnabled(selected > 0)
        self.scope.setCurrentIndex(1 if (only_selected and selected) else 0)
        self.scope.setToolTip("Selected parts are the ones chosen in the Parts list, hidden or not.")
        form.addRow("Parts", self.scope)
        root.addLayout(form)
        self.sep = QCheckBox("Save each part as its own file (into a folder)")
        self.sep.setChecked(separate)
        self.sep.setToolTip("One file per part, named after the model and the part. Nothing is simplified, and each part keeps\n"
                            "its UVs, material and full-size textures.")
        root.addWidget(self.sep)
        orow = QHBoxLayout()
        self.origin_lab = QLabel("Place each part")
        self.origin = QComboBox()
        self.origin.addItem("Where it is in the model", "keep")
        self.origin.addItem("Centred on the origin", "centre")
        self.origin.addItem("Standing on the origin (base centre)", "base")
        self.origin.setCurrentIndex(max(0, self.origin.findData(origin)))
        orow.addWidget(self.origin_lab)
        orow.addWidget(self.origin, 1)
        root.addLayout(orow)
        self.sep.toggled.connect(self._refresh)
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
        self.slider.setEnabled(on and EXPORT_FORMATS[self.fmt.currentIndex()][2] != "glb" and not self.sep.isChecked())
        self.keep_label.setText(f"Keep {pct}%  (about {int(self.tris * pct / 100):,} triangles)"
                                if on else "Keeps every face")
        kind = EXPORT_FORMATS[self.fmt.currentIndex()][2]
        is_glb = kind == "glb"
        is_obj = kind == "obj"
        sep = self.sep.isChecked()
        self.origin.setEnabled(sep)
        self.origin_lab.setEnabled(sep)
        self.simp.setEnabled(not is_glb and not sep)
        if (is_glb or sep) and self.simp.isChecked():
            self.simp.setChecked(False)
            return
        on = on and not sep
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
        lead = ("Each part is written to its own file with its geometry, materials and textures exactly as they are. "
                if sep else "Exports the geometry as it is shown, including its placement; hidden parts are left out. ")
        self.note.setText(lead + txt)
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

    def only_selected(self) -> bool:
        return self.scope.currentData() == "selected"

    def separate(self) -> bool:
        return self.sep.isChecked()

    def origin_mode(self) -> str:
        return self.origin.currentData() if self.sep.isChecked() else "keep"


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
        self.method.addItem("xatlas – fast (looser packing)" + ("" if have_xatlas else " – not installed"), "xatlas_fast")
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


class TagsDialog(QDialog):
    """Edit the tags of one or several files. Shows the tags every selected file shares; files keep their own extra tags."""

    def __init__(self, parent, count: int, shared: list, known: list):
        super().__init__(parent)
        self.setWindowTitle("Tags")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        what = "this file" if count == 1 else f"all {count} selected files"
        lay.addWidget(QLabel(f"Tags for {what}:"))
        self.edit = TagPillEdit(shared)
        lay.addWidget(self.edit)
        if count > 1:
            note = QLabel("Only tags shared by every selected file are shown. Other tags on each file are kept.")
            note.setWordWrap(True)
            note.setObjectName("barLabel")
            lay.addWidget(note)
        if known:
            lay.addWidget(QLabel("Existing tags (click to add):"))
            # Alphabetical by name (the count is still shown per tag) rather than most-used-first: a name you
            # already know is faster to scan for than a rank that shifts as usage counts change elsewhere.
            known = sorted(known, key=lambda tn: tn[0].lower())
            self.known = QListWidget()
            self.known.setMinimumHeight(100)
            # Newspaper-style columns (fills one column top to bottom, then wraps to the next) instead of one long
            # single-column list, so resizing the dialog shows more tags instead of just adding empty space.
            self.known.setFlow(QListView.Flow.TopToBottom)
            self.known.setWrapping(True)
            self.known.setResizeMode(QListView.ResizeMode.Adjust)
            self.known.setUniformItemSizes(True)
            self.known.setItemDelegate(PillItemDelegate(self.known))     # pill-badge look; layout above is untouched
            self.known.setSpacing(2)
            for t, n in known:
                self.known.addItem(f"{t}   ({n})")
                item = self.known.item(self.known.count() - 1)
                item.setData(Qt.UserRole, t)
                item.setToolTip(f"{t} ({n})")          # the full tag, in case the column elides it
            fm = self.known.fontMetrics()
            col_w = fm.horizontalAdvance("some longer tag") + 24          # a reasonable column width; longer
            row_h = (self.known.sizeHintForRow(0) if self.known.count() else fm.height() + 12)  # tags elide with …
            self.known.setGridSize(QSize(col_w, row_h))
            self.known.itemClicked.connect(self._add_known)
            lay.addWidget(self.known, 1)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.edit.entry.setFocus()

    def _add_known(self, item):
        self.edit._add(item.data(Qt.UserRole))
        self.edit._relayout()

    def tags(self) -> list:
        return self.edit.tags()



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
            # No hard height cap (same fix as the Tags dialog's known-tags list): with a stretch factor instead,
            # resizing the dialog taller shows more recent folders rather than just adding dead space. Single
            # column, unlike Tags -- folder paths are long and variable-width, so columns wouldn't help here.
            self.recent.setMinimumHeight(100)
            for p in recent:
                self.recent.addItem(p)
            self.recent.itemClicked.connect(lambda it: self.edit.setText(it.text()))
            self.recent.itemDoubleClicked.connect(lambda it: (self.edit.setText(it.text()), self._ok()))
            lay.addWidget(self.recent, 1)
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


class _VBox:
    """A bare QWidget with its own QVBoxLayout, handed out as `.widget` for addWidget() and used
    directly (`.addWidget`/`.addLayout`) like the layout it wraps -- saves repeating that boilerplate per page."""

    def __init__(self):
        self.widget = QWidget()
        self._lay = QVBoxLayout(self.widget)

    def addWidget(self, w, stretch: int = 0):
        self._lay.addWidget(w, stretch)

    def addLayout(self, lay):
        self._lay.addLayout(lay)

    def addStretch(self, stretch: int = 0):
        self._lay.addStretch(stretch)

    def setSpacing(self, px: int):
        self._lay.setSpacing(px)

    def setContentsMargins(self, *m):
        self._lay.setContentsMargins(*m)


class _LibraryScanWorker(QThread):
    """Looks for library entries whose file is gone, searching the given folders by content for ones that just moved; also for favourite
    folders that are gone and for left-over entries of the visual search index. Read-only: nothing is written here. Runs off the UI
    thread because hashing a real folder tree can take seconds."""
    done = Signal(dict, dict, dict)
    failed = Signal(str)

    def __init__(self, library_path: str, roots: list):
        super().__init__()
        self.library_path, self.roots = library_path, roots

    def run(self):
        try:
            import mcp_core
            import mcp_library_write as libwrite
            cfg = mcp_core.Config(roots=self.roots, out=os.path.dirname(os.path.abspath(self.library_path)),
                                  library=self.library_path, allow_library_write=True)
            relink = libwrite.relink_library(cfg, dry_run=True, limit=200)
            prune = libwrite.prune_library(cfg, dry_run=True, limit=200)
            self.done.emit(relink, prune, self._extra(relink.get("scan_incomplete") or prune.get("scan_incomplete")))
        except Exception as e:                                    # never let a thread die silently
            self.failed.emit(str(e))


    def _extra(self, incomplete) -> dict:
        import library
        import mcp_assets as assets
        import mcp_library_write as libwrite
        import time
        import visual_index
        lib = library.Library.open_existing(self.library_path)
        gone, offline = libwrite.missing_favourites(lib) if lib is not None else ([], [])
        extra = {"favourites": gone, "offline": offline, "index_moved": [], "index_gone": []}
        index_file = visual_index.visual_index_path(self.library_path)
        if not incomplete and os.path.isfile(index_file):
            files, incomplete = assets.scan(self.roots, True, assets._is_model, time.time() + assets.TIME_BUDGET)
            if not incomplete:                                    # else a model that was not reached would look gone
                extra["index_moved"], extra["index_gone"] = visual_index.VisualIndex.load(index_file).leftovers(
                    files, self.roots, library.fingerprint)
        return extra


def _library_row_label(e: dict) -> str:
    name = os.path.basename(e["was"])
    folder = os.path.basename(os.path.dirname(e["was"]))
    bits = [f"{name}  ({folder})"]
    if e.get("tags"):
        bits.append("tags: " + ", ".join(e["tags"]))
    return "   —   ".join(bits)


class _Pages(QWidget):
    """Pages of which one is shown, like QStackedWidget, but only the shown one counts for the size. QStackedWidget asks for the height of its
    tallest page when texts wrap: Windows then refused to make the window smaller, while Qt drew it as if it were, and the lower half
    of the page before stayed on the screen."""

    def __init__(self):
        super().__init__()
        self._pages = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def addWidget(self, page):
        page.setVisible(not self._pages)
        self._pages.append(page)
        self.layout().addWidget(page)

    def currentIndex(self) -> int:
        return next(i for i, p in enumerate(self._pages) if not p.isHidden())

    def currentWidget(self):
        return self._pages[self.currentIndex()]

    def setCurrentIndex(self, i: int):
        for k, p in enumerate(self._pages):                       # hide first: never two at once
            if k != i:
                p.hide()
        self._pages[i].show()


class _RowHeight(QStyledItemDelegate):
    """Rows a little taller than their text on every system (the Windows 11 style makes them half as tall again)."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(option.fontMetrics.height() + 9)
        return size


class _RowsList(QListWidget):
    """A list that asks for the height of its rows, `most` at most: no empty space under one row, and long lists scroll. Long paths are
    shortened in the middle (the whole one is in the tooltip)."""

    def __init__(self, most: int = 6, least: int = 1):
        super().__init__()
        self.most, self.least = most, least
        self.setItemDelegate(_RowHeight(self))
        self.setTextElideMode(Qt.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setStyleSheet(f"QListWidget {{ background:{theme.PANEL}; border:1px solid {theme.BORDER}; border-radius:6px; padding:4px; }}")

    def height_of(self, rows: int) -> int:
        return max(rows, 1) * max(self.sizeHintForRow(0), self.fontMetrics().height() + 9) + 2 * self.frameWidth() + 2

    def sizeHint(self):
        return QSize(400, self.height_of(max(self.least, min(self.most, self.count()))))

    def minimumSizeHint(self):
        return QSize(120, self.height_of(max(self.least, min(2, self.count()))))


class LibraryCleanupDialog(QDialog):
    """Finds library entries (tags, colour, rating) whose file is gone: re-attaches ones found elsewhere by content,
    and offers to forget the rest. Mirrors exactly what the MCP server's gleek_relink_library/gleek_prune_library
    tools do (same functions, same backup-before-write discipline) -- this just gives a person at the keyboard the
    same housekeeping without going through an AI assistant."""

    def __init__(self, parent, library_path: str, roots: list):
        super().__init__(parent)
        self.setWindowTitle("Clean up library")
        self.setMinimumWidth(560)
        self.resize(660, 420)
        self.library_path = library_path
        self._worker = None
        self.progress = None
        self._relink_preview = None
        self._prune_preview = None
        self._applied = False

        outer = QVBoxLayout(self)
        self.stack = _Pages()
        outer.addWidget(self.stack)

        # ----- page 0: choose where to search for moved files -------------------------------------------
        pick = _VBox()
        head = QLabel("Find what is out of date")
        head.setStyleSheet(f"font-size:16px; font-weight:600; color:{theme.TEXT_BRIGHT};")
        pick.addWidget(head)
        note = QLabel("Looks for tagged, coloured and rated files that are missing. A file that was only moved or renamed inside these "
                      "folders keeps its tags, so add the folder it may have moved to.\n"
                      "Missing favourite folders and old visual search entries are listed too. Nothing changes until you have seen "
                      "the results and press Apply.")
        note.setStyleSheet(f"color:{theme.MUTED};")
        note.setWordWrap(True)
        pick.setSpacing(8)
        pick.addWidget(note)
        pick.addWidget(QLabel("Search these folders:"))
        self.roots_list = _RowsList(most=9, least=4)
        for r in roots:
            self.roots_list.addItem(r)
        pick.addWidget(self.roots_list, 1)
        row = QHBoxLayout()
        add_btn = QPushButton("Add folder…")
        add_btn.clicked.connect(self._add_root)
        rm_btn = QPushButton("Remove")
        rm_btn.clicked.connect(self._remove_root)
        row.addWidget(add_btn)
        row.addWidget(rm_btn)
        row.addStretch(1)
        pick.addLayout(row)
        lib_note = QLabel(f"Library file: {library_path}")
        lib_note.setObjectName("barLabel")
        lib_note.setWordWrap(True)
        pick.addWidget(lib_note)
        pick_box = QDialogButtonBox(QDialogButtonBox.Cancel)
        pick_box.rejected.connect(self.reject)
        self.scan_btn = QPushButton("Scan")
        self.scan_btn.setDefault(True)
        self.scan_btn.clicked.connect(self._start_scan)
        pick_box.addButton(self.scan_btn, QDialogButtonBox.ActionRole)
        pick.addWidget(pick_box)
        self.stack.addWidget(pick.widget)

        # ----- page 1: review what was found -------------------------------------------------------------
        results = _VBox()
        results.setSpacing(10)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"font-size:16px; font-weight:600; color:{theme.TEXT_BRIGHT};")
        results.addWidget(self.summary)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet(f"color:{theme.MUTED};")
        results.addWidget(self.notes)
        self.moves_box, self.moves_list = self._section(
            "Moved or renamed files", "Found again by their content. Their tags, colour and rating will follow them.")
        self.drop_box, self.drop_list = self._section(
            "Missing files", "Not found in the folders you searched. Their tags, colour and rating will be removed.")
        self.ambi_box, self.ambi_list = self._section(
            "Files with more than one match", "Left alone: several files have the same content, so the choice is yours.")
        self.fav_box, self.fav_list = self._section(
            "Missing favourite folders", "Will come off your favourites. Untick any you want to keep.")
        self.index_box, self.index_list = self._section(
            "Visual search: missing models", "Will be removed from the search index.")
        for box in (self.moves_box, self.drop_box, self.ambi_box, self.fav_box, self.index_box):
            results.addWidget(box, 100)
        results.addStretch(1)                                    # a window made taller first shows more rows, then empty space at the end
        res_box = QDialogButtonBox(QDialogButtonBox.Cancel)
        res_box.rejected.connect(self.reject)
        back_btn = QPushButton("Back")
        back_btn.clicked.connect(lambda: self._show_page(0))
        res_box.addButton(back_btn, QDialogButtonBox.ResetRole)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.clicked.connect(self._apply)
        res_box.addButton(self.apply_btn, QDialogButtonBox.AcceptRole)
        self.close_btn = res_box.button(QDialogButtonBox.Cancel)
        results.addWidget(res_box)
        self.stack.addWidget(results.widget)

        # ----- page 2: done -------------------------------------------------------------------------------
        done_page = _VBox()
        self.done_label = QLabel()
        self.done_label.setWordWrap(True)
        done_page.addWidget(self.done_label)
        done_page.addStretch(1)
        done_box = QDialogButtonBox(QDialogButtonBox.Close)
        done_box.rejected.connect(self.accept)                   # Close maps to RejectRole; treat it as a plain close
        done_page.addWidget(done_box)
        self.stack.addWidget(done_page.widget)
        self._show_page(0)

    def _show_page(self, i: int):
        """Show a page, and make the window as tall as that page needs."""
        self.stack.setCurrentIndex(i)
        QTimer.singleShot(0, self._fit)                           # once the texts and lists have been laid out

    def _fit(self):
        page, m = self.stack.currentWidget().layout(), self.layout().contentsMargins()
        page.activate()
        width = self.width() - m.left() - m.right()
        height = page.totalHeightForWidth(width) if page.hasHeightForWidth() else page.totalSizeHint().height()
        self.resize(self.width(), min(height + m.top() + m.bottom(), int(self.screen().availableGeometry().height() * 0.9)))

    # ----- page 0: folders ------------------------------------------------------------------------------
    def _add_root(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder to search")
        if d and not any(os.path.normcase(self.roots_list.item(i).text()) == os.path.normcase(d)
                         for i in range(self.roots_list.count())):
            self.roots_list.addItem(d)

    def _remove_root(self):
        for item in self.roots_list.selectedItems():
            self.roots_list.takeItem(self.roots_list.row(item))

    def roots(self) -> list:
        return [self.roots_list.item(i).text() for i in range(self.roots_list.count())]

    # ----- scanning ---------------------------------------------------------------------------------------
    def _start_scan(self):
        roots = self.roots()
        if not roots:
            QMessageBox.information(self, "Clean up library", "Add at least one folder to search.")
            return
        self._show_progress("Checking the library and searching for moved files…")
        self._worker = _LibraryScanWorker(self.library_path, roots)
        self._worker.done.connect(self._scan_done)
        self._worker.failed.connect(self._scan_failed)
        self._worker.start()

    def _show_progress(self, text: str):
        self.progress = QProgressDialog(text, "", 0, 0, self)
        self.progress.setCancelButton(None)
        self.progress.setWindowModality(Qt.WindowModal)
        self.progress.setMinimumDuration(0)
        self.progress.show()

    def _close_progress(self):
        if self.progress is not None:
            self.progress.close()
            self.progress = None

    def _scan_failed(self, msg: str):
        self._close_progress()
        QMessageBox.warning(self, "Clean up library", f"The scan could not finish: {msg}")

    def _scan_done(self, relink: dict, prune: dict, extra: dict | None = None):
        self._close_progress()
        extra = extra or {}
        incomplete = bool(relink.get("scan_incomplete") or prune.get("scan_incomplete"))
        self._relink_preview, self._prune_preview = relink, prune
        moves = relink.get("moves", [])
        ambiguous = relink.get("ambiguous", [])
        drops = [] if incomplete else prune.get("entries", [])       # a file the search did not get to is not gone
        favs, self._index_moved, self._index_gone = extra.get("favourites", []), extra.get("index_moved", []), extra.get("index_gone", [])
        self._fill(self.moves_box, self.moves_list, moves, lambda e: _library_row_label(e) + f"   →   {os.path.basename(e['now'])}",
                   lambda e: f"{e['was']}\n→ {e['now']}")
        self._fill(self.drop_box, self.drop_list, drops, _library_row_label, lambda e: e["was"])
        self._fill(self.ambi_box, self.ambi_list, ambiguous, _library_row_label, lambda e: "\n".join([e["was"], *e.get("candidates", [])]))
        self._fill(self.fav_box, self.fav_list, favs)
        for i in range(self.fav_list.count()):
            self.fav_list.item(i).setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            self.fav_list.item(i).setCheckState(Qt.Checked)
        self._fill(self.index_box, self.index_list, [p for _id, p in self._index_gone])
        in_library = bool(moves or drops or favs)
        todo = len(moves) + len(drops) + len(favs) + len(self._index_gone) + len(self._index_moved)
        offline = extra.get("offline", [])
        if todo:
            self.summary.setText(f"{todo} thing{'s' if todo != 1 else ''} to clean up")
        else:
            self.summary.setText("Nothing to change" if ambiguous or incomplete else "Nothing to clean up")
        notes = []
        if todo:
            notes.append("Nothing changes until you press Apply." + (" A backup of the library is made first." if in_library else ""))
        elif not (ambiguous or incomplete):
            notes.append("Every tagged, coloured or rated file in these folders was found.")
        if self._index_moved:
            n = len(self._index_moved)
            notes.append(f"Visual search: the new place of {n} moved model{'s' if n != 1 else ''} will be filled in.")
        if relink.get("truncated") or prune.get("truncated"):
            notes.append("Showing the first 200 of each: run this again after applying these.")
        if offline:
            notes.append(f"{len(offline)} favourite folder{'s are' if len(offline) != 1 else ' is'} on a drive that is not connected, and left alone.")
        if incomplete:
            notes.append("These folders are too large to search completely, so nothing is offered for removal: search fewer at a time.")
        self.notes.setText("\n".join(notes))
        self.notes.setVisible(bool(notes))
        self.apply_btn.setEnabled(bool(todo))
        self.apply_btn.setVisible(bool(todo))
        self.close_btn.setText("Cancel" if todo else "Close")
        self._show_page(1)

    # ----- results ------------------------------------------------------------------------------------------
    def _section(self, title: str, about: str):
        """(a heading with a line about it and a list, the list)"""
        box = _VBox()
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(4)
        head, line, lst = QLabel(title), QLabel(about), _RowsList()
        head.setStyleSheet(f"font-weight:600; color:{theme.ACCENT};")
        line.setStyleSheet(f"color:{theme.MUTED};")
        line.setWordWrap(True)
        head.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        box.addWidget(head)
        box.addWidget(line)
        box.addWidget(lst, 1)
        box.widget.heading, box.widget.title = head, title
        return box.widget, lst

    def _fill(self, box, widget: QListWidget, rows: list, label_fn=str, tip_fn=str):
        widget.clear()
        for e in rows:
            widget.addItem(label_fn(e))
            widget.item(widget.count() - 1).setToolTip(tip_fn(e))
        widget.setMaximumHeight(widget.height_of(len(rows)))
        widget.updateGeometry()
        box.heading.setText(f"{box.title}  ({len(rows)})")
        box.setVisible(bool(rows))

    # ----- apply ---------------------------------------------------------------------------------------------
    def _apply(self):
        roots = self.roots()
        self._show_progress("Updating the library…")
        favs = [self.fav_list.item(i).text() for i in range(self.fav_list.count()) if self.fav_list.item(i).checkState() == Qt.Checked]
        self._apply_worker = _LibraryApplyWorker(self.library_path, roots, favs, self._index_moved, self._index_gone)
        self._apply_worker.done.connect(self._apply_done)
        self._apply_worker.failed.connect(self._apply_failed)
        self._apply_worker.start()

    def _apply_failed(self, msg: str):
        self._close_progress()
        self._applied = True                                      # some steps may have been done: the app reads the library again
        QMessageBox.warning(self, "Clean up library", msg)

    def _apply_done(self, relinked: int, forgotten: int, backups: list, more: dict | None = None):
        self._close_progress()
        self._applied = True
        bits = []
        if relinked:
            bits.append(f"{relinked} file{'s' if relinked != 1 else ''} re-linked")
        if forgotten:
            bits.append(f"{forgotten} entr{'ies' if forgotten != 1 else 'y'} forgotten")
        for key, one, many in (("favourites", "favourite folder removed", "favourite folders removed"),
                               ("index_gone", "search index entry removed", "search index entries removed"),
                               ("index_moved", "search index path corrected", "search index paths corrected")):
            k = (more or {}).get(key, 0)
            if k:
                bits.append(f"{k} {one if k == 1 else many}")
        text = ("The library was updated: " + ", ".join(bits) + "." if bits else "Nothing was changed.")
        if backups:
            text += " A copy of the library from before this change is in " + backups[0] + "."
        self.done_label.setText(text)
        self._show_page(2)

    def applied(self) -> bool:
        return self._applied


class _LibraryApplyWorker(QThread):
    """Applies the already-previewed changes for real: re-attaches files found elsewhere by content, then forgets entries for files that
    are gone for good, then the chosen favourites and the left-over search index entries. Same backup-before-write discipline as the MCP server's tools
    (gleek_relink_library / gleek_prune_library) -- in fact, the very same functions."""
    done = Signal(int, int, list, dict)
    failed = Signal(str)

    def __init__(self, library_path: str, roots: list, favourites=(), index_moved=(), index_gone=()):
        super().__init__()
        self.library_path, self.roots = library_path, roots
        self.favourites, self.index_moved, self.index_gone = list(favourites), list(index_moved), list(index_gone)

    def _tidy_index(self) -> dict:
        import visual_index
        out = {"index_moved": 0, "index_gone": 0}
        if not (self.index_moved or self.index_gone):
            return out
        index = visual_index.VisualIndex.load(visual_index.visual_index_path(self.library_path))
        for cid, old, new in self.index_moved:                    # only what is still as it was in the preview
            if index.entries.get(cid, {}).get("path") == old and os.path.isfile(new):
                index.entries[cid]["path"] = new
                out["index_moved"] += 1
        for cid, old in self.index_gone:
            if index.entries.get(cid, {}).get("path") == old and not os.path.isfile(old):
                del index.entries[cid]
                out["index_gone"] += 1
        if any(out.values()):
            index.save()
        return out

    def run(self):
        backups = []
        try:
            import mcp_core
            import mcp_library_write as libwrite
            cfg = mcp_core.Config(roots=self.roots, out=os.path.dirname(os.path.abspath(self.library_path)),
                                  library=self.library_path, allow_library_write=True)
            relink = libwrite.relink_library(cfg, dry_run=False, limit=200)
            if relink.get("backup"):
                backups.append(relink["backup"])
            prune = {} if relink.get("scan_incomplete") else libwrite.prune_library(cfg, dry_run=False, limit=200)
            if prune.get("backup"):
                backups.append(prune["backup"])
            favs = libwrite.drop_favourites(cfg, self.favourites)
            if favs.get("backup"):
                backups.append(favs["backup"])
            self.done.emit(relink.get("applied", 0), prune.get("applied", 0), backups, {"favourites": favs["applied"], **self._tidy_index()})
        except Exception as e:                                    # never let a thread die silently
            self.failed.emit(f"Part of the clean-up was done, then it stopped: {e}\n\nA copy of the library from before it is in {backups[0]}."
                             if backups else f"Nothing was changed: {e}")
