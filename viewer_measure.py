"""Measurements: size and volume, the point-to-point tool and the cross-section."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication
from analysis import angle_at, fmt_num, measure_model, unit_scale, UNITS, world_parts
from formats import _mapper_data
from vtkmodules.vtkCommonDataModel import vtkPlane
from vtkmodules.vtkCommonTransforms import vtkTransform
from vtkmodules.vtkFiltersCore import vtkCutter
from vtkmodules.vtkFiltersGeneral import vtkTransformPolyDataFilter
from vtkmodules.vtkFiltersSources import vtkLineSource, vtkSphereSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkPolyDataMapper, vtkRenderer
from viewer_helpers import vtkBillboardTextActor3D


def nearest_marker(disp, x: float, y: float, radius: float = 12.0) -> int:
    """Index of the screen point (display pixels, one (x, y) per row) closest to (x, y) within `radius`, else -1."""
    best, best_d = -1, float(radius)
    for i, p in enumerate(disp):
        d = float(np.hypot(p[0] - x, p[1] - y))
        if d <= best_d:
            best, best_d = i, d
    return best


class MeasureMixin:
    """Methods of Viewer: Measurements: size and volume, the point-to-point tool and the cross-section"""

    # ----- measurements: size / volume, point-to-point tool, cross-section ------------------
    def _world_parts(self) -> list:
        """[(world-space points, triangles)] for the visible parts."""
        return world_parts(self.actors)

    def measure_calculate(self):
        if not self.actors:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._measure_result = measure_model(self._world_parts()) or None
        finally:
            QApplication.restoreOverrideCursor()
        self.measure_changed.emit()

    def set_units(self, src: str, disp: str):
        keys = [k for k, _l, _f in UNITS]
        if src in keys:
            self.unit_src = src
            self.settings.setValue("measure_src", src)
        if disp in keys:
            self.unit_disp = disp
            self.settings.setValue("measure_disp", disp)
        self._measure_rebuild()
        self.measure_changed.emit()

    def _annot_visible(self, on: bool):
        for pr in self._meas_props:
            pr.SetVisibility(bool(on))
        for _a, _tr, cut in self._sec_items:
            cut.SetVisibility(bool(on) and bool(_a.GetVisibility()))

    # point-to-point tool
    def set_measure_mode(self, on: bool):
        self.measure_on = bool(on)
        if not self.measure_on:
            self._meas_drag, self._meas_hover = None, False
            self.vtk_widget.unsetCursor()
            self._measure_clear()
        else:
            self.message.emit("Measure: click 2 or 3 points on the model (distance, then the angle at the middle point). "
                              "Drag a marker to move it; drag elsewhere still orbits. Shift+R to stop.")
        self.measure_changed.emit()

    def toggle_measure_mode(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        self.set_measure_mode(not self.measure_on)

    def _surface_point(self, x: float, y: float):
        """World point on the visible model under the view position (x, y), or None."""
        vis = [a for a in self.actors if a.GetVisibility()]
        if not vis:
            return None
        try:
            pk = vtkCellPicker()
            pk.SetTolerance(0.0005)
            pk.PickFromListOn()
            for a in vis:
                pk.AddPickList(a)
            dpr = self.vtk_widget.devicePixelRatioF()
            _w, h = self._view_px()
            ok = pk.Pick(x * dpr, h - y * dpr, 0, self.renderer)
            if not ok or pk.GetCellId() < 0:
                return None
            return np.array(pk.GetPickPosition(), float)
        except Exception:
            return None

    def _measure_pick(self, x: float, y: float):
        if not any(a.GetVisibility() for a in self.actors):
            return
        pos = self._surface_point(x, y)
        if pos is None:
            self.message.emit("No surface there: click on the model")
            return
        if len(self._meas_pts) >= 3:
            self._measure_clear(render=False)
        self._meas_pts.append(pos)
        self._measure_rebuild()
        self.measure_changed.emit()

    def _marker_display(self) -> list:
        """The placed points as view pixels (x from the left, y from the top) for hit-testing."""
        dpr = self.vtk_widget.devicePixelRatioF()
        _w, h = self._view_px()
        out = []
        for q in self._meas_pts:
            self.renderer.SetWorldPoint(float(q[0]), float(q[1]), float(q[2]), 1.0)
            self.renderer.WorldToDisplay()
            dx, dy, _dz = self.renderer.GetDisplayPoint()
            out.append((dx / dpr, (h - dy) / dpr))
        return out

    def _measure_hit(self, x: float, y: float) -> int:
        """Which placed point (if any) is under the view position (x, y)."""
        if not self._meas_pts:
            return -1
        try:
            return nearest_marker(self._marker_display(), x, y)
        except Exception:
            return -1

    def _measure_drag_to(self, x: float, y: float):
        """Move the point being dragged to the surface under the cursor (it stays put if the cursor is off the model)."""
        i = self._meas_drag
        pos = self._surface_point(x, y)
        if i is None or pos is None or not 0 <= i < len(self._meas_pts):
            return
        self._meas_pts[i] = pos
        self._measure_rebuild()
        self.measure_changed.emit()

    def _measure_mouse(self, ev, t) -> bool:
        """Dragging a placed point moves it; returns True when the event was used."""
        if t not in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            return False                                    # other events (input-method queries, ...) have no position
        x, y = ev.position().x(), ev.position().y()
        if self._meas_drag is not None:
            if t == QEvent.MouseMove:
                self._measure_drag_to(x, y)
                return True
            if t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
                self._meas_drag = None
                self.vtk_widget.unsetCursor()
                return True
            return False
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton and not (
                ev.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier)):
            i = self._measure_hit(x, y)
            if i >= 0:
                self._meas_drag = i
                self._meas_press = None                     # not a click that places a new point
                self.vtk_widget.setCursor(Qt.ClosedHandCursor)
                return True
        elif t == QEvent.MouseMove and not ev.buttons():
            over = self._measure_hit(x, y) >= 0
            if over != self._meas_hover:
                self._meas_hover = over
                if over:
                    self.vtk_widget.setCursor(Qt.OpenHandCursor)
                else:
                    self.vtk_widget.unsetCursor()
        return False

    def measure_readout(self):
        """Raw numbers (model units) for the picked points, or None."""
        pts = self._meas_pts
        if not pts:
            return None
        out = {"n": len(pts)}
        if len(pts) >= 2:
            d = pts[1] - pts[0]
            out.update(ab=float(np.linalg.norm(d)), delta=d)
        if len(pts) == 3:
            out.update(bc=float(np.linalg.norm(pts[2] - pts[1])), angle=angle_at(pts[0], pts[1], pts[2]))
        return out

    def _measure_clear(self, render: bool = True):
        ann = getattr(self, "_ann_ren", None) or self.renderer
        for pr in self._meas_props:
            ann.RemoveViewProp(pr)
        self._meas_props = []
        self._meas_pts = []
        if render and self.actors:
            self.rw.Render()
            self.measure_changed.emit()

    def measure_clear_points(self):
        self._measure_clear()

    def _annotation_renderer(self):
        """A second layer over the model, sharing its camera: the depth buffer is not shared, so the measure
        markers, lines and readouts are never hidden by the object."""
        r = getattr(self, "_ann_ren", None)
        if r is None:
            r = vtkRenderer()
            r.SetLayer(1)
            r.SetInteractive(False)
            r.SetActiveCamera(self.renderer.GetActiveCamera())
            self.rw.SetNumberOfLayers(max(2, self.rw.GetNumberOfLayers()))
            self.rw.AddRenderer(r)
            self._ann_ren = r
        return r

    def _measure_rebuild(self):
        ann = self._annotation_renderer()
        for pr in self._meas_props:
            ann.RemoveViewProp(pr)
        self._meas_props = []
        pts = self._meas_pts
        if not pts or not self.actors:
            if self.actors:
                self.rw.Render()
            return
        lo, hi = self._model_bounds()
        rad = max(float(np.linalg.norm(np.asarray(hi) - np.asarray(lo))) * 0.007, 1e-9)
        cols = [(1.0, 0.55, 0.1), (0.1, 0.85, 0.95), (0.95, 0.3, 0.8)]
        for i, q in enumerate(pts):
            sp = vtkSphereSource()
            sp.SetCenter(*q)
            sp.SetRadius(rad)
            sp.SetThetaResolution(18)
            sp.SetPhiResolution(18)
            m = vtkPolyDataMapper()
            m.SetInputConnection(sp.GetOutputPort())
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().SetColor(*cols[i])
            a.GetProperty().LightingOff()
            a.PickableOff()
            ann.AddActor(a)
            self._meas_props.append(a)
        k = unit_scale(self.unit_src, self.unit_disp)
        for i in range(len(pts) - 1):
            ls = vtkLineSource()
            ls.SetPoint1(*pts[i])
            ls.SetPoint2(*pts[i + 1])
            m = vtkPolyDataMapper()
            m.SetInputConnection(ls.GetOutputPort())
            a = vtkActor()
            a.SetMapper(m)
            a.GetProperty().SetColor(1.0, 0.85, 0.1)
            a.GetProperty().SetLineWidth(2.5)
            a.GetProperty().LightingOff()
            a.PickableOff()
            ann.AddActor(a)
            self._meas_props.append(a)
            if vtkBillboardTextActor3D is not None:
                try:
                    t = vtkBillboardTextActor3D()
                    t.SetInput(f"{fmt_num(float(np.linalg.norm(pts[i + 1] - pts[i])) * k)} {self.unit_disp}")
                    t.SetPosition(*((pts[i] + pts[i + 1]) / 2.0))
                    tp = t.GetTextProperty()
                    tp.SetFontSize(18)
                    tp.SetBold(True)
                    tp.SetColor(1.0, 0.95, 0.4)
                    tp.SetBackgroundColor(0.0, 0.0, 0.0)
                    tp.SetBackgroundOpacity(0.55)
                    t.PickableOff()
                    ann.AddActor(t)
                    self._meas_props.append(t)
                except Exception:
                    pass
        r = self.measure_readout()
        if r and "ab" in r:
            txt = f"Distance {fmt_num(r['ab'] * k)} {self.unit_disp}"
            if "angle" in r:
                txt += f"  ·  angle {r['angle']:.1f}°"
            self.message.emit(txt)
        self.rw.Render()

    # cross-section: a clipping plane on every part plus a bright outline where the plane cuts
    def _section_clear(self):
        for a, _tr, cut in self._sec_items:
            self.renderer.RemoveActor(cut)
            try:
                a.GetMapper().RemoveAllClippingPlanes()
            except Exception:
                pass
        self._sec_items = []
        self._sec_plane = None

    def _section_apply(self):
        """Build (or tear down) the clipping and outline for the current settings."""
        self._section_clear()
        if not (self.section_on and self.actors):
            if self.actors:
                self.rw.Render()
            return
        self._sec_plane = vtkPlane()
        for a in self.actors:
            try:
                pd = _mapper_data(a.GetMapper())
                a.GetMapper().AddClippingPlane(self._sec_plane)
                tr = vtkTransform()
                tf = vtkTransformPolyDataFilter()
                tf.SetInputData(pd)
                tf.SetTransform(tr)
                cu = vtkCutter()
                cu.SetCutFunction(self._sec_plane)
                cu.SetInputConnection(tf.GetOutputPort())
                m = vtkPolyDataMapper()
                m.SetInputConnection(cu.GetOutputPort())
                m.ScalarVisibilityOff()
                cut = vtkActor()
                cut.SetMapper(m)
                cut.GetProperty().SetColor(1.0, 0.8, 0.1)
                cut.GetProperty().SetLineWidth(3.0)
                cut.GetProperty().LightingOff()
                cut.PickableOff()
                self.renderer.AddActor(cut)
                self._sec_items.append((a, tr, cut))
            except Exception:
                continue
        self._section_update()

    def _section_update(self):
        if self._sec_plane is None or not self.actors:
            return
        lo, hi = self._model_bounds()
        ax = self.section_axis
        o = (np.asarray(lo, float) + np.asarray(hi, float)) / 2.0
        o[ax] = lo[ax] + (hi[ax] - lo[ax]) * self.section_pos
        n = np.zeros(3)
        n[ax] = -1.0 if self.section_flip else 1.0
        self._sec_plane.SetOrigin(*o)
        self._sec_plane.SetNormal(*n)
        for a, tr, _cut in self._sec_items:
            try:
                a.ComputeMatrix()
                tr.SetMatrix(a.GetMatrix())
            except Exception:
                pass
        self._section_sync_vis()
        self.rw.Render()

    def _section_sync_vis(self):
        for a, _tr, cut in self._sec_items:
            cut.SetVisibility(bool(a.GetVisibility()))

    def set_section(self, on: bool):
        self.section_on = bool(on)
        self._section_apply()
        self.measure_changed.emit()

    def set_section_axis(self, ax: int):
        self.section_axis = max(0, min(2, int(ax)))
        self._section_update()

    def set_section_pos(self, frac: float):
        self.section_pos = min(1.0, max(0.0, float(frac)))
        self._section_update()

    def set_section_flip(self, on: bool):
        self.section_flip = bool(on)
        self._section_update()
