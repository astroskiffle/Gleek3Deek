"""Editing a texture with ComfyUI, and the dialog that manages saved workflow actions.

TextureAIDialog opens from the Materials panel (Textures tab > "Edit with AI…"). It sends one texture to a ComfyUI
workflow (a saved action: your own workflow, or one of the two built-in ones), shows the result beside the
original, and lets you put it on the model, save it as a new picture, or go back. The original file on disk is never
touched: Apply only changes what the viewer shows, and Save always writes a new file.

ActionEditDialog is where an action is created from a workflow file or changed. Both the AI panel (Actions tab) and
the texture dialog use it.

export_textures() and image_file_to_array() back the plain (no ComfyUI) "Export textures…" and "Import texture…"
buttons on the same tab: export writes every texture to a full-resolution PNG, import reads a picture from disk and
puts it on the model with apply_texture(), the same slot-routing and undo the AI tools above use.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QStandardPaths, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox,
                               QVBoxLayout, QWidget)

import comfy_actions as ca
import comfy_client as cc
from formats import set_prop_texture

PROVENANCE = "AI-edited with Gleek3Deek through ComfyUI"


def _hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("barLabel")
    lab.setTextFormat(Qt.PlainText)
    lab.setWordWrap(True)
    return lab


def _form() -> QFormLayout:
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapAllRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setContentsMargins(0, 0, 0, 0)
    f.setVerticalSpacing(4)
    return f


def _show_row(form: QFormLayout, widget, on: bool):
    try:
        form.setRowVisible(widget, on)
    except AttributeError:                                  # Qt older than 6.4
        widget.setVisible(on)
        lab = form.labelForField(widget)
        if lab is not None:
            lab.setVisible(on)


def actions_dir() -> str:
    base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or str(Path.home() / ".gleek3deek")
    return os.path.join(base, "actions")


def action_store() -> ca.ActionStore:
    return ca.ActionStore(actions_dir())


# ---- image conversions ---------------------------------------------------------------------------------------------

def png_bytes(img: QImage) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def array_to_qimage(arr: np.ndarray) -> QImage:
    """(H, W, C) uint8, C = 1, 3 or 4, to a QImage that owns its pixels."""
    arr = np.ascontiguousarray(arr)
    h, w, c = arr.shape
    fmt = {1: QImage.Format_Grayscale8, 3: QImage.Format_RGB888, 4: QImage.Format_RGBA8888}.get(c)
    if fmt is None:
        arr = np.ascontiguousarray(arr[:, :, :3])
        fmt, c = QImage.Format_RGB888, 3
    return QImage(arr.data, w, h, c * w, fmt).copy()


def qimage_to_rgb(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    raw = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return np.ascontiguousarray(raw[:, :w * 3].reshape(h, w, 3)).copy()


def role_slug(role: str) -> str:
    """A texture role label ('Occlusion / roughness / metallic') as a plain file-name stem ('occlusion_roughness_metallic')."""
    return re.sub(r"[^A-Za-z0-9]+", "_", role).strip("_").lower()


def image_file_to_array(path: str):
    """An image file from disk as a top-down uint8 array (H, W, C): RGBA if the file has alpha, RGB otherwise.
    None if the file can't be read as an image. Unlike qimage_to_rgb, alpha is kept (a user-supplied base colour
    or emissive map may rely on it for cutout transparency)."""
    img = QImage(path)
    if img.isNull():
        return None
    c = 4 if img.hasAlphaChannel() else 3
    img = img.convertToFormat(QImage.Format_RGBA8888 if c == 4 else QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    raw = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return np.ascontiguousarray(raw[:, :w * c].reshape(h, w, c)).copy()


def export_textures(entries: list, folder: str) -> tuple:
    """Save every (texture, role) entry, as the Textures tab lists them, as a full-resolution PNG in `folder`, named
    by its role and size. Nothing already in the folder is ever overwritten (see comfy_actions.unique_path).
    Returns (saved file names, ['role: problem', ...] for entries that could not be read or written)."""
    from analysis import texture_to_array
    saved, failed = [], []
    for e in entries:
        arr = texture_to_array(e["tex"], 1 << 30)
        if arr is None:
            failed.append(f"{e['role']}: pixels can't be read")
            continue
        img = array_to_qimage(arr)
        path = ca.unique_path(folder, f"{role_slug(e['role'])}_{img.width()}x{img.height()}.png")
        if not img.save(path, "PNG"):
            failed.append(f"{e['role']}: could not write {os.path.basename(path)}")
            continue
        saved.append(os.path.basename(path))
    return saved, failed


def to_send_png(arr: np.ndarray, max_side: int) -> tuple:
    """The texture as PNG bytes for ComfyUI (RGB, scaled down to max_side if bigger). Returns (png, (w, h))."""
    img = array_to_qimage(arr[:, :, :3] if arr.shape[2] >= 3 else np.repeat(arr[:, :, :1], 3, axis=2))
    w, h = ca.fit_input(img.width(), img.height(), max_side)
    if (w, h) != (img.width(), img.height()):
        img = img.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return png_bytes(img), (w, h)


def _held(viewer, actor):
    """While the UV heatmap shows, an actor's base colour texture is kept aside (the actor itself has none). Returns
    that record, or None when the actor holds its own texture."""
    return getattr(viewer, "_uv_saved", {}).get(id(actor))


def apply_texture(viewer, entry: dict, arr_topdown: np.ndarray) -> list:
    """Put a new picture (top-down uint8 array) on every part that uses `entry`'s texture. Returns what was replaced
    as [(actor, slot_name or None, old_texture)] so it can be undone. The file on disk is not touched.
    If the UV heatmap is showing, the new base colour goes where the heatmap will restore it from, so it shows when
    the heatmap is switched off instead of being overwritten by the old texture."""
    from analysis import OTHER_TEXTURE_SLOTS
    from formats import _rows_to_texture
    slot = next((n for n, label in OTHER_TEXTURE_SLOTS if label == entry["role"]), None)
    new_tex = _rows_to_texture(np.ascontiguousarray(arr_topdown[::-1]))
    done = []
    for idx in entry["parts"]:
        if not (0 <= idx < len(viewer.actors)):
            continue
        a = viewer.actors[idx]
        if slot is None:
            held = _held(viewer, a)
            if held is not None:
                done.append((a, None, held.get("tex")))
                held["tex"] = new_tex
            else:
                done.append((a, None, a.GetTexture()))
                a.SetTexture(new_tex)
        else:
            done.append((a, slot, a.GetProperty().GetTexture(slot)))
            set_prop_texture(a.GetProperty(), slot, new_tex)
    viewer.rw.Render()
    return done


def revert_texture(viewer, done: list):
    for a, slot, old in done:
        if slot is None:
            held = _held(viewer, a)
            if held is not None:
                held["tex"] = old
            else:
                a.SetTexture(old)
        elif old is not None:
            set_prop_texture(a.GetProperty(), slot, old)
        else:
            try:
                a.GetProperty().RemoveTexture(slot)           # the slot was empty before: leave it empty again
            except Exception:
                pass
    viewer.rw.Render()


def rasterize_mask(px: np.ndarray, w: int, h: int, tick=None) -> np.ndarray:
    """(h, w) bool image of the pixels covered by triangles given in pixel coordinates (N, 3, 2). Edges are drawn too, so
    thin triangles are not lost."""
    img = QImage(w, h, QImage.Format_Grayscale8)
    img.fill(0)
    pr = QPainter(img)
    pr.setRenderHint(QPainter.Antialiasing, False)
    pr.setPen(QPen(QColor(255, 255, 255), 1))
    pr.setBrush(QColor(255, 255, 255))
    for k, t in enumerate(px):
        pr.drawPolygon(QPolygonF([QPointF(float(t[0, 0]), float(t[0, 1])), QPointF(float(t[1, 0]), float(t[1, 1])),
                                  QPointF(float(t[2, 0]), float(t[2, 1]))]))
        if tick is not None and k % 20000 == 0:
            tick(k, len(px))
    pr.end()
    bpl = img.bytesPerLine()
    return np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)[:, :w] > 127


def uv_mask_for(viewer, entry: dict, w: int, h: int, tick=None):
    """The painted area of a texture as a bool mask, from the UVs of every part that uses it. None if no part has UVs."""
    from analysis import uv_part_triangles
    from formats import _mapper_data
    chunks = []
    for idx in entry["parts"]:
        if not (0 <= idx < len(viewer.actors)):
            continue
        res = uv_part_triangles(_mapper_data(viewer.actors[idx].GetMapper()))
        if res is not None:
            chunks.append(ca.uv_pixel_triangles(res[0], res[1], w, h))
    px = np.concatenate(chunks) if chunks else np.empty((0, 3, 2))
    if not len(px):
        return None
    return rasterize_mask(px, w, h, tick)


def uv_stats_for(viewer, entry: dict):
    """UV statistics for a texture (see analysis.texture_uv_stats), or None if the UV tests have not been run."""
    if not getattr(viewer, "_uv_ready", False):
        return None
    from analysis import texture_uv_stats
    try:
        return texture_uv_stats(viewer._uv_data, entry["parts"], getattr(viewer, "uv_th", None))
    except Exception:
        return None


# ---- background run ------------------------------------------------------------------------------------------------

class ProgressRow(QWidget):
    """A progress bar and one line of text: sampler step, time so far, time left, and a warning if ComfyUI goes quiet.
    Shows a moving 'busy' bar until the first step is reported (loading models, waiting in the queue)."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.bar = QProgressBar()
        self.bar.setMaximumHeight(14)
        self.bar.setTextVisible(False)
        self.text = _hint("")
        lay.addWidget(self.bar)
        lay.addWidget(self.text)
        self.hide()

    def start(self):
        self.bar.setRange(0, 0)
        self.text.setText("Starting…")
        self.show()

    def update_steps(self, value, mx, elapsed, idle, eta):
        if mx > 0:
            self.bar.setRange(0, mx)
            self.bar.setValue(min(value, mx))
        else:
            self.bar.setRange(0, 0)
        self.text.setText(cc.format_progress(int(value), int(mx), float(elapsed), float(idle), eta))
        self.show()

    def finish(self):
        self.hide()


class ActionWorker(QThread):
    progress = Signal(str)
    steps = Signal(int, int, float, float, object)
    done = Signal(bytes)
    failed = Signal(str)

    def __init__(self, base, action, images, opt):
        super().__init__()
        self.base, self.action, self.images, self.opt = base, action, images, opt
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.done.emit(ca.run_action(self.base, self.action, self.images, self.opt, self.progress.emit,
                                         lambda: self._cancel, self.steps.emit))
        except cc.Cancelled:
            self.failed.emit("Cancelled")
        except cc.ComfyError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Unexpected problem: {e}")


# ---- add / change an action ----------------------------------------------------------------------------------------

class ActionEditDialog(QDialog):
    """Create an action from a workflow file (API format), or change a saved one's name, prompt and limits."""

    def __init__(self, parent, action: dict | None = None):
        super().__init__(parent)
        self.editing = action
        self._wf = action["workflow"] if action else None
        self._result = None
        self.setWindowTitle("Change action" if action else "Add a workflow as an action")
        self.setMinimumWidth(420)
        root = QVBoxLayout(self)
        f = _form()
        self.name = QLineEdit(action["name"] if action else "")
        self.name.setPlaceholderText("For example: Weather it")
        f.addRow("Name", self.name)
        self.file_label = QLabel(("Workflow: kept as saved" if action else "No workflow chosen yet"))
        self.file_label.setWordWrap(True)
        self.file_label.setTextFormat(Qt.PlainText)
        self.pick = QPushButton("Choose workflow file…")
        self.pick.clicked.connect(self._pick)
        if action:
            self.pick.setText("Use a different workflow file…")
        f.addRow(self.file_label)
        f.addRow(self.pick)
        self.prompt = QPlainTextEdit(action["prompt"] if action else "")
        self.prompt.setFixedHeight(64)
        self.prompt.setPlaceholderText("Optional. Used when the prompt box is left empty. Empty here as well keeps the "
                                       "prompt saved inside the workflow.")
        f.addRow("Default prompt", self.prompt)
        self.max_in = QSpinBox()
        self.max_in.setRange(0, 8192)
        self.max_in.setSingleStep(256)
        self.max_in.setSpecialValueText("No limit")
        self.max_in.setValue(int(action["max_input"]) if action else 1024)
        self.max_in.setSuffix(" px")
        self.max_in.setToolTip("The longest side of the picture that is sent. Bigger textures are scaled down first; "
                               "a small graphics card can run out of memory on a 4K texture.")
        f.addRow("Largest picture to send", self.max_in)
        self.keep = QCheckBox("Scale the result back to the size of the texture")
        self.keep.setChecked(bool(action["keep_size"]) if action else True)
        self.keep.setToolTip("Leave on for edits. Turn off for upscaling, where the bigger result is the point.")
        f.addRow(self.keep)
        root.addLayout(f)
        self.info = _hint("In ComfyUI, load your workflow and use Workflow > Export (API) (or Save (API Format)). It needs "
                          "a Load Image node, which receives the picture, and a Save Image node.")
        root.addWidget(self.info)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("Save")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        root.addLayout(row)

    def _pick(self):
        fn, _ = QFileDialog.getOpenFileName(self, "ComfyUI workflow (API format)", "", "Workflow (*.json)")
        if not fn:
            return
        try:
            wf = cc.load_template(fn)
            d = ca.describe_workflow(wf)
        except cc.ComfyError as e:
            self.info.setText(str(e))
            return
        self._wf = wf
        self.file_label.setText(f"Workflow: {os.path.basename(fn)}")
        if not self.name.text().strip():
            self.name.setText(Path(fn).stem.replace("_", " "))
        bits = [f"{d['images']} Load Image node(s); the first one receives the picture",
                "the prompt can be replaced" if d["has_prompt"] else "no prompt node was found, so the prompt box is ignored"]
        self.info.setText("Found: " + "; ".join(bits) + ".")

    def _ok(self):
        try:
            if self._wf is None:
                raise cc.ComfyError("Choose a workflow file first")
            self._result = ca.make_action(self.name.text(), self._wf, self.prompt.toPlainText().strip(),
                                          self.max_in.value(), self.keep.isChecked())
        except cc.ComfyError as e:
            self.info.setText(str(e))
            return
        self.accept()

    def action(self) -> dict | None:
        return self._result


# ---- the texture dialog --------------------------------------------------------------------------------------------

class TextureAIDialog(QDialog):
    def __init__(self, panel, viewer, entry: dict):
        super().__init__(panel)
        from analysis import texture_to_array
        self.panel, self.viewer, self.entry = panel, viewer, entry
        self.settings = viewer.settings
        self.store = action_store()
        self.worker = None
        self.result_rgb = None
        self.result_png = None
        self.raw_img = None                         # what ComfyUI returned, before the UV mask is applied
        self._mask = None                           # painted-area mask, computed on first use
        self._mask_tried = False
        self._generative = True
        self._orig_img = None
        self._t = None                              # state of a tiled edit while it runs
        self.applied = []
        self.actors_at_open = list(viewer.actors)
        self.orig = texture_to_array(entry["tex"], 1 << 30)
        self.setWindowTitle(f"Edit with AI: {entry['role']}")
        self.setMinimumSize(560, 520)
        S = lambda k, d: str(self.settings.value(k, d))
        root = QVBoxLayout(self)

        h, w = (self.orig.shape[0], self.orig.shape[1]) if self.orig is not None else (0, 0)
        n = len(entry["parts"])
        root.addWidget(_hint(f"{entry['role']}  ·  {w}×{h}  ·  used by {n} part{'s' if n != 1 else ''}"))
        if entry["role"] != "Base colour":
            root.addWidget(_hint("This is not a colour picture. Its pixels describe how light behaves, so an AI edit "
                                 "usually makes it wrong. Try it on a copy, and check the result in the view."))

        f = _form()
        self.action_box = QComboBox()
        self.action_box.currentIndexChanged.connect(self._action_changed)
        row = QHBoxLayout()
        row.addWidget(self.action_box, 1)
        add = QPushButton("Add workflow…")
        add.clicked.connect(self._add_action)
        row.addWidget(add)
        wrap = QWidget_row(row)
        f.addRow("Action", wrap)
        self.action_note = _hint("")
        f.addRow(self.action_note)
        self.uv_note = _hint("")
        f.addRow(self.uv_note)
        self.prompt = QPlainTextEdit()
        self.prompt.setFixedHeight(64)
        self.prompt.setPlainText(S("comfy_tex_prompt", ""))
        f.addRow("Prompt", self.prompt)
        self.neg = QLineEdit(S("comfy_tex_neg", "blurry, low quality, watermark, text"))
        f.addRow("Avoid", self.neg)
        self.ckpt = QComboBox()
        f.addRow("Checkpoint", self.ckpt)
        self.denoise = QDoubleSpinBox()
        self.denoise.setRange(0.05, 1.0)
        self.denoise.setSingleStep(0.05)
        self.denoise.setValue(float(S("comfy_tex_denoise", "0.45")))
        self.denoise.setToolTip("How far the picture may depart from the original. About 0.3 keeps the layout; 0.7 repaints most of it.")
        f.addRow("Change (how far it may depart)", self.denoise)
        self.upscaler = QComboBox()
        f.addRow("Upscale model", self.upscaler)
        self.keep = QCheckBox("Scale the result back to the original size")
        f.addRow(self.keep)
        self.mask_cb = QCheckBox("Only change the painted parts (UV mask)")
        self.mask_cb.setChecked(S("comfy_tex_mask", "true").lower() in ("1", "true"))
        self.mask_cb.setToolTip("The AI knows nothing about the UVs, so it also paints the empty space between islands. "
                                "With this on, only the areas the model actually uses are changed, and a gutter is "
                                "continued around each island so seams and mipmaps stay clean. The picture is also kept at "
                                "the original size. The dimmed parts of the Original picture will not change.")
        self.mask_cb.toggled.connect(self._mask_toggled)
        f.addRow(self.mask_cb)
        self.tile_cb = QCheckBox("Edit in tiles to keep full detail")
        self.tile_cb.setChecked(S("comfy_tex_tiles", "false").lower() in ("1", "true"))
        self.tile_cb.setToolTip("A big texture is normally scaled down before it is sent, so the result comes back soft. "
                                "With this on, it is first edited whole at the small size (to set the overall colours and "
                                "lighting), then edited again in overlapping full-detail tiles that are matched to it and "
                                "blended. It takes one run per tile, so it is much slower.")
        f.addRow(self.tile_cb)
        sr = QHBoxLayout()
        self.seed = QSpinBox()
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.setValue(int(S("comfy_tex_seed", "1")))
        self.rand = QCheckBox("New random seed each time")
        self.rand.setChecked(True)
        sr.addWidget(self.seed, 1)
        sr.addWidget(self.rand)
        f.addRow("Seed", QWidget_row(sr))
        self._form = f
        root.addLayout(f)

        pics = QHBoxLayout()
        self.before = QLabel("Original")
        self.after = QLabel("Result appears here")
        for lab in (self.before, self.after):
            lab.setAlignment(Qt.AlignCenter)
            lab.setMinimumSize(200, 200)
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            lab.setObjectName("barLabel")
            pics.addWidget(lab, 1)
        root.addLayout(pics, 1)
        self.msg = _hint("")
        root.addWidget(self.msg)
        self.pbar = ProgressRow()
        root.addWidget(self.pbar)

        b1 = QHBoxLayout()
        self.run_btn = QPushButton("Run")
        self.run_btn.setDefault(True)
        self.run_btn.clicked.connect(self.run)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        b1.addWidget(self.run_btn)
        b1.addWidget(self.cancel_btn)
        b1.addStretch(1)
        root.addLayout(b1)
        b2 = QHBoxLayout()
        self.apply_btn = QPushButton("Apply to model")
        self.apply_btn.setToolTip("Show the result on the model. The texture file on disk is not changed.")
        self.apply_btn.clicked.connect(self.apply)
        self.revert_btn = QPushButton("Revert")
        self.revert_btn.clicked.connect(self.revert)
        self.save_btn = QPushButton("Save as…")
        self.save_btn.setToolTip("Write the result as a new PNG. Your original is never overwritten.")
        self.save_btn.clicked.connect(self.save)
        self.big_btn = QPushButton("Larger view")
        self.big_btn.clicked.connect(self.larger)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for b in (self.apply_btn, self.revert_btn, self.save_btn, self.big_btn):
            b2.addWidget(b)
        b2.addStretch(1)
        b2.addWidget(close)
        root.addLayout(b2)
        self._set_result_buttons()

        self.info = None
        self._connect()
        self._fill_actions(S("comfy_tex_action", ""))
        if self.orig is None:
            self.msg.setText("That texture's pixels can't be read.")
            self.run_btn.setEnabled(False)

    # ----- setup -----
    def _connect(self):
        try:
            self.info = cc.server_info(cc.normalize_url(str(self.settings.value("comfy_url", cc.DEFAULT_URL))))
        except cc.ComfyError as e:
            self.info = None
            self.msg.setText(f"{e}. Connect in the AI panel first.")
            return
        self.ckpt.clear()
        self.ckpt.addItems(self.info["checkpoints"])
        want = str(self.settings.value("comfy_ckpt", "")) or cc.pick_checkpoint(self.info["checkpoints"], "balanced")
        if want:
            self.ckpt.setCurrentIndex(max(0, self.ckpt.findText(want)))
        self.upscaler.clear()
        self.upscaler.addItems(self.info["upscalers"])
        pref = str(self.settings.value("comfy_upscaler", "")) or cc.pick_default(self.info["upscalers"], "ultrasharp") \
            or cc.pick_default(self.info["upscalers"], "4x")
        if pref:
            self.upscaler.setCurrentIndex(max(0, self.upscaler.findText(pref)))
        self.msg.setText(f"Connected: ComfyUI {self.info['version']} · {self.info['gpu']}")

    def _fill_actions(self, want: str):
        self.actions = self.store.list()
        self.action_box.blockSignals(True)
        self.action_box.clear()
        for a in self.actions:
            self.action_box.addItem(a["name"] + ("" if a["builtin"] else "  (yours)"))
        i = next((k for k, a in enumerate(self.actions) if a["name"] == want), 0)
        self.action_box.setCurrentIndex(i)
        self.action_box.blockSignals(False)
        self._action_changed()

    def current_action(self) -> dict:
        return self.actions[max(0, self.action_box.currentIndex())]

    def _action_changed(self, *_):
        a = self.current_action()
        kind = a["builtin"]
        note = a.get("note") or ("Your workflow. The texture goes into its first Load Image node; the prompt "
                                 "replaces its positive prompt if you type one.")
        self.action_note.setText(note)
        _show_row(self._form, self.prompt, kind != "upscale")
        _show_row(self._form, self.neg, kind == "restyle")
        _show_row(self._form, self.ckpt, kind == "restyle")
        _show_row(self._form, self.denoise, kind == "restyle")
        _show_row(self._form, self.upscaler, kind == "upscale")
        self.keep.setChecked(bool(a["keep_size"]))
        self._generative = kind != "upscale"
        _show_row(self._form, self.mask_cb, self._generative)
        self._update_tile_row()
        hint = ca.uv_hint(uv_stats_for(self.viewer, self.entry), generative=kind != "upscale")
        self.uv_note.setText(hint)
        self.uv_note.setVisible(bool(hint))
        self.prompt.setPlaceholderText(a.get("prompt") or ("What the picture should become" if kind == "restyle"
                                                           else "Optional: replaces the prompt in your workflow"))
        self._show_original()

    def _add_action(self):
        dlg = ActionEditDialog(self)
        if dlg.exec() and dlg.action():
            try:
                self.store.save(dlg.action())
            except (cc.ComfyError, OSError) as e:
                self.msg.setText(f"Could not save the action: {e}")
                return
            self._fill_actions(dlg.action()["name"])

    # ----- pictures -----
    def _tile_size(self) -> int:
        return max(256, int(self.current_action()["max_input"]))

    def _tile_possible(self) -> bool:
        a = self.current_action()
        return bool(self.orig is not None and self._generative and int(a["max_input"]) > 0
                    and max(self.orig.shape[:2]) > int(a["max_input"]))

    def _update_tile_row(self):
        ok = self._tile_possible()
        if ok:
            h, w = self.orig.shape[:2]
            t = self._tile_size()
            n = len(ca.tile_grid(w, h, t, t // 8)) + 1
            self.tile_cb.setText(f"Edit in tiles to keep full detail (up to {n} runs)")
        _show_row(self._form, self.tile_cb, ok)

    def _get_mask(self):
        """The painted-area mask at the texture's full size (computed once). None when the parts have no UVs."""
        if not self._mask_tried and self.orig is not None:
            self._mask_tried = True
            h, w = self.orig.shape[:2]
            self.msg.setText("Preparing the UV mask…")
            QApplication.processEvents()
            try:
                self._mask = uv_mask_for(self.viewer, self.entry, w, h,
                                         lambda k, n: (self.msg.setText(f"Preparing the UV mask… {100 * k // max(n, 1)}%"),
                                                       QApplication.processEvents()))
            except Exception as e:
                self._mask = None
                self.msg.setText(f"Could not build the UV mask: {e}")
            if self._mask is None:
                self.mask_cb.setChecked(False)
                self.mask_cb.setEnabled(False)
                self.mask_cb.setToolTip("These parts have no UV coordinates, so there is no painted area to limit the edit to.")
            else:
                self.msg.setText(f"UV mask ready: {100.0 * self._mask.mean():.0f}% of the texture is painted.")
        return self._mask

    def _mask_active(self) -> bool:
        return self._generative and self.mask_cb.isEnabled() and self.mask_cb.isChecked()

    def _orig_rgb(self) -> np.ndarray:
        o = self.orig
        return np.ascontiguousarray(o[:, :, :3] if o.shape[2] >= 3 else np.repeat(o[:, :, :1], 3, axis=2))

    def _show_original(self):
        if self.orig is None:
            return
        mask = self._get_mask() if self._mask_active() else None
        key = (mask is not None)
        if self._orig_img is None or self._orig_img[0] != key:
            rgb = self._orig_rgb()
            if mask is not None:
                rgb = rgb.copy()
                rgb[~mask] = (rgb[~mask] * 0.35).astype(np.uint8)         # dim what will not change
            self._orig_img = (key, array_to_qimage(rgb))
        self._fit(self.before, self._orig_img[1])

    def _mask_toggled(self, *_):
        self._show_original()
        if self.raw_img is not None:
            self._compose()

    def _fit(self, label, img: QImage):
        if not img.isNull() and label.width() > 8:
            label.setPixmap(QPixmap.fromImage(img).scaled(label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._show_original()
        if self.result_rgb is not None:
            self._fit(self.after, array_to_qimage(self.result_rgb))

    def showEvent(self, e):
        super().showEvent(e)
        self._show_original()

    # ----- running -----
    def _busy(self, on):
        self.run_btn.setEnabled(not on)
        self.cancel_btn.setEnabled(on)
        self.pbar.start() if on else self.pbar.finish()

    def run(self):
        if self.orig is None:
            return
        if self.info is None:
            self._connect()
            if self.info is None:
                return
        a = self.current_action()
        if self.rand.isChecked():
            self.seed.setValue(cc.random_seed())
        png, (w, h) = to_send_png(self.orig, int(a["max_input"]))
        opt = {"prompt": self.prompt.toPlainText().strip(), "negative": self.neg.text(), "seed": self.seed.value(),
               "width": w, "height": h, "checkpoint": self.ckpt.currentText(), "denoise": self.denoise.value(),
               "upscale_model": self.upscaler.currentText()}
        self.settings.setValue("comfy_tex_prompt", opt["prompt"])
        self.settings.setValue("comfy_tex_neg", opt["negative"])
        self.settings.setValue("comfy_tex_denoise", self.denoise.value())
        self.settings.setValue("comfy_tex_seed", self.seed.value())
        self.settings.setValue("comfy_tex_action", a["name"])
        self.settings.setValue("comfy_tex_mask", "true" if self.mask_cb.isChecked() else "false")
        self.settings.setValue("comfy_upscaler", opt["upscale_model"])
        self.settings.setValue("comfy_tex_tiles", "true" if self.tile_cb.isChecked() else "false")
        if self._tile_possible() and self.tile_cb.isChecked():
            return self._run_tiled(a, opt, png)
        self._busy(True)
        self.worker = ActionWorker(str(self.settings.value("comfy_url", cc.DEFAULT_URL)), a, [("texture", png)], opt)
        self.worker.progress.connect(self.msg.setText)
        self.worker.steps.connect(self.pbar.update_steps)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    # ----- tiled edit: an overview pass, then full-detail tiles, matched to it and blended -----
    def _run_tiled(self, action: dict, opt: dict, overview_png: bytes):
        H, W = self.orig.shape[:2]
        tile = self._tile_size()
        overlap = tile // 8
        grid = ca.tile_grid(W, H, tile, overlap)
        mask = self._get_mask() if self._mask_active() else None
        need = [b for b in grid if mask is None or ca.tile_needed(b, mask, ca.default_gutter(W, H) + 2)]
        self._t = {"action": action, "opt": opt, "grid": grid, "need": list(need), "results": {}, "ref": None,
                   "overlap": overlap, "total": len(need) + 1, "n": 0, "box": None}
        self._busy(True)
        self._tile_start(overview_png, "Overview pass")

    def _tile_start(self, png: bytes, label: str):
        t = self._t
        t["n"] += 1
        self.msg.setText(f"Run {t['n']} of {t['total']}: {label}")
        self.worker = ActionWorker(str(self.settings.value("comfy_url", cc.DEFAULT_URL)), t["action"], [("texture", png)], t["opt"])
        self.worker.steps.connect(self.pbar.update_steps)
        self.worker.done.connect(self._tile_done)
        self.worker.failed.connect(self._tile_failed)
        self.worker.start()

    def _tile_failed(self, text: str):
        self._t = None
        self._busy(False)
        self.msg.setText("Tiled edit stopped: " + text if text != "Cancelled" else "Cancelled.")

    def _tile_done(self, png: bytes):
        t = self._t
        if t is None:
            return
        img = QImage.fromData(QByteArray(png))
        if img.isNull():
            return self._tile_failed("ComfyUI returned something that is not an image")
        H, W = self.orig.shape[:2]
        if t["ref"] is None:                                           # the overview, brought to the full size
            t["ref"] = qimage_to_rgb(img.scaled(W, H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                                     if (img.width(), img.height()) != (W, H) else img)
        else:
            x0, y0, x1, y1 = t["box"]
            if (img.width(), img.height()) != (x1 - x0, y1 - y0):
                img = img.scaled(x1 - x0, y1 - y0, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            t["results"][t["box"]] = qimage_to_rgb(img)
        if t["need"]:
            box = t["need"].pop(0)
            t["box"] = box
            x0, y0, x1, y1 = box
            crop = self._orig_rgb()[y0:y1, x0:x1]
            t["opt"] = dict(t["opt"], width=x1 - x0, height=y1 - y0)
            return self._tile_start(png_bytes(array_to_qimage(crop)), f"tile {t['n']} (of {t['total'] - 1})")
        self.msg.setText("Blending the tiles…")
        QApplication.processEvents()
        tiles = [(b, t["results"].get(b)) for b in t["grid"]]
        out = ca.assemble_tiles(t["ref"], tiles, t["overlap"], max(8, self._tile_size() // 8))
        self._t = None
        self._busy(False)
        self.raw_img = array_to_qimage(out)
        self._compose()

    def cancel(self):
        if self.worker is not None:
            self.worker.cancel()
            self.msg.setText("Cancelling…")

    def _finished(self, png: bytes):
        self._busy(False)
        img = QImage.fromData(QByteArray(png))
        if img.isNull():
            self.msg.setText("ComfyUI returned something that is not an image.")
            return
        self.raw_img = img
        self._compose()

    def _compose(self):
        """Make the result from ComfyUI's picture: scaled to the original size when asked (always with the UV mask),
        and, with the UV mask, changed only where the texture is painted."""
        img = self.raw_img
        oh, ow = self.orig.shape[:2]
        masked = self._mask_active() and self._get_mask() is not None
        if (self.keep.isChecked() or masked) and (img.width(), img.height()) != (ow, oh):
            img = img.scaled(ow, oh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        rgb = qimage_to_rgb(img)
        note = ""
        if masked:
            rgb = ca.blend_into_islands(self._orig_rgb(), rgb, self._mask, ca.default_gutter(ow, oh))
            note = " Only the painted parts were changed."
        self.result_rgb = rgb
        out = array_to_qimage(rgb)
        self.result_png = png_bytes(out)
        self._fit(self.after, out)
        self._set_result_buttons()
        self.msg.setText(f"Done: {out.width()}×{out.height()} px.{note} Apply it to see it on the model, or Save as… to keep it.")

    def _failed(self, text: str):
        self._busy(False)
        self.msg.setText(text)

    def _set_result_buttons(self):
        has = self.result_rgb is not None
        for b in (self.apply_btn, self.save_btn, self.big_btn):
            b.setEnabled(has)
        self.revert_btn.setEnabled(bool(self.applied))

    # ----- using the result -----
    def _same_model(self) -> bool:
        a, b = self.actors_at_open, self.viewer.actors
        return len(a) == len(b) and all(x is y for x, y in zip(a, b))

    def apply(self):
        if self.result_rgb is None:
            return
        if not self._same_model():
            self.msg.setText("The model has changed since this window opened. Close it and open the texture again.")
            return
        if self.applied:
            revert_texture(self.viewer, self.applied)             # replacing an earlier apply: go back to the original first
        try:
            self.applied = apply_texture(self.viewer, self.entry, ca.keep_alpha(self.result_rgb, self.orig))
        except Exception as e:
            self.applied = []
            self.msg.setText(f"Could not put the picture on the model: {e}")
            return
        self.panel.refresh()
        self._set_result_buttons()
        self.msg.setText("Applied to the model in the view. The file on disk is unchanged; use Save as… to keep the "
                         "picture, or Revert to go back.")

    def revert(self):
        if self.applied and self._same_model():
            revert_texture(self.viewer, self.applied)
            self.applied = []
            self.panel.refresh()
            self.msg.setText("Back to the original texture.")
        self._set_result_buttons()

    def save(self):
        if self.result_png is None:
            return
        path = getattr(self.viewer, "path", None)
        folder = os.path.dirname(path) if path else (QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
                                                     or str(Path.home()))
        stem = (Path(path).stem if path else "texture") + "_" + role_slug(self.entry["role"])
        fn, _ = QFileDialog.getSaveFileName(self, "Save the picture as a new file", os.path.join(folder, stem + "_ai.png"),
                                            "PNG image (*.png)")
        if not fn:
            return
        img = QImage.fromData(QByteArray(self.result_png))
        img.setText("Comment", f"{PROVENANCE}: {self.current_action()['name']}")
        if img.save(fn, "PNG"):
            self.msg.setText("Saved " + os.path.basename(fn))
        else:
            self.msg.setText("Could not save that file.")

    def larger(self):
        if self.result_png:
            from ai_panel import ResultPreview
            ResultPreview(self, self.result_png, self.save).show()

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)


class BatchUpscaleDialog(QDialog):
    """Upscale several of the model's textures in one go with an upscale model from ComfyUI.

    Textures that would be too big, or are already big, are listed but cannot be ticked, with the reason. Results are
    always saved as new files in a folder of your choice (nothing is overwritten) and can also be put on the model in
    the view; Revert undoes that."""

    def __init__(self, panel, viewer, entries: list):
        super().__init__(panel)
        self.panel, self.viewer, self.entries = panel, viewer, entries
        self.settings = viewer.settings
        self.actors_at_open = list(viewer.actors)
        self.worker = None
        self.applied, self.queue, self.plans, self.stats = [], [], [], []
        self.cancelled = False
        self.info = None
        self.setWindowTitle("Upscale textures")
        self.setMinimumSize(560, 560)
        root = QVBoxLayout(self)
        root.addWidget(_hint("Makes the ticked textures bigger and sharper with an upscale model. Nothing is repainted, so "
                             "this is the safe way to improve a texture. Textures flagged below get too little of the "
                             "model's detail (low texel density) once the UV tests have run."))
        f = _form()
        self.model = QComboBox()
        self.model.currentIndexChanged.connect(self._replan)
        f.addRow("Upscale model", self.model)
        root.addLayout(f)
        self.list = QListWidget()
        self.list.setMinimumHeight(180)
        root.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, fn in (("Select flagged", self._sel_flagged), ("Select all", self._sel_all), ("Select none", self._sel_none)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        root.addLayout(row)
        f = _form()
        path = getattr(viewer, "path", None)
        stem = Path(path).stem if path else "model"
        folder = os.path.join(os.path.dirname(path), stem + "_upscaled") if path else os.path.join(
            QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home()), "upscaled")
        self.folder = QLineEdit(folder)
        brow = QHBoxLayout()
        brow.addWidget(self.folder, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        brow.addWidget(browse)
        f.addRow("Save the results in", QWidget_row(brow))
        root.addLayout(f)
        self.apply_cb = QCheckBox("Also show them on the model in the view")
        self.apply_cb.setChecked(True)
        root.addWidget(self.apply_cb)
        self.msg = _hint("")
        root.addWidget(self.msg)
        self.pbar = ProgressRow()
        root.addWidget(self.pbar)
        b = QHBoxLayout()
        self.run_btn = QPushButton("Upscale")
        self.run_btn.setDefault(True)
        self.run_btn.clicked.connect(self.run)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        self.revert_btn = QPushButton("Revert the view")
        self.revert_btn.setEnabled(False)
        self.revert_btn.clicked.connect(self.revert)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for w in (self.run_btn, self.cancel_btn, self.revert_btn):
            b.addWidget(w)
        b.addStretch(1)
        b.addWidget(close)
        root.addLayout(b)
        self._connect()

    def _connect(self):
        try:
            self.info = cc.server_info(cc.normalize_url(str(self.settings.value("comfy_url", cc.DEFAULT_URL))))
        except cc.ComfyError as e:
            self.msg.setText(f"{e}. Connect in the AI panel first.")
            self.run_btn.setEnabled(False)
            return
        ups = self.info["upscalers"]
        if not ups:
            self.msg.setText("ComfyUI has no upscale models installed. Put one (for example 4x-UltraSharp or "
                             "RealESRGAN_x2plus) in ComfyUI's models/upscale_models folder, then reopen this window.")
            self.run_btn.setEnabled(False)
            return
        self.model.blockSignals(True)
        self.model.addItems(ups)
        pref = str(self.settings.value("comfy_upscaler", "")) or cc.pick_default(ups, "ultrasharp") or cc.pick_default(ups, "4x")
        if pref:
            self.model.setCurrentIndex(max(0, self.model.findText(pref)))
        self.model.blockSignals(False)
        self.msg.setText(f"Connected: ComfyUI {self.info['version']} · {self.info['gpu']}")
        self._replan()

    def _replan(self, *_):
        factor = ca.upscale_factor(self.model.currentText())
        self.list.clear()
        self.plans, self.stats = [], []
        flagged = False
        for e in self.entries:
            w, h = e["size"] if e.get("size") else (0, 0)
            plan = ca.plan_upscale(w, h, factor, e["role"]) if w and h else \
                {"ok": False, "out_w": 0, "out_h": 0, "renormalize": False, "notes": [], "reason": "size unknown"}
            st = uv_stats_for(self.viewer, e)
            flag = bool(st) and st["low_pct"] >= ca.LOW_DENSITY_FLAG
            self.plans.append(plan)
            self.stats.append(st)
            n = len(e["parts"])
            head = f"{e['role']}  ·  {w}×{h}" + (f" → {plan['out_w']}×{plan['out_h']}" if plan["ok"] else "") + \
                   f"  ·  used by {n} part{'s' if n != 1 else ''}"
            if not plan["ok"]:
                line2 = "Skipped: " + plan["reason"]
            else:
                bits = []
                if st is None:
                    bits.append("UV tests not run, so low texel density can't be checked")
                elif flag:
                    bits.append(f"flagged: {st['low_pct']:.0f}% of its surface has low texel density")
                else:
                    bits.append(f"texel density looks fine ({st['low_pct']:.0f}% low)")
                bits += plan["notes"]
                line2 = "; ".join(bits)
            it = QListWidgetItem(head + "\n    " + line2)
            if plan["ok"]:
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if flag else Qt.Unchecked)
                flagged = flagged or flag
            else:
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsUserCheckable)
            self.list.addItem(it)
        if not flagged and any(p["ok"] for p in self.plans):
            self.msg.setText("Nothing is flagged, or the UV tests haven't been run (Materials > UV). Tick the textures you want.")

    def _each(self, fn):
        for i in range(self.list.count()):
            if self.plans[i]["ok"]:
                fn(i, self.list.item(i))

    def _sel_flagged(self):
        self._each(lambda i, it: it.setCheckState(Qt.Checked if (self.stats[i] and self.stats[i]["low_pct"] >= ca.LOW_DENSITY_FLAG)
                                                  else Qt.Unchecked))

    def _sel_all(self):
        self._each(lambda i, it: it.setCheckState(Qt.Checked))

    def _sel_none(self):
        self._each(lambda i, it: it.setCheckState(Qt.Unchecked))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for the upscaled textures", self.folder.text())
        if d:
            self.folder.setText(d)

    # ----- running one after another -----
    def _busy(self, on):
        self.run_btn.setEnabled(not on)
        self.cancel_btn.setEnabled(on)
        self.model.setEnabled(not on)
        self.pbar.start() if on else self.pbar.finish()

    def _same_model(self) -> bool:
        a, b = self.actors_at_open, self.viewer.actors
        return len(a) == len(b) and all(x is y for x, y in zip(a, b))

    def run(self):
        self.queue = [i for i in range(self.list.count()) if self.plans[i]["ok"] and self.list.item(i).checkState() == Qt.Checked]
        if not self.queue:
            self.msg.setText("Tick at least one texture.")
            return
        if not self._same_model():
            self.msg.setText("The model has changed since this window opened. Close it and open it again.")
            return
        folder = self.folder.text().strip()
        if not folder:
            self.msg.setText("Choose a folder for the results.")
            return
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError as e:
            self.msg.setText(f"Could not use that folder: {e}")
            return
        self.settings.setValue("comfy_upscaler", self.model.currentText())
        self.total, self.done_n, self.failed_list, self.saved = len(self.queue), 0, [], []
        self.cancelled = False
        self._busy(True)
        self._next()

    def _next(self):
        if self.cancelled or not self.queue:
            return self._finish()
        from analysis import texture_to_array
        i = self.queue.pop(0)
        e = self.entries[i]
        self.cur = i
        self.cur_orig = texture_to_array(e["tex"], 1 << 30)
        if self.cur_orig is None:
            self.failed_list.append(f"{e['role']}: pixels can't be read")
            return self._next()
        png, _wh = to_send_png(self.cur_orig, 0)
        self.msg.setText(f"Texture {self.done_n + len(self.failed_list) + 1} of {self.total}: {e['role']}")
        self.worker = ActionWorker(str(self.settings.value("comfy_url", cc.DEFAULT_URL)), ca.BUILTINS[0], [("texture", png)],
                                   {"upscale_model": self.model.currentText()})
        self.worker.steps.connect(self.pbar.update_steps)
        self.worker.done.connect(self._one_done)
        self.worker.failed.connect(self._one_failed)
        self.worker.start()

    def _one_failed(self, text: str):
        e = self.entries[self.cur]
        if text == "Cancelled":
            self.cancelled = True
        else:
            self.failed_list.append(f"{e['role']}: {text}")
        self._next()

    def _one_done(self, png: bytes):
        e, plan = self.entries[self.cur], self.plans[self.cur]
        img = QImage.fromData(QByteArray(png))
        if img.isNull():
            self.failed_list.append(f"{e['role']}: ComfyUI returned something that is not an image")
            return self._next()
        rgb = qimage_to_rgb(img)
        if plan["renormalize"]:
            rgb = ca.renormalize_normals(rgb)
        arr = ca.keep_alpha(rgb, self.cur_orig)
        out = array_to_qimage(arr)
        out.setText("Comment", f"{PROVENANCE}: upscaled with {self.model.currentText()}")
        path = ca.unique_path(self.folder.text().strip(), f"{role_slug(e['role'])}_{out.width()}x{out.height()}.png")
        if not out.save(path, "PNG"):
            self.failed_list.append(f"{e['role']}: could not write {os.path.basename(path)}")
            return self._next()
        self.saved.append(os.path.basename(path))
        if self.apply_cb.isChecked() and self._same_model():
            try:
                self.applied.extend(apply_texture(self.viewer, e, arr))
            except Exception as ex:
                self.failed_list.append(f"{e['role']}: saved, but could not be put on the model ({ex})")
        self.done_n += 1
        self._next()

    def _finish(self):
        self._busy(False)
        if self.applied:
            self.panel.refresh()
        self.revert_btn.setEnabled(bool(self.applied))
        txt = ("Cancelled. " if self.cancelled else "") + f"{self.done_n} of {self.total} upscaled and saved in {self.folder.text().strip()}."
        if self.failed_list:
            txt += " Problems: " + "; ".join(self.failed_list)
        self.msg.setText(txt)

    def cancel(self):
        self.cancelled = True
        self.queue = []
        if self.worker is not None:
            self.worker.cancel()
        self.msg.setText("Cancelling…")

    def revert(self):
        if self.applied and self._same_model():
            revert_texture(self.viewer, self.applied)
            self.applied = []
            self.panel.refresh()
            self.msg.setText("The view is back to the original textures. The upscaled files are still saved.")
        self.revert_btn.setEnabled(bool(self.applied))

    def closeEvent(self, e):
        self.cancelled = True
        self.queue = []
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)


def QWidget_row(layout):
    """A plain widget holding a layout, so a row of controls can be one field of a form."""
    w = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    w.setLayout(layout)
    return w


# ---- texture a model with TRELLIS.2 ---------------------------------------------------------------------------------

def trellis_parts(viewer) -> list:
    """[(actor index, name)] of the parts that have UVs (TRELLIS.2 paints on the UVs it is given)."""
    from analysis import uv_part_triangles
    from formats import _mapper_data
    out = []
    for i, a in enumerate(viewer.actors):
        try:
            ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())
            if ds is not None and uv_part_triangles(ds) is not None:
                out.append((i, getattr(a, "_name", "") or f"Part {i + 1}"))
        except Exception:
            continue
    return out


def part_geometry(viewer, idx: int) -> tuple:
    """(world-space points turned Y-up, UVs with V up, triangles) of one part."""
    import trellis_tex as tt
    from analysis import uv_part_triangles
    from formats import _mapper_data
    from vtkmodules.util import numpy_support
    a = viewer.actors[idx]
    ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())
    got = uv_part_triangles(ds)
    if got is None:
        raise tt.TrellisError("This part has no UVs")
    uv, tris = got
    pts = numpy_support.vtk_to_numpy(ds.GetPoints().GetData()).astype(np.float64)[:, :3]
    try:
        a.ComputeMatrix()
    except Exception:
        pass
    m = a.GetMatrix()
    M = np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])
    pts = pts @ M[:3, :3].T + M[:3, 3]
    return tt.to_y_up(pts, viewer.up_axis), uv, tris


def write_part_glb(viewer, idx: int, path: str) -> dict:
    """Write one part to a .glb for ComfyUI."""
    import trellis_tex as tt
    return tt.write_glb(path, *part_geometry(viewer, idx))


def write_parts_glb(viewer, idxs, path: str) -> dict:
    """Write several parts that share one UV layout to a single .glb (one mesh), so TRELLIS.2 textures them together."""
    import trellis_tex as tt
    return tt.write_glb(path, *tt.merge_meshes([part_geometry(viewer, i) for i in idxs]))


class TrellisWorker(QThread):
    progress = Signal(str)
    steps = Signal(int, int, float, float, object)
    done = Signal(bytes, bytes)
    failed = Signal(str)

    def __init__(self, base, glb_path, reference_png, opt):
        super().__init__()
        self.base, self.glb_path, self.ref, self.opt = base, glb_path, reference_png, opt
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        import trellis_tex as tt
        try:
            b, m = tt.run(self.base, self.glb_path, self.ref, self.opt, self.progress.emit, lambda: self._cancel,
                          self.steps.emit)
            self.done.emit(b, m)
        except cc.Cancelled:
            self.failed.emit("Cancelled")
        except cc.ComfyError as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(f"Unexpected problem: {e}")
        finally:
            try:
                os.remove(self.glb_path)
            except OSError:
                pass


OVERLAP_LIMIT = 0.02                                          # parts sharing more of the UV space than this cannot share a texture


class TrellisTextureDialog(QDialog):
    """Paint a base colour map and a metallic / roughness map on one part (or all parts sharing one UV layout) that already have UVs, with TRELLIS.2 in ComfyUI.
    The UVs are kept, so the maps fit the model as it is. Apply changes what the viewer shows; Save writes the maps as new
    pictures; Revert goes back. Your model file is never changed."""

    def __init__(self, panel, viewer):
        super().__init__(panel)
        self.panel, self.viewer = panel, viewer
        self.settings = viewer.settings
        self.actors_at_open = list(viewer.actors)
        self.worker = None
        self.run_targets = []                                # the parts the last run was made for
        self.result = None                                   # (base array, metallic/roughness array), top-down uint8
        self.applied = None
        self.setWindowTitle("Texture with TRELLIS.2")
        self.setMinimumSize(560, 640)
        root = QVBoxLayout(self)
        root.addWidget(_hint("Paints a base colour map and a metallic / roughness map on a part that already has UVs, "
                             "following a reference image of what it should look like. The UVs are kept as they are. "
                             "It needs ComfyUI with the ComfyUI-Trellis2 nodes, running on this computer; one run takes "
                             "a few minutes."))
        f = _form()
        self.part = QComboBox()
        self.parts = trellis_parts(viewer)
        self.overlap = 0.0
        if len(self.parts) > 1:
            self.overlap = self._overlap()
            self.part.addItem(f"All {len(self.parts)} parts (one shared texture)", -1)
        for i, name in self.parts:
            self.part.addItem(name, i)
        if len(self.parts) > 1 and self.overlap > OVERLAP_LIMIT:
            self.part.setCurrentIndex(1)                     # the parts reuse the same UV space: start with one part
        f.addRow("Part to texture", self.part)
        self.ref = QLineEdit(str(self.settings.value("trellis_ref", "")))
        row = QHBoxLayout()
        row.addWidget(self.ref, 1)
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse)
        row.addWidget(b)
        f.addRow("Reference image", QWidget_row(row))
        self.model = QComboBox()
        self.model.setEditable(True)
        f.addRow("TRELLIS.2 model", self.model)
        self.res = QComboBox()
        for r in (512, 1024, 1536):
            self.res.addItem(str(r), r)
        self.res.setCurrentIndex(1)
        f.addRow("Generation resolution", self.res)
        self.tsize = QComboBox()
        for r in (1024, 2048, 4096):
            self.tsize.addItem(f"{r} × {r}", r)
        self.tsize.setCurrentIndex(1)
        f.addRow("Texture size", self.tsize)
        self.steps_sp = QSpinBox()
        self.steps_sp.setRange(1, 50)
        self.steps_sp.setValue(12)
        f.addRow("Steps", self.steps_sp)
        self.guid = QDoubleSpinBox()
        self.guid.setRange(0.5, 15.0)
        self.guid.setSingleStep(0.5)
        self.guid.setDecimals(1)
        self.guid.setValue(float(self.settings.value("trellis_guidance", 1.0)))
        f.addRow("Guidance (1 = TRELLIS.2's default; higher follows the image more closely, try 4 to 8)", self.guid)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.setValue(cc.random_seed())
        self.rand_cb = QCheckBox("New random seed every run")
        self.rand_cb.setChecked(True)
        srow = QHBoxLayout()
        srow.addWidget(self.seed)
        srow.addWidget(self.rand_cb, 1)
        f.addRow("Seed", QWidget_row(srow))
        root.addLayout(f)
        self.mr_cb = QCheckBox("Also replace the roughness / metallic map")
        self.mr_cb.setChecked(True)
        root.addWidget(self.mr_cb)
        root.addWidget(_hint("The normal map and anything else on the model stay as they are. The reference image should "
                             "show the same object, seen from the front, ideally on a plain background."))
        prev = QHBoxLayout()
        self.p_ref, self.p_base, self.p_mr = QLabel(), QLabel(), QLabel()
        for lab, t in ((self.p_ref, "reference"), (self.p_base, "base colour"), (self.p_mr, "metallic / roughness")):
            lab.setMinimumSize(150, 150)
            lab.setAlignment(Qt.AlignCenter)
            lab.setObjectName("barLabel")
            lab.setText(t)
            prev.addWidget(lab, 1)
        root.addLayout(prev)
        self.msg = _hint("")
        root.addWidget(self.msg)
        self.pbar = ProgressRow()
        root.addWidget(self.pbar)
        b = QHBoxLayout()
        self.run_btn = QPushButton("Generate")
        self.run_btn.setDefault(True)
        self.run_btn.clicked.connect(self.run)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        self.apply_btn = QPushButton("Apply to the model")
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.apply)
        self.revert_btn = QPushButton("Revert")
        self.revert_btn.setEnabled(False)
        self.revert_btn.clicked.connect(self.revert)
        self.save_btn = QPushButton("Save maps…")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        for w in (self.run_btn, self.cancel_btn, self.apply_btn, self.revert_btn, self.save_btn):
            b.addWidget(w)
        b.addStretch(1)
        b.addWidget(close)
        root.addLayout(b)
        self._connect()
        self._show_ref()
        self.ref.editingFinished.connect(self._show_ref)

    # ---- setup
    def _overlap(self) -> float:
        """The share of the UV space that more than one part uses (0 = the parts share one layout without overlap)."""
        import trellis_tex as tt
        from analysis import uv_part_triangles
        from formats import _mapper_data
        try:
            got = []
            for i, _n in self.parts:
                a = self.viewer.actors[i]
                r = uv_part_triangles(getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper()))
                if r is not None:
                    got.append(r)
            return tt.uv_overlap(got)
        except Exception:
            return 0.0

    def _targets(self) -> list:
        """The actor indexes the chosen entry stands for."""
        d = self.part.currentData()
        return [i for i, _n in self.parts] if d == -1 else [d]

    def _url(self) -> str:
        return str(self.settings.value("comfy_url", cc.DEFAULT_URL))

    def _connect(self):
        import trellis_tex as tt
        if self.part.count() == 0:
            self.msg.setText("No part of this model has UVs. Make some first with Generate UVs (UV tab).")
            self.run_btn.setEnabled(False)
            return
        base = cc.normalize_url(self._url())
        try:
            cc.get_json(base, "/system_stats")
        except cc.ComfyError as e:
            self.msg.setText(f"{e}. Start ComfyUI (with the Trellis2 nodes) and reopen this window.")
            self.run_btn.setEnabled(False)
            return
        problem = tt.check_nodes(base)
        if problem:
            self.msg.setText(problem)
            self.run_btn.setEnabled(False)
            return
        if not tt.is_local(base):
            self.msg.setText("ComfyUI is not on this computer. It reads the model from a file here, so it has to run locally.")
            self.run_btn.setEnabled(False)
            return
        names = tt.model_choices(base) or [tt.DEFAULT_MODEL]
        self.model.addItems(names)
        want = str(self.settings.value("trellis_model", tt.DEFAULT_MODEL))
        self.model.setCurrentIndex(max(0, self.model.findText(want)))
        if len(self.parts) > 1 and self.overlap > OVERLAP_LIMIT:
            self.msg.setText(f"Connected. The parts reuse the same UV space ({self.overlap:.0%} overlap), so they cannot share "
                             "one texture: texture them one at a time.")
        else:
            self.msg.setText("Connected. Choose a part (or all parts) and a reference image, then Generate.")

    def _browse(self):
        path, _f = QFileDialog.getOpenFileName(self, "Reference image", self.ref.text() or str(Path.home()),
                                               "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.ref.setText(path)
            self._show_ref()

    def _show_ref(self):
        img = QImage(self.ref.text().strip()) if self.ref.text().strip() else QImage()
        if img.isNull():
            self.p_ref.setPixmap(QPixmap())
            self.p_ref.setText("reference")
        else:
            self._fit(self.p_ref, img)

    @staticmethod
    def _fit(label, img: QImage):
        label.setPixmap(QPixmap.fromImage(img).scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _same_model(self) -> bool:
        return list(self.viewer.actors) == self.actors_at_open

    def _busy(self, on: bool):
        for w in (self.run_btn, self.part, self.ref, self.model, self.res, self.tsize, self.steps_sp, self.guid, self.seed):
            w.setEnabled(not on)
        self.cancel_btn.setEnabled(on)
        self.apply_btn.setEnabled(not on and self.result is not None and self.applied is None)
        self.save_btn.setEnabled(not on and self.result is not None)
        if on:
            self.pbar.start()
        else:
            self.pbar.finish()

    # ---- run
    def run(self):
        import tempfile
        import trellis_tex as tt
        if not self._same_model():
            self.msg.setText("The model has changed since this window opened. Close it and open it again.")
            return
        ref_path = self.ref.text().strip()
        ref = QImage(ref_path) if ref_path else QImage()
        if ref.isNull():
            self.msg.setText("Choose a reference image (PNG or JPG) first.")
            return
        idx = self.part.currentData()
        if idx == -1 and self.overlap > OVERLAP_LIMIT:
            self.msg.setText(f"The parts overlap in UV space ({self.overlap:.0%} of the used area is shared), so one texture "
                             "would paint them over each other. Texture them one at a time, or give them separate UV "
                             "layouts with Generate UVs.")
            return
        glb = os.path.join(tempfile.gettempdir(), f"gleek3deek_trellis_{os.getpid()}_{'all' if idx == -1 else idx}.glb")
        try:
            info = write_parts_glb(self.viewer, self._targets(), glb) if idx == -1 else write_part_glb(self.viewer, idx, glb)
        except Exception as e:
            self.msg.setText(f"Could not prepare the model: {e}")
            return
        self.run_targets = self._targets()
        if self.rand_cb.isChecked():
            self.seed.setValue(cc.random_seed())
        opt = {"model": self.model.currentText().strip() or tt.DEFAULT_MODEL, "resolution": self.res.currentData(),
               "texture_size": self.tsize.currentData(), "steps": self.steps_sp.value(), "seed": self.seed.value(),
               "guidance": self.guid.value()}
        self.settings.setValue("trellis_guidance", self.guid.value())
        self.settings.setValue("trellis_ref", ref_path)
        self.settings.setValue("trellis_model", opt["model"])
        self.msg.setText(f"Sending {info['triangles']:,} triangles to ComfyUI…")
        self.result = None
        self._busy(True)
        self.worker = TrellisWorker(self._url(), glb, png_bytes(ref), opt)
        self.worker.progress.connect(self.msg.setText)
        self.worker.steps.connect(self.pbar.update_steps)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def cancel(self):
        if self.worker is not None:
            self.worker.cancel()
        self.msg.setText("Cancelling…")

    def _failed(self, text: str):
        self._busy(False)
        self.msg.setText("Cancelled." if text == "Cancelled" else text)

    def _finished(self, base_png: bytes, mr_png: bytes):
        b, m = QImage.fromData(QByteArray(base_png)), QImage.fromData(QByteArray(mr_png))
        if b.isNull() or m.isNull():
            self._busy(False)
            self.msg.setText("ComfyUI returned something that is not an image.")
            return
        self.result = (qimage_to_rgb(b), qimage_to_rgb(m))
        self._fit(self.p_base, b)
        self._fit(self.p_mr, m)
        self._busy(False)
        self.msg.setText(f"Done: base colour {b.width()}×{b.height()}"
                         + ("" if self.mr_cb.isChecked() else ", roughness / metallic not used")
                         + ". Press Apply to put the maps on the model.")

    # ---- result
    def apply(self):
        if self.result is None or not self._same_model():
            return
        import trellis_tex as tt
        from analysis import OTHER_TEXTURE_SLOTS
        idxs = list(self.run_targets)
        self.viewer.uv_refresh()                              # drop the heatmap and old analysis before the maps go on
        saved = {"states": [], "done": []}
        for i in idxs:
            a = self.viewer.actors[i]
            saved["states"].append({"actor": a, "vis": a.GetMapper().GetScalarVisibility(), "color": a.GetProperty().GetColor(),
                                    "pbr": getattr(a, "_pbr", None), "pbr_map": getattr(a, "_pbr_map", None)})
        base_arr, mr_arr = self.result
        saved["done"] += apply_texture(self.viewer, {"role": "Base colour", "parts": idxs}, base_arr)
        orm = tt.orm_from_metallic_roughness(mr_arr) if self.mr_cb.isChecked() else None
        if orm is not None:
            label = OTHER_TEXTURE_SLOTS[0][1]
            saved["done"] += apply_texture(self.viewer, {"role": label, "parts": idxs}, orm)
        for i in idxs:
            a = self.viewer.actors[i]
            a.GetMapper().ScalarVisibilityOff()
            a.GetProperty().SetColor(1, 1, 1)
            if orm is not None:
                a._pbr = (float(orm[:, :, 2].mean()) / 255.0, float(orm[:, :, 1].mean()) / 255.0)
                a._pbr_map = (1.0, 1.0)
        self.applied = saved
        self._refresh_view()
        self.apply_btn.setEnabled(False)
        self.revert_btn.setEnabled(True)
        self.msg.setText("The maps are on the model. Revert puts the previous look back; Save maps… writes them as pictures.")

    def _refresh_view(self):
        v = self.viewer
        try:
            v._uv_tex_cache = {}
            v._install_env()
        except Exception:
            pass
        v.rw.Render()
        self.panel.refresh()

    def revert(self):
        st = self.applied
        if st is None or not self._same_model():
            return
        revert_texture(self.viewer, st["done"])
        for s in st["states"]:
            a = s["actor"]
            a.GetMapper().SetScalarVisibility(s["vis"])
            a.GetProperty().SetColor(*s["color"])
            for name, key in (("_pbr", "pbr"), ("_pbr_map", "pbr_map")):
                if s[key] is None:
                    if hasattr(a, name):
                        delattr(a, name)
                else:
                    setattr(a, name, s[key])
        self.applied = None
        self._refresh_view()
        self.revert_btn.setEnabled(False)
        self.apply_btn.setEnabled(self.result is not None)
        self.msg.setText("The model looks as it did before.")

    def save(self):
        if self.result is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Save the maps in", str(Path(getattr(self.viewer, "path", "") or str(Path.home())).parent))
        if not folder:
            return
        stem = Path(getattr(self.viewer, "path", "") or "model").stem
        out = []
        for name, arr in (("basecolor", self.result[0]), ("metallic_roughness", self.result[1])):
            img = array_to_qimage(arr)
            img.setText("Comment", "Made with TRELLIS.2 through Gleek3Deek")
            p = ca.unique_path(folder, f"{stem}_trellis_{name}.png")
            if img.save(p, "PNG"):
                out.append(os.path.basename(p))
        self.msg.setText("Saved: " + ", ".join(out) if out else "Could not write the pictures.")

    def closeEvent(self, e):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)
