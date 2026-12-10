"""Shading modes: MatCap, view channels (albedo / normals), the draw modes and transparency."""

from __future__ import annotations

import copy
import json
from formats import _log_size, _shader_error_since, cutout_attach, emissive_expr
from matcap import custom_matcap_parts, default_spec, MatCapEditor, MATCAPS, spec_to_preset
from panels import VIEW_CHANNELS
from viewer_helpers import VIEW_SHADERS


class ShadingMixin:
    """Methods of Viewer: Shading modes: MatCap, view channels (albedo / normals), the draw modes and transparency"""

    # ----- shading modes ----------------------------------------------------
    def cycle_matcap(self):
        """M: Frosted Glass -> Goosh -> RealSkin -> Glossy -> normal shading."""
        if not self.actors:
            return
        nxt = 0 if self.mode != "matcap" else self.matcap_idx + 1
        if nxt >= len(self._matcaps()):
            self.set_mode("surface")
        else:
            self.matcap_idx = nxt
            self.set_mode("matcap", force=True)

    def set_mode(self, mode: str, force: bool = False):
        if not self.actors:
            return
        if mode == self.mode and mode != "surface" and not force:
            mode = "surface"  # pressing W/P again toggles back to shaded
        entries = self._matcaps()
        self.matcap_idx = min(self.matcap_idx, len(entries) - 1)
        self._ao_mode = mode                      # the mode being installed (self.mode still has the old one)
        log_pos = _log_size()
        for a in self.actors:
            prop = a.GetProperty()
            try:                                  # always start from stock VTK shading
                a.GetShaderProperty().ClearAllFragmentShaderReplacements()
            except Exception:
                pass
            self._ao_detach(a)
            if mode == "wire":
                prop.SetRepresentationToWireframe()
            elif mode == "points":
                prop.SetRepresentationToPoints()
            else:
                prop.SetRepresentationToSurface()
        if mode == "matcap":
            try:
                self._install_matcap(entries[self.matcap_idx][1], entries[self.matcap_idx][2])
            except Exception:                     # VTK < 9.0 has no per-actor shader property
                self._clear_replacements()
                mode = "surface"
        elif mode in VIEW_SHADERS:
            try:
                self._install_view_shader(mode)
            except Exception:
                self._clear_replacements()
                mode = "surface"
        self._env_code = ""
        self._ao_mode = mode
        self._emissive_flags(mode)
        for a in self.actors:
            if mode != "matcap":
                a._mc_untint = False
            cutout_attach(a)                      # cut-out textures (leaves) keep their hard edges, lamps their glow
        if mode == "surface" and self._env_code_all():
            try:
                self._install_env()
            except Exception:
                self._clear_replacements()
                self._env_code = ""
        self._sync_env_lights(mode)
        self._apply_edges(mode)
        old_mode = self.mode
        self.mode = mode
        self._outline_follow(old_mode, mode)
        self._sync_mode_actions()
        self._ao_mode = None
        self._split_sync()
        label = entries[self.matcap_idx][0]
        self.matcap_btn.setText((label if len(label) <= 16 else label[:15] + "…")
                                if mode == "matcap" else "MatCap")
        self._place_hud()
        self.rw.Render()
        if (not self._uv_saved and any(getattr(a, "_emis_k", 0) or getattr(a, "_emis_only", False) for a in self.actors)
                and _shader_error_since(log_pos)):
            self._emis_broken = True              # the emissive step did not compile on this GPU: leave the glow out
            self._emissive_flags(self.mode)
            for a in self.actors:
                cutout_attach(a)
            self.message.emit("Your GPU rejected the emissive glow, so it is left out")
            self.set_mode(self.mode, force=True)
            return
        if any(getattr(a, "_glass", False) for a in self.actors) and _shader_error_since(log_pos):
            self._glass_broken = True             # the edge glow did not compile on this GPU: draw glass as before
            self._apply_transparency()
            self.message.emit("Your GPU rejected the glass edge glow, so it is left out")
            self.set_mode(self.mode, force=True)
            return
        if any(getattr(a, "_cutout", False) for a in self.actors) and _shader_error_since(log_pos):
            for a in self._tr_actors():           # the hard-edge test did not compile on this GPU: blend as before
                a._tr.cutout = False
            self._apply_transparency()
            self.message.emit("Your GPU rejected the cut-out test for leaf-style textures, so they are blended instead")
            self.set_mode(self.mode, force=True)
            return
        if mode == "surface" and self._env_code and _shader_error_since(log_pos):
            self._env_failed()
        if mode in VIEW_SHADERS and _shader_error_since(log_pos):
            self._view_failed()
        if mode == "matcap" and _shader_error_since(log_pos):
            alt = entries[self.matcap_idx][3]
            if alt is not None:                   # full image table rejected: try the lite one
                after = _log_size()
                try:
                    self._install_matcap(*alt)
                    self.rw.Render()
                except Exception:
                    pass
                if not _shader_error_since(after):
                    self.message.emit("Your GPU rejected the full image MatCap, so a lower-detail "
                                      "version is being used")
                    return
            self._matcap_failed()

    def _matcaps(self) -> list:
        """(name, impl, decl, fallback) for every MatCap in the M cycle."""
        entries = [(n, code, "", None) for n, code in MATCAPS]
        if self.custom is not None:
            entries.append((self.custom.get("name") or "Custom", *self._custom_parts))
        return entries

    def _clear_replacements(self):
        for a in self.actors:
            try:
                a.GetShaderProperty().ClearAllFragmentShaderReplacements()
            except Exception:
                pass

    def _install_matcap(self, impl: str, decl: str):
        untint = not getattr(self, "matcap_tint", False)
        if untint:                                # VTK multiplies the colour map in after this slot: keep the MatCap's own colour
            impl = impl + "  gkMc = clamp(mcCol, 0.0, 1.0); gkMcOn = true;\n"
            decl = decl + "\nbool gkMcOn = false;\nvec3 gkMc = vec3(0.0);\n"
        if self.split_on:
            impl = self._wrap_split(impl)
        for a in self.actors:
            sp = a.GetShaderProperty()
            sp.ClearAllFragmentShaderReplacements()
            a._mc_untint = False
            if getattr(a, "_unlit", False):
                continue
            a._mc_untint = untint
            if decl:                              # global declarations (e.g. the image table)
                sp.AddFragmentShaderReplacement(
                    "//VTK::Light::Dec", True, "//VTK::Light::Dec\n" + decl, False)
            sp.AddFragmentShaderReplacement("//VTK::Light::Impl", True, impl, False)
            cutout_attach(a)

    def _matcap_failed(self):
        """The GPU/driver rejected a MatCap shader: restore normal shading instead of a blank view."""
        for a in self.actors:
            try:
                a.GetShaderProperty().ClearAllFragmentShaderReplacements()
            except Exception:
                pass
            a._mc_untint = False
            try:
                cutout_attach(a)
            except Exception:
                pass
            a.GetProperty().SetRepresentationToSurface()
        self.mode = "surface"
        self.matcap_btn.setText("MatCap")
        self._split_sync()
        self.rw.Render()
        self.message.emit("That MatCap shader failed to compile on this GPU, so normal shading was "
                          "restored (details are in the VTK log in your temp folder)")

    def set_custom_matcap(self, spec: dict):
        """Called by the editor: store the custom MatCap and show it."""
        spec = copy.deepcopy(spec)
        try:
            parts = custom_matcap_parts(spec)
        except Exception as e:
            self.message.emit(f"Could not build that MatCap: {e}")
            return
        self.custom, self._custom_parts = spec, parts
        try:
            self.settings.setValue("custom_matcap", json.dumps(spec_to_preset(spec)))
        except Exception:
            pass
        if self.actors:
            self.matcap_idx = len(MATCAPS)
            self.set_mode("matcap", force=True)

    def matcap_editor(self):
        if self._editor is None:
            self._editor = MatCapEditor(None, self.custom if self.custom is not None else default_spec())
            self._editor.changed.connect(self.set_custom_matcap)
        return self._editor

    def open_matcap_editor(self):
        if not self.actors and self.custom is None:
            self.message.emit("Open a model first, then edit its MatCap")
        spec = self.custom if self.custom is not None else default_spec()
        self.matcap_editor().set_spec(spec)
        self.panel_requested.emit("matcap")
        if self.custom is None:
            self.set_custom_matcap(spec)

    # ----- material views (albedo / normals) -----------------------
    def set_view_channel(self, name: str):
        if name == "emissive" and self.actors and not self._has_emissive():
            self.message.emit("This model has no emissive map")
            return
        self.set_mode(name, force=True)
        label = dict(VIEW_CHANNELS).get(name, name)
        self.message.emit(f"View: {label}")

    def cycle_view_channel(self):
        """V: shaded -> albedo (no lighting) -> normals -> shaded."""
        order = [k for k, _l in VIEW_CHANNELS
                 if not k.startswith("lines_") and (k != "emissive" or self._has_emissive())]       # no Emissive stop without a map, no outline stops
        nxt = order[(order.index(self.mode) + 1) % len(order)] if self.mode in order else "albedo"
        self.set_view_channel(nxt)

    def _install_view_shader(self, mode: str):
        for a in self.actors:
            sp = a.GetShaderProperty()
            sp.ClearAllFragmentShaderReplacements()
            if getattr(a, "_unlit", False):
                continue
            sp.AddFragmentShaderReplacement("//VTK::Light::Impl", True, self._view_shader_code(mode), False)
            cutout_attach(a)

    def _view_shader_code(self, mode: str) -> str:
        code = VIEW_SHADERS[mode]
        if mode == "lines_fill":                  # a flat fill the colour of the background (the middle of a gradient)
            c1, c2 = self.renderer.GetBackground(), self.renderer.GetBackground2()
            c = [(c1[i] + c2[i]) / 2.0 if self.renderer.GetGradientBackground() else c1[i] for i in range(3)]
            code = code.replace("@FILL@", "vec3(%.4f, %.4f, %.4f)" % tuple(c))
        return code

    def _outline_follow(self, old: str, new: str):
        """Outline-only modes need the sharp edges: switch them on when entering, and off again on leaving if it was us."""
        if new.startswith("lines_"):
            if not self.sharp_on():
                self._outline_auto = True
                self.act_sharp.setChecked(True)
                self.message.emit("Sharp edges switched on for the outline view")
        elif old.startswith("lines_") and getattr(self, "_outline_auto", False):
            self._outline_auto = False
            self.act_sharp.setChecked(False)

    def _view_failed(self):
        self._clear_replacements()
        self.mode = "surface"
        self.matcap_btn.setText("MatCap")
        self.rw.Render()
        self.message.emit("This GPU rejected that view's shader, so normal shading was restored")

    # ----- transparency (the material's own by default) ---------------------------------
    def _tr_actors(self):
        return [a for a in self.actors if getattr(a, "_tr", None) is not None]

    def _has_transparency(self) -> bool:
        return any(a._tr.has_effect for a in self._tr_actors())

    def _sync_transp_action(self, on: bool):
        self.act_transp.blockSignals(True)
        self.act_transp.setChecked(bool(on))
        self.act_transp.blockSignals(False)

    def _apply_transparency(self):
        for a in self._tr_actors():
            a._tr.apply(a, solid=not self.transparent)
        self._glass_sync()
        self._emissive_flags(self.mode)
        for a in self.actors:
            cutout_attach(a)

    def _glass_sync(self):
        """Mark the see-through parts that get the Fresnel edge: the material's own transparency is on, the part is not a
        cut-out, it is lit (the code reads the view-space normal, which an unlit part does not have) and it does not glow
        (a flame or lamp card is seen by its own light; the rim made its far side an opaque pale disc)."""
        on = bool(getattr(self, "glass_edge", True)) and bool(self.transparent) and not getattr(self, "_glass_broken", False)
        for a in self.actors:
            t = getattr(a, "_tr", None)
            ok = (on and t is not None and t.has_effect and not t.cutout and not getattr(a, "_unlit", False)
                  and not self._uv_saved and a.GetProperty().GetLighting() and emissive_expr(a) is None)
            a._glass = bool(ok)
            if ok:
                a._glass_op = min(max(float(a.GetProperty().GetOpacity()), 0.0), 1.0)
                a.GetProperty().SetOpacity(1.0)             # the shader applies the part's own opacity (see GLASS_EDGE_CODE)
                a.SetForceTranslucent(True)
                a.SetForceOpaque(False)

    def set_glass_edge(self, on: bool):
        self.glass_edge = bool(on)
        self.settings.setValue("glass_edge", "true" if on else "false")
        self._glass_broken = False
        if self.actors:
            self._apply_transparency()
            self.rw.Render()
        if on and self.actors and not self._has_transparency():
            self.message.emit("This model has no transparent materials")

    # ----- emissive (the glow of lamps, screens, eyes) -------------------------------------------------
    def _has_emissive(self) -> bool:
        return any(emissive_expr(a) for a in self.actors)

    def _emissive_flags(self, mode: str):
        """Tell each actor how to treat its emissive map in `mode`: added to the shaded look (with the user's strength),
        shown alone in the Emissive view, and left out of every other mode (MatCap, wire, points, albedo, normals)."""
        add = bool(self.emissive_on and mode == "surface" and not self._emis_broken)
        only = bool(mode == "emissive" and not self._emis_broken)
        for a in self.actors:
            a._emis_k = float(self.emissive_strength) if add else 0.0
            a._emis_only = only

    def _emissive_refresh(self):
        self._emissive_flags(self.mode)
        for a in self.actors:
            cutout_attach(a)
        self.rw.Render()

    def _has_vertex_tint(self) -> bool:
        return any(getattr(a, "_vcol", False) for a in self.actors)

    def _apply_vertex_tint(self):
        """Show or hide the vertex colours of parts that also have a colour map (glTF COLOR_0 multiplied into the texture)."""
        for a in self.actors:
            if getattr(a, "_vcol", False):
                m = a.GetMapper()
                if m is not None:
                    m.SetScalarVisibility(bool(self.vertex_tint))

    def set_matcap_tint(self, on: bool):
        self.matcap_tint = bool(on)
        self.settings.setValue("matcap_tint", "true" if on else "false")
        if self.mode == "matcap" and self.actors:
            self.set_mode("matcap", force=True)
        self.message.emit("MatCap tinted by the colour map" if on else "MatCap shows the pure material (colour map ignored)")

    def set_vertex_tint(self, on: bool):
        self.vertex_tint = bool(on)
        self.settings.setValue("vertex_tint", "true" if on else "false")
        if self.actors and not self._has_vertex_tint():
            self.message.emit("This model has no vertex colours on textured parts")
            return
        self.message.emit("Vertex colours on textured parts: on (multiplied into the colour map)" if on
                          else "Vertex colours on textured parts: off (the colour map alone)")
        self._apply_vertex_tint()
        self.rw.Render()

    def set_emissive(self, on: bool):
        self.emissive_on = bool(on)
        self.settings.setValue("emissive_on", "true" if on else "false")
        if self.actors and not self._has_emissive():
            self.message.emit("This model has no emissive map")
        else:
            self.message.emit("Emissive glow: on" if on else "Emissive glow: off")
        self._emissive_refresh()

    def set_emissive_strength(self, k: float):
        self.emissive_strength = float(k)
        self.settings.setValue("emissive_strength", float(k))
        if self.actors:
            self.message.emit(f"Emissive strength: {k:g}x")
            self._emissive_refresh()

    def toggle_transparency(self):
        """T: switch between solid and the material's own transparency."""
        if not self.actors:
            return
        if not self._has_transparency():
            self.message.emit("This model has no transparent materials")
            return
        self.act_transp.toggle()

    def set_transparency(self, on: bool):
        if not self._has_transparency():
            self._sync_transp_action(False)
            self.message.emit("This model has no transparent materials")
            return
        self.transparent = bool(on)
        self.settings.setValue("transparency_on", "true" if on else "false")
        self._apply_transparency()
        self.rw.Render()
        self.message.emit("Transparency: respecting the material (may look rough where layers overlap)"
                          if on else "Transparency: off (solid)")
