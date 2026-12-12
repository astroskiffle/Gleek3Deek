"""The reference sheet for AI 3D tools and the control maps (depth, normal, Canny, lines, part IDs)."""

from __future__ import annotations

import copy
import json
import math
import numpy as np
import os
from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog
from analysis import (background_mask, canny_from_passes, CANNY_SENSITIVITY, combine_lines, control_scale,
    cutout_code, depth_range, depth_shader, LINE_DETAIL, NORMAL_PASS_SHADER, part_id_shader, part_palette,
    SHEET_BACKGROUNDS, SHEET_ENV, sheet_framing, sheet_views, snap_to_palette)
from environment import clean_env
from formats import _log_size, _mapper_data, _shader_error_since
from pathlib import Path
from vtkmodules.vtkCommonDataModel import vtkPolyData
from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper
from viewer_helpers import _fit_long_side, _tex_has_alpha, SEE_THROUGH_BELOW
from viewer_widgets import ControlMapsDialog, ReferenceSheetDialog


def feature_edges_pipeline(ds, angle: float):
    """The (not yet run) filter chain that finds the creases (past `angle` degrees) and open borders of a mesh. Built on the
    calling thread; `.Update()` may then run on a worker thread, and `feature_edges_result` collects the outcome back on the
    main one (creating VTK objects from two Python threads at once is not safe, running a pipeline is)."""
    from vtkmodules.vtkFiltersCore import vtkCleanPolyData, vtkFeatureEdges, vtkTriangleFilter
    tri = vtkTriangleFilter()
    tri.SetInputData(ds)
    tri.PassLinesOff()
    tri.PassVertsOff()
    weld = vtkCleanPolyData()
    weld.SetInputConnection(tri.GetOutputPort())
    weld.ConvertPolysToLinesOff()
    weld.ConvertLinesToPointsOff()
    weld.SetTolerance(1e-6)
    fe = vtkFeatureEdges()
    fe.SetInputConnection(weld.GetOutputPort())
    fe.BoundaryEdgesOn()
    fe.FeatureEdgesOn()
    fe.NonManifoldEdgesOff()
    fe.ManifoldEdgesOff()
    fe.SetFeatureAngle(float(angle))
    fe.ColoringOff()
    fe._chain = (tri, weld)                              # keep the whole chain alive with its last filter
    return fe


def feature_edges_result(fe):
    edges = vtkPolyData()
    edges.ShallowCopy(fe.GetOutput())
    return edges if edges.GetNumberOfCells() else None


def feature_edges_of(ds, angle: float):
    """The creases and open borders of a mesh as a line mesh, or None when there are none."""
    fe = feature_edges_pipeline(ds, angle)
    fe.Update()
    return feature_edges_result(fe)


class MapsMixin:
    """Methods of Viewer: The reference sheet for AI 3D tools and the control maps (depth, normal, Canny, lines, part IDs)"""

    # ----- reference sheet for AI 3D tools ----------------------------------------------
    def open_reference_sheet_dialog(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        if not [a for a in self.actors if a.GetVisibility()]:
            self.message.emit("All parts are hidden, so there is nothing to capture")
            return
        dlg = ReferenceSheetDialog(self.window(), self.settings)
        if dlg.exec() != QDialog.Accepted:
            return
        opt = dlg.values()
        for k, v in (("sheet_layout", opt["layout"]), ("sheet_bg", opt["bg"]), ("sheet_cell", opt["cell"]),
                     ("sheet_labels", "true" if opt["labels"] else "false"),
                     ("sheet_single", "true" if opt["single"] else "false")):
            self.settings.setValue(k, v)
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        stem = Path(self.path).stem if self.path else "model"
        fn, _ = QFileDialog.getSaveFileName(self, "Save reference sheet",
                                            os.path.join(pics, f"{stem}_reference_sheet.png"), "PNG image (*.png)")
        if not fn:
            return
        if not fn.lower().endswith(".png"):
            fn += ".png"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            sheet, cells = self.render_reference_sheet(opt)
        except Exception as e:
            sheet, cells = None, []
            self.message.emit(f"Could not render the reference sheet: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        if sheet is None:
            return
        ok = sheet.save(fn, "PNG")
        if ok and opt["single"]:
            base = fn[:-4]
            for label, img in cells:
                img.save(f"{base}_{label}.png", "PNG")
        self.message.emit(f"Saved reference sheet: {fn}" if ok else "Could not save the reference sheet")

    def render_reference_sheet(self, opt: dict):
        """Capture every view with temporary overrides, always restoring the viewer afterwards.
        Returns (sheet QImage, [(file label, cell QImage)])."""
        u, f, r = self._axes_vectors()
        views = sheet_views(opt["layout"], u, f, r)
        lo, hi = self._model_bounds()
        centre, half = sheet_framing(lo, hi, [v[2] for v in views], u)
        cell = int(opt["cell"])
        bg = next(c for k, _l, c in SHEET_BACKGROUNDS if k == opt["bg"])

        cam = self.renderer.GetActiveCamera()
        saved = {"cam": (cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp(), cam.GetViewAngle(),
                         cam.GetParallelProjection(), cam.GetParallelScale()),
                 "env": copy.deepcopy(self.env), "mode": self.mode, "split": self.split_on,
                 "edges": self.edges_on, "grid": self.grid_on,
                 "axes": self._axes_widget is not None and self.axes_on,
                 "orbit": self._orbit_timer.isActive()}
        self._orbit_timer.stop()
        if saved["axes"]:
            self._axes_widget.SetEnabled(0)
        self._annot_visible(False)                         # measurement marks and section outline stay out of the sheet
        cells = []
        try:
            # --- temporary scene: flat light, no sky/grid/edges/shadow, solid background, orthographic
            self.split_on = False
            self.edges_on = False
            self.grid_on = False
            self.env = clean_env({**saved["env"], **SHEET_ENV})
            self._env_refresh()
            self.set_mode("surface", force=True)           # shaded look, with the flat environment lighting
            self._sync_ground()
            self.renderer.SetBackground(*bg)
            self.renderer.SetBackground2(*bg)
            self.renderer.SetGradientBackground(False)

            cam.SetParallelProjection(True)
            wpx, hpx = self._view_px()
            side = max(1, min(wpx, hpx))
            aspect = wpx / float(hpx)
            cam.SetParallelScale(half if aspect >= 1.0 else half / aspect)   # the square cell is exactly `half` wide
            scale = max(1, min(4, int(math.ceil(cell / float(side)))))
            dist = half * 6.0 + float(np.linalg.norm(np.asarray(hi) - np.asarray(lo)))
            for label, _caption, d in views:
                cam.SetFocalPoint(*centre)
                cam.SetPosition(*(centre + np.asarray(d, float) * dist))
                cam.SetViewUp(*u)
                self.renderer.ResetCameraClippingRange()
                arr, _s = self._grab_pass(bg, scale)
                if arr is None:
                    raise RuntimeError("the viewport could not be captured")
                h, w, _ = arr.shape
                sq = min(h, w)
                y0, x0 = (h - sq) // 2, (w - sq) // 2
                crop = np.ascontiguousarray(arr[y0:y0 + sq, x0:x0 + sq])
                img = QImage(crop.data, sq, sq, 3 * sq, QImage.Format_RGB888).copy()
                if sq != cell:
                    img = img.scaled(cell, cell, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                cells.append((label, img))
        finally:
            # --- put everything back
            cam.SetPosition(*saved["cam"][0])
            cam.SetFocalPoint(*saved["cam"][1])
            cam.SetViewUp(*saved["cam"][2])
            cam.SetViewAngle(saved["cam"][3])
            cam.SetParallelProjection(bool(saved["cam"][4]))
            cam.SetParallelScale(saved["cam"][5])
            self.env = saved["env"]
            self.split_on = saved["split"]
            self.edges_on = saved["edges"]
            self.grid_on = saved["grid"]
            self._env_refresh()
            self.set_mode(saved["mode"], force=True)
            self._sync_ground()
            if self._bg_from_env:
                self._sync_background()
            else:
                self.set_background(self.bg_idx, announce=False)
            if saved["axes"]:
                self._axes_widget.SetEnabled(1)
            self._annot_visible(True)
            self.renderer.ResetCameraClippingRange()
            if saved["orbit"]:
                self._orbit_timer.start(20)
            self.rw.Render()

        sheet = QImage(cell * len(cells), cell, QImage.Format_RGB888)
        sheet.fill(QColor.fromRgbF(*bg))
        p = QPainter(sheet)
        for i, (label, img) in enumerate(cells):
            p.drawImage(i * cell, 0, img)
        if opt.get("labels"):
            p.setPen(QColor(60, 60, 60) if sum(bg) > 2.0 else QColor(235, 235, 235))
            fnt = QFont()
            fnt.setPixelSize(max(12, cell // 40))
            p.setFont(fnt)
            for i, (label, _caption, _d) in enumerate(views):
                p.drawText(i * cell + cell // 40, cell - cell // 40, _caption)
        p.end()
        return sheet, cells

    # ----- control maps (depth / normal / Canny) ----------------------------
    def open_control_maps_dialog(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        if not [a for a in self.actors if a.GetVisibility()]:
            self.message.emit("All parts are hidden, so there is nothing to capture")
            return
        dlg = ControlMapsDialog(self.window(), self.settings)
        if dlg.exec() != QDialog.Accepted:
            return
        opt = dlg.values()
        if not opt["maps"]:
            self.message.emit("No control map was ticked")
            return
        self.settings.setValue("ctl_maps", ",".join(opt["maps"]))
        self.settings.setValue("ctl_canny", opt["canny"])
        self.settings.setValue("ctl_size", opt["size"])
        self.settings.setValue("ctl_lines", opt["lines"])
        self.settings.setValue("ctl_cutout", "true" if opt["cutout"] else "false")
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        stem0 = Path(self.path).stem if self.path else "model"
        base, _ = QFileDialog.getSaveFileName(
            self, "Save control maps (the map name is added to this file name)",
            os.path.join(pics, f"{stem0}.png"), "PNG image (*.png)")
        if not base:
            return
        folder, stem = os.path.dirname(base), Path(base).stem
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            maps = self.render_control_maps(opt)
        except Exception as e:
            maps = {}
            self.message.emit(f"Could not render the control maps: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        saved = []
        for key, arr in maps.items():
            h, w, _ = arr.shape
            img = QImage(np.ascontiguousarray(arr).data, w, h, 3 * w, QImage.Format_RGB888).copy()
            fn, n = os.path.join(folder, f"{stem}_{key}.png"), 2
            while os.path.exists(fn):                     # never overwrite an earlier set
                fn = os.path.join(folder, f"{stem}_{key}_{n}.png")
                n += 1
            if img.save(fn, "PNG"):
                saved.append(os.path.basename(fn))
                if key == "parts" and self.last_parts_legend:
                    try:
                        with open(os.path.splitext(fn)[0] + ".json", "w", encoding="utf-8") as fh:
                            json.dump(self.last_parts_legend, fh, indent=2)
                        saved.append(os.path.splitext(os.path.basename(fn))[0] + ".json")
                    except OSError:
                        pass
        if saved:
            self.message.emit("Saved " + ", ".join(saved))

    def _feature_line_actors(self, angle: float, scale: int = 1):
        """White line actors for the sharp edges (creases past `angle` degrees and open borders) of every visible part.
        The mesh is welded by position first, because imported meshes are split at every UV seam and hard normal."""
        out = []
        for a in self.actors:
            if not a.GetVisibility():
                continue
            ds = _mapper_data(a.GetMapper()) if a.GetMapper() is not None else None
            if ds is None or not isinstance(ds, vtkPolyData) or ds.GetNumberOfPolys() == 0:
                continue
            edges = feature_edges_of(ds, angle)
            if edges is None:
                continue
            out.append(self._line_actor(a, edges, scale))
        return out

    @staticmethod
    def _line_actor(a, edges, scale: int = 1):
        m = vtkPolyDataMapper()
        m.SetInputData(edges)
        m.ScalarVisibilityOff()
        la = vtkActor()
        la.SetMapper(m)
        la.SetUserMatrix(a.GetMatrix())
        p = la.GetProperty()
        p.SetColor(1.0, 1.0, 1.0)
        p.LightingOff()
        p.SetLineWidth(float(max(1, scale)))
        la.SetPickable(False)
        return la

    def render_control_maps(self, opt: dict) -> dict:
        """{'depth': rgb, 'normal': rgb, 'canny': rgb} uint8 arrays of the current view (camera untouched)."""
        want = set(opt["maps"])
        self.last_parts_legend = []
        target = int(opt.get("size") or 0)
        vw, vh = self._view_px()
        scale = control_scale(target, vw, vh, int(self.shot_scale))
        cam = self.renderer.GetActiveCamera()
        saved = {"env": copy.deepcopy(self.env), "mode": self.mode, "split": self.split_on,
                 "edges": self.edges_on, "grid": self.grid_on,
                 "axes": self._axes_widget is not None and self.axes_on,
                 "orbit": self._orbit_timer.isActive()}
        self._orbit_timer.stop()
        if saved["axes"]:
            self._axes_widget.SetEnabled(0)
        self._annot_visible(False)
        out = {}
        hidden = []                                    # see-through parts, left out of every pass (restored below)
        try:
            if opt.get("cutout", True):
                shown = [a for a in self.actors if a.GetVisibility()]
                see_through = [a for a in shown if a.GetProperty().GetOpacity() < SEE_THROUGH_BELOW]
                if see_through and len(see_through) < len(shown):          # never leave the maps empty
                    hidden = see_through
                    for a in hidden:
                        a.SetVisibility(0)
            self.split_on = False
            self.edges_on = False
            self.grid_on = False
            self.env = clean_env({**saved["env"], **SHEET_ENV})
            self._env_refresh()
            self.set_mode("surface", force=True)
            self._sync_ground()
            self.renderer.ResetCameraClippingRange()

            # depth range from the visible parts' bounding boxes, in distance along the viewing axis
            corners = []
            for a in self.actors:
                if a.GetVisibility():
                    b = a.GetBounds()
                    corners += [(x, y, z) for x in b[0:2] for y in b[2:4] for z in b[4:6]]
            vm = cam.GetViewTransformMatrix()
            near, far = depth_range(corners, [[vm.GetElement(r, c) for c in range(4)] for r in range(4)])

            use_cut = {id(a): bool(opt.get("cutout", True)) and _tex_has_alpha(a) for a in self.actors}

            def run(code, bg):
                for attempt in (0, 1):
                    pos = _log_size()
                    for a in self.actors:
                        sp = a.GetShaderProperty()
                        sp.ClearAllFragmentShaderReplacements()
                        sp.AddFragmentShaderReplacement("//VTK::Light::Impl", True,
                                                        code(a) if callable(code) else code, False)
                        sp.AddFragmentShaderReplacement("//VTK::TCoord::Impl", True,
                                                        cutout_code(use_cut[id(a)]), False)
                    arr, _s = self._grab_pass(bg, scale)
                    # a texture VTK did not declare as actortexture (PBR / property textures) -> retry without cut-outs
                    if attempt == 0 and any(use_cut.values()) and _shader_error_since(pos):
                        use_cut.update({k: False for k in use_cut})
                        continue
                    break
                if arr is None:
                    raise RuntimeError("the viewport could not be captured")
                return _fit_long_side(arr, target)

            need_depth = want & {"depth", "canny", "lines"}
            need_normal = want & {"normal", "canny"}
            depth = run(depth_shader(near, far), (0.0, 0.0, 0.0)) if need_depth else None
            normal = run(NORMAL_PASS_SHADER, (0.5, 0.5, 1.0)) if need_normal else None
            if "parts" in want:
                pal = part_palette(len(self.actors))
                where = {id(a): i for i, a in enumerate(self.actors)}
                shown = [i for i, a in enumerate(self.actors) if a.GetVisibility()]
                raw = run(lambda a: part_id_shader(pal[where[id(a)]]), (0.0, 0.0, 0.0))
                out["parts"] = snap_to_palette(raw, [pal[i] for i in shown])
                self.last_parts_legend = [
                    {"part": i + 1, "name": getattr(self.actors[i], "_name", "") or f"Part {i + 1}",
                     "color": list(pal[i]), "hex": "#%02x%02x%02x" % pal[i]} for i in shown]
            if "depth" in want:
                out["depth"] = depth
            if "normal" in want:
                out["normal"] = normal
            if "lines" in want:
                key = opt.get("lines", "mid")
                angle = next((v for k, _l, v in LINE_DETAIL if k == key), 40.0)
                ckey = opt.get("canny", "mid")
                strength = next((v for k, _l, v in CANNY_SENSITIVITY if k == ckey), 0.18)
                line_actors = self._feature_line_actors(angle, scale)
                for la in line_actors:
                    self.renderer.AddActor(la)
                try:
                    black = "  fragOutput0 = vec4(0.0, 0.0, 0.0, 1.0);\n"
                    feat = run(black, (0.0, 0.0, 0.0))
                finally:
                    for la in line_actors:
                        self.renderer.RemoveActor(la)
                dmask = background_mask(depth, (0, 0, 0))
                out["lines"] = combine_lines(feat, depth, dmask, strength=strength,
                                             thickness=2 if max(depth.shape) >= 1400 else 1)
            if "canny" in want:
                key = opt.get("canny", "mid")
                strength = next((v for k, _l, v in CANNY_SENSITIVITY if k == key), 0.18)
                mask = background_mask(depth, (0, 0, 0))
                out["canny"] = canny_from_passes(depth, normal, mask, strength=strength, sigma=1.0)
        finally:
            for a in hidden:
                a.SetVisibility(1)
            self.env = saved["env"]
            self.split_on = saved["split"]
            self.edges_on = saved["edges"]
            self.grid_on = saved["grid"]
            self._env_refresh()
            self.set_mode(saved["mode"], force=True)
            self._sync_ground()
            if self._sky_added:
                self.renderer.AddActor(self._skybox)
            if self._bg_from_env:
                self._sync_background()
            else:
                self.set_background(self.bg_idx, announce=False)
            if saved["axes"]:
                self._axes_widget.SetEnabled(1)
            self._annot_visible(True)
            self.renderer.ResetCameraClippingRange()
            if saved["orbit"]:
                self._orbit_timer.start(20)
            self.rw.Render()
        return out
