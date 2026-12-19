"""Scene helpers: moving the model to the ground, grid, edges, part visibility and highlight, background and axes gizmo."""

from __future__ import annotations

import numpy as np
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog
from panels import MaterialsPanel, ScenePanel
from vtkmodules.vtkCommonMath import vtkMatrix4x4
from vtkmodules.vtkFiltersCore import vtkAppendPolyData
from vtkmodules.vtkFiltersSources import vtkOutlineSource, vtkPlaneSource
from vtkmodules.vtkInteractionWidgets import vtkOrientationMarkerWidget
from vtkmodules.vtkRenderingAnnotation import vtkAxesActor
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
from viewer_helpers import BACKGROUNDS, CUSTOM_BG, ground_grid_geometry, ground_level


class SceneMixin:
    """Methods of Viewer: Scene helpers: moving the model to the ground, grid, edges, part visibility and highlight, background and axes gizmo"""

    # -- placement
    # ----- scene helpers: moving the model, ground grid, edges -----
    def _model_bb(self):
        """Every visible actor's GetBounds(), as one (n, 3, 2) array: the one walk of the actor list that
        _model_bounds() and _ground_level() both need, so a caller wanting both (as _sync_shadow does, every
        turntable frame) can walk the actors once and hand the same array to each rather than paying for it twice."""
        vis = [a for a in self.actors if a.GetVisibility()] or self.actors     # hidden parts don't count
        return np.array([a.GetBounds() for a in vis], dtype=float).reshape(-1, 3, 2)

    def _model_bounds(self, bb=None):
        bb = self._model_bb() if bb is None else bb
        return bb[:, :, 0].min(0), bb[:, :, 1].max(0)

    def _ground_level(self, bb=None):
        """Height of the ground under the model (see viewer_helpers.ground_level, plus the floor offset set in the Environment panel):
        what the blob, grid and floor rest on. An animation can hold it still (`_ground_lock`) while parts move. `bb`, when the
        caller already has it from `_model_bb()`, skips walking every actor's bounds a second time."""
        lock = getattr(self, "_ground_lock", None)
        if lock is not None:
            return float(lock)
        bb = self._model_bb() if bb is None else bb
        vax = 2 if self.up_axis == "Z" else 1
        big = float((bb[:, :, 1].max(0) - bb[:, :, 0].min(0)).max())
        return ground_level(bb[:, vax, 0], big) + float(getattr(self, "floor_offset", 0.0))

    @staticmethod
    def _user_matrix_list(a):
        m = a.GetUserMatrix()
        return None if m is None else [m.GetElement(i, j) for i in range(4) for j in range(4)]

    def _translate_world(self, delta):
        """Shift every part by `delta` in world space (composed after any placement the file has)."""
        t = vtkMatrix4x4()
        for i in range(3):
            t.SetElement(i, 3, float(delta[i]))
        for a in self.actors:
            old = a.GetUserMatrix()
            new = vtkMatrix4x4()
            vtkMatrix4x4.Multiply4x4(t, old if old is not None else vtkMatrix4x4(), new)
            a.SetUserMatrix(new)
        self._after_move()

    def _after_move(self):
        self._pwire_update(render=False)
        self.sharp_update(render=False)
        self._dims_rebuild(render=False)
        if self._ao_live():
            self._ao_refresh_arrays()
        self._sync_ground()
        self._sync_floor()
        self._sync_shadow()
        self._reset_camera()
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    def move_to_ground(self):
        if not self.actors:
            return
        lo, _hi = self._model_bounds()
        vax = 2 if self.up_axis == "Z" else 1
        d = [0.0, 0.0, 0.0]
        d[vax] = -lo[vax]
        self._translate_world(d)
        self.message.emit("Moved to the ground (lowest point at height 0)")

    def move_to_origin(self):
        if not self.actors:
            return
        lo, hi = self._model_bounds()
        self._translate_world(-(lo + hi) / 2.0)
        self.message.emit("Moved to the origin (centre of the model at 0, 0, 0)")

    def reset_position(self):
        if not self.actors:
            return
        for a in self.actors:
            flat = getattr(a, "_orig_um", None)
            m = vtkMatrix4x4()
            if flat is not None:
                for i in range(4):
                    for j in range(4):
                        m.SetElement(i, j, flat[i * 4 + j])
            a.SetUserMatrix(m)
        self._after_move()
        self.message.emit("Position reset to the file's own placement")

    # -- ground grid
    def _remove_ground(self):
        if self._grid_added:
            self.renderer.RemoveActor(self._grid)
            self._grid_added = False

    def _sync_ground(self):
        if not (self.grid_on and self.actors):
            self._remove_ground()
            return
        lo, hi = self._model_bounds()
        o, p1, p2, n, _cell = ground_grid_geometry(lo, hi, self.up_axis, self._ground_level())
        if self._grid is None:
            self._grid_src = vtkPlaneSource()
            m = vtkPolyDataMapper()
            m.SetInputConnection(self._grid_src.GetOutputPort())
            self._grid = vtkActor()
            self._grid.SetMapper(m)
            prop = self._grid.GetProperty()
            prop.SetRepresentationToWireframe()
            prop.LightingOff()
            prop.SetColor(0.62, 0.68, 0.78)
            prop.SetOpacity(0.35)
            prop.SetLineWidth(1.0)
            self._grid.UseBoundsOff()
            self._grid.SetPickable(False)
        self._grid.GetProperty().SetRepresentationToWireframe()   # stays a grid whatever else happens
        self._grid_src.SetOrigin(*o)
        self._grid_src.SetPoint1(*p1)
        self._grid_src.SetPoint2(*p2)
        self._grid_src.SetXResolution(n)
        self._grid_src.SetYResolution(n)
        self._grid_src.Update()
        if not self._grid_added:
            self.renderer.AddActor(self._grid)
            self._grid_added = True

    def set_grid(self, on: bool):
        self.grid_on = bool(on)
        self.settings.setValue("grid_on", "true" if on else "false")
        self._sync_ground()
        self.rw.Render()

    def toggle_grid(self):
        self.act_grid.toggle()

    # -- edges over shaded
    def _apply_edges(self, mode=None):
        m = mode or self.mode
        # In a split compare the edges belong on the normal-shaded half (the MatCap half covers them).
        on = self.edges_on and (m == "surface" or (m == "matcap" and self.split_on))
        for a in self.actors:
            p = a.GetProperty()
            if on:
                p.EdgeVisibilityOn()
                p.SetEdgeColor(0.08, 0.10, 0.14)
            else:
                p.EdgeVisibilityOff()

    def set_edges(self, on: bool):
        had_ao = self._ao_wanted()
        self.edges_on = bool(on)
        self.settings.setValue("edges_on", "true" if on else "false")
        self._apply_edges()
        if self.actors and self.mode == "surface" and had_ao != self._ao_wanted():
            self.set_mode("surface")              # Fake AO is paused while the wireframe overlay is on
            if on:
                self.message.emit("Wireframe overlay on (Fake AO is paused while it is on)")
            return
        self.rw.Render()

    def toggle_edges(self):
        self.act_edges.toggle()

    def scene_panel(self):
        if self._scene_panel is None:
            self._scene_panel = ScenePanel(None, self)
        return self._scene_panel

    def open_scene_panel(self):
        self.scene_panel().sync()
        self.panel_requested.emit("scene")

    def set_part_visible(self, idx: int, on: bool):
        if 0 <= idx < len(self.actors):
            self.actors[idx].SetVisibility(bool(on))
            self._after_visibility()

    def set_parts_visible(self, idxs, on: bool):
        for i in idxs:
            if 0 <= i < len(self.actors):
                self.actors[i].SetVisibility(bool(on))
        self._after_visibility()

    def isolate_part(self, idx: int):
        self.isolate_parts([idx])

    def isolate_parts(self, idxs):
        keep = set(idxs)
        for i, a in enumerate(self.actors):
            a.SetVisibility(i in keep)
        self._after_visibility()

    def show_all_parts(self):
        for a in self.actors:
            a.SetVisibility(True)
        self._after_visibility()

    def invert_parts(self):
        for a in self.actors:
            a.SetVisibility(not a.GetVisibility())
        self._after_visibility()

    def _after_visibility(self):
        if self._explode_visible_only() and getattr(self, "explode", 0) > 0:
            self.set_explode(self.explode, render=False)      # the explode follows which parts are shown
        self._section_sync_vis()
        self._sync_ground()
        self._sync_floor()
        self._sync_shadow()
        self._update_info()
        self._pwire_update(render=False)
        self.sharp_update(render=False)
        self._dims_rebuild(render=False)
        self.rw.Render()

    def _remove_outline(self):
        if self._outline_added:
            self.renderer.RemoveActor(self._outline)
            self._outline_added = False

    def highlight_part(self, idx):
        """Show one part (None clears it) as a wireframe."""
        self.highlight_parts([] if idx is None else [idx])

    def highlight_parts(self, idxs):
        """Show each of the given parts as a wireframe over the model (an empty list clears them)."""
        idxs = sorted({i for i in (idxs or []) if 0 <= i < len(self.actors)})
        if idxs == self.sel_parts:
            return
        self.sel_parts = idxs
        self._pwire_update()

    def clear_part_selection(self) -> bool:
        """Unselect the parts (in the Parts list too). True if something was selected."""
        had = bool(self.sel_parts)
        mp = getattr(self, "_materials_panel", None)
        if mp is not None:
            mp.parts.clearSelection()
        self.highlight_parts([])
        return had

    def materials_panel(self):
        if self._materials_panel is None:
            self._materials_panel = MaterialsPanel(None, self)
        return self._materials_panel

    def open_materials_panel(self):
        self.materials_panel().refresh()
        self.panel_requested.emit("materials")

    def ai_panel(self):
        if getattr(self, "_ai_panel", None) is None:
            from ai_panel import AIPanel
            self._ai_panel = AIPanel(None, self)
        return self._ai_panel

    def open_ai_panel(self):
        self.ai_panel()
        self.panel_requested.emit("ai")

    # ----- background + axes gizmo -----------------------------------------
    def set_background(self, idx: int, announce: bool = True):
        if announce and self._bg_from_env:
            self.env["gradient_bg"] = False              # the user chose a background: stop overriding it
            self._bg_from_env = False
            self._save_env()
            if self._env_panel is not None:
                self._env_panel.set_env(self.env)
        if idx >= CUSTOM_BG:
            c = QColor(str(self.settings.value("bg_custom", "#202428")))
            col = (c.redF(), c.greenF(), c.blueF())
            name, c1, c2 = "Custom", col, col
            idx = CUSTOM_BG
        else:
            idx = max(0, idx)
            name, c1, c2 = BACKGROUNDS[idx]
        self.bg_idx = idx
        self.settings.setValue("bg_idx", idx)
        self.renderer.SetBackground(*c1)
        self.renderer.SetBackground2(*c2)
        if self.mode == "lines_fill" and self.actors:
            self._install_view_shader("lines_fill")          # the fill follows the background
        self.renderer.SetGradientBackground(tuple(c1) != tuple(c2))
        self._style_axes()
        self.rw.Render()
        if announce:
            self.message.emit(f"Background: {name}")

    def cycle_background(self):
        self.set_background(0 if self.bg_idx >= len(BACKGROUNDS) - 1 else self.bg_idx + 1)

    def pick_background(self):
        initial = QColor(str(self.settings.value("bg_custom", "#202428")))
        c = QColorDialog.getColor(initial, self, "Background colour")
        if c.isValid():
            self.settings.setValue("bg_custom", c.name())
            self.set_background(CUSTOM_BG)

    def _style_axes(self):
        if self._axes_actor is None:
            return
        c1 = self.renderer.GetBackground()
        c2 = self.renderer.GetBackground2()
        lum = sum(c1) / 6 + sum(c2) / 6
        text = (0.08, 0.08, 0.1) if lum > 0.55 else (0.92, 0.94, 0.97)
        for cap in (self._axes_actor.GetXAxisCaptionActor2D(),
                    self._axes_actor.GetYAxisCaptionActor2D(),
                    self._axes_actor.GetZAxisCaptionActor2D()):
            tp = cap.GetCaptionTextProperty()
            tp.SetColor(*text)
            tp.ShadowOff()

    def _sync_axes(self):
        want = self.axes_on and bool(self.actors)
        if want and self._axes_widget is None:
            try:
                self._axes_actor = vtkAxesActor()
                w = vtkOrientationMarkerWidget()
                w.SetOrientationMarker(self._axes_actor)
                w.SetInteractor(self.iren)
                w.SetViewport(0.0, 0.0, 0.16, 0.26)
                w.SetEnabled(1)
                w.InteractiveOff()
                self._axes_widget = w
                self._style_axes()
            except Exception:
                self._axes_widget = None
                self.axes_on = False
                return
        if self._axes_widget is not None:
            self._axes_widget.SetEnabled(1 if want else 0)

    def _gizmo_pick(self, px: float, py: float):
        """Which standard view name a click at window pixel (px, py) (VTK's own bottom-left-origin,
        device-pixel convention -- see click_choose_part's x * dpr, h - y * dpr) lands on in the axes
        gizmo, or None if the gizmo isn't showing or the click missed it. vtkAxesActor exposes no
        per-arm sub-actor to pick against (it isn't an assembly), so this compares screen positions
        instead: each candidate direction is the same front/back/left/right/top/bottom vector set_view
        uses, projected through the gizmo's own little renderer (which always mirrors the main camera's
        orientation), and whichever lands closest to the click wins."""
        w = self._axes_widget
        if w is None or not self.axes_on or not self.actors:
            return None
        try:
            ww, wh = self._view_px()
            vx0, vy0, vx1, vy1 = w.GetViewport()
            gx0, gy0, gx1, gy1 = vx0 * ww, vy0 * wh, vx1 * ww, vy1 * wh
            if not (gx0 <= px <= gx1 and gy0 <= py <= gy1):
                return None
            lx, ly = px - gx0, py - gy0
            gr = w.GetRenderer()
            u, f, r = self._axes_vectors()
            best, best_d2 = None, None
            for name, d in (("front", f), ("back", -f), ("right", r), ("left", -r), ("top", u), ("bottom", -u)):
                gr.SetWorldPoint(float(d[0]), float(d[1]), float(d[2]), 1.0)
                gr.WorldToDisplay()
                gx, gy = gr.GetDisplayPoint()[:2]
                d2 = (gx - lx) ** 2 + (gy - ly) ** 2
                if best_d2 is None or d2 < best_d2:
                    best, best_d2 = name, d2
            return best
        except Exception:
            return None

    def set_axes(self, on: bool):
        self.axes_on = bool(on)
        self.settings.setValue("axes_on", "true" if on else "false")
        self._sync_axes()
        self.rw.Render()
