"""Side-by-side compare: this viewer is the second pane and follows the look of the first."""

from __future__ import annotations

import copy
import json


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
                round(float(src.fov), 3), bool(cam.GetParallelProjection()), bool(src.info_on))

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
        self._env_refresh()                       # sky, lights, shadow and the shader of the normal view
        if src.mode != old_mode or self.matcap_idx != old_idx or (src.mode == "matcap" and self.custom is not old_custom):
            self.set_mode(src.mode, force=True)
        else:
            self.rw.Render()
