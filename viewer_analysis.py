"""LOD (decimation) preview and the mesh-integrity diagnostics."""

from __future__ import annotations

from PySide6.QtCore import QThreadPool
from analysis import mesh_part_analysis, mesh_totals
from formats import _face_count, _mapper_data
from vtkmodules.vtkCommonDataModel import vtkPolyData
from viewer_widgets import AnalysisTask, LodTask


class AnalysisMixin:
    """Methods of Viewer: LOD (decimation) preview and the mesh-integrity diagnostics"""

    # ----- LOD / decimation preview ------------------------------------------------------------
    def _lod_reset(self):
        if self._lod_task is not None:
            self._lod_task.cancelled = True
        self._lod_task = None
        self._lod_token += 1
        self._lod_sets, self._lod_info, self._lod_level, self.lod_status = None, {}, 0, ""
        self._lod_ignore_uv = False

    def lod_generate(self, ignore_uv: bool = False):
        if not self.actors or self._lod_task is not None:
            return
        inputs = []
        for a in self.actors:
            ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())
            if ds is not None and isinstance(ds, vtkPolyData):
                c = vtkPolyData()
                c.ShallowCopy(ds)                   # shared arrays, read-only: the worker never touches the live one
                inputs.append(c)
            else:
                inputs.append(None)
        if not any(i is not None for i in inputs):
            self.message.emit("There is no mesh data to simplify")
            return
        self._lod_token += 1
        self._lod_ignore_uv = ignore_uv
        task = LodTask(self._lod_token, inputs, ignore_uv=ignore_uv)
        task.signals.progress.connect(self._lod_progress)
        task.signals.done.connect(self._lod_done)
        task.signals.failed.connect(self._lod_failed)
        self._lod_task = task
        self.lod_status = "Simplifying …"
        self.lod_changed.emit()
        QThreadPool.globalInstance().start(task)

    def _lod_progress(self, text: str):
        if self._lod_task is not None:
            self.lod_status = text
            self.lod_changed.emit()

    def _lod_failed(self, token: int, msg: str):
        if token != self._lod_token:
            return
        self._lod_task = None
        self.lod_status = "Simplification failed: " + msg if msg != "cancelled" else ""
        self.lod_changed.emit()

    def _lod_done(self, token: int, results: dict):
        if token != self._lod_token:
            return                                   # a different model was opened meanwhile
        self._lod_task = None
        orig_t = orig_v = 0
        for a in self.actors:
            ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())
            if ds is not None:
                orig_t += _face_count(ds)
                orig_v += ds.GetNumberOfPoints()
        self._lod_orig_counts = (orig_t, orig_v)
        info = {}
        for lvl, outs in results.items():
            t = v = 0
            for a, o in zip(self.actors, outs):
                src = o if o is not None else (getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper()))
                if src is not None:
                    t += _face_count(src)
                    v += src.GetNumberOfPoints()
            info[lvl] = {"tris": t, "verts": v, "tcoords": all(
                o is None or o.GetPointData().GetTCoords() is not None or
                (getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())).GetPointData().GetTCoords() is None
                for a, o in zip(self.actors, outs))}
        self._lod_sets, self._lod_info = results, info
        self.lod_status = "Done. Pick a level to preview."
        self.lod_changed.emit()

    def set_lod(self, level: int):
        """Show the original geometry (0) or a generated level (50, 25, 10)."""
        level = int(level)
        if not self.actors or (level != 0 and not (self._lod_sets and level in self._lod_sets)):
            return
        if level == self._lod_level:
            return
        self._uv_restore_heatmap()                  # colours live on the geometry that is about to change
        for i, a in enumerate(self.actors):
            m = a.GetMapper()
            if not hasattr(a, "_lod_orig"):
                ds = _mapper_data(m)
                if ds is None or not isinstance(ds, vtkPolyData):
                    continue
                a._lod_orig = ds
                a._lod_orig_faces = getattr(a, "_faces", None)
                a._lod_orig_verts = getattr(a, "_verts", None)
            new = None
            if level != 0:
                outs = self._lod_sets[level]
                new = outs[i] if i < len(outs) else None
            if new is None:
                m.SetInputData(a._lod_orig)
                a._faces, a._verts = a._lod_orig_faces, a._lod_orig_verts
            else:
                m.SetInputData(new)
                a._faces, a._verts = _face_count(new), new.GetNumberOfPoints()
        self._lod_level = level
        # everything measured on the old geometry no longer applies
        self.uv_tests, self.uv_heat = set(), "off"
        self.mesh_tests = set()
        self._mesh_stop()
        self._mesh_data = None
        self._measure_result = None
        self.uv_refresh()
        if self.section_on:
            self._section_apply()
        self._update_info()
        self.rw.Render()
        t = self._lod_info.get(level, {}).get("tris") if level else self._lod_orig_counts[0]
        self.message.emit(f"Showing {'the original' if level == 0 else f'the {level}% LOD'}"
                          + (f": {t:,} triangles" if t else ""))
        self.lod_changed.emit()
        self.mesh_changed.emit()
        self.measure_changed.emit()

    # ----- mesh integrity diagnostics ------------------------------------------------------
    def mesh_ensure(self):
        """Start the integrity analysis of every part (once per model). It runs in the background: the window stays
        usable and the Run button turns into Cancel until it finishes."""
        if self._mesh_data is not None or not self.actors or self._mesh_task is not None:
            return
        self._mesh_token += 1
        task = AnalysisTask(self._mesh_token, mesh_part_analysis, self._task_inputs(), "Analysing the mesh")
        task.signals.progress.connect(self._mesh_progress)
        task.signals.done.connect(self._mesh_done)
        task.signals.failed.connect(self._mesh_failed)
        self._mesh_task = task
        self.mesh_status = "Analysing the mesh …"
        self.mesh_changed.emit()
        QThreadPool.globalInstance().start(task)

    def mesh_run_or_cancel(self):
        if self._mesh_task is not None:
            self._mesh_task.cancelled = True
            self.mesh_status = "Cancelling …"
            self.mesh_changed.emit()
        else:
            self.mesh_ensure()

    def _mesh_stop(self):
        """Drop a running integrity analysis without waiting for it (a model was opened or the geometry changed)."""
        if self._mesh_task is not None:
            self._mesh_task.cancelled = True
        self._mesh_task = None
        self._mesh_token += 1
        self.mesh_status = ""

    def _mesh_failed(self, token: int, msg: str):
        if token != self._mesh_token:
            return
        self._mesh_task = None
        self.mesh_status = "" if msg == "cancelled" else "The mesh analysis failed: " + msg
        self.mesh_changed.emit()

    def _mesh_done(self, token: int, data: list):
        if token != self._mesh_token:
            return
        self._mesh_task = None
        self.mesh_status = ""
        self._mesh_data = data
        self.mesh_changed.emit()

    def mesh_summary(self) -> dict:
        """Totals over all parts for the Mesh tab (empty dict when nothing is analysed yet)."""
        return mesh_totals(self._mesh_data) if self._mesh_data else {}

    def _mesh_need_view(self):
        if self.mode != "surface":
            self.set_mode("surface")                # the colours show in the shaded view

    def set_mesh_test(self, key: str, on: bool):
        if on:
            if self._mesh_data is None:              # the tests need the analysis first (the checkboxes are off until then)
                self.mesh_ensure()
                return
            self.mesh_tests.add(key)
            self._mesh_need_view()
        else:
            self.mesh_tests.discard(key)
        self._uv_recolor()
