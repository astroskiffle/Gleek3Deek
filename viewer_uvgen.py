"""Generating UVs for parts that have none, and baking vertex colours into a texture."""

from __future__ import annotations

import numpy as np
import uvgen
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QDialog
from analysis import bake_part, BAKE_SOURCES, uvgen_atlas, uvgen_part
from formats import _face_count, _mapper_data
from gallery import _setting_int
from panels import BakeDialog, UVGenDialog
from vtkmodules.vtkCommonDataModel import vtkPolyData
from viewer_widgets import AnalysisTask


class UvGenMixin:
    """Methods of Viewer: Generating UVs for parts that have none, and baking vertex colours into a texture"""

    # ----- generate UVs for parts that have none -------------------------------------------------------
    def uvgen_state(self) -> dict:
        return {"running": self._uvgen_task is not None,
                "generated": sum(1 for a in self.actors if hasattr(a, "_uvgen_orig"))}

    def _uvgen_stop(self):
        if self._uvgen_task is not None:
            self._uvgen_task.cancelled = True
        self._uvgen_task = None
        self._uvgen_token += 1
        self.uvgen_status = ""

    def open_uvgen_dialog(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        if self._uvgen_task is not None:                     # the button doubles as Cancel
            self._uvgen_task.cancelled = True
            self.uvgen_status = "Cancelling …"
            self.uv_changed.emit()
            return
        without = 0
        for a in self.actors:
            ds = getattr(a, "_lod_orig", None) or _mapper_data(a.GetMapper())
            if isinstance(ds, vtkPolyData) and ds.GetNumberOfPolys() and ds.GetPointData().GetTCoords() is None:
                without += 1
        dlg = UVGenDialog(self.window(), len(self.actors), without, uvgen.have_xatlas(),
                          _setting_int(self.settings, "uvgen_size", 2048), _setting_int(self.settings, "uvgen_pad", 4),
                          str(self.settings.value("uvgen_method", "auto")),
                          str(self.settings.value("uvgen_replace", "false")).lower() in ("1", "true"),
                          str(self.settings.value("uvgen_shared", "false")).lower() in ("1", "true"))
        if dlg.exec() != QDialog.Accepted:
            return
        o = dlg.values()
        self.settings.setValue("uvgen_shared", "true" if o["shared"] else "false")
        self.settings.setValue("uvgen_size", o["size"])
        self.settings.setValue("uvgen_pad", o["padding"])
        self.settings.setValue("uvgen_method", o["method"])
        self.settings.setValue("uvgen_replace", "true" if o["replace"] else "false")
        self.uvgen_start(**o)

    def uvgen_start(self, method: str = "auto", size: int = 2048, padding: int = 4, replace: bool = False,
                    shared: bool = False):
        if not self.actors or self._uvgen_task is not None:
            return
        if self._lod_level:
            self.set_lod(0)                                  # work on the real geometry, not a LOD preview
        self._uv_stop()
        self._uv_restore_heatmap()
        self._uvgen_token += 1
        self._uvgen_shared = bool(shared)
        if shared:                                           # one job over every part: they pack into one layout
            data = [None if pd is None else (pd, [a.GetMatrix().GetElement(i, j) for i in range(4) for j in range(4)])
                    for a, pd in zip(self.actors, self._task_inputs())]
            task = AnalysisTask(self._uvgen_token,
                                lambda d, cancel: uvgen_atlas(d, cancel, method, size, padding, replace),
                                [data], "Generating one shared UV layout")
        else:
            task = AnalysisTask(self._uvgen_token,
                                lambda pd, cancel: uvgen_part(pd, cancel, method, size, padding, replace),
                                self._task_inputs(), "Generating UVs")
        task.signals.progress.connect(self._uvgen_progress)
        task.signals.done.connect(self._uvgen_done)
        task.signals.failed.connect(self._uvgen_failed)
        self._uvgen_task = task
        self.uvgen_status = "Generating UVs …"
        self.uv_changed.emit()
        QThreadPool.globalInstance().start(task)

    def _uvgen_progress(self, text: str):
        if self._uvgen_task is not None and not self._uvgen_task.cancelled:
            self.uvgen_status = text
            self.uv_changed.emit()

    def _uvgen_failed(self, token: int, msg: str):
        if token != self._uvgen_token:
            return
        self._uvgen_task = None
        self.uvgen_status = "" if msg == "cancelled" else "Generating UVs failed: " + msg
        self.uv_changed.emit()

    def _uvgen_done(self, token: int, results: list):
        if token != self._uvgen_token:
            return
        self._uvgen_task = None
        done, errors, notes, charts = 0, [], [], 0
        atlas = None
        if self._uvgen_shared:                               # one result for all parts
            r0 = results[0] if results else None
            if r0 and "parts" in r0:
                atlas, results = r0["info"], r0["parts"]
                self._atlas_id += 1
            else:
                errors = [r0["error"]] if r0 and "error" in r0 else []
                results = []
        for a, r in zip(self.actors, results):
            if not r:
                continue
            if "error" in r:
                errors.append(r["error"])
                continue
            m = a.GetMapper()
            self._bake_restore(a)                            # a baked texture belongs to the old UVs
            old = _mapper_data(m)
            if not hasattr(a, "_uvgen_orig"):
                a._uvgen_orig = (old, getattr(a, "_faces", None), getattr(a, "_verts", None))
            new = r["pd"]
            m.SetInputData(new)
            a._faces, a._verts = _face_count(new), new.GetNumberOfPoints()
            if hasattr(a, "_lod_orig"):                      # exports read this, so it must be the new mesh
                a._lod_orig, a._lod_orig_faces, a._lod_orig_verts = new, a._faces, a._verts
            done += 1
            if atlas is not None:
                a._uvgen_atlas = self._atlas_id
            charts += r["res"]["charts"]
            if r["res"]["note"] and r["res"]["note"] not in notes:
                notes.append(r["res"]["note"])
        if done:
            self._uvgen_geometry_changed()
        if done:
            used = {r["res"]["method"] for r in results if r and "pd" in r}
            if atlas is not None:
                self.uvgen_status = (f"Made one shared layout for {done} part{'s' if done != 1 else ''} with "
                                     f"{'xatlas' if atlas['method'] == 'xatlas' else 'box projection'} "
                                     f"({atlas['charts']:,} islands, {atlas['coverage'] * 100:.0f}% of the square used). "
                                     "Bake colours to texture… makes the one picture they share. "
                                     + atlas["note"]).strip()
            else:
                self.uvgen_status = (f"Made UVs for {done} part{'s' if done != 1 else ''} with "
                                     f"{' and '.join(sorted('xatlas' if u == 'xatlas' else 'box projection' for u in used))} "
                                     f"({charts:,} islands). Run the UV tests to check them. " + " ".join(notes)).strip()
        elif errors:
            self.uvgen_status = "No UVs were made: " + errors[0]
        else:
            self.uvgen_status = "Nothing to do: every part already has UVs."
        if errors and done:
            self.uvgen_status += f" {len(errors)} part(s) could not be unwrapped."
        self.uv_changed.emit()
        self.message.emit(self.uvgen_status)

    def uvgen_revert(self):
        n = 0
        for a in self.actors:
            st = getattr(a, "_uvgen_orig", None)
            if st is None:
                continue
            old, faces, verts = st
            self._bake_restore(a)
            a.GetMapper().SetInputData(old)
            a._faces, a._verts = faces, verts
            if hasattr(a, "_lod_orig"):
                a._lod_orig, a._lod_orig_faces, a._lod_orig_verts = old, faces, verts
            del a._uvgen_orig
            if hasattr(a, "_uvgen_atlas"):
                del a._uvgen_atlas
            n += 1
        if n:
            self._uv_restore_heatmap()
            self._uvgen_geometry_changed()
            self.uvgen_status = f"Put the original geometry back on {n} part{'s' if n != 1 else ''}."
            self.uv_changed.emit()

    def _uvgen_geometry_changed(self):
        """The geometry of some parts was replaced: everything measured on the old one no longer applies."""
        self._lod_reset()
        self._uv_restore_heatmap()
        self.uv_tests, self.uv_heat = set(), "off"
        self.mesh_tests = set()
        self._mesh_stop()
        self._mesh_data = None
        self._measure_result = None
        self._uv_tex_cache = {}
        try:                                         # a mesh with UVs must not carry the sky reflection map (it would be
            self._install_env()                      # painted over the surface by UV), and one that lost them may again
        except Exception:
            pass
        self.uv_refresh()
        if self.section_on:
            self._section_apply()
        self._update_info()
        self.rw.Render()

    # ----- bake vertex colours into a texture ------------------------------------------------------------
    def open_bake_dialog(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        if self._bake_task is not None or self._uvgen_task is not None:
            self.message.emit("Another UV task is still running")
            return
        def has_uv(a):
            ds = _mapper_data(a.GetMapper())
            return isinstance(ds, vtkPolyData) and ds.GetPointData().GetTCoords() is not None
        with_uv = sum(1 for a in self.actors if has_uv(a))
        atlas_idx = [i for i, a in enumerate(self.actors)
                     if getattr(a, "_uvgen_atlas", None) == self._atlas_id and self._atlas_id and has_uv(a)]
        dlg = BakeDialog(self.window(), _setting_int(self.settings, "bake_size", 2048), with_uv, BAKE_SOURCES,
                         str(self.settings.value("bake_source", "auto")), len(atlas_idx))
        if dlg.exec() != QDialog.Accepted:
            return
        size, source = dlg.value(), dlg.source()
        shared = len(atlas_idx) >= 2 and dlg.shared()
        self.settings.setValue("bake_size", size)
        self.settings.setValue("bake_source", source)
        self.bake_start(size, source, shared)

    def bake_start(self, size: int = 2048, source: str = "auto", shared: bool = False):
        """Paint colours onto the UV layout (shared: one picture for the parts of the generated shared layout)."""
        if not self.actors or self._bake_task is not None or self._uvgen_task is not None:
            return

        def has_uv(a):
            ds = _mapper_data(a.GetMapper())
            return isinstance(ds, vtkPolyData) and ds.GetPointData().GetTCoords() is not None
        atlas_idx = [i for i, a in enumerate(self.actors)
                     if getattr(a, "_uvgen_atlas", None) == self._atlas_id and self._atlas_id and has_uv(a)]
        shared = shared and len(atlas_idx) >= 2
        self._uv_restore_heatmap()
        self._uvgen_token += 1
        pds = self._task_inputs()
        item = lambda i: None if pds[i] is None else (pds[i], tuple(self.actors[i].GetProperty().GetColor()))  # noqa: E731
        inputs, self._bake_groups = [], []
        if shared:                                           # parts that share one layout are painted onto one picture
            inputs.append([item(i) for i in atlas_idx])
            self._bake_groups.append(list(atlas_idx))
        for i in range(len(self.actors)):
            if shared and i in atlas_idx:
                continue
            inputs.append(item(i))
            self._bake_groups.append([i])
        task = AnalysisTask(self._uvgen_token, lambda d, cancel: bake_part(d, cancel, size, source),
                            inputs, "Baking colours")
        task.signals.progress.connect(self._uvgen_progress)
        task.signals.done.connect(self._bake_done)
        task.signals.failed.connect(self._bake_failed)
        self._bake_task = self._uvgen_task = task
        self.uvgen_status = "Baking colours …"
        self.uv_changed.emit()
        QThreadPool.globalInstance().start(task)

    def _bake_failed(self, token: int, msg: str):
        if token != self._uvgen_token:
            return
        self._bake_task = self._uvgen_task = None
        self.uvgen_status = "" if msg == "cancelled" else "Baking failed: " + msg
        self.uv_changed.emit()

    def _bake_done(self, token: int, results: list):
        if token != self._uvgen_token:
            return
        self._bake_task = self._uvgen_task = None
        from formats import _rows_to_texture
        n = 0
        for r, idxs in zip(results, self._bake_groups):
            if not r:
                continue
            tex = _rows_to_texture(np.ascontiguousarray(r["img"]))       # one texture object for a shared group
            for i in idxs:
                a = self.actors[i]
                m = a.GetMapper()
                if not hasattr(a, "_bake_orig"):
                    a._bake_orig = (a.GetTexture(), m.GetScalarVisibility(), a.GetProperty().GetColor())
                a.SetTexture(tex)
                m.ScalarVisibilityOff()                      # the colours are in the texture now
                a.GetProperty().SetColor(1, 1, 1)
                n += 1
        if n:
            self._uv_tex_cache = {}
            self.uv_refresh()
            self.rw.Render()
            names = {"vertex": "vertex colours", "face": "face colours", "part": "part colours"}
            used = sorted({names[s] for r in results if r for s in r["source"].split("/")})
            self.uvgen_status = (f"Baked {' and '.join(used)} into a texture on {n} part{'s' if n != 1 else ''}. "
                                 "It shows in the Textures tab; Export / convert writes it to a file.")
        else:
            self.uvgen_status = "Nothing was baked: a part needs UVs and the chosen kind of colour."
        self.uv_changed.emit()
        self.message.emit(self.uvgen_status)

    def _bake_restore(self, a) -> bool:
        st = getattr(a, "_bake_orig", None)
        if st is None:
            return False
        tex, vis, color = st
        self._uv_restore_heatmap()
        a.SetTexture(tex)
        a.GetMapper().SetScalarVisibility(vis)
        a.GetProperty().SetColor(*color)
        del a._bake_orig
        return True

    def bake_revert(self):
        n = sum(1 for a in self.actors if self._bake_restore(a))
        if n:
            self._uv_tex_cache = {}
            self.uv_refresh()
            self.rw.Render()
            self.uvgen_status = f"Put the previous look back on {n} part{'s' if n != 1 else ''}."
            self.uv_changed.emit()
