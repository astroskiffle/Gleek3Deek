"""Fake ambient occlusion: crease darkening as a per-vertex attribute, computed in the background."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QThreadPool
from analysis import cavity_part
from formats import _mapper_data
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonDataModel import vtkPolyData
from viewer_widgets import AnalysisTask


class AoMixin:
    """Methods of Viewer: Fake ambient occlusion: crease darkening as a per-vertex attribute, computed in the background"""

    # ----- Fake AO: crease darkening + a gentle height gradient, as a per-vertex attribute -----
    AO_ARRAY = "gk_fake_ao"

    def _ao_wanted(self) -> bool:
        return bool(self._env_on("lighting") and self.env.get("fake_ao") and self.env.get("ao_strength", 0) > 0
                    and self.actors and not self._ao_split_blocks() and not self.edges_on
                    and not getattr(self, "_ao_broken", False))

    def _ao_split_blocks(self) -> bool:
        """Split compare pauses Fake AO only while the MatCap | normal split is actually showing. The setting
        itself stays on after you leave MatCap, so it must not block AO in plain shaded mode."""
        m = getattr(self, "_ao_mode", None) or self.mode
        return bool(self.split_on and m == "matcap")

    def _ao_live(self) -> bool:
        return bool(self._ao_wanted() and self._ao_on and self.mode == "surface" and self._env_code)

    def _ao_attach(self, a):
        pd = _mapper_data(a.GetMapper())
        arr = getattr(a, "_ao_arr", None)
        if pd is None or arr is None or not isinstance(pd, vtkPolyData):
            return
        pd.GetPointData().AddArray(arr)
        sp = a.GetShaderProperty()
        sp.AddVertexShaderReplacement("//VTK::PositionVC::Dec", True,
                                      "//VTK::PositionVC::Dec\nin vec2 gkAO;\nout vec2 gkAOv;\n", False)
        sp.AddVertexShaderReplacement("//VTK::PositionVC::Impl", True,
                                      "//VTK::PositionVC::Impl\ngkAOv = gkAO;\n", False)
        sp.AddFragmentShaderReplacement("//VTK::Light::Dec", True,
                                        "//VTK::Light::Dec\nin vec2 gkAOv;\n", False)
        a.GetMapper().MapDataArrayToVertexAttribute("gkAO", self.AO_ARRAY, 0, -1)   # 0 = point data
        self._ao_on = True

    def _ao_detach(self, a):
        if not self._ao_on:
            return
        try:
            a.GetShaderProperty().ClearAllVertexShaderReplacements()
            a.GetMapper().RemoveAllVertexAttributeMappings()
            pd = _mapper_data(a.GetMapper())
            if pd is not None and pd.GetPointData().GetArray(self.AO_ARRAY) is not None:
                pd.GetPointData().RemoveArray(self.AO_ARRAY)
        except Exception:
            pass

    def _ao_heights(self):
        """Per part: height of every vertex in world space, scaled 0 (lowest point of the model) to 1 (highest)."""
        vax = 2 if self.up_axis == "Z" else 1
        hs = []
        for a in self.actors:
            pd = _mapper_data(a.GetMapper())
            if pd is None or pd.GetPoints() is None or pd.GetNumberOfPoints() == 0:
                hs.append(None)
                continue
            m = a.GetMatrix()
            row = np.array([m.GetElement(vax, j) for j in range(4)])
            p = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float64)
            hs.append(p @ row[:3] + row[3])
        got = [h for h in hs if h is not None]
        if not got:
            return hs
        lo, hi = min(h.min() for h in got), max(h.max() for h in got)
        span = max(hi - lo, 1e-12)
        return [None if h is None else ((h - lo) / span).astype(np.float32) for h in hs]

    def _ao_update(self):
        """(Re)build the attribute arrays from the cached crease values and the current placement.
        The crease values come from a worker thread the first time; until then they are zero."""
        hs = self._ao_heights()
        for i, a in enumerate(self.actors):
            h = hs[i]
            if h is None:
                a._ao_arr = None
                continue
            cav = self._ao_cav[i] if (self._ao_cav is not None and i < len(self._ao_cav)) else None
            data = np.zeros((len(h), 2), np.float32)
            if cav is not None and len(cav) == len(h):
                data[:, 0] = cav
            data[:, 1] = h
            arr = numpy_support.numpy_to_vtk(data, deep=True, array_type=None)
            arr.SetName(self.AO_ARRAY)
            a._ao_arr = arr
        if self._ao_cav is None and self._ao_task is None:
            self._ao_start()

    def _ao_start(self):
        self._ao_token += 1
        task = AnalysisTask(self._ao_token, cavity_part, self._task_inputs(), "Fake AO")
        task.signals.done.connect(self._ao_done)
        task.signals.failed.connect(self._ao_failed)
        self._ao_task = task
        QThreadPool.globalInstance().start(task)

    def _ao_stop(self):
        if self._ao_task is not None:
            self._ao_task.cancelled = True
        self._ao_task = None
        self._ao_token += 1
        self._ao_cav = None
        self._ao_on = False
        self._ao_broken = False
        self._pbr_broken = False
        self._albedo_broken = False

    def _ao_failed(self, token: int, msg: str):
        if token == self._ao_token:
            self._ao_task = None                  # no crease values: the height gradient still works
            self._ao_cav = [None] * len(self.actors)

    def _ao_done(self, token: int, data: list):
        if token != self._ao_token:
            return
        self._ao_task = None
        self._ao_cav = data
        if self._ao_live():
            self._ao_refresh_arrays()

    def _ao_refresh_arrays(self):
        """New values for the live attribute (no shader change): after the crease values arrive or a part moves."""
        self._ao_update()
        for a in self.actors:
            pd = _mapper_data(a.GetMapper())
            arr = getattr(a, "_ao_arr", None)
            if pd is not None and arr is not None and isinstance(pd, vtkPolyData):
                pd.GetPointData().AddArray(arr)      # replaces the array of the same name
                pd.Modified()
        self.rw.Render()
