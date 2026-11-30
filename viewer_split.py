"""Split compare: MatCap on one side of a movable divider, normal shading on the other."""

from __future__ import annotations

import math
from PySide6.QtCore import QEvent, Qt
from vtkmodules.vtkCommonCore import vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
from viewer_helpers import vtkActor2D, vtkPolyDataMapper2D


class SplitMixin:
    """Methods of Viewer: Split compare: MatCap on one side of a movable divider, normal shading on the other"""

    # ----- split compare: MatCap on one side, normal shading on the other ----------------
    # One render only. The fragment shader chooses the look per pixel from its screen position
    # (gl_FragCoord), so there is no second pass. The divider position is baked into the shader as
    # a literal (this app avoids custom uniforms), so while the divider is dragged the shader is
    # re-baked on a short throttle; the divider line itself is a 2D overlay and follows instantly.
    def _split_visible(self) -> bool:
        return bool(self.split_on and self.actors and self.mode == "matcap")

    def _view_px(self):
        try:
            w, h = self.rw.GetSize()
        except Exception:
            w = h = 0
        if w < 2 or h < 2:
            dpr = self.vtk_widget.devicePixelRatioF()
            w, h = self.vtk_widget.width() * dpr, self.vtk_widget.height() * dpr
        return max(int(w), 2), max(int(h), 2)

    def _split_geom(self, w: int, h: int):
        """(line start, line end, handle centre, GLSL condition that is true on the MatCap side)."""
        pos = min(1.0, max(0.0, self.split_pos))
        if self.split_style == "horizontal":
            cy = (1.0 - pos) * h
            p0, p1, hp, cond = (0.0, cy), (float(w), cy), (w / 2.0, cy), f"gl_FragCoord.y > {cy:.1f}"
        elif self.split_style == "diagonal":
            cx, cy = pos * w, h / 2.0
            s = cx + cy
            p0, p1, hp, cond = (s - 2.0 * h, 2.0 * h), (s + h, -float(h)), (cx, cy), \
                f"gl_FragCoord.x + gl_FragCoord.y < {s:.1f}"
        else:
            cx = pos * w
            p0, p1, hp, cond = (cx, 0.0), (cx, float(h)), (cx, h / 2.0), f"gl_FragCoord.x < {cx:.1f}"
        if self.split_swap:
            cond = f"!({cond})"
        return p0, p1, hp, cond

    def _wrap_split(self, impl: str) -> str:
        """Matcap on one side of the divider; the other side keeps the normal look (the
        environment lighting if it is on, otherwise stock VTK shading)."""
        w, h = self._view_px()
        cond = self._split_geom(w, h)[3]
        base = self._current_env_code() if self._env_on("lighting") else "//VTK::Light::Impl\n"
        return f"{base}\n  if ({cond}) {{\n{impl}\n  }}\n"

    def _split_build(self):
        if self._split_props is not None or vtkActor2D is None:
            return
        props = []
        for layer, colour, width, opacity in ((0, (0, 0, 0), 5, 0.45), (1, (1, 1, 1), 2, 1.0),
                                              (2, (0, 0, 0), 0, 0.85), (3, (1, 1, 1), 0, 1.0)):
            pd = vtkPolyData()
            pd.SetPoints(vtkPoints())
            m = vtkPolyDataMapper2D()
            m.SetInputData(pd)
            a = vtkActor2D()
            a.SetMapper(m)
            a.SetLayerNumber(layer)
            a.GetProperty().SetColor(*colour)
            a.GetProperty().SetOpacity(opacity)
            if width:
                a.GetProperty().SetLineWidth(width)
            a.SetVisibility(False)
            self.renderer.AddViewProp(a)
            props.append((pd, a))
        self._split_props = props

    def _split_fill(self):
        if self._split_props is None:
            return
        w, h = self._view_px()
        scale = w / max(self.vtk_widget.width(), 1)
        p0, p1, hp, _c = self._split_geom(w, h)

        def disc(radius):
            pts, cells = vtkPoints(), vtkCellArray()
            n = 28
            cells.InsertNextCell(n)
            for i in range(n):
                ang = 2.0 * math.pi * i / n
                cells.InsertCellPoint(pts.InsertNextPoint(hp[0] + radius * math.cos(ang),
                                                          hp[1] + radius * math.sin(ang), 0.0))
            return pts, cells

        for idx in (0, 1):                                    # shadow + line
            pd = self._split_props[idx][0]
            pts, cells = vtkPoints(), vtkCellArray()
            cells.InsertNextCell(2)
            cells.InsertCellPoint(pts.InsertNextPoint(p0[0], p0[1], 0.0))
            cells.InsertCellPoint(pts.InsertNextPoint(p1[0], p1[1], 0.0))
            pd.SetPoints(pts)
            pd.SetLines(cells)
            pd.Modified()
        for idx, radius in ((2, 13.0 * scale), (3, 10.0 * scale)):   # handle: dark ring, white disc
            pd = self._split_props[idx][0]
            pts, cells = disc(radius)
            pd.SetPoints(pts)
            pd.SetPolys(cells)
            pd.Modified()

    def _split_sync(self):
        """Show or hide the divider and bring its geometry up to date."""
        vis = self._split_visible()
        if vis:
            self._split_build()
        if self._split_props is not None:
            for _pd, a in self._split_props:
                a.SetVisibility(bool(vis))
            if vis:
                self._split_fill()
        if not vis and self._split_cursor:
            self.vtk_widget.unsetCursor()
            self._split_cursor = False

    def _split_request_rebake(self):
        if not self._split_visible():
            return
        heavy = False
        try:
            heavy = self._matcaps()[self.matcap_idx][3] is not None      # image MatCaps compile slower
        except Exception:
            pass
        if not self._split_timer.isActive():
            self._split_timer.start(260 if heavy else 70)

    def _split_rebake(self):
        if self._split_visible():
            self.set_mode("matcap", force=True)

    def _split_after_resize(self):
        if self._split_visible():
            self._split_fill()
            self._split_rebake()

    def set_split(self, on: bool):
        if on and not self.actors:
            self.message.emit("Open a model first")
            self.act_split.blockSignals(True)
            self.act_split.setChecked(False)
            self.act_split.blockSignals(False)
            return
        had_ao = self._ao_wanted()
        self.split_on = bool(on)
        if self.actors:
            self._split_timer.stop()
            if self.split_on or self.mode == "matcap":
                self.set_mode("matcap", force=True)   # re-bakes (and switches to MatCap when turning on)
        if on and had_ao:
            self.message.emit("Split compare on (Fake AO is paused while it is on): drag the line, "
                              "double-click it to centre, D hides it")
            return
        self.message.emit("Split compare on: drag the line, double-click it to centre, D hides it"
                          if on else "Split compare off")

    def toggle_split(self):
        self.act_split.toggle()

    def set_split_style(self, style: str):
        if style not in ("vertical", "horizontal", "diagonal"):
            return
        self.split_style = style
        self._split_style_acts[style].setChecked(True)
        if self.split_on:
            self._split_sync()
            self._split_rebake()
        else:
            self.act_split.setChecked(True)            # choosing a style implies you want to see it

    def cycle_split_style(self):
        order = ["vertical", "horizontal", "diagonal"]
        self.set_split_style(order[(order.index(self.split_style) + 1) % 3])

    def swap_split_sides(self):
        self.split_swap = not self.split_swap
        if self._split_visible():
            self._split_rebake()

    def reset_split(self):
        self.split_pos = 0.5
        if self._split_visible():
            self._split_fill()
            self.rw.Render()
            self._split_rebake()

    def _split_hit(self, dx: float, dy: float, w: int, h: int, scale: float) -> bool:
        p0, p1, hp, _c = self._split_geom(w, h)
        if math.hypot(dx - hp[0], dy - hp[1]) < 16.0 * scale:
            return True
        reach = 8.0 * scale
        if self.split_style == "horizontal":
            return abs(dy - p0[1]) < reach
        if self.split_style == "diagonal":
            return abs(dx + dy - (p0[0] + p0[1])) / 1.4142 < reach
        return abs(dx - p0[0]) < reach

    def _split_move_to(self, dx: float, dy: float, w: int, h: int):
        if self.split_style == "horizontal":
            pos = 1.0 - dy / h
        elif self.split_style == "diagonal":
            pos = (dx + dy - h / 2.0) / w
        else:
            pos = dx / w
        self.split_pos = min(1.0, max(0.0, pos))
        self._split_fill()
        self.rw.Render()
        self._split_request_rebake()

    def _split_event(self, ev, t) -> bool:
        """Mouse handling for the divider. Only the visible line / handle is grabbed, so normal
        orbit, pan and zoom elsewhere in the viewport are untouched."""
        w, h = self._view_px()
        scale = w / max(self.vtk_widget.width(), 1)
        pos = ev.position()
        dx, dy = pos.x() * scale, h - pos.y() * scale
        if self._split_drag:
            if t == QEvent.MouseMove:
                self._split_move_to(dx, dy, w, h)
            elif t == QEvent.MouseButtonRelease:
                self._split_drag = False
                self._split_timer.stop()
                self._split_rebake()
            return True
        near = self._split_hit(dx, dy, w, h, scale)
        if t == QEvent.MouseMove:
            if ev.buttons() == Qt.NoButton:
                if near != self._split_cursor:
                    self._split_cursor = near
                    if near:
                        shape = {"horizontal": Qt.SizeVerCursor, "diagonal": Qt.SizeAllCursor}.get(
                            self.split_style, Qt.SizeHorCursor)
                        self.vtk_widget.setCursor(shape)
                    else:
                        self.vtk_widget.unsetCursor()
            return False
        if near and ev.button() == Qt.LeftButton:
            if t == QEvent.MouseButtonPress:
                self._split_drag = True
                return True
            if t == QEvent.MouseButtonDblClick:
                self.reset_split()
                return True
        return False
