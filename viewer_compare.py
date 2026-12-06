"""Side-by-side compare: this viewer is the second pane and follows the look of the first."""

from __future__ import annotations

import copy
import json

from formats import cutout_attach
from viewer_helpers import BLOOM_SIZES, BLOOM_STRENGTHS, EMISSIVE_STRENGTHS


class CompareMixin:
    """Methods of Viewer: Side-by-side compare: this viewer is the second pane and follows the look of the first"""

    # ----- side-by-side compare: this viewer is the second pane and copies the look of the first --------
    @staticmethod
    def _look_key(src) -> tuple:
        cam = src.renderer.GetActiveCamera()
        try:
            custom = json.dumps(src.custom, sort_keys=True, default=str)
        except Exception:
            custom = repr(src.custom)
        return (src.mode, src.matcap_idx, custom, json.dumps(src.env, sort_keys=True, default=str), src.bg_idx,
                str(src.settings.value("bg_custom", "")), src.grid_on, src.edges_on, src.axes_on, src.transparent,
                round(float(src.fov), 3), bool(cam.GetParallelProjection()), bool(src.info_on),
                bool(src.emissive_on), round(float(src.emissive_strength), 3), bool(src.vertex_tint), bool(getattr(src, "matcap_tint", False)), bool(src.ao_map_on),
                bool(src.bloom_on), round(float(src.bloom_strength), 3), round(float(src.bloom_size), 3),
                bool(src.fxaa_on), bool(src.line_smooth_on))

    def follow(self, src, force: bool = False):
        """Copy how `src` is shown (shading, MatCap, environment, background, grid, edges, transparency, lens) onto
        this model. Does nothing if that has not changed since the last call."""
        key = self._look_key(src)
        if not self.actors or (key == self._followed and not force):
            return
        self._followed = key
        if self.info_on != bool(src.info_on):                 # the model info panel is shown or hidden on both sides
            self.info_on = bool(src.info_on)
            self.act_info.blockSignals(True)
            self.act_info.setChecked(self.info_on)
            self.act_info.blockSignals(False)
            self._update_info()
        old_mode, old_idx, old_custom = self.mode, self.matcap_idx, self.custom
        if bool(self.vertex_tint) != bool(src.vertex_tint):
            self.vertex_tint = bool(src.vertex_tint)
            self.act_vtint.blockSignals(True)
            self.act_vtint.setChecked(self.vertex_tint)
            self.act_vtint.blockSignals(False)
            self._apply_vertex_tint()
        if bool(self.matcap_tint) != bool(getattr(src, "matcap_tint", False)):
            self.matcap_tint = bool(getattr(src, "matcap_tint", False))
            self.act_mctint.blockSignals(True)
            self.act_mctint.setChecked(self.matcap_tint)
            self.act_mctint.blockSignals(False)
        if bool(self.ao_map_on) != bool(src.ao_map_on):
            self.ao_map_on = bool(src.ao_map_on)
            self.act_aomap.blockSignals(True)
            self.act_aomap.setChecked(self.ao_map_on)
            self.act_aomap.blockSignals(False)                # the environment refresh below re-installs the shader
        glow_changed = (bool(self.emissive_on) != bool(src.emissive_on)
                        or abs(float(self.emissive_strength) - float(src.emissive_strength)) > 1e-6)
        if glow_changed:                                      # the emissive glow and its strength follow the first pane
            self.emissive_on, self.emissive_strength = bool(src.emissive_on), float(src.emissive_strength)
            self.act_emissive.blockSignals(True)
            self.act_emissive.setChecked(self.emissive_on)
            self.act_emissive.blockSignals(False)
            for ea in self.m_emissive.actions():
                ea.blockSignals(True)
                ea.setChecked(any(abs(k - self.emissive_strength) < 1e-6 and ea.text() == name
                                  for name, k in EMISSIVE_STRENGTHS))
                ea.blockSignals(False)
        if (bool(self.fxaa_on), bool(self.line_smooth_on)) != (bool(src.fxaa_on), bool(src.line_smooth_on)):
            self.fxaa_on, self.line_smooth_on = bool(src.fxaa_on), bool(src.line_smooth_on)    # follow the first pane, without saving
            self.renderer.SetUseFXAA(self.fxaa_on)
            self.rw.SetLineSmoothing(self.line_smooth_on)
            for act, on in ((self.act_fxaa, self.fxaa_on), (self.act_linesm, self.line_smooth_on)):
                act.blockSignals(True)
                act.setChecked(on)
                act.blockSignals(False)
        if (bool(self.bloom_on), self.bloom_strength, self.bloom_size) != (bool(src.bloom_on), src.bloom_strength, src.bloom_size):
            self.bloom_on, self.bloom_strength, self.bloom_size = bool(src.bloom_on), float(src.bloom_strength), float(src.bloom_size)
            self.act_bloom.blockSignals(True)
            self.act_bloom.setChecked(self.bloom_on)             # the halo follows the first pane (it shows once the view rests)
            self.act_bloom.blockSignals(False)
            for menu, table, cur in ((self.m_bloom_strength, BLOOM_STRENGTHS, self.bloom_strength), (self.m_bloom_size, BLOOM_SIZES, self.bloom_size)):
                for ba in menu.actions():
                    ba.blockSignals(True)
                    ba.setChecked(any(abs(k - cur) < 1e-6 and ba.text() == name for name, k in table))
                    ba.blockSignals(False)
        self.custom, self._custom_parts = src.custom, src._custom_parts
        self.matcap_idx = src.matcap_idx
        self.env = copy.deepcopy(src.env)
        self.grid_on, self.edges_on, self.axes_on = src.grid_on, src.edges_on, src.axes_on
        for flag, on in ((self.act_grid, src.grid_on), (self.act_edges, src.edges_on), (self.act_axes, src.axes_on)):
            flag.blockSignals(True)
            flag.setChecked(bool(on))
            flag.blockSignals(False)
        self._sync_env_action()
        self._sync_axes()
        self.set_background(src.bg_idx, announce=False)
        self.transparent = src.transparent
        self._sync_transp_action(self.transparent)
        if self.actors:
            self._apply_transparency()
        want_ortho = bool(src.renderer.GetActiveCamera().GetParallelProjection())
        if want_ortho != bool(self.renderer.GetActiveCamera().GetParallelProjection()):
            self.act_ortho.blockSignals(True)
            self.act_ortho.setChecked(want_ortho)
            self.act_ortho.blockSignals(False)
            self.set_ortho(want_ortho)
        if abs(float(src.fov) - float(self.fov)) > 1e-6 and not want_ortho:
            self.set_fov(src.fov)
        self._sync_ground()
        self._apply_edges()
        if glow_changed:
            self._emissive_flags(self.mode)
            for a in self.actors:
                cutout_attach(a)
        self._env_refresh()                       # sky, lights, shadow and the shader of the normal view
        if src.mode != old_mode or self.matcap_idx != old_idx or (src.mode == "matcap" and self.custom is not old_custom):
            self.set_mode(src.mode, force=True)
        else:
            self.rw.Render()
