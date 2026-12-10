"""A frame guide over the 3D view: the rectangle an animation (or any picture of a set shape) will be cut to.

It is four thin solid strips and a label rather than a see-through sheet, so it needs nothing special from the 3D window under it
and the mouse passes straight through to the view."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

import turntable as T

LINE = 3
COLOUR = "#ffb000"


DIM_OPACITY = 0.5


class GuideDim:
    """Darkens the part of the 3D view an export will leave out. It is drawn by VTK inside the 3D window (a see-through Qt sheet cannot be
    laid over that window), so it is never part of a screenshot or an export: Viewer.grab_image hides it while it captures."""

    def __init__(self, renderer):
        from vtkmodules.vtkCommonCore import vtkPoints
        from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
        from vtkmodules.vtkRenderingCore import vtkActor2D, vtkCoordinate, vtkPolyDataMapper2D
        self.renderer = renderer
        self.pts = vtkPoints()
        for _ in range(8):
            self.pts.InsertNextPoint(0.0, 0.0, 0.0)
        cells = vtkCellArray()
        for quad in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):       # four bands between the outer and the inner rectangle
            cells.InsertNextCell(4)
            for i in quad:
                cells.InsertCellPoint(i)
        self.poly = vtkPolyData()
        self.poly.SetPoints(self.pts)
        self.poly.SetPolys(cells)
        coord = vtkCoordinate()
        coord.SetCoordinateSystemToNormalizedViewport()
        mapper = vtkPolyDataMapper2D()
        mapper.SetInputData(self.poly)
        mapper.SetTransformCoordinate(coord)
        self.actor = vtkActor2D()
        self.actor.SetMapper(mapper)
        self.actor.GetProperty().SetColor(0.0, 0.0, 0.0)
        self.actor.GetProperty().SetOpacity(DIM_OPACITY)
        self.actor.PickableOff()
        self.actor.SetVisibility(0)
        renderer.AddViewProp(self.actor)             # not AddActor2D: VTK 9.7 removed it (the packaged program bundles 9.7, the source install may have 9.6)
        self._wanted = False                         # whether the dimming is switched on (it may be hidden for a capture)

    def place(self, ratio, w: int, h: int) -> bool:
        """Dim outside the frame for `ratio` in a w x h view (off for no ratio). True when what is drawn changed."""
        frame = T.dim_frame_norm(w, h, ratio) if (w >= 20 and h >= 20) else None
        before = bool(self.actor.GetVisibility())
        if frame is None or frame == (0.0, 0.0, 1.0, 1.0):
            self._wanted = False
            self.actor.SetVisibility(0)
            return before
        x0, y0, x1, y1 = frame
        for i, (px, py) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1), (x0, y0), (x1, y0), (x1, y1), (x0, y1))):
            self.pts.SetPoint(i, px, py, 0.0)
        self.pts.Modified()
        self.poly.Modified()
        self._wanted = True
        self.actor.SetVisibility(1)
        return True

    def visible(self) -> bool:
        return bool(self.actor.GetVisibility())

    def hold(self, hidden: bool):
        """Hide it for a capture (True) and show it again afterwards (False); only shows what was wanted."""
        self.actor.SetVisibility(0 if hidden else (1 if self._wanted else 0))

    def remove(self):
        try:
            self.renderer.RemoveViewProp(self.actor)
        except Exception:
            pass


class FrameGuide:
    def __init__(self, stage: QWidget):
        self.strips = []
        for _ in range(4):
            w = QWidget(stage)
            w.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            w.setStyleSheet(f"background:{COLOUR};")
            w.hide()
            self.strips.append(w)
        self.label = QLabel(stage)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.label.setStyleSheet(f"background:{COLOUR};color:#101010;padding:1px 6px;font-weight:bold;")
        self.label.hide()

    def place(self, ratio, x: int, y: int, w: int, h: int, text: str = ""):
        """Show the guide for `ratio` inside the view whose top-left is (x, y) and size w x h; hide it for no ratio."""
        if not ratio or w < 20 or h < 20:
            self.hide()
            return
        cx, cy, cw, ch = T.crop_rect(w, h, ratio)
        L = min(LINE, max(1, min(cw, ch) // 4))
        x0, y0 = x + cx, y + cy
        rects = ((x0, y0, cw, L), (x0, y0 + ch - L, cw, L), (x0, y0, L, ch), (x0 + cw - L, y0, L, ch))
        for s, (a, b, c, d) in zip(self.strips, rects):
            s.setGeometry(a, b, c, d)
            s.show()
            s.raise_()
        self.label.setText(text or "")
        if text:
            self.label.adjustSize()
            self.label.move(x0 + L + 4, y0 + L + 4)
            self.label.show()
            self.label.raise_()
        else:
            self.label.hide()

    def hide(self):
        for s in self.strips:
            s.hide()
        self.label.hide()
