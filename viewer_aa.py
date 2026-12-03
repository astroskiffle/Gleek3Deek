"""Anti-aliasing: smoother edges.

Three things work together: MSAA (the graphics card smooths the outlines of polygons while it draws; the level is chosen
when the window is created, so a change applies at the next start), FXAA (a smoothing pass over the finished picture
that also catches texture cut-outs, highlights and thin lines; it switches on and off at once) and line smoothing (for
wireframes and edge overlays). edge_test() measures whether the graphics card really delivers MSAA."""

from __future__ import annotations

import numpy as np
from vtkmodules.vtkCommonCore import vtkPoints
from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers the OpenGL window)
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkWindowToImageFilter

MSAA_LEVELS = (0, 2, 4, 8)


def valid_msaa(n) -> int:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return 4
    return n if n in MSAA_LEVELS else 4


def edge_test(samples: int, size: int = 96) -> dict:
    """Draw a white triangle on black, off screen, with `samples` MSAA and FXAA off, and count the grey steps along its
    slanted edges. Without anti-aliasing an edge pixel is black or white; with it there are in-between greys."""
    rw = vtkRenderWindow()
    rw.SetOffScreenRendering(1)
    rw.SetMultiSamples(int(samples))
    rw.SetSize(size, size)
    ren = vtkRenderer()
    ren.SetBackground(0, 0, 0)
    ren.SetUseFXAA(False)
    pts = vtkPoints()
    for p in ((-0.9, -0.8, 0), (0.9, -0.3, 0), (-0.2, 0.9, 0)):
        pts.InsertNextPoint(*p)
    cells = vtkCellArray()
    cells.InsertNextCell(3)
    for i in range(3):
        cells.InsertCellPoint(i)
    poly = vtkPolyData()
    poly.SetPoints(pts)
    poly.SetPolys(cells)
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(poly)
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetLighting(False)
    actor.GetProperty().SetColor(1, 1, 1)
    ren.AddActor(actor)
    cam = ren.GetActiveCamera()
    cam.ParallelProjectionOn()
    cam.SetPosition(0, 0, 5)
    cam.SetFocalPoint(0, 0, 0)
    cam.SetParallelScale(1.0)
    rw.AddRenderer(ren)
    try:
        rw.Render()
        w2i = vtkWindowToImageFilter()
        w2i.SetInput(rw)
        w2i.SetInputBufferTypeToRGB()
        w2i.ReadFrontBufferOff()
        w2i.Update()
        from vtkmodules.util import numpy_support
        img = w2i.GetOutput()
        w, h, _ = img.GetDimensions()
        arr = numpy_support.vtk_to_numpy(img.GetPointData().GetScalars()).reshape(h, w, 3)
    finally:
        rw.Finalize()
    grey = arr[..., 0].astype(int)
    mid = (grey > 8) & (grey < 247)
    return {"samples": int(samples), "edge_pixels": int(mid.sum()), "levels": int(len(np.unique(grey[mid]))),
            "white": int((grey >= 247).sum())}


def verdict(samples: int, levels: int, edge_pixels: int) -> str:
    """The sentence shown to the user for an edge_test result."""
    if samples <= 0:
        return "MSAA is off, so edges rely on FXAA alone."
    if levels >= 2 and edge_pixels >= 10:
        return (f"{samples}× MSAA works on this graphics card: the test edge shows {levels} smoothing steps.")
    return (f"{samples}× MSAA did not smooth the test edge: this graphics driver ignored the request. "
            "FXAA still works; try a lower or higher MSAA level, or update the graphics driver.")


class AAMixin:
    """Methods of Viewer: Anti-aliasing"""

    def _aa_init(self):
        self.renderer.SetUseFXAA(bool(self.fxaa_on))
        self.rw.SetLineSmoothing(bool(self.line_smooth_on))

    def _aa_drag(self, start: bool):
        """FXAA is a full-screen pass: leave it out while the camera is being dragged and put it back when the view rests."""
        if not self.fxaa_on:
            return
        self.renderer.SetUseFXAA(not start)
        if not start:
            self.rw.Render()

    def set_fxaa(self, on: bool):
        self.fxaa_on = bool(on)
        self.settings.setValue("fxaa_on", self.fxaa_on)
        self.renderer.SetUseFXAA(self.fxaa_on)
        self.rw.Render()

    def set_line_smooth(self, on: bool):
        self.line_smooth_on = bool(on)
        self.settings.setValue("line_smooth_on", self.line_smooth_on)
        self.rw.SetLineSmoothing(self.line_smooth_on)
        self.rw.Render()

    def set_msaa(self, n: int):
        n = valid_msaa(n)
        self.settings.setValue("msaa", n)
        changed = n != self.msaa_running
        self.msaa = n
        if hasattr(self, "m_msaa_note"):
            self.m_msaa_note.setText("Restart Gleek3Deek to use this level" if changed else "In use")
        return changed

    def check_antialiasing(self):
        """Ask the graphics card for MSAA off screen and say whether it was delivered."""
        from PySide6.QtWidgets import QMessageBox
        try:
            r = edge_test(self.msaa)
            text = verdict(r["samples"], r["levels"], r["edge_pixels"])
        except Exception as e:
            text = f"The test could not run: {e}"
        running = f"The viewport was started with {self.msaa_running}× MSAA." if self.msaa_running else "The viewport was started with MSAA off."
        post = "FXAA is on." if self.fxaa_on else "FXAA is off."
        QMessageBox.information(self.window(), "Anti-aliasing check", f"{text}\n\n{running} {post}")
