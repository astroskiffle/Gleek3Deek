"""UV diagnostics: the layout view, the heatmap on the model and the UV tests."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QThreadPool
from analysis import (_HEAT_STOPS, _STRETCH_STOPS, texture_channel_rgb, texture_to_array, uv_collect_part,
    UV_COLOR_OK, UV_GRID_DEFAULT, uv_grid_rgb, uv_heat_density, uv_heat_stretch, UV_ISLAND_TESTS, uv_poly_colors, uv_texture_need, UV_TESTS, unit_scale, weighted_median, nearest_depth, view_pixels_per_cm)
from formats import _mapper_data, set_prop_texture
from panels import _rgb_to_qimage
from vtkmodules.util import numpy_support
from vtkmodules.vtkCommonDataModel import vtkPolyData
from vtkmodules.vtkRenderingCore import vtkActor, vtkCellPicker, vtkPolyDataMapper
from viewer_widgets import AnalysisTask, unique_edges


# textures that live in the material (VTK's PBR names); the heatmap takes them off while it shows
_PROP_TEXTURES = ("albedoTex", "materialTex", "normalTex", "emissiveTex", "aoTex", "anisotropyTex", "coatNormalTex")


class UvMixin:
    """Methods of Viewer: UV diagnostics: the layout view, the heatmap on the model and the UV tests"""

    # ----- UV diagnostics: layout beside the model + heatmap on the model ----------------
    def _uv_collect(self) -> list:
        data = []
        for a in self.actors:
            try:
                data.append(uv_collect_part(_mapper_data(a.GetMapper())))
            except Exception:
                data.append(None)
        return data

    @property
    def uv_part(self) -> int:
        """The single part chosen in the UV tab, or -1 when none or several are (all parts)."""
        return self.uv_parts[0] if len(self.uv_parts) == 1 else -1

    @uv_part.setter
    def uv_part(self, idx: int):
        self.uv_parts = [int(idx)] if int(idx) >= 0 else []

    def _uv_chosen(self) -> list:
        return sorted({i for i in self.uv_parts if 0 <= i < len(self.actors)})

    def _uv_selected(self) -> list:
        chosen = [i for i in self._uv_chosen() if i < len(self._uv_data)]
        if chosen:
            return chosen
        return [i for i, d in enumerate(self._uv_data) if d is not None]

    def uv_counts(self) -> dict:
        """Totals for the chosen part(s): triangles, how many fail each test, and whether UVs exist."""
        out = {"has_uv": False, "tris": 0, "islands": 0, "isl_ok": True,
               **{k: 0 for k, *_r in UV_TESTS}, **{"inv_" + k: 0 for k in UV_ISLAND_TESTS}}
        for i in self._uv_selected():
            d = self._uv_data[i]
            if d is None:
                continue
            out["has_uv"] = True
            out["tris"] += len(d["tris"])
            for k, *_r in UV_TESTS:
                out[k] += int(d["flags"][k].sum())
            if d.get("isl") is None:
                out["isl_ok"] = False                   # too large (or failed): island tests were not run
            else:
                out["islands"] += d["isl"]["n"]
                for k in UV_ISLAND_TESTS:
                    out["inv_" + k] += d["isl"]["involved"][k]
        return out

    def uv_refresh(self):
        """A model opened: forget the old analysis. Nothing is calculated until the user asks (uv_ensure)."""
        self._uv_stop()
        self._uv_restore_heatmap()
        self._uv_data = []
        self._uv_ready = False
        self._uv_update_layout()
        self._pwire_update(render=False)
        if self.actors:
            self.rw.Render()
        self.uv_changed.emit()

    def _task_inputs(self) -> list:
        """Read-only copies of every part's geometry for a worker (the live data is never handed over)."""
        out = []
        for a in self.actors:
            ds = _mapper_data(a.GetMapper())
            if ds is not None and isinstance(ds, vtkPolyData):
                c = vtkPolyData()
                c.ShallowCopy(ds)                   # shared arrays, read-only
                out.append(c)
            else:
                out.append(None)
        return out

    def uv_ensure(self):
        """Start the UV analysis for the open model (once). It runs in the background: the window stays usable and
        the Run button turns into Cancel until it finishes."""
        if self._uv_ready or not self.actors or self._uv_task is not None:
            return
        self._uv_restore_heatmap()
        self._uv_token += 1
        task = AnalysisTask(self._uv_token, uv_collect_part, self._task_inputs(), "Analysing UVs")
        task.signals.progress.connect(self._uv_progress)
        task.signals.done.connect(self._uv_done)
        task.signals.failed.connect(self._uv_failed)
        self._uv_task = task
        self.uv_status = "Analysing UVs …"
        self.uv_changed.emit()
        QThreadPool.globalInstance().start(task)

    def uv_run_or_cancel(self):
        if self._uv_task is not None:
            self._uv_task.cancelled = True
            self.uv_status = "Cancelling …"
            self.uv_changed.emit()
        else:
            self.uv_ensure()

    def _uv_stop(self):
        """Drop a running UV analysis without waiting for it (a model was opened or the geometry changed)."""
        if self._uv_task is not None:
            self._uv_task.cancelled = True
        self._uv_task = None
        self._uv_token += 1
        self.uv_status = ""

    def _uv_progress(self, text: str):
        if self._uv_task is not None and not self._uv_task.cancelled:
            self.uv_status = text
            self.analysis_progress.emit("uv", text)

    def _mesh_progress(self, text: str):
        if self._mesh_task is not None and not self._mesh_task.cancelled:
            self.mesh_status = text
            self.analysis_progress.emit("mesh", text)

    def _uv_failed(self, token: int, msg: str):
        if token != self._uv_token:
            return                                   # another model was opened meanwhile
        self._uv_task = None
        self.uv_status = "" if msg == "cancelled" else "The UV analysis failed: " + msg
        self.uv_changed.emit()

    def _uv_done(self, token: int, data: list):
        if token != self._uv_token:
            return
        self._uv_task = None
        self.uv_status = ""
        self._uv_data = data
        dens, w = [], []
        for d in self._uv_data:
            if d is not None:
                ok = d["m"]["valid"]
                dens.append(d["m"]["dens"][ok])
                w.append(d["m"]["area3"][ok])
        self._uv_ref = weighted_median(np.concatenate(dens), np.concatenate(w)) if dens else 0.0
        self._uv_ready = True
        self._uv_recolor()

    def _uv_heat_active(self) -> bool:
        return bool(self.uv_tests) or bool(self.mesh_tests) or self.uv_heat != "off"

    def _uv_heat_colors(self, i: int):
        """Per-triangle colours of the chosen heatmap for part i (None when the heatmap is off)."""
        d = self._uv_data[i] if i < len(self._uv_data) else None
        if d is None or self.uv_heat in ("off", "grid"):
            return None
        m = d["m"]
        if self.uv_heat == "density":
            return uv_heat_density(m["dens"], m["valid"], self._uv_ref, self.uv_th["dens_low"], self.uv_th["dens_high"])
        return uv_heat_stretch(m["stretch"], self.uv_th["stretch"])

    def uv_heat_stats(self) -> dict:
        """Share of triangles (of the chosen parts) outside the thresholds, for the tab."""
        n = lo = hi = bad = 0
        for i in self._uv_selected():
            d = self._uv_data[i]
            if d is None:
                continue
            m = d["m"]
            n += len(m["dens"])
            if self.uv_heat == "density" and self._uv_ref > 0:
                r = m["dens"] / self._uv_ref
                lo += int(((r < self.uv_th["dens_low"]) & m["valid"]).sum())
                hi += int(((r > self.uv_th["dens_high"]) & m["valid"]).sum())
            elif self.uv_heat == "stretch":
                bad += int((m["stretch"] > self.uv_th["stretch"]).sum())
        return {"n": n, "low": lo, "high": hi, "bad": bad}

    def uv_texture_estimate(self):
        """Texture size the chosen parts need for the target density (px per cm), or None. Includes what the
        existing map (when all the chosen parts share one) delivers."""
        if not self._uv_ready:
            return None
        idx = [i for i in self._uv_selected() if self._uv_data[i] is not None]
        k = unit_scale(self.unit_src, "cm")                 # centimetres per model unit
        res = uv_texture_need([self._uv_data[i]["m"] for i in idx], float(self.uv_target) * k)
        if res is None:
            return None
        res["target"] = float(self.uv_target)
        sizes = set()
        for i in idx:
            tex = self.actors[i].GetTexture()
            img = tex.GetInput() if tex is not None else None
            sizes.add(max(img.GetDimensions()[:2]) if img is not None else 0)
        cur = sizes.pop() if len(sizes) == 1 else 0
        res["current_px"] = cur
        if cur:                                             # px per cm = (UV units per model unit) * map size / (cm per unit)
            res["current_typ"] = res["weak_typ"] * cur / k
            res["current_low"] = res["weak_low"] * cur / k
        return res

    def target_from_view(self, render_height: float, sharpness: float = 1.0) -> str:
        """Set the texture target from the current camera: the pixels per cm the chosen parts cover at their closest
        to the camera in a render `render_height` pixels tall. Returns a sentence for the tab."""
        idx = [i for i in self._uv_selected() if i < len(self.actors) and self.actors[i].GetVisibility()]
        if not idx:
            return "There is no visible part to measure from."
        cam = self.renderer.GetActiveCamera()
        pos, fp = np.array(cam.GetPosition()), np.array(cam.GetFocalPoint())
        fwd = fp - pos
        n = float(np.linalg.norm(fwd))
        if n <= 0:
            return "The camera has no direction to measure from."
        fwd = fwd / n
        corners = []
        for i in idx:
            b = self.actors[i].GetBounds()
            corners += [(x, y, z) for x in b[0:2] for y in b[2:4] for z in b[4:6]]
        ortho = bool(cam.GetParallelProjection())
        depth = nearest_depth(corners, pos, fwd)
        ppc = view_pixels_per_cm(render_height, depth, cam.GetViewAngle(), unit_scale(self.unit_src, "cm"),
                                 cam.GetParallelScale() if ortho else 0.0, sharpness)
        if ppc <= 0:
            return "The chosen parts are behind the camera: turn to face them and try again."
        self.set_uv_target(min(ppc, 2000.0))
        where = "in this view" if ortho else "at their closest to the camera in this view"
        return (f"{ppc:.1f} px per cm {where}, for a render {int(render_height)} px tall"
                f"{'' if sharpness == 1 else f' with {sharpness:g} texels per pixel'}.")

    def set_uv_target(self, value: float):
        self.uv_target = max(0.1, float(value))
        try:
            self.settings.setValue("uv_target_ppcm", self.uv_target)
        except Exception:
            pass
        self.uv_changed.emit()

    def _uv_edges(self, i: int):
        """The unique edges of part i, worked out once and kept with its UV data (the layout is rebuilt on every
        change of heat map or selection, and the edge list took seconds on a big mesh)."""
        d = self._uv_data[i]
        e = d.get("edges")
        if e is None:
            e = d["edges"] = unique_edges(d["tris"])
        return e

    def _uv_update_layout(self):
        if not self.uv_on:
            return
        idx = self._uv_selected()
        names = [getattr(self.actors[i], "_name", "") or f"Part {i + 1}" for i in idx]
        idx = [i for i in idx if self._uv_data[i] is not None]        # a part without UVs has nothing to draw
        parts = [{"uv": self._uv_data[i]["uv"], "tris": self._uv_data[i]["tris"], "edges": self._uv_edges(i),
                  "flags": self._uv_data[i]["flags"], "heat": self._uv_heat_colors(i)} for i in idx]
        sel = self._uv_chosen()
        if not names:                                                  # picked parts before the UV tests were run
            names = [getattr(self.actors[i], "_name", "") or f"Part {i + 1}" for i in sel]
        if sel:
            title = names[0] if len(sel) == 1 and names else f"{len(sel)} selected parts"
        else:
            title = f"All parts ({len(names)})"
        c = self.uv_counts()
        if not self.actors:
            summary = "Open a model to see its UV layout."
        elif not self._uv_ready:
            summary = "Press “Run UV tests” in the UV tab of the Materials panel to analyse the UVs."
        elif not c["has_uv"]:
            summary = ("This part has no UV coordinates." if len(sel) == 1 else
                       "These parts have no UV coordinates." if sel else "This model has no UV coordinates.")
        else:
            bits = [f"{c['tris']:,} triangles"]
            bits += [f"{c[k]:,} {label.lower()}" for k, label, _t, _c in UV_TESTS if k in self.uv_tests]
            st = self.uv_heat_stats()
            if self.uv_heat == "density" and st["n"]:
                bits.append(f"{100.0 * st['low'] / st['n']:.1f}% low, {100.0 * st['high'] / st['n']:.1f}% high density")
            elif self.uv_heat == "stretch" and st["n"]:
                bits.append(f"{100.0 * st['bad'] / st['n']:.1f}% stretched past {self.uv_th['stretch']:g}")
            summary = "  ·  ".join(bits)
        backdrop = None
        if self.uv_backdrop_on:
            for i in idx:
                backdrop = self._uv_texture_image(self.actors[i])
                if backdrop is not None:
                    break
        legend = None
        if self.uv_heat == "density":
            lo, hi = self.uv_th["dens_low"], self.uv_th["dens_high"]
            legend = {"title": "Texel density (relative to the median)", "stops": _HEAT_STOPS,
                      "labels": [(0.0, f"≤ ×{lo:g}"), (0.5, "×1"), (1.0, f"≥ ×{hi:g}")]}
        elif self.uv_heat == "stretch":
            w = self.uv_th["stretch"]
            legend = {"title": "Stretch (1 = undistorted)", "stops": _STRETCH_STOPS,
                      "labels": [(0.0, "1"), (0.5, f"{(1 + w) / 2:g}"), (1.0, f"≥ {w:g}")]}
        self.uv_view.tile_backdrop = self.uv_tile_on
        self.uv_view.set_data(parts, sorted(self.uv_tests, key=[k for k, *_r in UV_TESTS].index),
                              backdrop, title, summary, legend, tight=bool(sel))

    def _uv_texture_image(self, actor):
        tex = actor.GetTexture()
        if tex is None:
            return None
        key = id(tex)
        if key not in self._uv_tex_cache:
            arr = texture_to_array(tex, 1024)
            self._uv_tex_cache[key] = None if arr is None else _rgb_to_qimage(texture_channel_rgb(arr))
        return self._uv_tex_cache[key]

    def _uv_grid_image(self, n: int):
        """The grid texture for n squares (cached): the generated colours plus a letter and a number in each square."""
        key = int(n)
        if key not in self._uv_grid_tex:
            arr = uv_grid_rgb(key, 1024)
            try:
                from PySide6.QtGui import QColor, QFont, QImage, QPainter
                top = np.ascontiguousarray(arr[::-1])                      # drawn with v = 1 at the top
                img = QImage(top.data, 1024, 1024, 1024 * 3, QImage.Format_RGB888)
                if key <= 16:
                    p = QPainter(img)
                    f = QFont("Arial")
                    f.setPixelSize(max(8, int(1024 / key * 0.30)))
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(QColor(25, 25, 25))
                    cell = 1024.0 / key
                    for r in range(key):                                    # r = 0 is the top row (highest v)
                        for c in range(key):
                            p.drawText(int(c * cell + cell * 0.22), int(r * cell + cell * 0.62), f"{chr(65 + c % 26)}{key - r}")
                    p.end()
                top = np.ascontiguousarray(np.frombuffer(img.constBits(), np.uint8, 1024 * 1024 * 3).reshape(1024, 1024, 3))
                arr = np.ascontiguousarray(top[::-1])
            except Exception:
                pass
            self._uv_grid_tex[key] = arr
        return self._uv_grid_tex[key]

    def _uv_grid_scale(self, i: int) -> float:
        """How many times the grid repeats per UV tile on part i: 1, or (equal physical size) the part's density against the model's."""
        if not self.uv_grid_equal or not self._uv_ready or self._uv_ref <= 0 or i >= len(self._uv_data):
            return 1.0
        d = self._uv_data[i]
        if d is None:
            return 1.0
        ok = d["m"]["valid"]
        if not ok.any():
            return 1.0
        return float(np.clip(self._uv_ref / max(float(np.median(d["m"]["dens"][ok])), 1e-12), 0.02, 50.0))

    def _uv_apply_grid(self, i: int, a):
        """Show the test grid on a part (instead of its texture) until the heatmap is restored."""
        from formats import _rows_to_texture
        from vtkmodules.vtkCommonTransforms import vtkTransform
        m = a.GetMapper()
        pd = _mapper_data(m)
        if pd.GetPointData().GetTCoords() is None:
            return
        prop = a.GetProperty()
        st = {"actor": a, "m": m, "pd": pd, "old": pd.GetCellData().GetScalars(), "vis": m.GetScalarVisibility(),
              "smode": m.GetScalarMode(), "cmode": m.GetColorMode(), "tex": a.GetTexture(),
              "light": prop.GetLighting(), "interp": prop.GetInterpolation()}
        held = {}
        for tn in _PROP_TEXTURES:
            try:
                t = prop.GetTexture(tn)
            except Exception:
                t = None
            if t is not None:
                held[tn] = t
                prop.RemoveTexture(tn)
        st["ptex"] = held
        self._uv_saved[id(a)] = st
        tex = _rows_to_texture(self._uv_grid_image(self.uv_grid_n))
        tex.RepeatOn()
        sc = self._uv_grid_scale(i)
        if abs(sc - 1.0) > 1e-6:
            tr = vtkTransform()
            tr.Scale(sc, sc, 1.0)
            tex.SetTransform(tr)
        m.ScalarVisibilityOff()
        prop.LightingOff()
        if prop.GetInterpolation() > 1:
            prop.SetInterpolationToGouraud()
        a.SetTexture(tex)

    def _uv_apply_heatmap(self):
        for i, a in enumerate(self.actors):
            if self.uv_heat == "grid":
                if id(a) not in self._uv_saved:
                    try:
                        self._uv_apply_grid(i, a)
                    except Exception:
                        self._uv_saved.pop(id(a), None)
                continue
            d = self._uv_data[i] if i < len(self._uv_data) else None
            md = None
            if self.mesh_tests and self._mesh_data and i < len(self._mesh_data):
                md = self._mesh_data[i]
            src = d if d is not None else md
            if src is None or id(a) in self._uv_saved:
                continue
            try:
                m = a.GetMapper()
                pd = _mapper_data(m)
                flags = dict(d["flags"]) if d is not None else {}
                if md is not None:
                    flags.update(md["flags"])
                active = (list(self.uv_tests) if d is not None else []) + (list(self.mesh_tests) if md is not None else [])
                colors, _bad = uv_poly_colors(src["npoly"], src["parent"], flags, active,
                                              base=self._uv_heat_colors(i))
                full = np.tile(np.array(UV_COLOR_OK, np.uint8), (pd.GetNumberOfCells(), 1))
                full[src["first"]:src["first"] + src["npoly"]] = colors
                arr = numpy_support.numpy_to_vtk(np.ascontiguousarray(full), deep=True)
                arr.SetName("gk_uvdiag")
                cd = pd.GetCellData()
                self._uv_saved[id(a)] = {"actor": a, "m": m, "pd": pd, "old": cd.GetScalars(),
                                         "vis": m.GetScalarVisibility(), "smode": m.GetScalarMode(),
                                         "cmode": m.GetColorMode(), "tex": a.GetTexture(),
                                         "light": a.GetProperty().GetLighting(),
                                         "interp": a.GetProperty().GetInterpolation()}
                prop = a.GetProperty()
                held = {}
                for tn in _PROP_TEXTURES:           # a glTF colour map can also sit in the material (albedoTex): it would tint the heat colours
                    try:
                        t = prop.GetTexture(tn)
                    except Exception:
                        t = None
                    if t is not None:
                        held[tn] = t
                        prop.RemoveTexture(tn)
                self._uv_saved[id(a)]["ptex"] = held
                prop.LightingOff()                  # show the heat colours as they are, not dimmed by shading and reflections
                if prop.GetInterpolation() > 1:     # PBR: its shader adds reflections and darkens the colours
                    prop.SetInterpolationToGouraud()
                cd.SetScalars(arr)
                m.SetScalarModeToUseCellData()
                m.SetColorModeToDirectScalars()
                m.ScalarVisibilityOn()
                a.SetTexture(None)                  # the heatmap replaces the texture while it is on
            except Exception:
                self._uv_saved.pop(id(a), None)
        if self._uv_saved:
            self._install_env()                       # the heatmap bypasses the environment shader

    def _uv_restore_heatmap(self):
        had = bool(self._uv_saved)
        for st in list(self._uv_saved.values()):
            try:
                cd = st["pd"].GetCellData()
                cd.RemoveArray("gk_uvdiag")
                if st["old"] is not None:
                    cd.SetScalars(st["old"])
                m = st["m"]
                m.SetScalarVisibility(st["vis"])
                m.SetScalarMode(st["smode"])
                m.SetColorMode(st["cmode"])
                prop = st["actor"].GetProperty()
                prop.SetLighting(st.get("light", True))
                if "interp" in st:
                    prop.SetInterpolation(st["interp"])
                st["actor"].SetTexture(st["tex"])          # also None: a part that had no texture must lose the test grid
                for tn, t in (st.get("ptex") or {}).items():
                    set_prop_texture(prop, tn, t)
            except Exception:
                pass
        self._uv_saved = {}
        if had:
            try:
                self._install_env()
            except Exception:
                pass
            if self._emis_broken:                     # the glow was switched off while the heatmap hid its map: try it again
                self._emis_broken = False
                try:
                    self.set_mode(self.mode, force=True)
                except Exception:
                    pass

    def set_uv_view(self, on: bool):
        self.uv_on = bool(on)
        self.uv_view.setVisible(self.uv_on)
        if self.act_uv.isChecked() != self.uv_on:
            self.act_uv.blockSignals(True)
            self.act_uv.setChecked(self.uv_on)
            self.act_uv.blockSignals(False)
        if self.uv_on:
            tot = max(sum(self.view_split.sizes()), 2)
            self.view_split.setSizes([int(tot * 0.58), int(tot * 0.42)])
            self._uv_update_layout()
        self.uv_changed.emit()

    def toggle_uv_view(self):
        self.act_uv.toggle()

    def _uv_recolor(self):
        """Colours changed (a test or heatmap setting): redo the model colours and the layout."""
        self._uv_restore_heatmap()
        if self._uv_heat_active():
            self._uv_apply_heatmap()
        self._apply_transparency()                  # the glass edge needs lighting, which the heatmaps turn off
        self._uv_update_layout()
        if self.actors:
            self.rw.Render()
        self.uv_changed.emit()
        self.mesh_changed.emit()

    def _uv_need_view(self):
        if self.mode != "surface":
            self.set_mode("surface")                # the heatmap shows in the shaded view
        if not self.uv_on:
            self.set_uv_view(True)

    def set_uv_test(self, key: str, on: bool):
        if on:
            self.uv_tests.add(key)
            self._uv_need_view()
        else:
            self.uv_tests.discard(key)
        self._uv_recolor()

    def set_uv_heat(self, mode: str):
        self.uv_heat = mode if mode in ("off", "density", "stretch", "grid") else "off"
        if self.uv_heat in ("density", "stretch") and not self._uv_ready:
            self.message.emit("Run the UV tests first (the Run UV tests button) to colour the heatmap")
        if self.uv_heat != "off":
            self._uv_need_view()
        self._uv_recolor()

    def set_uv_grid(self, n=None, equal=None):
        """Settings of the test grid: squares across a UV tile, and equal physical size on every part."""
        if n is not None:
            self.uv_grid_n = int(min(max(int(n), 1), 64))
        if equal is not None:
            self.uv_grid_equal = bool(equal)
        if self.uv_heat == "grid":
            self._uv_recolor()
        else:
            self.uv_changed.emit()

    def set_uv_threshold(self, key: str, value: float):
        if key in self.uv_th:
            self.uv_th[key] = float(value)
            if self.uv_heat != "off":
                self._uv_recolor()

    def set_uv_part(self, idx: int):
        """Choose one part in the UV tab, or all parts (-1)."""
        idx = int(idx)
        if idx >= len(self.actors):                    # the Part box's "N selected parts" entry: nothing to change
            return
        self._set_uv_parts([idx] if idx >= 0 else [])

    def toggle_uv_part(self, idx: int):
        """Add a part to the UV tab's choice, or take it out; with none left the choice is all parts."""
        if not 0 <= idx < len(self.actors):
            return
        cur = set(self._uv_chosen())
        cur.symmetric_difference_update({idx})
        self._set_uv_parts(sorted(cur))

    def _set_uv_parts(self, idxs: list):
        self.uv_parts = list(idxs)
        self._uv_update_layout()
        self._pwire_update()
        self.uv_changed.emit()

    # ----- wireframe of the part chosen in the UV tab (Q), and click-to-choose ------------
    def _pwire_clear(self):
        for ov in getattr(self, "_pwire", None) or []:
            self.renderer.RemoveActor(ov)
        self._pwire = []

    def _pwire_indices(self) -> list:
        """Parts to draw as a wireframe: the Parts-list selection, else the UV tab's part when Q is on."""
        if self.sel_parts:
            idxs = list(self.sel_parts)
        elif self.part_wire_on:
            idxs = self._uv_chosen()
        else:
            idxs = []
        return [i for i in idxs if i < len(self.actors) and self.actors[i].GetVisibility()]

    def _pwire_update(self, render: bool = True):
        """Draw (or remove) the wireframe overlay of the chosen part(s)."""
        had = bool(getattr(self, "_pwire", None))
        self._pwire_clear()
        for idx in self._pwire_indices():
            a = self.actors[idx]
            try:
                m = vtkPolyDataMapper()
                m.SetInputData(_mapper_data(a.GetMapper()))
                m.ScalarVisibilityOff()
                m.SetResolveCoincidentTopologyToPolygonOffset()
                m.SetRelativeCoincidentTopologyLineOffsetParameters(-1.0, -66000.0)
                ov = vtkActor()
                ov.SetMapper(m)
                p = ov.GetProperty()
                p.SetRepresentationToWireframe()
                p.SetColor(1.0, 0.78, 0.20)
                p.SetLineWidth(1.5)
                p.LightingOff()
                um = a.GetUserMatrix()
                if um is not None:
                    ov.SetUserMatrix(um)
                ov.SetPosition(a.GetPosition())          # follows an exploded part
                ov.UseBoundsOff()
                ov.SetPickable(False)
                self.renderer.AddActor(ov)
                self._pwire.append(ov)
            except Exception:
                pass
        if render and (had or self._pwire) and self.actors:
            self.rw.Render()

    def set_part_wire(self, on: bool):
        self.part_wire_on = bool(on)
        if self.part_wire_on and not self._uv_chosen():
            self.message.emit("Part wireframe on: choose a part in the UV tab's Part box, or click one in the 3D view")
        self._pwire_update()
        self.uv_changed.emit()

    def toggle_part_wire(self):
        if not self.actors:
            self.message.emit("Open a model first")
            return
        if not self.part_wire_on and not self.uv_tab_active:
            self.message.emit("The part wireframe (Q) works in the UV tab of the Materials panel")
            return
        self.set_part_wire(not self.part_wire_on)

    def _pick_part(self, x: float, y: float) -> int:
        """Index of the visible part under the pixel (x, y) in the view, or -1."""
        vis = [a for a in self.actors if a.GetVisibility()]
        if not vis:
            return -1
        try:
            pk = vtkCellPicker()
            pk.SetTolerance(0.0005)
            pk.PickFromListOn()
            for a in vis:
                pk.AddPickList(a)
            dpr = self.vtk_widget.devicePixelRatioF()
            _w, h = self._view_px()
            if not pk.Pick(x * dpr, h - y * dpr, 0, self.renderer) or pk.GetCellId() < 0:
                return -1
            hit = pk.GetActor()
            for i, a in enumerate(self.actors):
                if a is hit:
                    return i
        except Exception:
            pass
        return -1

    def click_choose_part(self, x: float, y: float, add: bool = False):
        """A click on the model chooses that part: in the Parts list while that tab shows, otherwise in the UV tab
        while the part wireframe is on. Ctrl+click adds the part to the selection or takes it out (none left = all); Ctrl+click on empty space
        unselects every part in the Parts list."""
        i = self._pick_part(x, y)
        if i < 0:
            if add and self.parts_pick_on:                 # Ctrl+click on empty space: unselect every part
                self.part_picked.emit(-1, True)
            return
        if self.parts_pick_on:
            self.part_picked.emit(i, bool(add))
            return
        if add:                                        # Ctrl+click in the UV tab adds or removes a part
            self.toggle_uv_part(i)
            n = len(self._uv_chosen())
            self.message.emit("UV tab: all parts" if n == 0 else
                              "UV tab: " + (getattr(self.actors[i], "_name", "") or f"Part {i + 1}") if n == 1 else
                              f"UV tab: {n} selected parts")
            return
        if self._uv_chosen() == [i]:
            return
        self.set_uv_part(i)
        self.message.emit("Part: " + (getattr(self.actors[i], "_name", "") or f"Part {i + 1}"))

    def set_uv_backdrop(self, on: bool):
        self.uv_backdrop_on = bool(on)
        self._uv_update_layout()

    def set_uv_tile(self, on: bool):
        self.uv_tile_on = bool(on)
        self.settings.setValue("uv_tile", "true" if on else "false")
        self.uv_view.set_tiling(self.uv_tile_on)

    def set_uv_below(self, below: bool):
        self.view_split.setOrientation(Qt.Vertical if below else Qt.Horizontal)
