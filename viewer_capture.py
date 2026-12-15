"""Screenshots: grabbing the render window as an image, saving and copying it."""

from __future__ import annotations

import math
import numpy as np
import os
import time
from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QProgressDialog
from pathlib import Path
from vtkmodules.util import numpy_support
from vtkmodules.vtkRenderingCore import vtkWindowToImageFilter
from viewer_helpers import matte_rgba, turntable_rel
import pt_core
import turntable as T


class CaptureMixin:
    """Methods of Viewer: Screenshots: grabbing the render window as an image, saving and copying it"""

    # ----- frame guide ------------------------------------------------------
    def set_frame_guide(self, ratio, text: str = "", dim: bool = False):
        """Show (or, with ratio None, hide) the outline of the shape a picture will be cut to, over the 3D view; with `dim`, the part the
        pictures leave out is darkened too (in the normal view and in the path-traced picture)."""
        self._guide_ratio, self._guide_text, self._guide_dim = ratio, text, bool(dim and ratio)
        if ratio and getattr(self, "_guide", None) is None:
            from viewer_guide import FrameGuide
            self._guide = FrameGuide(self.stage)
        if self._guide_dim and getattr(self, "_dim", None) is None:
            try:
                from viewer_guide import GuideDim
                self._dim = GuideDim(self.renderer)
            except Exception as e:                           # the outline must still show if the dimming cannot be drawn by this VTK
                self._guide_dim = False
                self.message.emit(f"The dimming outside the outline could not be drawn: {type(e).__name__}: {str(e)[:120]}")
        self._place_guide()
        label = getattr(self, "_pt_label", None)
        if label is not None:
            label.update()                                   # the path-traced picture paints its own dimming
        if getattr(self, "_dim", None) is not None:
            try:
                self.rw.Render()
            except Exception:
                pass

    # ----- the screenshot shape, size and samples (shared by the Scene and Animation panels) -----------------------
    def apply_shot_guide(self):
        """Show the outline (and dimming) of the screenshot shape, or hide it for the whole viewport."""
        try:
            ratio = T.aspect_ratio(self.shot_aspect)
            self.set_frame_guide(ratio, self.shot_aspect if ratio else "", dim=bool(self.shot_dim))
        except Exception as e:
            self.message.emit(f"The shape outline could not be drawn: {type(e).__name__}: {str(e)[:120]}")

    def set_shot_options(self, aspect=None, dim=None, long_side=None, spp=None):
        """Change the shared screenshot settings, remember them, and tell the panels that show them."""
        if aspect is not None and aspect in [k for k, _l, _r in T.ASPECTS]:
            self.shot_aspect = aspect
            self.settings.setValue("shot_aspect", aspect)
        if dim is not None:
            self.shot_dim = bool(dim)
            self.settings.setValue("shot_dim", "true" if dim else "false")
        if long_side is not None:
            self.shot_long = max(0, int(long_side))
            self.settings.setValue("shot_long", self.shot_long)
        if spp is not None:
            self.shot_spp = int(spp) if int(spp) in T.SHOT_SAMPLES else 0
            self.settings.setValue("shot_spp", self.shot_spp)
        if aspect is not None or dim is not None:
            self.apply_shot_guide()
        for fn in list(self._shot_listeners):
            try:
                fn()
            except Exception:
                pass

    def _shape_screenshot(self, img):
        """Cut a screenshot to the chosen shape and scale it to the chosen long side."""
        if img is None:
            return None
        ratio = T.aspect_ratio(self.shot_aspect)
        if ratio:
            x, y, cw, ch = T.crop_rect(img.width(), img.height(), ratio)
            if (cw, ch) != (img.width(), img.height()):
                img = img.copy(x, y, cw, ch)
        if self.shot_long and max(img.width(), img.height()) != self.shot_long:
            k = float(self.shot_long) / max(img.width(), img.height())
            img = img.scaled(max(1, int(round(img.width() * k))), max(1, int(round(img.height() * k))),
                             Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return img

    def guide_dim_ratio(self):
        """The shape whose outside is dimmed over the path-traced picture, or None."""
        return getattr(self, "_guide_ratio", None) if getattr(self, "_guide_dim", False) else None

    def _place_guide(self):
        g = getattr(self, "_guide", None)
        if g is None:
            return
        r = self.vtk_widget.geometry()
        g.place(getattr(self, "_guide_ratio", None), r.x(), r.y(), r.width(), r.height(), getattr(self, "_guide_text", ""))
        dim = getattr(self, "_dim", None)
        if dim is not None:
            dim.place(self._guide_ratio if getattr(self, "_guide_dim", False) else None, r.width(), r.height())

    # ----- screenshots ------------------------------------------------------
    def _grab_pass(self, background, scale: int):
        """One capture of the render window. background=None keeps what the viewer shows;
        a colour tuple temporarily replaces it with a flat colour (no sky, no gradient)."""
        if background is not None:
            self.renderer.SetBackground(*background)
            self.renderer.SetBackground2(*background)
            self.renderer.SetGradientBackground(False)
            if self._sky_added:
                self.renderer.RemoveActor(self._skybox)
        self.rw.Render()
        for s in [x for x in dict.fromkeys([scale, 2, 1]) if x <= scale]:
            try:
                w2i = vtkWindowToImageFilter()
                w2i.SetInput(self.rw)
                w2i.SetScale(s)
                w2i.SetInputBufferTypeToRGB()
                w2i.ReadFrontBufferOff()
                w2i.Update()
                vimg = w2i.GetOutput()
                w, h, _ = vimg.GetDimensions()
                if w == 0 or h == 0:
                    continue
                arr = numpy_support.vtk_to_numpy(vimg.GetPointData().GetScalars())
                return np.ascontiguousarray(arr.reshape(h, w, 3)[::-1]), s
            except Exception:
                continue
        return None, scale

    def grab_image(self):
        if not self.actors:
            return None
        scale = int(self.shot_scale)
        axes_were_on = self._axes_widget is not None and self.axes_on
        if axes_were_on:
            self._axes_widget.SetEnabled(0)               # clean shot without the gizmo
        dim = getattr(self, "_dim", None)
        if dim is not None:
            dim.hold(True)                                # and without the dimming outside the frame guide
        # Enlarged captures are rendered in tiles, which would shift the split's screen positions,
        # so those shots show the plain MatCap. At 1x the split is captured as you see it.
        split_paused = scale > 1 and self._split_visible()
        if split_paused:
            self.split_on = False
            self.set_mode("matcap", force=True)
            self.message.emit("Screenshot taken without the split (use screenshot scale 1x to include it)")
        try:
            if self.shot_transparent:
                black, s = self._grab_pass((0.0, 0.0, 0.0), scale)
                white, _ = self._grab_pass((1.0, 1.0, 1.0), s) if black is not None else (None, s)
                if black is None or white is None or black.shape != white.shape:
                    return None
                rgba = matte_rgba(black, white)
                h, w, _ = rgba.shape
                return QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy()
            self._bloom_before_shot()
            arr, _s = self._grab_pass(None, scale)
            if arr is None:
                return None
            arr = self._bloom_in_shot(arr, _s)
            h, w, _ = arr.shape
            return QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        finally:
            if split_paused:
                self.split_on = True
                self.set_mode("matcap", force=True)
            if self._sky_added:
                self.renderer.AddActor(self._skybox)
            if self._bg_from_env:
                self._sync_background()
            else:
                self.set_background(self.bg_idx, announce=False)
            if axes_were_on:
                self._axes_widget.SetEnabled(1)
            if dim is not None:
                dim.hold(False)
            self.rw.Render()

    def _screenshot_image(self):
        """What the screenshot buttons capture: the path-traced picture while that view is on, else the 3D view.
        None if there is nothing to capture, or if the person cancelled the path-traced render (self._shot_cancelled is then True)."""
        self._shot_cancelled = False
        if getattr(self, "pt_on", False):
            ratio = T.aspect_ratio(self.shot_aspect)
            long_side = T.shot_render_long(self.vtk_widget.width(), self.vtk_widget.height(), ratio, self.shot_long)
            img = self._grab_pathtraced_cancellable(long_side, self.shot_spp or None)
            if self._shot_cancelled:
                return None
            if img is not None:
                return self._shape_screenshot(self.pt_annotate(img))
        return self._shape_screenshot(self.grab_image())

    def _grab_pathtraced_cancellable(self, long_side: int, spp):
        """The path-traced screenshot with a progress window that has a Cancel button (Escape works too). A render that takes a
        while can be dropped between passes; nothing is kept or saved then."""
        bar = QProgressDialog("Rendering the path-traced screenshot…", "Cancel", 0, 100, self)
        bar.setWindowTitle("Screenshot")
        bar.setWindowModality(Qt.WindowModal)
        bar.setMinimumDuration(700)                      # a quick one never shows the window
        bar.setAutoClose(False)
        bar.setAutoReset(False)
        t0 = time.perf_counter()

        def progress(done, total):
            bar.setMaximum(max(1, int(total)))
            bar.setValue(min(int(done), int(total)))
            left = (time.perf_counter() - t0) / max(1, done) * (total - done)
            bar.setLabelText(f"Rendering the path-traced screenshot: {done} of {total} samples"
                             + (f"\nabout {T.format_duration(left)} left. Press Cancel or Escape to stop." if done >= 2 and left >= 5 else ""))

        try:
            return self.grab_pathtraced(long_side, spp, should_stop=bar.wasCanceled, on_progress=progress)
        except pt_core.Stopped:
            self._shot_cancelled = True
            self.message.emit("Screenshot cancelled")
            return None
        finally:
            bar.close()

    def save_screenshot(self):
        img = self._screenshot_image()
        if img is None:
            if not self._shot_cancelled:
                self.message.emit("Nothing to capture yet")
            return
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        stem = Path(self.path).stem if self.path else "screenshot"
        fn, _ = QFileDialog.getSaveFileName(self, "Save screenshot",
                                            os.path.join(pics, f"{stem}.png"), "PNG image (*.png)")
        if fn:
            if not fn.lower().endswith(".png"):
                fn += ".png"
            ok = img.save(fn, "PNG")
            self.message.emit(f"Saved {fn}" if ok else "Could not save the screenshot")

    def copy_screenshot(self):
        img = self._screenshot_image()
        if img is None:
            if not self._shot_cancelled:
                self.message.emit("Nothing to capture yet")
            return
        QApplication.clipboard().setImage(img)
        self.message.emit("Screenshot copied to clipboard")

    # ----- turntable (the rendering loop is in media_export.py) -----------------------------------------------
    def open_turntable_dialog(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        self.open_animation_panel()

    def open_animation_panel(self):
        """The animation settings, preview and Export button live in the Animation tab of the Scene panel."""
        self.scene_panel().show_animation()
        self.panel_requested.emit("scene")

    def turntable_state(self) -> dict:
        """What a turntable changes (camera and lighting direction), so it can be put back afterwards."""
        cam = self.renderer.GetActiveCamera()
        return {"pos": cam.GetPosition(), "fp": cam.GetFocalPoint(), "up": cam.GetViewUp(), "angle": cam.GetViewAngle(),
                "scale": cam.GetParallelScale(), "ortho": cam.GetParallelProjection(),
                "sun_az": self.env.get("sun_az"), "yaw": self.env.get("yaw")}

    def turntable_restore(self, st: dict, render: bool = True):
        cam = self.renderer.GetActiveCamera()
        cam.SetPosition(*st["pos"])
        cam.SetFocalPoint(*st["fp"])
        cam.SetViewUp(*st["up"])
        cam.SetViewAngle(st["angle"])
        cam.SetParallelScale(st["scale"])
        cam.SetParallelProjection(st["ortho"])
        self.renderer.ResetCameraClippingRange()
        if st.get("sun_az") is not None:
            self.env["sun_az"], self.env["yaw"] = st["sun_az"], st["yaw"]
            self._sync_env_scene()
        if render:
            self.rw.Render()

    def turntable_step(self, deg: float, follow_light: bool = True, render: bool = True, preview: bool = False):
        """Turn the camera by `deg` around the model's up axis, keeping the horizon level (even when the viewer is in free
        rotation and the camera is tilted). With follow_light the sun and the sky turn by the same amount, so the model
        seems to spin under fixed lights; without it the lighting stays fixed in the world. `preview` draws the skybox at
        the same small, fast size used while dragging the lighting dial in the Environment panel -- the viewport preview
        scrubs through many frames a second and would otherwise re-project the full panorama on every one; the export
        itself never passes this, so the written file still gets the full-quality sky."""
        cam = self.renderer.GetActiveCamera()
        u = np.array(self._axes_vectors()[0])
        self._level_horizon()
        if deg:
            fp = np.array(cam.GetFocalPoint())
            rel = turntable_rel(np.array(cam.GetPosition()) - fp, u, np.array(cam.GetViewUp()), math.radians(deg), 0.0)
            cam.SetPosition(*(fp + rel))
            self._level_horizon()
            if follow_light and self.env.get("enabled"):
                self.env["sun_az"] = (self.env["sun_az"] + deg + 180.0) % 360.0 - 180.0
                if self._pano is not None:
                    self.env["yaw"] = (self.env["yaw"] + deg + 180.0) % 360.0 - 180.0
                self._sync_skybox(preview=preview)
                self._sync_shadow()
                self._sync_env_lights()
        self.renderer.ResetCameraClippingRange()
        if render:
            self.rw.Render()
