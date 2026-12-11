"""Measurements: size and volume, the point-to-point tool and the cross-section."""

from __future__ import annotations

import math
import numpy as np
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication
from cad_materials import combine_facts
from analysis import angle_at, fmt_num, measure_model, unit_scale, UNITS, world_parts, world_parts_indexed
from formats import _mapper_data
from vtkmodules.vtkCommonCore import vtkIdList
from vtkmodules.vtkCommonDataModel import vtkPlane
from vtkmodules.vtkCommonTransforms import vtkTransform
from vtkmodules.vtkFiltersCore import vtkCutter
from vtkmodules.vtkFiltersGeneral import vtkTransformPolyDataFilter
from vtkmodules.vtkFiltersSources import vtkLineSource, vtkSphereSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkPolyDataMapper, vtkRenderer
from viewer_helpers import vtkBillboardTextActor3D


MARKER_PX = 5.0                      # a measure marker is this many pixels in radius, whatever the zoom or the model size


def marker_world_size(px: float, dist: float, view_angle_deg: float, height_px: float, parallel_scale=None) -> float:
    """World-space radius that draws `px` pixels across on a window `height_px` tall. Perspective: the view is
    2*dist*tan(angle/2) tall at distance `dist`; parallel: 2*parallel_scale tall."""
    h = max(float(height_px), 1.0)
    if parallel_scale is not None:
        return px * 2.0 * float(parallel_scale) / h
    return px * 2.0 * max(float(dist), 1e-12) * math.tan(math.radians(float(view_angle_deg)) / 2.0) / h


def nearest_marker(disp, x: float, y: float, radius: float = 12.0) -> int:
    """Index of the screen point (display pixels, one (x, y) per row) closest to (x, y) within `radius`, else -1."""
    best, best_d = -1, float(radius)
    for i, p in enumerate(disp):
        d = float(np.hypot(p[0] - x, p[1] - y))
        if d <= best_d:
            best, best_d = i, d
    return best


SNAP_PX = 14.0                                           # how close (screen pixels) a corner must be for a click to snap to it
DIM_COLOURS = {"X": (1.0, 0.38, 0.38), "Y": (0.45, 0.9, 0.45), "Z": (0.45, 0.62, 1.0)}


def dim_labels(lo, hi, k: float, unit: str) -> list:
    """The size of the box lo..hi as three dimension lines from its lowest corner: [(axis, text, p0, p1, colour)]."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    out = []
    for i, ax in enumerate("XYZ"):
        span = float(hi[i] - lo[i])
        if span <= 0.0:
            continue
        p1 = lo.copy()
        p1[i] = hi[i]
        out.append((ax, f"{ax} {fmt_num(span * k)} {unit}", lo.copy(), p1, DIM_COLOURS[ax]))
    return out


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
            idx = world_parts_indexed(self.actors)
            self._measure_result = measure_model([(p, t) for _i, p, t in idx]) or None
            if self._measure_result:
                self._measure_result["part_idx"] = [i for i, _p, _t in idx]       # which part each volume belongs to
            self._measure_exact_cad()
        finally:
            QApplication.restoreOverrideCursor()
        self.measure_changed.emit()

    def _measure_exact_cad(self):
        """For CAD parts, replace the area and volume measured on the generated mesh with the exact ones from the solid itself, when
        every shown part has them (the reader stores them with the mesh)."""
        r = self._measure_result
        if not r:
            return
        shown = [a for a in self.actors if a.GetVisibility()]
        facts = combine_facts(getattr(a, "_cad_facts", None) for a in shown) if shown and all(getattr(a, "_cad", False) for a in shown) else None
        if facts is None:
            return
        r["area"], r["exact"] = facts["area"], True
        r["cad_faces"], r["cad_sewn"], r["cad_solids"] = facts["faces"], facts["sewn"], facts["solids"]
        if facts["volume"] is not None:
            r["volume"], r["open_parts"], r["closed_parts"] = facts["volume"], 0, max(facts["solids"], 1)

    def set_density(self, density: float):
        """g/cm3 for the mass; 0 = not set. Kept between runs."""
        try:
            d = max(0.0, float(density or 0.0))
        except (TypeError, ValueError):
            d = 0.0
        self.density = d
        self.settings.setValue("measure_density", d)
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
        self._dims_rebuild()
        self.measure_changed.emit()

    def _annot_visible(self, on: bool):
        for pr in list(self._meas_props) + list(getattr(self, "_dim_props", [])):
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

    def _world_to_view(self, q):
        """A world point as view pixels (x from the left, y from the top), the units of the mouse positions."""
        dpr = self.vtk_widget.devicePixelRatioF()
        _w, h = self._view_px()
        self.renderer.SetWorldPoint(float(q[0]), float(q[1]), float(q[2]), 1.0)
        self.renderer.WorldToDisplay()
        dx, dy, _dz = self.renderer.GetDisplayPoint()
        return (dx / dpr, (h - dy) / dpr)

    def _snap_corner(self, pk, x: float, y: float):
        """The corner of the picked triangle nearest the cursor, when it is within SNAP_PX pixels, else None."""
        try:
            actor = pk.GetActor()
            pd = _mapper_data(actor.GetMapper())
            ids = vtkIdList()
            pd.GetCellPoints(pk.GetCellId(), ids)
            actor.ComputeMatrix()
            mat = actor.GetMatrix()
            pts = pd.GetPoints()
            world = []
            for j in range(ids.GetNumberOfIds()):
                p = pts.GetPoint(ids.GetId(j))
                w = mat.MultiplyPoint((p[0], p[1], p[2], 1.0))
                world.append(np.array(w[:3], float))
            j = nearest_marker([self._world_to_view(q) for q in world], x, y, SNAP_PX)
            return world[j] if j >= 0 else None
        except Exception:
            return None

    def _surface_point(self, x: float, y: float):
        """World point on the visible model under the view position (x, y), or None. With snapping on, a corner of
        the triangle under the cursor wins when it is close enough on screen."""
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
            if self.measure_snap:
                corner = self._snap_corner(pk, x, y)
                if corner is not None:
                    return corner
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
        """The placed points as view pixels for hit-testing."""
        return [self._world_to_view(q) for q in self._meas_pts]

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

    def set_measure_snap(self, on: bool):
        self.measure_snap = bool(on)
        self.settings.setValue("measure_snap", "true" if on else "false")

    # the size of the model drawn on it: X, Y and Z dimension lines from the lowest corner of its box
    def _dims_clear(self):
        ann = getattr(self, "_ann_ren", None) or self.renderer
        for pr in getattr(self, "_dim_props", []):
            ann.RemoveViewProp(pr)
        self._dim_props = []

    def _dims_rebuild(self, render: bool = True):
        if not self.show_dims and not getattr(self, "_dim_props", None):
            return
        self._dims_clear()
        if self.show_dims and self.actors:
            ann = self._annotation_renderer()
            lo, hi = self._model_bounds()
            k = unit_scale(self.unit_src, self.unit_disp)
            for _ax, text, p0, p1, col in dim_labels(lo, hi, k, self.unit_disp):
                ls = vtkLineSource()
                ls.SetPoint1(*p0)
                ls.SetPoint2(*p1)
                m = vtkPolyDataMapper()
                m.SetInputConnection(ls.GetOutputPort())
                a = vtkActor()
                a.SetMapper(m)
                a.GetProperty().SetColor(*col)
                a.GetProperty().SetLineWidth(2.5)
                a.GetProperty().LightingOff()
                a.PickableOff()
                ann.AddActor(a)
                self._dim_props.append(a)
                if vtkBillboardTextActor3D is not None:
                    try:
                        t = vtkBillboardTextActor3D()
                        t.SetInput(text)
                        t.SetPosition(*((p0 + p1) / 2.0))
                        tp = t.GetTextProperty()
                        tp.SetFontSize(18)
                        tp.SetBold(True)
                        tp.SetColor(*col)
                        tp.SetBackgroundColor(0.0, 0.0, 0.0)
                        tp.SetBackgroundOpacity(0.55)
                        t.PickableOff()
                        ann.AddActor(t)
                        self._dim_props.append(t)
                    except Exception:
                        pass
        if render and self.actors:
            self.rw.Render()

    def set_show_dims(self, on: bool):
        self.show_dims = bool(on)
        self.settings.setValue("show_dims", "true" if on else "false")
        self._dims_rebuild()
        self.measure_changed.emit()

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
        self._meas_marks = []
        self._meas_pts = []
        if render and self.actors:
            self.rw.Render()
            self.measure_changed.emit()

    def measure_undo_point(self):
        """Ctrl+Z while measuring: take the last point away."""
        if self._meas_pts:
            self._meas_pts.pop()
            self._measure_rebuild()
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
            r.AddObserver("StartEvent", lambda *_: (self._measure_resize(), self._pins_update(), self._pt_anno_update()))   # markers keep one size on screen
            self.rw.SetNumberOfLayers(max(2, self.rw.GetNumberOfLayers()))
            self.rw.AddRenderer(r)
            self._ann_ren = r
        return r

    def _measure_resize(self):
        """Give every marker the same size in pixels, however far the camera is or whatever the model's size."""
        marks = getattr(self, "_meas_marks", None)
        ann = getattr(self, "_ann_ren", None)
        if not marks or ann is None:
            return
        cam = ann.GetActiveCamera()
        h = ann.GetSize()[1]
        par = cam.GetParallelScale() if cam.GetParallelProjection() else None
        pos = np.asarray(cam.GetPosition(), dtype=float)
        for a, q in marks:
            r = marker_world_size(MARKER_PX, float(np.linalg.norm(np.asarray(q, dtype=float) - pos)),
                                  cam.GetViewAngle(), h, par)
            a.SetScale(r, r, r)

    def _measure_rebuild(self):
        ann = self._annotation_renderer()
        for pr in self._meas_props:
            ann.RemoveViewProp(pr)
        self._meas_props = []
        self._meas_marks = []
        pts = self._meas_pts
        if not pts or not self.actors:
            if self.actors:
                self.rw.Render()
            return
        cols = [(1.0, 0.55, 0.1), (0.1, 0.85, 0.95), (0.95, 0.3, 0.8)]
        for i, q in enumerate(pts):
            sp = vtkSphereSource()
            sp.SetRadius(1.0)                          # a unit sphere, scaled to a fixed size in pixels by _measure_resize
            sp.SetThetaResolution(18)
            sp.SetPhiResolution(18)
            m = vtkPolyDataMapper()
            m.SetInputConnection(sp.GetOutputPort())
            a = vtkActor()
            a.SetMapper(m)
            a.SetPosition(*q)
            a.GetProperty().SetColor(*cols[i])
            a.GetProperty().LightingOff()
            a.PickableOff()
            ann.AddActor(a)
            self._meas_props.append(a)
            self._meas_marks.append((a, q))
        self._measure_resize()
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
        for la in getattr(self, "_sharp_actors", []):               # the sharp-edge outline was cut with the surface
            try:
                la.GetMapper().RemoveAllClippingPlanes()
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
        for la in getattr(self, "_sharp_actors", []):
            la.GetMapper().AddClippingPlane(self._sec_plane)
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
