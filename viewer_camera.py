"""Camera: standard views, projection, up axis, turntable, field of view, bookmarks and auto-orbit."""

from __future__ import annotations

import math
import time
import numpy as np
from gallery import ORIENT, TURN
import turn as turnmod
from viewer_helpers import fov_distance, ORBIT_SPEEDS, turntable_rel


FRAME_MIN_FRACTION = 0.03        # F never frames a box smaller than this fraction of the model's size


class CameraMixin:
    """Methods of Viewer: Camera: standard views, projection, up axis, turntable, field of view, bookmarks and auto-orbit"""

    # ----- camera -----------------------------------------------------------
    def _axes_vectors(self):
        if self.up_axis == "Z":
            u, f, r = (0, 0, 1), (0, -1, 0), (1, 0, 0)
        else:
            u, f, r = (0, 1, 0), (0, 0, 1), (1, 0, 0)
        return np.array(u, float), np.array(f, float), np.array(r, float)

    def set_view(self, name: str, scope: str = "target"):
        """Front/back/left/right/top/bottom/iso relative to the model's up axis. Like F, the view frames what you are working
        on (the measure points, else the selected parts, else the whole model); scope="model" always frames the whole model."""
        if not self.actors:
            return
        u, f, r = self._axes_vectors()
        views = {"front": (f, u), "back": (-f, u), "right": (r, u), "left": (-r, u),
                 "top": (u, -f), "bottom": (-u, f), "iso": (f + r + u, u)}
        d, up = views.get(name, views["front"])
        d = d / np.linalg.norm(d)
        kind, what = self._frame_target() if scope == "target" else ("model", None)
        if kind != "model":
            lo, hi = self._target_box(kind, what)
            cam = self.renderer.GetActiveCamera()
            mid = (lo + hi) / 2.0
            dist = max(cam.GetDistance(), 1e-6)
            cam.SetFocalPoint(*mid)
            cam.SetPosition(*(mid + d * dist))
            cam.SetViewUp(*up)
            self._frame_box(lo, hi)
            self.rw.Render()
            self.message.emit(f"{name.capitalize()} view of the {'measurement' if kind == 'measure' else 'selected parts'}"
                              "  (R shows the whole model)")
            return
        self._reset_camera()                             # recentre on the model
        cam = self.renderer.GetActiveCamera()
        fp = np.array(cam.GetFocalPoint())
        dist = cam.GetDistance()
        cam.SetPosition(*(fp + d * dist))
        cam.SetViewUp(*up)
        self._reset_camera()
        cam.Zoom(1.05)
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    def reset_camera(self):
        """R: the front view of the whole model, whatever is selected or measured."""
        self.set_view("front", scope="model")

    def set_ortho(self, on: bool):
        cam = self.renderer.GetActiveCamera()
        cam.SetParallelProjection(bool(on))
        if on:
            cam.SetParallelScale(cam.GetDistance() * math.tan(math.radians(cam.GetViewAngle() / 2)))
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()
        self.message.emit("Orthographic view" if on else "Perspective view")

    def toggle_up_axis(self):
        """U: treat the model as Z-up (CAD/Blender) or Y-up; remembered per file."""
        if not self.actors:
            return
        self.up_axis = "Y" if self.up_axis == "Z" else "Z"
        self.act_upz.blockSignals(True)
        self.act_upz.setChecked(self.up_axis == "Z")
        self.act_upz.blockSignals(False)
        if self.path:
            ORIENT.set(self.path, self.up_axis)
            self.orientation_changed.emit(self.path)
        self.set_view("front")
        self._env_refresh()
        self._update_info()
        self.message.emit(f"{self.up_axis}-up (remembered for this file)")

    def turn_model(self, axis: str, k: int = 1):
        """Turn the model a quarter-turn about X, Y or Z (about its centre); remembered for this file."""
        if not self.actors:
            return
        step = turnmod.quarter(axis, k)
        turnmod.apply_to_actors(self.actors, step)
        self.turn = turnmod.mul(step, self.turn)
        self._turn_finish(f"Turned {'+' if k % 4 == 1 else '-'}90\u00b0 about {axis}")

    def reset_turn(self):
        if not self.actors or self.turn == turnmod.IDENTITY:
            return
        inv = tuple(self.turn[j * 3 + i] for i in range(3) for j in range(3))     # a turn's inverse is its transpose
        turnmod.apply_to_actors(self.actors, inv)
        self.turn = turnmod.IDENTITY
        self._turn_finish("Turn removed (the file's own orientation)")

    def _turn_finish(self, text: str):
        if self.path:
            TURN.set(self.path, self.turn)
            self.orientation_changed.emit(self.path)
        self._explode_cache = None
        self._after_move()
        self.set_view("front")
        self._env_refresh()
        self._update_info()
        self.message.emit(text + " (remembered for this file)")

    def _reset_camera(self):
        """ResetCamera frames the model only: the big floor disc is left out of the framing (it still counts for the
        clipping range, so it is not cut off)."""
        f = self._floor if self._floor_added else None
        if f is not None:
            f.VisibilityOff()
        try:
            self.renderer.ResetCamera()
        finally:
            if f is not None:
                f.VisibilityOn()

    # ----- turntable (locked horizon) vs trackball rotation -----
    def _level_horizon(self):
        """Snap the camera's up direction to the model's up axis (unless looking straight along it)."""
        cam = self.renderer.GetActiveCamera()
        u = np.array(self._axes_vectors()[0])
        d = np.array(cam.GetFocalPoint()) - np.array(cam.GetPosition())
        n = float(np.linalg.norm(d))
        if n > 1e-12 and abs(float(np.dot(d / n, u))) < 0.9995:
            cam.SetViewUp(*u)
            cam.OrthogonalizeViewUp()

    def _turntable_rotate(self, dx: float, dy: float):
        cam = self.renderer.GetActiveCamera()
        u = np.array(self._axes_vectors()[0])
        fp = np.array(cam.GetFocalPoint())
        w, h = max(self.vtk_widget.width(), 1), max(self.vtk_widget.height(), 1)
        rel = turntable_rel(np.array(cam.GetPosition()) - fp, u, np.array(cam.GetViewUp()),
                            math.radians(-dx * 200.0 / w), math.radians(dy * 200.0 / h))
        cam.SetPosition(*(fp + rel))
        cam.SetViewUp(*u)
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    def set_turntable(self, on: bool):
        self.turntable = bool(on)
        self.settings.setValue("turntable", "true" if on else "false")
        if on:
            self._level_horizon()
            self.rw.Render()
        self.message.emit("Horizon locked: turntable rotation" if on else "Free rotation: trackball")

    def toggle_turntable(self):
        self.act_turntable.toggle()

    # ----- fit to view, field of view, saved views ----
    def _frame_target(self):
        """What F should frame: ('measure', points), ('parts', indices) or ('model', None)."""
        if getattr(self, "measure_on", False) and len(getattr(self, "_meas_pts", [])) >= 1:
            return "measure", [np.asarray(q, dtype=float) for q in self._meas_pts]
        idx = [i for i in self.sel_parts if 0 <= i < len(self.actors) and self.actors[i].GetVisibility()]
        if idx:
            return "parts", idx
        return "model", None

    def _target_box(self, kind, what):
        """The box (lo, hi) around what F frames: measure points or selected parts."""
        if kind == "measure":
            pts = np.asarray(what)
            return pts.min(axis=0), pts.max(axis=0)
        bb = np.array([self.actors[i].GetBounds() for i in what], dtype=float).reshape(-1, 3, 2)
        return bb[:, :, 0].min(0), bb[:, :, 1].max(0)

    def _frame_box(self, lo, hi):
        """Bring the box lo..hi into view without changing the viewing direction. A box smaller than a few per cent of the
        model (two close measure points, one point) is widened, so the view never zooms in absurdly far."""
        mlo, mhi = self._model_bounds()
        diag = float(np.linalg.norm(np.asarray(mhi, float) - np.asarray(mlo, float)))
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        mid = (lo + hi) / 2.0
        half = np.maximum((hi - lo) / 2.0, max(diag * FRAME_MIN_FRACTION, 1e-9) / 2.0)
        b = [mid[0] - half[0], mid[0] + half[0], mid[1] - half[1], mid[1] + half[1], mid[2] - half[2], mid[2] + half[2]]
        self.renderer.ResetCamera(*b)
        self.renderer.GetActiveCamera().Zoom(1.05)
        self.renderer.ResetCameraClippingRange()

    def fit_view(self):
        """F: frame what you are working on - the measure points while measuring, else the selected parts, else the whole
        model. The viewing direction does not change. Home frames the whole model whatever is selected."""
        if not self.actors:
            return
        kind, what = self._frame_target()
        if kind == "measure":
            self._frame_box(*self._target_box(kind, what))
            self.message.emit("Framed the measurement  (Home frames the whole model)")
        elif kind == "parts":
            self._frame_box(*self._target_box(kind, what))
            self.message.emit(f"Framed {len(what)} selected part{'s' if len(what) != 1 else ''}  (Home frames the whole model)")
        else:
            self.fit_model(announce=False)
            return
        self.rw.Render()

    def fit_model(self, announce: bool = True, render: bool = True):
        """Home: re-centre and re-fit the whole model without changing the viewing direction."""
        if not self.actors:
            return
        self._reset_camera()
        self.renderer.GetActiveCamera().Zoom(1.05)
        self.renderer.ResetCameraClippingRange()
        if render:
            self.rw.Render()
        if announce:
            self.message.emit("Framed the whole model")

    def set_fov(self, deg: float):
        """Change the field of view; the camera moves so the model stays the same size."""
        deg = max(10.0, min(90.0, float(deg)))
        cam = self.renderer.GetActiveCamera()
        if not cam.GetParallelProjection():
            fp = np.array(cam.GetFocalPoint())
            offset = np.array(cam.GetPosition()) - fp
            n = float(np.linalg.norm(offset))
            if n > 1e-9:
                new_dist = fov_distance(n, cam.GetViewAngle(), deg)
                cam.SetViewAngle(deg)
                cam.SetPosition(*(fp + offset / n * new_dist))
            else:
                cam.SetViewAngle(deg)
        else:
            cam.SetViewAngle(deg)
        self.fov = deg
        self.settings.setValue("fov", int(round(deg)))
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    def save_bookmark(self, n: int):
        if not self.actors:
            return
        cam = self.renderer.GetActiveCamera()
        self._bookmarks[n] = {"pos": cam.GetPosition(), "fp": cam.GetFocalPoint(), "up": cam.GetViewUp(),
                              "angle": cam.GetViewAngle(), "par": cam.GetParallelProjection(),
                              "scale": cam.GetParallelScale()}
        self.message.emit(f"Saved camera view {n}  (Alt+{n} to return)")

    def go_bookmark(self, n: int):
        b = self._bookmarks.get(n)
        if b is None:
            self.message.emit(f"No camera view {n} saved yet  (Ctrl+Shift+{n} saves one)")
            return
        cam = self.renderer.GetActiveCamera()
        cam.SetPosition(*b["pos"])
        cam.SetFocalPoint(*b["fp"])
        cam.SetViewUp(*b["up"])
        cam.SetViewAngle(b["angle"])
        cam.SetParallelProjection(bool(b["par"]))
        cam.SetParallelScale(b["scale"])
        self.fov = b["angle"]
        self.act_ortho.blockSignals(True)
        self.act_ortho.setChecked(bool(b["par"]))
        self.act_ortho.blockSignals(False)
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    # ----- auto-orbit -------------------------------------------------------
    def toggle_orbit(self):
        self.orbit_btn.toggle()

    def set_orbit(self, on: bool):
        if on:
            self._orbit_last = time.monotonic()
            self._orbit_timer.start(20)
        else:
            self._orbit_timer.stop()

    def set_orbit_speed(self, idx: int):
        self.orbit_speed_idx = idx
        self.settings.setValue("orbit_speed", idx)

    def _orbit_tick(self):
        """Turn the camera about the up axis at a steady degrees-per-second rate. The angle comes from the real time since
        the last tick (a timer tick is late when a frame is slow, which made the spin speed up and slow down), and with the
        horizon locked the view-up is re-levelled so the spin cannot drift into a tilt."""
        now = time.monotonic()
        dt = min(max(now - getattr(self, "_orbit_last", now), 0.0), 0.1)
        self._orbit_last = now
        if self._dragging or not self.actors or not self.isVisible():
            return
        theta = math.radians(ORBIT_SPEEDS[self.orbit_speed_idx][1] * dt)
        u, _f, _r = self._axes_vectors()
        if self.turntable:
            self._level_horizon()
        cam = self.renderer.GetActiveCamera()
        fp = np.array(cam.GetFocalPoint())
        rel = np.array(cam.GetPosition()) - fp
        rel = (rel * math.cos(theta) + np.cross(u, rel) * math.sin(theta)
               + u * np.dot(u, rel) * (1 - math.cos(theta)))     # turntable about the up axis
        cam.SetPosition(*(fp + rel))
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()
