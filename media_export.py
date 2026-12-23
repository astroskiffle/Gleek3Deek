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
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QLabel, QLineEdit, QMessageBox, QProgressDialog, QSpinBox, QVBoxLayout)

import pt_core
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
def export_turntable(viewer, opts: dict, out_path: str, progress=None, cancelled=None, writing=None) -> str:
    """A full turn of the camera around the model (the animation with no explode). See export_animation for the options."""
    return export_animation(viewer, dict(opts, explode_from=None, explode_to=None), out_path, progress, cancelled, writing)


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


def _zoom_curve(viewer, opts: dict, factors, ranks) -> list:
    """How far (0..1) the zoom-out camera has pulled back at each picture. With the parts moving together it follows the overall explode
    amount. With them set off one after another it follows how wide the model really is at each picture (see turntable.zoom_curve), so the
    camera stops pulling back when the model stops growing."""
    a, b = opts.get("explode_from"), opts.get("explode_to")
    st = float(opts.get("stagger", 0.0))
    fn = getattr(viewer, "explode_extents", None)
    if st > 0 and ranks is not None and a is not None and b is not None and fn is not None:
        try:
            scales = np.array([T.stagger_unit_factors(f, float(a), float(b), ranks, st, opts.get("ease", "smooth")) for f in factors])
            return T.zoom_curve(fn(scales))
        except Exception as e:                        # fall back to the overall amount, but say so: it would otherwise look like no change
            sys.stderr.write("zoom-out: could not pace the camera by the model's size (%s: %s); it follows the overall explode amount\n"
                             % (type(e).__name__, e))
    lo, hi = min(factors), max(factors)
    return [T.plain_progress(f, lo, hi) for f in factors]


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


def _ratio(opts: dict):
    """The (w, h) shape the pictures are cut to, or None for the viewport's own."""
    a = opts.get("aspect")
    return tuple(a) if isinstance(a, (tuple, list)) else T.aspect_ratio(a)


def fit_model_to_frame(viewer, ratio, render: bool = True):
    """Frame the whole model so it fits inside the part of the viewport the pictures will keep. "Frame the model" fits it to the
    viewport; when the pictures are cut to a narrower (or shorter) shape, the camera goes back far enough that the cut loses nothing."""
    viewer.fit_model(announce=False, render=False)
    try:
        f = T.frame_widen(int(viewer.vtk_widget.width()), int(viewer.vtk_widget.height()), ratio)
    except Exception:
        f = 1.0
    if f < 0.999:
        cam = viewer.renderer.GetActiveCamera()
        if cam.GetParallelProjection():
            cam.SetParallelScale(cam.GetParallelScale() / f)
        else:
            fp = np.array(cam.GetFocalPoint())
            cam.SetPosition(*(fp + (np.array(cam.GetPosition()) - fp) / f))
        viewer.renderer.ResetCameraClippingRange()
    if render:
        viewer.rw.Render()


def _zoom_ends(viewer, state, top: float, render: bool = True, ratio=None):
    """The two framings of a zoom-out: as the person has it (in `state`) and the whole model fully exploded to `top`, fitted to the
    part of the viewport the pictures keep (`ratio`)."""
    viewer.set_explode(top, render=render)
    fit_model_to_frame(viewer, ratio, render=render)
    cam = viewer.renderer.GetActiveCamera()
    fp1 = np.array(cam.GetFocalPoint())
    dist1 = float(np.linalg.norm(np.array(cam.GetPosition()) - fp1))
    scale1 = float(cam.GetParallelScale())
    viewer.turntable_restore(state, render=render)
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
        per = T.stagger_unit_factors(f, float(opts["explode_from"]), float(opts["explode_to"]), ranks, st, opts.get("ease", "smooth"))
    viewer.set_explode(f, render=render, per_unit=per)


def crop_image(img, ratio):
    """The middle of a picture, cut to a shape ((w, h) ratio; None keeps it whole)."""
    if not ratio or img is None or img.isNull():
        return img
    x, y, w, h = T.crop_rect(img.width(), img.height(), ratio)
    return img if (w, h) == (img.width(), img.height()) else img.copy(x, y, w, h)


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
        # The panorama skybox is real per-frame work (a resample plus a texture upload) even kept as cheap as
        # _sync_skybox can manage -- but only follow-light's turntable_step actually touches it every frame (a
        # static skybox is never resynced while scrubbing). So it's swapped for the flat sky gradient only while
        # follow-light is on, not for the whole preview; see _set_follow_sky, called fresh from show() every frame,
        # since the checkbox can be toggled mid-scrub. None here means "not currently swapped".
        self._sky_was = None
        self._grad_was = None

    def _set_follow_sky(self, follow_light: bool):
        v = self.v
        if self._sky_was is None:
            if follow_light and hasattr(v, "_env_on") and v._env_on("skybox") \
                    and getattr(v, "_pano", None) is not None:        # matches _sync_skybox's own "want"
                self._sky_was, self._grad_was = True, bool(v.env.get("gradient_bg"))
                v.env["skybox"] = False
                v.env["gradient_bg"] = True
                v._sync_skybox()
                v._sync_background()
        elif not follow_light:
            self._restore_sky()

    def show(self, opts: dict, i: int):
        v = self.v
        n = max(2, int(opts.get("frames", 72)))
        i = min(max(0, int(i)), n - 1)
        steps, factors = _plan(opts, n)
        self.active = True
        self._set_follow_sky(bool(opts.get("follow_light", True)))
        v.turntable_restore(self.base, render=False)          # one picture at the end: no in-between ones to flicker
        ranks = zoom = None
        zc = None
        if factors is not None and v.can_explode():
            style = opts.get("explode_style") or self.style
            if style and style != v._explode_style():
                v.set_explode_style(style)
            if opts.get("ground_fixed", True):
                key = ("lock", style, factors[0])
                if key not in self.cache:
                    v._ground_lock = None
                    v.set_explode(factors[0], render=False)
                    self.cache[key] = v._ground_level()
                v._ground_lock = self.cache[key]
            else:
                v._ground_lock = None
            if opts.get("zoom_out") and max(factors) > min(factors):
                key = ("zoom", style, max(factors), _ratio(opts))
                if key not in self.cache:
                    self.cache[key] = _zoom_ends(v, self.base, max(factors), render=False, ratio=_ratio(opts))
                zoom = self.cache[key]
            elif opts.get("fit_exploded", True):                # frame the model at its widest, as the export does
                key = ("fit", style, max(factors), _ratio(opts))
                if key not in self.cache:
                    v.set_explode(max(factors), render=False)
                    fit_model_to_frame(v, _ratio(opts), render=False)
                    self.cache[key] = v.turntable_state()
                v.turntable_restore(self.cache[key], render=False)
            if float(opts.get("stagger", 0.0)) > 0:
                ranks = v.explode_unit_ranks(opts.get("stagger_order", "outer"))
            if zoom is not None:                                # the camera's pull-back for every picture, worked out once
                key = ("zc", style, n, tuple(sorted((k, repr(x)) for k, x in opts.items() if k in (
                    "explode_from", "explode_to", "ease", "hold", "pingpong", "stagger", "stagger_order"))))
                if key not in self.cache:
                    self.cache[key] = _zoom_curve(v, opts, factors, ranks)
                zc = self.cache[key]
            _explode_to(v, factors[i], opts, ranks, render=False)
        v.turntable_step(float(sum(steps[:i + 1])), bool(opts.get("follow_light", True)), render=False, preview=True)
        if zoom is not None:
            _zoom_camera(v, zoom, zc[i] if zc is not None else 0.0, render=False)
        v.rw.Render()

    def _restore_sky(self):
        """Put the real skybox (if it was swapped out) back in place of the preview's flat gradient stand-in."""
        if self._sky_was:
            self.v.env["skybox"] = True
            self.v.env["gradient_bg"] = self._grad_was
            self.v._sync_skybox()
            self.v._sync_background()
        self._sky_was = None

    def discard(self):
        """Forget the preview without putting anything back (the scene it belonged to is gone)."""
        self.active = False
        try:
            self._restore_sky()
            self.v._ground_lock = None
        except Exception:
            pass

    def end(self):
        if not self.active:
            return
        self.active = False
        v = self.v
        v._ground_lock = None
        if self.style and self.style != v._explode_style():
            v.set_explode_style(self.style)
        v.set_explode(self.explode)
        self._restore_sky()
        v.turntable_restore(self.base)


def _write_animation(fmt: str, out_path: str, fps: float, n: int, size, frames: list, stills: list, tmpdir: str, ffmpeg: str,
                     cancelled=None, writing=None) -> str:
    """The finished pictures of an animation as one file (or a folder of PNG frames). `frames` holds a GIF's arrays, `stills` a WebP's
    encoded pictures; MP4 and PNG frames wait in `tmpdir`, which is removed here whatever happens.
    writing(i, n): called as a GIF is put together, which takes a while; `cancelled` is asked each time. Nothing is saved if it is cancelled."""
    def encoded(i, total):
        if writing:
            writing(i, total)
        if cancelled and cancelled():
            raise Cancelled()

    try:
        if fmt == "gif":
            data = T.encode_gif(frames, fps, progress=encoded)
            with open(out_path, "wb") as fh:
                fh.write(data)
        elif fmt == "webp":
            data = T.encode_webp_anim(stills, size, fps)
            with open(out_path, "wb") as fh:
                fh.write(data)
        elif fmt == "mp4":
            cmd = T.ffmpeg_args(ffmpeg, os.path.join(tmpdir, "frame_%04d.png"), fps, out_path)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, creationflags=flags)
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


def _progress_window(viewer, frames: int):
    """(the progress window of an animation export, the function that moves it on, the one for the writing of the file afterwards)."""
    bar = QProgressDialog("Rendering frames…", "Cancel", 0, frames, viewer)
    bar.setWindowTitle("Export animation")
    bar.setWindowModality(Qt.WindowModal)
    bar.setMinimumDuration(0)
    bar.setAutoReset(False)                                # else it hides itself at the last frame, while the file is still being written
    bar.setAutoClose(False)
    t0 = time.perf_counter()

    def progress(i, n):
        bar.setValue(i)
        if i < n:
            left = (time.perf_counter() - t0) / max(1, i) * (n - i)
            bar.setLabelText(f"Rendering frame {i} of {n}…" + (f"  about {T.format_duration(left)} left" if i >= 2 and left >= 5 else ""))
        else:
            bar.setLabelText("Writing the file…")
        QApplication.processEvents()

    def writing(i, n):
        bar.setMaximum(n)
        bar.setValue(i)
        bar.setLabelText(f"Writing the file: frame {i} of {n}…")
        QApplication.processEvents()

    return bar, progress, writing


def export_animation(viewer, opts: dict, out_path: str, progress=None, cancelled=None, writing=None) -> str:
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
    zc = None
    rig = False
    zoom = None
    zoom_out = bool(opts.get("zoom_out")) and factors is not None and max(factors) > min(factors)
    ratio = T.aspect_ratio(opts.get("aspect")) if not isinstance(opts.get("aspect"), (tuple, list)) else tuple(opts["aspect"])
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
                zoom = _zoom_ends(viewer, state, max(factors), ratio=ratio)
                zc = _zoom_curve(viewer, opts, factors, ranks)
            elif opts.get("fit_exploded", True):
                viewer.set_explode(max(factors))           # frame the model at its widest, so no frame cuts a part off
                fit_model_to_frame(viewer, ratio)          # ... including the cut to the chosen shape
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
                _zoom_camera(viewer, zoom, zc[i])
            if app is not None:
                app.processEvents()
            if use_pt:
                t_frame = time.perf_counter()
                long_side = int(opts.get("long_side", 0))
                if ratio and long_side > 0:                 # the whole view is drawn and then cut, so it is drawn bigger
                    vw, vh = max(1, viewer.vtk_widget.width()), max(1, viewer.vtk_widget.height())
                    _x, _y, cw, ch = T.crop_rect(vw, vh, ratio)
                    long_side = int(round(long_side * max(vw, vh) / float(max(cw, ch))))
                try:
                    img = viewer.pt_frame(long_side, int(opts.get("pt_spp", 128)), relight, opts.get("denoise") or None, cancelled)
                except pt_core.Stopped:                    # Cancel was pressed part-way through this picture
                    raise Cancelled()
                pt_times.append(time.perf_counter() - t_frame)
            else:
                img = viewer.grab_image()
            if img is None or img.isNull():
                raise RuntimeError("the viewport could not be captured")
            img = crop_image(img, ratio)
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
    except BaseException:                                  # cancelled or failed: the frames made so far are of no use
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        raise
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
    if use_pt:                                             # the live view waits until the file is written: it would slow that down
        viewer.pt_hold(True)
    try:
        return _write_animation(fmt, out_path, fps, n, size, frames, stills, tmpdir, ffmpeg, cancelled, writing)
    finally:
        if use_pt:
            viewer.pt_hold(False)


def export_gltf_animation(viewer, clip_index: int, opts: dict, out_path: str, progress=None, cancelled=None, writing=None) -> str:
    """Grab a picture at evenly spaced times across one embedded glTF/GLB animation clip (posed by VTK's own glTF
    importer, the same way the Animation tab's preview does it), and write the result. The camera does not move.

    opts: fmt ('gif' | 'webp' | 'mp4' | 'png'), frames, fps, long_side (0 = viewport size), aspect, transparent.
    out_path: the file to write (a folder for 'png'). Returns the path written. The model's pose is put back afterwards.
    Shaded view only: path-traced export of an embedded clip isn't supported (every frame would need a full scene
    rebuild, since the clip deforms the mesh itself rather than just moving parts the way explode does)."""
    clips = viewer.gltf_animation_clips()
    if not (0 <= clip_index < len(clips)):
        raise RuntimeError("This embedded animation is no longer available.")
    duration = float(clips[clip_index]["duration"])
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
    ratio = T.aspect_ratio(opts.get("aspect")) if not isinstance(opts.get("aspect"), (tuple, list)) else tuple(opts["aspect"])
    was_transparent = bool(getattr(viewer, "shot_transparent", False))
    want_transparent = bool(opts.get("transparent", was_transparent)) and fmt in ("png", "webp")
    viewer.shot_transparent = want_transparent
    if bool(getattr(viewer, "pt_on", False)):
        viewer.message.emit("Exporting the shaded view; the path-traced view isn't supported for embedded animations yet")
    tmpdir = tempfile.mkdtemp(prefix="gleek_gltfanim_") if fmt not in ("gif", "webp") else ""
    frames, stills, size = [], [], None
    try:
        for i in range(n):
            if cancelled and cancelled():
                raise Cancelled()
            t = duration * i / max(1, n - 1)
            viewer.preview_gltf_animation(clip_index, t)
            if app is not None:
                app.processEvents()
            img = viewer.grab_image()
            if img is None or img.isNull():
                raise RuntimeError("the viewport could not be captured")
            img = crop_image(img, ratio)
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
    except BaseException:                                  # cancelled or failed: the frames made so far are of no use
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
        raise
    finally:
        viewer.shot_transparent = was_transparent
        viewer.end_gltf_preview()
    return _write_animation(fmt, out_path, fps, n, size, frames, stills, tmpdir, ffmpeg, cancelled, writing)


def run_export(viewer, opts: dict):
    """Ask for a file name (or a folder for PNG frames), then export with a progress bar. Called by the Animation tab's Export button."""
    name = Path(viewer.path).stem if getattr(viewer, "path", "") else "animation"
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
    bar, progress, writing = _progress_window(viewer, opts["frames"])

    try:
        export_animation(viewer, opts, out, progress, bar.wasCanceled, writing)
        viewer.message.emit(f"Saved {out}")
    except Cancelled:
        viewer.message.emit("Animation export cancelled")
    except Exception as e:
        QMessageBox.warning(viewer, "Export animation", str(e))
    finally:
        bar.close()


def run_gltf_export(viewer, clip_index: int, opts: dict):
    """Ask for a file name (or a folder for PNG frames), then export one embedded glTF/GLB animation clip with a
    progress bar. Called by the Animation tab's Export button when an "Embedded: ..." clip is chosen."""
    from exporters import safe_name
    clips = viewer.gltf_animation_clips()
    if not (0 <= clip_index < len(clips)):
        viewer.message.emit("That embedded animation is no longer available")
        return
    stem = Path(viewer.path).stem if getattr(viewer, "path", "") else "animation"
    name = f"{stem}_{safe_name(clips[clip_index]['name'], f'clip{clip_index + 1}')}"
    start = QStandardPaths.writableLocation(QStandardPaths.MoviesLocation) or str(Path.home())
    if opts["fmt"] == "png":
        folder = QFileDialog.getExistingDirectory(viewer, "Folder for the frames", start)
        if not folder:
            return
        out = os.path.join(folder, name)
    else:
        ext = opts["fmt"]
        kinds = {"gif": "GIF animation (*.gif)", "webp": "Animated WebP (*.webp)", "mp4": "MP4 video (*.mp4)"}
        out, _ = QFileDialog.getSaveFileName(viewer, "Save animation", os.path.join(start, f"{name}.{ext}"), kinds[ext])
        if not out:
            return
        if not out.lower().endswith("." + ext):
            out += "." + ext
    bar, progress, writing = _progress_window(viewer, opts["frames"])

    try:
        export_gltf_animation(viewer, clip_index, opts, out, progress, bar.wasCanceled, writing)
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
