"""Bloom: a soft halo around emissive (glowing) parts, drawn once the camera has been still for a moment.

VTK has no bloom pass, so the viewer makes one itself: it draws the emissive map alone on black (off screen, nothing
flickers), blurs that picture (bloom.py), and lays it over the 3D view. While the camera moves the halo is hidden; it comes
back when the view rests. Screenshots get the halo too."""

from __future__ import annotations

import numpy as np
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonDataModel import vtkImageData
from vtkmodules.vtkRenderingCore import vtkImageActor, vtkRenderer, vtkWindowToImageFilter
import bloom

POLL_MS = 150                                       # how often the viewer checks whether the view has come to rest


class BloomMixin:
    """Methods of Viewer: Bloom (halo around emissive glow)"""

    # ----- state -------------------------------------------------------------------------------------------
    def _bloom_init(self):
        from PySide6.QtCore import QTimer
        self._bloom_ren = None
        self._bloom_actor = None
        self._bloom_seen = None                     # the view as of the last check
        self._bloom_shown = None                    # the view the visible halo was made for
        self._bloom_busy = False
        self._bloom_cam_key = None
        self._bloom_timer = QTimer(self)
        self._bloom_timer.timeout.connect(self._bloom_tick)
        self._bloom_timer.start(POLL_MS)
        self.renderer.GetActiveCamera().AddObserver("ModifiedEvent", lambda *a: self._bloom_camera_moved())

    def _bloom_possible(self) -> bool:
        """Bloom shows only in the shaded look of a model that has an emissive map, with the glow on."""
        return bool(self.bloom_on and self.actors and self.emissive_on and not self._emis_broken
                    and self.mode == "surface" and not self._split_visible() and self._has_emissive())

    def _bloom_view_key(self) -> tuple:
        cam = self.renderer.GetActiveCamera()
        pose = tuple(round(x, 6) for x in (*cam.GetPosition(), *cam.GetFocalPoint(), *cam.GetViewUp(),
                                           cam.GetViewAngle(), cam.GetParallelScale()))
        return (pose, tuple(self.rw.GetSize()), self.mode, bool(self.emissive_on), round(float(self.emissive_strength), 4),
                round(float(self.bloom_strength), 4), round(float(self.bloom_size), 4), tuple(id(a) for a in self.actors))

    def _bloom_camera_moved(self):
        """Hide the halo the moment the camera really moves (the clipping range changing on its own does not count)."""
        if self._bloom_busy or self._bloom_shown is None:
            return
        cam = self.renderer.GetActiveCamera()
        key = tuple(round(x, 6) for x in (*cam.GetPosition(), *cam.GetFocalPoint(), *cam.GetViewUp(),
                                          cam.GetViewAngle(), cam.GetParallelScale()))
        if key != self._bloom_cam_key:
            self._bloom_hide()

    # ----- showing and hiding ------------------------------------------------------------------------------
    def _bloom_hide(self):
        self._bloom_shown = None
        if self._bloom_actor is not None:
            self._bloom_actor.SetVisibility(0)

    def _bloom_layer(self):
        """A layer over the 3D view with one picture in it, measured in screen pixels."""
        if self._bloom_ren is None:
            r = vtkRenderer()
            r.SetLayer(1)
            r.SetInteractive(False)
            cam = r.GetActiveCamera()
            cam.ParallelProjectionOn()
            act = vtkImageActor()
            act.SetInterpolate(True)
            act.SetPickable(False)
            act.SetVisibility(0)
            r.AddActor(act)
            self.rw.SetNumberOfLayers(max(2, self.rw.GetNumberOfLayers()))
            self.rw.AddRenderer(r)
            self._bloom_ren, self._bloom_actor = r, act
        return self._bloom_ren, self._bloom_actor

    def _bloom_tick(self):
        """Every moment: when the view has changed, hide the halo; when it has rested since, make and show it."""
        if self._bloom_busy:
            return
        if not self._bloom_possible():
            if self._bloom_shown is not None:
                self._bloom_hide()
                self.rw.Render()
            self._bloom_seen = None
            return
        if self._dragging:
            return
        key = self._bloom_view_key()
        if key != self._bloom_seen:
            self._bloom_seen = key
            if self._bloom_shown is not None:
                self._bloom_hide()
                self.rw.Render()
            return
        if self._bloom_shown != key:
            self._bloom_update(key)

    def _bloom_update(self, key=None):
        key = key or self._bloom_view_key()
        glow = self._bloom_glow(1, swap=False)
        if glow is None:
            self._bloom_hide()
            return
        h, w = glow.shape[:2]
        halo = bloom.halo_from_glow(glow, self.bloom_size * h, self.bloom_strength)
        if float(halo.max()) < 1.0:
            self._bloom_hide()
            self._bloom_shown = key                 # nothing glows in this view: no need to try again until it changes
            self.rw.Render()
            return
        rgba = bloom.halo_rgba(halo, glow)
        sh, sw = rgba.shape[:2]
        img = vtkImageData()
        img.SetDimensions(sw, sh, 1)
        img.SetSpacing(w / sw, h / sh, 1.0)
        img.SetOrigin(w / sw / 2.0, h / sh / 2.0, 0.0)          # the picture has the glow's size, so this is 1 and 0.5
        flat = numpy_support.numpy_to_vtk(np.ascontiguousarray(rgba.reshape(-1, 4)), deep=True)
        flat.SetNumberOfComponents(4)
        img.GetPointData().SetScalars(flat)
        ren, act = self._bloom_layer()
        act.SetInputData(img)
        cam = ren.GetActiveCamera()
        cam.SetParallelScale(h / 2.0)
        cam.SetPosition(w / 2.0, h / 2.0, 1000.0)
        cam.SetFocalPoint(w / 2.0, h / 2.0, 0.0)
        cam.SetClippingRange(1.0, 2000.0)
        act.SetVisibility(1)
        cc = self.renderer.GetActiveCamera()
        self._bloom_cam_key = tuple(round(x, 6) for x in (*cc.GetPosition(), *cc.GetFocalPoint(), *cc.GetViewUp(),
                                                          cc.GetViewAngle(), cc.GetParallelScale()))
        self._bloom_shown = key
        self.rw.Render()

    # ----- the glow picture --------------------------------------------------------------------------------
    def _bloom_glow(self, scale: int = 1, swap: bool = True):
        """The emissive map alone on black, as the window shows it (rows run bottom to top), or None if it could not be read.
        The window does not swap buffers while it is drawn, so nothing flickers; the viewer is put back exactly as it was."""
        r, rw = self.renderer, self.rw
        bg, bg2, grad = r.GetBackground(), r.GetBackground2(), r.GetGradientBackground()
        sky, mode = self._sky_added, self.mode
        axes = self._axes_widget is not None and self.axes_on
        ann = getattr(self, "_ann_ren", None)
        self._bloom_busy = True
        if self._bloom_actor is not None:
            self._bloom_actor.SetVisibility(0)
        if axes:
            self._axes_widget.SetEnabled(0)
        if ann is not None:
            ann.SetDraw(0)
        if not swap:
            rw.SwapBuffersOff()
        hidden = []                                  # everything but the model (floor disc, grid, shadows, markers) stays out of the glow
        try:
            keep = {id(a) for a in self.actors}
            props = r.GetViewProps()
            props.InitTraversal()
            for _ in range(props.GetNumberOfItems()):
                pr = props.GetNextProp()
                if pr is not None and id(pr) not in keep and pr.GetVisibility():
                    pr.SetVisibility(0)
                    hidden.append(pr)
            r.SetBackground(0, 0, 0)
            r.SetBackground2(0, 0, 0)
            r.SetGradientBackground(False)
            if sky:
                r.RemoveActor(self._skybox)
            self.set_mode("emissive", force=True)
            rw.Render()
            w2i = vtkWindowToImageFilter()
            w2i.SetInput(rw)
            w2i.SetScale(int(scale))
            w2i.SetInputBufferTypeToRGB()
            w2i.ReadFrontBufferOff()
            w2i.Update()
            vimg = w2i.GetOutput()
            w, h, _ = vimg.GetDimensions()
            if w == 0 or h == 0:
                return None
            return np.ascontiguousarray(numpy_support.vtk_to_numpy(vimg.GetPointData().GetScalars()).reshape(h, w, 3))
        except Exception:
            return None
        finally:
            for pr in hidden:
                pr.SetVisibility(1)
            r.SetBackground(*bg)
            r.SetBackground2(*bg2)
            r.SetGradientBackground(grad)
            if sky:
                r.AddActor(self._skybox)
            self.set_mode(mode, force=True)
            if not swap:
                rw.SwapBuffersOn()
            if ann is not None:
                ann.SetDraw(1)
            if axes:
                self._axes_widget.SetEnabled(1)
            self._bloom_busy = False

    # ----- screenshots -------------------------------------------------------------------------------------
    def _bloom_before_shot(self):
        """Take the on-screen halo away while a screenshot is drawn (the shot gets its own, at the shot's size)."""
        if self._bloom_actor is not None and self._bloom_shown is not None:
            self._bloom_hide()

    def _bloom_in_shot(self, arr, scale: int):
        """Add the halo to a screenshot (rows top to bottom). Returns the picture unchanged when bloom is not showing."""
        if arr is None or not self._bloom_possible():
            return arr
        glow = self._bloom_glow(scale, swap=False)
        self.rw.Render()
        if glow is None or glow.shape[:2] != arr.shape[:2]:
            return arr
        halo = bloom.halo_from_glow(glow[::-1], self.bloom_size * glow.shape[0], self.bloom_strength)
        if float(halo.max()) < 1.0:
            return arr
        return np.ascontiguousarray(bloom.apply_halo(arr, halo))

    # ----- the Look menu -----------------------------------------------------------------------------------
    def set_bloom(self, on: bool):
        self.bloom_on = bool(on)
        self.settings.setValue("bloom_on", "true" if on else "false")
        self._bloom_changed("Bloom: on (the halo shows when the view is still)" if on else "Bloom: off")

    def set_bloom_strength(self, k: float):
        self.bloom_strength = float(k)
        self.settings.setValue("bloom_strength", float(k))
        self._bloom_changed(f"Bloom strength: {k:g}")

    def set_bloom_size(self, f: float):
        self.bloom_size = float(f)
        self.settings.setValue("bloom_size", float(f))
        self._bloom_changed(f"Bloom size: {f * 100:g}% of the picture height")

    def _bloom_changed(self, text: str):
        if self.actors:
            if self.bloom_on and not self._has_emissive():
                self.message.emit("This model has no emissive map, so there is nothing to bloom")
            else:
                self.message.emit(text)
        self._bloom_hide()
        self._bloom_seen = None
        self.rw.Render()
