"""Turntable and contact-sheet export: the dialogs, the rendering loop and the sheet drawing (Qt side).

The window-free parts (frame steps, GIF writer, ffmpeg command, sheet layout) are in turntable.py.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressDialog, QSlider, QSpinBox, QVBoxLayout)

import turntable as T


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------------------
# Pictures <-> arrays
# ---------------------------------------------------------------------------
def qimage_to_array(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h = img.width(), img.height()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=img.bytesPerLine() * h)
    return buf.reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3).copy()


# ---------------------------------------------------------------------------
# The turntable
# ---------------------------------------------------------------------------
def export_turntable(viewer, opts: dict, out_path: str, progress=None, cancelled=None) -> str:
    """A full turn of the camera around the model (the animation with no explode). See export_animation for the options."""
    return export_animation(viewer, dict(opts, explode_from=None, explode_to=None), out_path, progress, cancelled)


def webp_supported() -> bool:
    """Does this Qt have a WebP encoder (its imageformats plugin)?"""
    try:
        from PySide6.QtGui import QImageWriter
        return b"webp" in [bytes(f).lower() for f in QImageWriter.supportedImageFormats()]
    except Exception:
        return False


def encode_webp_still(img: QImage, quality: int = 92) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    ok = img.save(buf, "WEBP", int(quality))
    buf.close()
    if not ok or ba.isEmpty():
        raise RuntimeError("this Qt cannot write WebP pictures; choose GIF, MP4 or PNG frames")
    return bytes(ba)


PT_RATE_KEY = "animation/pt_seconds_per_sample_per_megapixel"


def saved_pt_rate() -> float:
    try:
        from settings_isolation import app_settings
        return float(app_settings().value(PT_RATE_KEY, 0.0) or 0.0)
    except Exception:
        return 0.0


def remember_pt_rate(seconds: float, spp: int, size: tuple):
    """Keep how long a path-traced picture took on this computer, so the dialog can estimate the next export."""
    try:
        from settings_isolation import app_settings
        mp = max(1, size[0]) * max(1, size[1]) / 1.0e6
        new = float(seconds) / (max(1, int(spp)) * mp)
        st = app_settings()
        st.setValue(PT_RATE_KEY, T.blend_rate(float(st.value(PT_RATE_KEY, 0.0) or 0.0), new))
    except Exception:
        pass


def _zoom_camera(viewer, zoom, z: float, render: bool = True):
    """Pull the camera back along its line of sight (and slide its target) by the fraction z of the way from the framing
    the person had to the framing of the fully exploded model. The turn already applied to the camera is kept."""
    fp0, fp1, d1, d0, s1, s0 = zoom[0], zoom[1], zoom[2], zoom[3], zoom[4], zoom[5]
    z = min(1.0, max(0.0, float(z)))
    cam = viewer.renderer.GetActiveCamera()
    cur_fp = np.array(cam.GetFocalPoint())
    rel = np.array(cam.GetPosition()) - cur_fp
    n = float(np.linalg.norm(rel)) or 1.0
    fp = fp0 + (fp1 - fp0) * z
    dist = d0 + (d1 - d0) * z
    cam.SetFocalPoint(*fp)
    cam.SetPosition(*(fp + rel / n * dist))
    cam.SetParallelScale(s0 + (s1 - s0) * z)
    viewer.renderer.ResetCameraClippingRange()
    if render:
        viewer.rw.Render()


def _zoom_ends(viewer, state, top: float):
    """The two framings of a zoom-out: as the person has it (in `state`) and the whole model fully exploded to `top`."""
    viewer.set_explode(top)
    viewer.fit_model(announce=False)
    cam = viewer.renderer.GetActiveCamera()
    fp1 = np.array(cam.GetFocalPoint())
    dist1 = float(np.linalg.norm(np.array(cam.GetPosition()) - fp1))
    scale1 = float(cam.GetParallelScale())
    viewer.turntable_restore(state)
    cam = viewer.renderer.GetActiveCamera()
    fp0 = np.array(cam.GetFocalPoint())
    dist0 = float(np.linalg.norm(np.array(cam.GetPosition()) - fp0))
    scale0 = float(cam.GetParallelScale())
    return (fp0, fp1, max(dist0, dist1), dist0, max(scale0, scale1), scale0)


def _explode_to(viewer, f: float, opts: dict, ranks, render: bool = True):
    """Move the parts to amount `f`, each one's own share if they are set to move one after another."""
    st = float(opts.get("stagger", 0.0))
    per = None
    if st > 0 and ranks is not None and opts.get("explode_from") is not None:
        per = T.stagger_unit_factors(f, float(opts["explode_from"]), float(opts["explode_to"]), ranks, st)
    viewer.set_explode(f, render=render, per_unit=per)


def _plan(opts: dict, n: int):
    """(camera steps, explode amounts or None) for an animation of n pictures."""
    steps = T.turn_steps(n, float(opts.get("turn", 360.0)), bool(opts.get("clockwise", True)))
    a, b = opts.get("explode_from"), opts.get("explode_to")
    factors = None if a is None or b is None else T.explode_factors(
        n, float(a), float(b), opts.get("ease", "smooth"), int(opts.get("hold", 0)), bool(opts.get("pingpong", False)))
    return steps, factors


class AnimationPreview:
    """Shows one picture of an animation in the viewport (the dialog's slider), and puts everything back afterwards."""

    def __init__(self, viewer):
        self.v = viewer
        self.base = viewer.turntable_state()
        self.explode = float(getattr(viewer, "explode", 0.0))
        self.style = viewer._explode_style() if hasattr(viewer, "_explode_style") else None
        self.cache = {}
        self.active = False

    def show(self, opts: dict, i: int):
        v = self.v
        n = max(2, int(opts.get("frames", 72)))
        i = min(max(0, int(i)), n - 1)
        steps, factors = _plan(opts, n)
        self.active = True
        v.turntable_restore(self.base, render=False)          # one picture at the end: no in-between ones to flicker
        ranks = zoom = None
        if factors is not None and v.can_explode():
            style = opts.get("explode_style") or self.style
            if style and style != v._explode_style():
                v.set_explode_style(style)
            if opts.get("ground_fixed", True):
                key = ("lock", style, factors[0])
                if key not in self.cache:
                    v._ground_lock = None
                    v.set_explode(factors[0])
                    self.cache[key] = v._ground_level()
                v._ground_lock = self.cache[key]
            else:
                v._ground_lock = None
            if opts.get("zoom_out") and max(factors) > min(factors):
                key = ("zoom", style, max(factors))
                if key not in self.cache:
                    self.cache[key] = _zoom_ends(v, self.base, max(factors))
                zoom = self.cache[key]
            if float(opts.get("stagger", 0.0)) > 0:
                ranks = v.explode_unit_ranks(opts.get("stagger_order", "outer"))
            _explode_to(v, factors[i], opts, ranks, render=False)
        v.turntable_step(float(sum(steps[:i + 1])), bool(opts.get("follow_light", True)), render=False)
        if zoom is not None:
            _zoom_camera(v, zoom, (factors[i] - min(factors)) / (max(factors) - min(factors)), render=False)
        v.rw.Render()

    def end(self):
        if not self.active:
            return
        self.active = False
        v = self.v
        v._ground_lock = None
        if self.style and self.style != v._explode_style():
            v.set_explode_style(self.style)
        v.set_explode(self.explode)
        v.turntable_restore(self.base)


def export_animation(viewer, opts: dict, out_path: str, progress=None, cancelled=None) -> str:
    """Grab a picture for each step of an animation (the camera turning, the parts moving apart, or both), and write the result.

    opts: fmt ('gif' | 'webp' | 'mp4' | 'png'), frames, fps, long_side (0 = viewport size), clockwise, follow_light,
    turn (degrees of camera turn, default 360; 0 = the camera stays), explode_from / explode_to (0..1; None = no explode),
    explode_style (radial | x | y | z; None = as set now), ease, hold (still frames at each end), pingpong (out and back),
    fit_exploded (frame the fully exploded model from the start), zoom_out (start as framed now and pull back to the fully exploded framing),
    stagger (0..0.9: parts set off one after another), stagger_order ('outer' | 'inner'), ground_fixed (default True: the ground stays at its first level).
    out_path: the file to write (a folder for 'png'). Returns the path written. The camera, lighting, explode and style are put back."""
    fmt = opts.get("fmt", "gif")
    n = max(2, int(opts.get("frames", 72)))
    fps = float(opts.get("fps", 24))
    ffmpeg = ""
    if fmt == "webp" and not webp_supported():
        raise RuntimeError("This Qt cannot write WebP pictures. Choose GIF, MP4 or PNG frames.")
    if fmt == "mp4":
        ffmpeg = T.find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("MP4 needs ffmpeg, which was not found. Install ffmpeg (or set GLEEK_FFMPEG to its path), "
                               "or choose GIF or PNG frames.")
    app = QApplication.instance()
    steps, factors = _plan(opts, n)
    if factors is not None and not viewer.can_explode():
        raise RuntimeError("this model has one piece, so there is nothing to explode")
    ranks = None
    rig = False
    zoom = None
    zoom_out = bool(opts.get("zoom_out")) and factors is not None and max(factors) > min(factors)
    old_explode = float(getattr(viewer, "explode", 0.0))
    old_style = viewer._explode_style() if hasattr(viewer, "_explode_style") else None
    state = viewer.turntable_state()
    # GIF and MP4 cannot hold transparency: with the screenshots' "transparent background" option on, the sky (and the floor's soft rim)
    # would come out black, or as whatever lies under the transparent pixels. Those formats are drawn on the background as it looks now.
    # PNG frames keep the transparency if the dialog's own box (which starts from that option) is ticked.
    was_transparent = bool(getattr(viewer, "shot_transparent", False))
    want_transparent = bool(opts.get("transparent", was_transparent)) and fmt in ("png", "webp")
    viewer.shot_transparent = want_transparent
    use_pt = bool(getattr(viewer, "pt_on", False)) and getattr(viewer, "_pt", None) is not None
    relight = use_pt and bool(opts.get("follow_light", True)) and bool(viewer.env.get("enabled"))
    if use_pt:
        viewer.pt_hold(True)
    tmpdir = tempfile.mkdtemp(prefix="gleek_turntable_") if fmt not in ("gif", "webp") else ""
    frames, stills, size, pt_times = [], [], None, []
    try:
        if factors is not None:
            if opts.get("explode_style") and opts["explode_style"] != old_style:
                viewer.set_explode_style(opts["explode_style"])
            if opts.get("ground_fixed", True):             # the ground stays where it is at the first picture
                viewer.set_explode(factors[0])
                viewer._ground_lock = viewer._ground_level()
            if float(opts.get("stagger", 0.0)) > 0:
                ranks = viewer.explode_unit_ranks(opts.get("stagger_order", "outer"))
            if zoom_out:                                   # start as framed now, end framed on the model at its widest
                zoom = _zoom_ends(viewer, state, max(factors))
            elif opts.get("fit_exploded", True):
                viewer.set_explode(max(factors))           # frame the model at its widest, so no frame cuts a part off
                viewer.fit_model(announce=False)
            if use_pt:                                     # build the scene so parts can be shifted in place from frame to frame
                viewer.set_explode(max(factors))
                rig = viewer.pt_rig_build()
        last_f = None
        for i, step in enumerate(steps):
            if cancelled and cancelled():
                raise Cancelled()
            if factors is not None and factors[i] != last_f:
                _explode_to(viewer, factors[i], opts, ranks)
                last_f = factors[i]
                if use_pt and not (rig and viewer.pt_rig_move()):          # shift the parts in place, or read them all again
                    if not viewer._pt_build():
                        raise RuntimeError("the path tracer could not follow the moving parts")
                    rig = False
            viewer.turntable_step(step, bool(opts.get("follow_light", True)))
            if zoom is not None:
                _zoom_camera(viewer, zoom, (factors[i] - min(factors)) / (max(factors) - min(factors)))
            if app is not None:
                app.processEvents()
            if use_pt:
                t_frame = time.perf_counter()
                img = viewer.pt_frame(int(opts.get("long_side", 0)), int(opts.get("pt_spp", 128)), relight, opts.get("denoise") or None)
                pt_times.append(time.perf_counter() - t_frame)
            else:
                img = viewer.grab_image()
            if img is None or img.isNull():
                raise RuntimeError("the viewport could not be captured")
            if size is None:
                size = T.fit_long_side(img.width(), img.height(), int(opts.get("long_side", 0)), make_even=True)
            if (img.width(), img.height()) != size:
                img = img.scaled(size[0], size[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            if fmt == "gif":
                frames.append(qimage_to_array(img))
            elif fmt == "webp":
                stills.append(encode_webp_still(img))
            else:
                img.save(os.path.join(tmpdir, f"frame_{i:04d}.png"), "PNG")
            if progress:
                progress(i + 1, n)
    finally:
        viewer.shot_transparent = was_transparent
        viewer._ground_lock = None
        if factors is not None:
            if old_style and old_style != viewer._explode_style():
                viewer.set_explode_style(old_style)
            viewer.set_explode(old_explode)
        viewer.turntable_restore(state)
        if use_pt:
            viewer.pt_hold(False)
    if use_pt and len(pt_times) > 1:                       # the first picture also builds the scene: leave it out
        remember_pt_rate(sum(pt_times[1:]) / (len(pt_times) - 1), int(opts.get("pt_spp", 128)), size)
    try:
        if fmt == "gif":
            data = T.encode_gif(frames, fps)
            with open(out_path, "wb") as fh:
                fh.write(data)
        elif fmt == "webp":
            with open(out_path, "wb") as fh:
                fh.write(T.encode_webp_anim(stills, size, fps))
        elif fmt == "mp4":
            cmd = T.ffmpeg_args(ffmpeg, os.path.join(tmpdir, "frame_%04d.png"), fps, out_path)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, creationflags=flags)
            if r.returncode != 0:
                raise RuntimeError("ffmpeg failed: " + (r.stderr.strip().splitlines() or ["unknown error"])[-1])
        else:
            os.makedirs(out_path, exist_ok=True)
            stem = Path(out_path).name
            for i in range(n):
                shutil.copyfile(os.path.join(tmpdir, f"frame_{i:04d}.png"), os.path.join(out_path, f"{stem}_{i:04d}.png"))
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return out_path


class TurntableDialog(QDialog):
    def __init__(self, parent=None, model_name: str = "model", path_traced: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Export animation")
        root = QVBoxLayout(self)
        root.addWidget(QLabel("Turns the camera around the model and/or moves its parts apart, with the view, lighting and "
                              "background as you see them now."))
        form = QFormLayout()
        self.fmt = QComboBox()
        self.fmt.addItem("GIF animation", "gif")
        self.fmt.addItem("Animated WebP (smooth colours, small file)" if webp_supported() else "Animated WebP (not supported by this Qt)", "webp")
        self.fmt.addItem("MP4 video" if T.find_ffmpeg() else "MP4 video (needs ffmpeg, not found)", "mp4")
        self.fmt.addItem("PNG frames (a folder of pictures)", "png")
        if not webp_supported():
            self.fmt.model().item(1).setEnabled(False)
        if not T.find_ffmpeg():
            self.fmt.model().item(2).setEnabled(False)
        form.addRow("Format", self.fmt)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.3, 60.0)
        self.duration.setDecimals(1)
        self.duration.setSingleStep(0.5)
        self.duration.setSuffix(" s")
        self.duration.setValue(3.0)
        form.addRow("Length", self.duration)
        self.frames = QSpinBox()
        self.frames.setRange(8, 360)
        self.frames.setValue(72)
        self.frames.setToolTip("Length and frames are tied together by the frame rate: change either one.")
        form.addRow("Frames", self.frames)
        self.fps = QSpinBox()
        self.fps.setRange(5, 60)
        self.fps.setValue(24)
        form.addRow("Frames per second", self.fps)
        self.duration.valueChanged.connect(self._length_changed)
        self.frames.valueChanged.connect(self._frames_changed)
        self.fps.valueChanged.connect(self._length_changed)
        self.size = QSpinBox()
        self.size.setRange(240, 3840)
        self.size.setSingleStep(120)
        self.size.setValue(720)
        self.size.setSuffix(" px")
        form.addRow("Long side", self.size)
        can_ex = bool(parent is not None and hasattr(parent, "can_explode") and parent.can_explode())
        self.preset = QComboBox()
        self.preset.addItem("Turntable (camera turns)", "turn")
        if can_ex:
            self.preset.addItem("Explode (parts move apart)", "explode")
            self.preset.addItem("Explode while turning", "both")
        form.addRow("Animation", self.preset)
        self.turn = QSpinBox()
        self.turn.setRange(0, 360)
        self.turn.setValue(360)
        self.turn.setSuffix("°")
        self.turn.setToolTip("How far the camera turns over the animation. 360 = a full circle that loops; 0 = the camera stays.")
        form.addRow("Camera turn", self.turn)
        self.direction = QComboBox()
        self.direction.addItems(["Default direction", "Reverse direction"])
        form.addRow("Turn direction", self.direction)
        self.ex_from = QSpinBox()
        self.ex_to = QSpinBox()
        for w, v in ((self.ex_from, 0), (self.ex_to, 100)):
            w.setRange(0, 100)
            w.setValue(v)
            w.setSuffix(" %")
        form.addRow("Explode from", self.ex_from)
        form.addRow("Explode to", self.ex_to)
        self.ex_style = QComboBox()
        import viewer_explode
        for key, label in viewer_explode.STYLES:
            self.ex_style.addItem(label, key)
        cur = parent._explode_style() if can_ex else "radial"
        self.ex_style.setCurrentIndex(max(0, self.ex_style.findData(cur)))
        form.addRow("Explode direction", self.ex_style)
        self.ex_ease = QComboBox()
        for key, label in T.EASES:
            self.ex_ease.addItem(label, key)
        form.addRow("Explode motion", self.ex_ease)
        self.ex_hold = QSpinBox()
        self.ex_hold.setRange(0, 60)
        self.ex_hold.setValue(6)
        self.ex_hold.setSuffix(" frames")
        self.ex_hold.setToolTip("Still frames at each end, so the eye can rest on the assembled and the exploded model.")
        form.addRow("Hold at each end", self.ex_hold)
        self.ex_back = QCheckBox("Come back together (out and back, loops)")
        self.ex_back.setChecked(True)
        form.addRow("", self.ex_back)
        self.ex_fit = QCheckBox("Frame the fully exploded model (nothing leaves the picture)")
        self.ex_fit.setChecked(True)
        form.addRow("", self.ex_fit)
        self.ex_zoom = QCheckBox("Zoom out: start as framed now, pull back to show the fully exploded model")
        self.ex_zoom.setToolTip("Frame a close shot first. The camera backs away as the parts move apart.")
        self.ex_zoom.toggled.connect(lambda on: self.ex_fit.setEnabled(not on and self.preset.currentData() != "turn"))
        form.addRow("", self.ex_zoom)
        self.ex_stagger = QSpinBox()
        self.ex_stagger.setRange(0, 90)
        self.ex_stagger.setValue(25)
        self.ex_stagger.setSuffix(" %")
        self.ex_stagger.setToolTip("0 = all parts move together. Higher: parts set off one after another, each starting a little later.")
        form.addRow("Stagger parts", self.ex_stagger)
        self.ex_order = QComboBox()
        self.ex_order.addItem("Outer parts first", "outer")
        self.ex_order.addItem("Inner parts first", "inner")
        form.addRow("Stagger order", self.ex_order)
        self.ex_ground = QCheckBox("Keep the ground at its starting level")
        self.ex_ground.setChecked(True)
        self.ex_ground.setToolTip("Otherwise the floor follows the lowest part as the parts move, so the model can seem to sink.")
        form.addRow("", self.ex_ground)
        self._ex_rows = [self.ex_from, self.ex_to, self.ex_style, self.ex_ease, self.ex_hold, self.ex_back, self.ex_fit, self.ex_zoom,
                         self.ex_stagger, self.ex_order, self.ex_ground]
        self.preset.currentIndexChanged.connect(self._preset)
        self.preset.setCurrentIndex(self.preset.count() - 1)          # "Explode while turning" when it is possible
        self._preset()
        self.pt_spp = None
        self.pt_den = None
        if path_traced:
            self.pt_spp = QComboBox()
            for label, n in (("Draft (64 samples per frame)", 64), ("Good (128)", 128), ("High (256)", 256), ("Best (512)", 512)):
                self.pt_spp.addItem(label, n)
            import pt_core
            q = getattr(parent, "pt_quality", "good")                                       # starts on the viewport's level
            self.pt_spp.setCurrentIndex(max(0, list(pt_core.PT_QUALITY).index(q) if q in pt_core.PT_QUALITY else 1))
            form.addRow("Path-traced quality", self.pt_spp)
            self.pt_den = QComboBox()                                                       # grain at few samples: the denoiser smooths it
            for label, key in (("Off", "off"), ("Light: only where grainy (keeps texture crisp)", "light"),
                               ("Full: smoothest (a little softer)", "full")):
                self.pt_den.addItem(label, key)
            start = "off" if not getattr(parent, "pt_denoise", True) else ("full" if self.pt_spp.currentData() <= 64 else "light")
            self.pt_den.setCurrentIndex(self.pt_den.findData(start))                        # starts from the viewport's switch and level
            self.pt_den.setToolTip("The OptiX AI denoiser. Draft frames are grainy without it; Full suits few samples, Light suits many.")
            form.addRow("Denoise", self.pt_den)
        root.addLayout(form)
        self.follow = QCheckBox("Lighting turns with the camera (like a model spinning under fixed lights)")
        self.follow.setChecked(True)
        root.addWidget(self.follow)
        self.transparent = QCheckBox("Transparent background (PNG frames and WebP)")
        self.transparent.setChecked(bool(getattr(parent, "shot_transparent", False)))      # starts from the screenshots' option
        self._transparent_choice = self.transparent.isChecked()
        self.transparent.toggled.connect(lambda on: setattr(self, "_transparent_choice", bool(on)) if self.transparent.isEnabled() else None)
        root.addWidget(self.transparent)
        self._pv = None                                           # the picture shown in the viewport while the slider is moved
        self._pv_ok = parent is not None and hasattr(parent, "turntable_state") and hasattr(parent, "renderer")
        self.pv_row = QHBoxLayout()
        self.pv_label = QLabel("Preview")
        self.pv_slider = QSlider(Qt.Horizontal)
        self.pv_slider.setRange(0, self.frames.value())
        self.pv_slider.setToolTip("Drag to see a frame of the animation in the viewport (0 = your own view). The view is put back when this closes.")
        self.pv_text = QLabel("off")
        self.pv_text.setMinimumWidth(70)
        self.pv_row.addWidget(self.pv_label)
        self.pv_row.addWidget(self.pv_slider, 1)
        self.pv_row.addWidget(self.pv_text)
        if self._pv_ok:
            root.addLayout(self.pv_row)
        self.pv_slider.valueChanged.connect(self._preview)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Export…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)
        for w in (self.frames, self.fps, self.turn, self.ex_from, self.ex_to, self.ex_hold, self.ex_stagger):
            w.valueChanged.connect(self._update)
        for w in (self.ex_style, self.ex_ease, self.ex_order, self.direction):
            w.currentIndexChanged.connect(self._update)
        for w in (self.ex_back, self.ex_fit, self.ex_zoom, self.ex_ground, self.follow):
            w.toggled.connect(self._update)
        self.fmt.currentIndexChanged.connect(self._update)
        self.size.valueChanged.connect(self._update)
        if self.pt_spp is not None:
            self.pt_spp.currentIndexChanged.connect(self._update)
        self._update()

    def _preset(self):
        kind = self.preset.currentData()
        ex = kind in ("explode", "both")
        for w in self._ex_rows:
            w.setEnabled(ex)
        if ex and self.ex_zoom.isChecked():
            self.ex_fit.setEnabled(False)
        self.turn.setEnabled(kind != "explode")
        self.direction.setEnabled(kind != "explode")
        if kind == "explode":
            self.turn.setValue(0)
        elif kind == "turn":
            self.turn.setValue(360)
        else:
            self.turn.setValue(360 if self.turn.value() == 0 else self.turn.value())
        if hasattr(self, "info"):
            self._update()

    def _length_changed(self, *_):
        """Length or frame rate changed: the number of frames follows (within the allowed range)."""
        n = T.frames_for(self.duration.value(), self.fps.value(), self.frames.minimum(), self.frames.maximum())
        self.frames.blockSignals(True)
        self.frames.setValue(n)
        self.frames.blockSignals(False)
        self._set_length(n / float(self.fps.value()))
        self._update()

    def _frames_changed(self, *_):
        self._set_length(self.frames.value() / float(self.fps.value()))
        self._update()

    def _set_length(self, secs: float):
        self.duration.blockSignals(True)
        self.duration.setValue(round(secs, 1))
        self.duration.blockSignals(False)

    def estimate_text(self) -> str:
        """How long a path-traced export will take, from the speed measured on earlier exports (empty when not path tracing)."""
        if self.pt_spp is None:
            return ""
        rate = saved_pt_rate()
        if rate <= 0:
            return "  Path-traced frames take longer; the time is estimated here once you have made one."
        par = self.parent()
        w, h = (par.width(), par.height()) if par is not None and hasattr(par, "width") else (16, 9)
        w, h = T.fit_long_side(max(1, w), max(1, h), self.size.value(), make_even=True)
        one = T.pt_frame_estimate(rate, self.pt_spp.currentData(), w, h)
        return f"  Rendering will take roughly {T.format_duration(one * self.frames.value())} ({one:.1f} s a frame, from your earlier exports)."

    def _preview(self, *_):
        if not self._pv_ok or not hasattr(self, "pv_slider"):
            return
        i = self.pv_slider.value()
        try:
            if i <= 0:
                self.pv_text.setText("off")
                if self._pv is not None:
                    self._pv.end()
                return
            if self._pv is None:
                self._pv = AnimationPreview(self.parent())
            self.pv_text.setText(f"{i} / {self.frames.value()}")
            self._pv.show(self.values(), i - 1)
        except Exception as e:                                    # a preview must never get in the way of exporting
            self.pv_text.setText("n/a")
            self.pv_text.setToolTip(str(e)[:200])
            try:
                if self._pv is not None:
                    self._pv.end()
            except Exception:
                pass
            self._pv = None

    def done(self, r):
        try:
            if self._pv is not None:
                self._pv.end()
        except Exception:
            pass
        self._pv = None
        super().done(r)

    def _update(self):
        if hasattr(self, "pv_slider") and self.pv_slider.maximum() != self.frames.value():
            self.pv_slider.setMaximum(self.frames.value())
        secs = self.frames.value() / float(self.fps.value())
        note = "  GIF frame rates are rounded to hundredths of a second." if self.fmt.currentData() == "gif" else ""
        slow = self.estimate_text()
        png = self.fmt.currentData() in ("png", "webp")
        self.transparent.setEnabled(png)                       # GIF and MP4 cannot hold transparency: they show the background
        self.transparent.setToolTip("" if png else "GIF and MP4 cannot hold transparency, so they are drawn with the background")
        self.transparent.blockSignals(True)
        self.transparent.setChecked(self._transparent_choice and png)
        self.transparent.blockSignals(False)
        self.info.setText(f"{secs:.1f} seconds long ({self.frames.value()} frames).{note}{slow}")
        if hasattr(self, "pv_slider") and self.pv_slider.value() > 0:
            self._preview()

    def values(self) -> dict:
        return {"fmt": self.fmt.currentData(), "frames": self.frames.value(), "fps": self.fps.value(),
                "long_side": self.size.value(), "clockwise": self.direction.currentIndex() == 0,
                "follow_light": self.follow.isChecked(),
                **self._animation_values(),
                "transparent": self.transparent.isEnabled() and self.transparent.isChecked(),
                "pt_spp": self.pt_spp.currentData() if self.pt_spp is not None else 0,
                "denoise": self.pt_den.currentData() if self.pt_spp is not None else ""}


def _animation_values_impl(self) -> dict:
    kind = self.preset.currentData()
    out = {"turn": float(self.turn.value()) if kind != "explode" else 0.0, "explode_from": None, "explode_to": None}
    if kind in ("explode", "both"):
        out.update(explode_from=self.ex_from.value() / 100.0, explode_to=self.ex_to.value() / 100.0,
                   explode_style=self.ex_style.currentData(), ease=self.ex_ease.currentData(), hold=self.ex_hold.value(),
                   pingpong=self.ex_back.isChecked(), fit_exploded=self.ex_fit.isChecked(), zoom_out=self.ex_zoom.isChecked(),
                   stagger=self.ex_stagger.value() / 100.0, stagger_order=self.ex_order.currentData(),
                   ground_fixed=self.ex_ground.isChecked())
    return out


TurntableDialog._animation_values = _animation_values_impl
AnimationDialog = TurntableDialog


def run_turntable_dialog(viewer):
    """Ask for the options and a file name, then export with a progress bar. Called from the File menu."""
    name = Path(viewer.path).stem if getattr(viewer, "path", "") else "animation"
    dlg = TurntableDialog(viewer, name, bool(getattr(viewer, "pt_on", False)))
    if dlg.exec() != QDialog.Accepted:
        return
    opts = dlg.values()
    start = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation) or str(Path.home())
    if opts["fmt"] == "png":
        folder = QFileDialog.getExistingDirectory(viewer, "Folder for the frames", start)
        if not folder:
            return
        out = os.path.join(folder, f"{name}_animation")
    else:
        ext = opts["fmt"]
        kinds = {"gif": "GIF animation (*.gif)", "webp": "Animated WebP (*.webp)", "mp4": "MP4 video (*.mp4)"}
        out, _ = QFileDialog.getSaveFileName(viewer, "Save animation", os.path.join(start, f"{name}_animation.{ext}"), kinds[ext])
        if not out:
            return
        if not out.lower().endswith("." + ext):
            out += "." + ext
    bar = QProgressDialog("Rendering frames…", "Cancel", 0, opts["frames"], viewer)
    bar.setWindowTitle("Export animation")
    bar.setWindowModality(Qt.WindowModal)
    bar.setMinimumDuration(0)

    t0 = time.perf_counter()

    def progress(i, n):
        bar.setValue(i)
        if i < n:
            left = (time.perf_counter() - t0) / max(1, i) * (n - i)
            bar.setLabelText(f"Rendering frame {i} of {n}…" + (f"  about {T.format_duration(left)} left" if i >= 2 and left >= 5 else ""))
        else:
            bar.setLabelText("Writing the file…")
        QApplication.processEvents()

    try:
        export_animation(viewer, opts, out, progress, bar.wasCanceled)
        viewer.message.emit(f"Saved {out}")
    except Cancelled:
        viewer.message.emit("Animation export cancelled")
    except Exception as e:
        QMessageBox.warning(viewer, "Export animation", str(e))
    finally:
        bar.close()


# ---------------------------------------------------------------------------
# Contact sheet
# ---------------------------------------------------------------------------
def contact_sheet_image(items: list, cols: int = 0, cell: int = 192, labels: bool = True, dark: bool = True,
                        title: str = "") -> QImage:
    """One picture with a grid of pictures. items = [(label, QImage or None), ...]."""
    label_h = 24 if labels else 0
    title_h = 36 if title else 0
    lay = T.sheet_layout(len(items), cols, cell, cell, label_h, pad=12, margin=16, title_h=title_h)
    W, H = lay["size"]
    bg, cell_bg, fg = (QColor(22, 25, 31), QColor(34, 38, 46), QColor(214, 220, 230)) if dark else \
        (QColor(246, 247, 249), QColor(232, 234, 238), QColor(40, 44, 52))
    out = QImage(W, H, QImage.Format_RGB32)
    out.fill(bg)
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setPen(fg)
    if title:
        f = QFont()
        f.setPointSize(14)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRect(16, 12, W - 32, 28), Qt.AlignLeft | Qt.AlignVCenter, title)
    f = QFont()
    f.setPointSize(9)
    p.setFont(f)
    fm = QFontMetrics(f)
    for (label, im), (x, y) in zip(items, lay["cells"]):
        p.fillRect(x, y, cell, cell, cell_bg)
        if im is not None and not im.isNull():
            fx, fy, fw, fh = T.fit_in(im.width(), im.height(), cell, cell)
            p.drawImage(QRect(x + fx, y + fy, fw, fh), im)
        if labels:
            p.drawText(QRect(x, y + cell + 3, cell, label_h - 3), Qt.AlignHCenter | Qt.AlignTop,
                       fm.elidedText(label, Qt.ElideMiddle, cell))
    p.end()
    return out


class ContactSheetDialog(QDialog):
    def __init__(self, parent, count: int, title: str, cell: int):
        super().__init__(parent)
        self.setWindowTitle("Contact sheet")
        root = QVBoxLayout(self)
        root.addWidget(QLabel(f"One picture with the thumbnails of {count} model(s), as shown in the gallery "
                              f"(each {cell} px)."))
        form = QFormLayout()
        self.cols = QSpinBox()
        self.cols.setRange(0, 40)
        self.cols.setSpecialValueText("Automatic")
        form.addRow("Columns", self.cols)
        self.title = QLineEdit(title)
        form.addRow("Title", self.title)
        self.names = QCheckBox("Show file names")
        self.names.setChecked(True)
        form.addRow("", self.names)
        self.bg = QComboBox()
        self.bg.addItems(["Dark", "Light"])
        form.addRow("Background", self.bg)
        root.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Save…")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

    def values(self) -> dict:
        return {"cols": self.cols.value(), "title": self.title.text().strip(), "labels": self.names.isChecked(),
                "dark": self.bg.currentIndex() == 0}


def run_contact_sheet_dialog(parent, entries: list, title: str, cell: int, say=None):
    """entries = [(path, QImage or None), ...] from the gallery's thumbnails. Asks for the options and a file name."""
    if not entries:
        if say:
            say("There are no models to put on a sheet")
        return
    dlg = ContactSheetDialog(parent, len(entries), title, cell)
    if dlg.exec() != QDialog.Accepted:
        return
    v = dlg.values()
    start = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in (title or "contact_sheet")).strip() or "contact_sheet"
    fn, _ = QFileDialog.getSaveFileName(parent, "Save contact sheet", os.path.join(start, f"{safe}.png"), "PNG image (*.png)")
    if not fn:
        return
    if not fn.lower().endswith(".png"):
        fn += ".png"
    img = contact_sheet_image([(Path(p).name, im) for p, im in entries], v["cols"], cell, v["labels"], v["dark"], v["title"])
    ok = img.save(fn, "PNG")
    if say:
        say(f"Saved {fn}" if ok else "Could not save the contact sheet")
