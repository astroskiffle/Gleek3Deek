"""Pins: numbered markers on the model for the Notes tab.

A pin belongs to a point on a part. It is stored in the part's own coordinates, so it stays on the part when parts are
exploded or moved, plus the world point and the camera it was made from (so a note can take you back to that view).
Pins are drawn on the annotation layer (see viewer_measure) at a fixed size in pixels, however far you zoom."""
from __future__ import annotations

import math
import numpy as np
from PySide6.QtCore import QEvent, Qt
from vtkmodules.vtkFiltersSources import vtkSphereSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkPolyDataMapper
from viewer_helpers import vtkBillboardTextActor3D
from viewer_measure import marker_world_size, nearest_marker
from settings_util import setting_bool

PIN_DOT_PX = 4.0                     # the dot on the surface, in pixels (radius)
PIN_LABEL_UP = 16                    # the numbered label sits this many pixels above the dot
PIN_HIT_PX = 14.0
COL_OPEN = (0.91, 0.56, 0.23)
COL_DONE = (0.35, 0.65, 0.42)
COL_SELECTED = (0.25, 0.55, 0.95)


def part_name(actor, index: int) -> str:
    return getattr(actor, "_name", "") or f"Part {index + 1}"


def find_part(actors, name: str, index) -> int:
    """The index of the part a pin belongs to: the stored index if it still has that name, else the part with that
    name, else -1 (the model was re-exported and the part is gone)."""
    names = [part_name(a, i) for i, a in enumerate(actors)]
    if isinstance(index, int) and 0 <= index < len(names) and names[index] == name:
        return index
    return names.index(name) if name in names else -1


def to_local(matrix16, world) -> list:
    m = np.array(matrix16, float).reshape(4, 4)
    p = np.linalg.solve(m, np.append(np.asarray(world, float), 1.0))
    return [float(x) for x in p[:3]]


def to_world(matrix16, local) -> np.ndarray:
    m = np.array(matrix16, float).reshape(4, 4)
    return (m @ np.append(np.asarray(local, float), 1.0))[:3]


class PinsMixin:
    """Methods of Viewer: pins for notes."""

    def _pins_init(self):
        self._pin_items: list = []            # dicts: id, number, pin, resolved, dot, label
        self._pin_selected = ""
        self.pin_mode = False
        self._pin_press = None
        self.pins_visible = setting_bool(self.settings, "pins_visible", True)

    def set_pins_visible(self, on: bool):
        """Show or hide every pin in the view (the notes and their numbers are kept)."""
        on = bool(on)
        changed = on != self.pins_visible
        self.pins_visible = on
        self.settings.setValue("pins_visible", "true" if on else "false")
        act = getattr(self, "act_pins", None)
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
        self._pins_update()
        if self.actors:
            self.rw.Render()
        if changed:
            self.pins_visibility_changed.emit(on)

    # ----- the camera of a pin
    def camera_state(self) -> dict:
        cam = self.renderer.GetActiveCamera()
        return {"pos": list(cam.GetPosition()), "fp": list(cam.GetFocalPoint()), "up": list(cam.GetViewUp()),
                "angle": cam.GetViewAngle(), "par": bool(cam.GetParallelProjection()), "scale": cam.GetParallelScale()}

    def go_camera_state(self, b: dict):
        if not self.actors or not b:
            return
        cam = self.renderer.GetActiveCamera()
        cam.SetPosition(*b["pos"])
        cam.SetFocalPoint(*b["fp"])
        cam.SetViewUp(*b["up"])
        cam.SetViewAngle(b.get("angle", cam.GetViewAngle()))
        cam.SetParallelProjection(bool(b.get("par")))
        cam.SetParallelScale(b.get("scale", cam.GetParallelScale()))
        self.renderer.ResetCameraClippingRange()
        self.rw.Render()

    # ----- snapshots for the report
    def snapshot_jpeg(self, max_w: int = 900, quality: int = 85):
        """The view as JPEG bytes at most `max_w` pixels wide (a transparent capture is put on white), or None."""
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QColor, QImage, QPainter
        img = self.grab_image()
        if img is None or img.isNull():
            return None
        if img.width() > max_w:
            img = img.scaledToWidth(max_w, Qt.SmoothTransformation)
        flat = QImage(img.size(), QImage.Format_RGB32)
        flat.fill(QColor("white"))
        p = QPainter(flat)
        p.drawImage(0, 0, img)
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.WriteOnly)
        flat.save(buf, "JPG", quality)
        buf.close()
        return bytes(ba)

    def note_snapshots(self, notes) -> tuple:
        """(per-note pictures, overview): for every note with a pin, the view it was placed from with that pin highlighted,
        plus the current view. The camera, the selected pin and the pins' visibility are put back afterwards."""
        saved, sel, was_visible = self.camera_state(), self._pin_selected, self.pins_visible
        shots = {}
        try:
            self.set_pins_visible(True)
            self.select_pin("")
            overview = self.snapshot_jpeg()
            for n in notes:
                cam = (n.get("pin") or {}).get("camera")
                if not cam:
                    continue
                self.go_camera_state(cam)
                self.select_pin(n["id"])
                shots[n["id"]] = self.snapshot_jpeg()
        finally:
            self.go_camera_state(saved)
            self.select_pin(sel)
            self.set_pins_visible(was_visible)
        return shots, overview

    # ----- placing a pin
    def set_pin_mode(self, on: bool):
        on = bool(on) and bool(self.actors) and not self.measure_on
        self.pin_mode = on
        try:
            self.vtk_widget.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        except Exception:
            pass
        if on:
            self.set_pins_visible(True)                    # a pin that is placed must be seen
            self.message.emit("Click the model to place the pin  (Esc cancels)")
        self.pin_mode_changed.emit(on)

    def _pin_pick(self, x: float, y: float):
        """A pin at the view position (x, y): part, point in the part's coordinates, world point and the camera, or None."""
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
            if not pk.Pick(x * dpr, h - y * dpr, 0, self.renderer) or pk.GetCellId() < 0:
                return None
            actor = pk.GetActor()
            idx = self.actors.index(actor)
            actor.ComputeMatrix()
            m = actor.GetMatrix()
            m16 = [m.GetElement(i, j) for i in range(4) for j in range(4)]
            world = list(pk.GetPickPosition())
            return {"part": part_name(actor, idx), "index": idx, "local": to_local(m16, world), "world": world,
                    "normal": list(pk.GetPickNormal()), "camera": self.camera_state()}
        except Exception:
            return None

    def _pin_mouse(self, ev, t):
        """A click without a drag: place a pin (in pin mode) or choose the pin under the cursor."""
        if not self._pin_items and not self.pin_mode:
            return
        if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
            self._pin_press = (ev.position().x(), ev.position().y())
        elif t == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton and self._pin_press is not None:
            x0, y0 = self._pin_press
            self._pin_press = None
            x, y = ev.position().x(), ev.position().y()
            if math.hypot(x - x0, y - y0) >= 5.0:
                return
            if self.pin_mode:
                pin = self._pin_pick(x, y)
                if pin is None:
                    self.message.emit("No surface there: click on the model")
                    return
                self.set_pin_mode(False)
                self.pin_placed.emit(pin)
            else:
                nid = self._pin_hit(x, y)
                if nid:
                    self.pin_clicked.emit(nid)

    # ----- drawing the pins
    def _pin_world(self, pin: dict):
        """Where a pin is now (parts may have been exploded or moved), or None if its part is gone."""
        i = find_part(self.actors, pin.get("part", ""), pin.get("index"))
        if i < 0:
            return None, False
        a = self.actors[i]
        a.ComputeMatrix()
        m = a.GetMatrix()
        m16 = [m.GetElement(r, c) for r in range(4) for c in range(4)]
        return to_world(m16, pin["local"]), bool(a.GetVisibility())

    def set_pins(self, items):
        """Show these pins: [(note id, number, pin dict, resolved)]. An empty list clears them."""
        ann = getattr(self, "_ann_ren", None) or (self._annotation_renderer() if items else None)
        for it in self._pin_items:
            for pr in (it["dot"], it["label"]):
                if pr is not None and ann is not None:
                    ann.RemoveViewProp(pr)
        self._pin_items = []
        if items and ann is not None and self.actors:
            for nid, number, pin, resolved in items:
                if not pin.get("local"):
                    continue
                sp = vtkSphereSource()
                sp.SetRadius(1.0)
                sp.SetThetaResolution(14)
                sp.SetPhiResolution(14)
                m = vtkPolyDataMapper()
                m.SetInputConnection(sp.GetOutputPort())
                dot = vtkActor()
                dot.SetMapper(m)
                dot.GetProperty().LightingOff()
                dot.PickableOff()
                ann.AddActor(dot)
                label = None
                if vtkBillboardTextActor3D is not None:
                    try:
                        label = vtkBillboardTextActor3D()
                        label.SetInput(f" {number} ")
                        label.SetDisplayOffset(0, PIN_LABEL_UP)
                        tp = label.GetTextProperty()
                        tp.SetFontSize(15)
                        tp.SetBold(True)
                        tp.SetColor(1.0, 1.0, 1.0)
                        tp.SetBackgroundOpacity(1.0)
                        label.PickableOff()
                        ann.AddActor(label)
                    except Exception:
                        label = None
                self._pin_items.append({"id": nid, "number": number, "pin": pin, "resolved": bool(resolved),
                                        "dot": dot, "label": label, "pos": None})
        self._pins_update()
        if self.actors:
            self.rw.Render()

    def select_pin(self, nid: str):
        self._pin_selected = nid or ""
        self._pins_update()
        if self.actors:
            self.rw.Render()

    def _pins_update(self):
        """Called before every frame: follow the parts, keep one size on screen, hide pins of hidden parts."""
        items = getattr(self, "_pin_items", None)
        ann = getattr(self, "_ann_ren", None)
        if not items or ann is None:
            return
        cam = ann.GetActiveCamera()
        h = ann.GetSize()[1]
        par = cam.GetParallelScale() if cam.GetParallelProjection() else None
        cpos = np.asarray(cam.GetPosition(), float)
        for it in items:
            pos, shown = self._pin_world(it["pin"])
            if pos is None:
                pos, shown = np.asarray(it["pin"].get("world", (0, 0, 0)), float), False     # part gone: detached
            shown = shown and self.pins_visible
            it["pos"] = pos if shown else None
            col = COL_SELECTED if it["id"] == self._pin_selected else (COL_DONE if it["resolved"] else COL_OPEN)
            r = marker_world_size(PIN_DOT_PX, float(np.linalg.norm(pos - cpos)), cam.GetViewAngle(), h, par)
            d = it["dot"]
            d.SetPosition(*pos)
            d.SetScale(r, r, r)
            d.GetProperty().SetColor(*col)
            d.SetVisibility(bool(shown))
            lab = it["label"]
            if lab is not None:
                lab.SetPosition(*pos)
                lab.GetTextProperty().SetBackgroundColor(*col)
                lab.SetVisibility(bool(shown))

    def _pin_hit(self, x: float, y: float) -> str:
        """The id of the note whose pin (dot or label) is under the view position (x, y), else ''."""
        pts, ids = [], []
        for it in self._pin_items:
            if it["pos"] is None:
                continue
            vx, vy = self._world_to_view(it["pos"])
            pts += [(vx, vy), (vx, vy - PIN_LABEL_UP)]
            ids += [it["id"], it["id"]]
        i = nearest_marker(pts, x, y, PIN_HIT_PX) if pts else -1
        return ids[i] if i >= 0 else ""

    def _pins_clear(self):
        self.set_pins([])
        self._pin_selected = ""
