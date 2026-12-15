"""Environment lighting: sky, sun, panorama reflections, skybox, blob shadow, floor and the presets."""

from __future__ import annotations

import json
import math
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from environment import (takes_albedo_here, blob_texture_array, clean_env, dir_to_azel, ENV_BUILTIN_PRESETS, ENV_DEFAULTS,
    env_shader_code, EnvironmentPanel, floor_texture_array, frame_to_world, numpy_to_vtk_image, pano_available,
    pano_frame_matrix, panorama_thumbnail, prepare_panorama, read_panorama, reproject_panorama, sky_actor_matrix,
    SKY_TEX_W, sun_dir_frame)
import ground_material
from viewer_helpers import BLOB_DROP, FLOOR_DROP
from formats import _log_size, _mapper_data, _shader_error_since, cutout_attach, has_base_texture, takes_reflection_map
from pathlib import Path
from procedural_pano import PROC_PREFIX
from vtkmodules.vtkCommonMath import vtkMatrix4x4
from vtkmodules.vtkFiltersSources import vtkPlaneSource
from vtkmodules.vtkRenderingCore import vtkActor, vtkLight, vtkPolyDataMapper, vtkSkybox, vtkTexture


class EnvironmentMixin:
    """Methods of Viewer: Environment lighting: sky, sun, panorama reflections, skybox, blob shadow, floor and the presets"""

    # ----- environment: sky, hemispheric lighting, sun, blob shadow ---------
    def _env_on(self, flag: str) -> bool:
        return bool(self.env.get("enabled") and self.env.get(flag))

    def _sun_frame_dir(self):
        return sun_dir_frame(math.radians(self.env["sun_az"]), math.radians(self.env["sun_el"]))

    def _pbr_wanted(self) -> bool:
        return bool(self.env.get("pbr") and not getattr(self, "_pbr_broken", False))

    @staticmethod
    def _pbr_values(a):
        """(metallic, roughness) for one actor: the glTF material if it has one, else a plain non-metal
        whose roughness follows the Phong specular power."""
        v = getattr(a, "_pbr_raster", None) or getattr(a, "_pbr", None)      # a default material may blur the plain views more
        if v:
            return v
        try:
            power = float(a.GetProperty().GetSpecularPower())
        except Exception:
            power = 30.0
        return (0.0, min(1.0, max(0.35, math.sqrt(2.0 / (power + 2.0)))))

    def _current_env_code(self, a=None) -> str:
        """The environment shader; with an actor, in the PBR form for that actor's material when PBR is on."""
        if not self._env_on("lighting"):
            return ""
        if a is not None and getattr(a, "_unlit", False):
            return ""                                 # lines only: no normals, so no lighting shader can be built for it
        if a is not None and id(a) in getattr(self, "_uv_saved", {}):
            return ""                                 # a heatmap is showing: plain colours, no reflections or shading
        pbr = self._pbr_values(a) if (a is not None and self._pbr_wanted()) else None
        sh = None
        p = self._pano
        if p is not None and p.get("sh") is not None and (self.env.get("pano_light", 0) > 0 or pbr is not None):
            sh = (p["sh"], pano_frame_matrix(self.up_axis, self.env["yaw"]), p.get("sh_rad"))
        tex = bool(pbr is not None and sh is not None and self._refl_wanted() and self._takes_refl(a))
        mr = self._mr_of(a) if pbr is not None else None
        return env_shader_code(self.env, self._sun_frame_dir(), self._env_view_locked, self._ao_wanted(),
                               sh, self.up_axis, pbr, tex, mr, self._ao_map_of(a),
                               getattr(a, "_ao_xf", None), getattr(a, "_mr_xf", None), self._albedo_here(a, pbr))

    def _albedo_here(self, a, pbr) -> bool:
        """The shader reads this actor's colour texture itself (so reflections are not tinted and darkened by it)."""
        return bool(a is not None and pbr is not None and not self._env_view_locked and not getattr(self, "_albedo_broken", False)
                    and has_base_texture(a))

    def _ao_map_of(self, a) -> float:
        """Strength of this actor's ambient occlusion map when the shader may use it (0 = not): the map is a property texture
        'aoTex', the mesh has texture coordinates, and the switch is on."""
        if a is None or not self.ao_map_on or self._aomap_broken or self._env_view_locked:
            return 0.0
        try:
            pd = _mapper_data(a.GetMapper())
            if pd is None or pd.GetPointData().GetTCoords() is None or a.GetProperty().GetTexture("aoTex") is None:
                return 0.0
        except Exception:
            return 0.0
        return float(getattr(a, "_ao_k", 1.0))

    def _has_ao_map(self) -> bool:
        return any(a.GetProperty().GetTexture("aoTex") is not None for a in self.actors)

    def set_ao_map(self, on: bool):
        self.ao_map_on = bool(on)
        self.settings.setValue("ao_map_on", "true" if on else "false")
        if self.actors and not self._has_ao_map():
            self.message.emit("This model has no ambient occlusion map")
        else:
            self.message.emit("Ambient occlusion map: on (darkens the ambient light)" if on else "Ambient occlusion map: off")
        self._env_refresh()

    def _mr_of(self, a):
        """(metallic, roughness) factors when this actor's metallic-roughness map can be read per pixel, else None."""
        mr = getattr(a, "_pbr_map", None)
        if mr is None or getattr(self, "_mr_broken", False) or self._env_view_locked:
            return None
        pd = _mapper_data(a.GetMapper())
        try:
            if pd is None or pd.GetPointData().GetTCoords() is None or a.GetProperty().GetTexture("materialTex") is None:
                return None
        except Exception:
            return None
        return mr

    # ----- panorama reflections: a small mipmapped copy of the panorama, attached to each actor as 'gkRefl' -----
    REFL_NAME = "gkRefl"

    def _refl_wanted(self) -> bool:
        p = self._pano
        return bool(self._pbr_wanted() and p is not None and p.get("refl") is not None
                    and not self._env_view_locked and not getattr(self, "_refl_broken", False))

    @staticmethod
    def _takes_refl(a) -> bool:
        return a is None or takes_reflection_map(a)

    def _sync_refl_tex(self):
        """Build (or refresh) the reflection texture when a panorama is loaded. About 0.5 MB, built once per panorama."""
        p = self._pano
        if p is None or p.get("refl") is None:
            return
        if getattr(self, "_refl_for", None) is p and self._refl_tex is not None:
            return
        if self._refl_tex is None:
            self._refl_tex = vtkTexture()
            self._refl_tex.InterpolateOn()
            self._refl_tex.MipmapOn()
            self._refl_tex.SetColorModeToDirectScalars()
        self._refl_tex.SetInputData(numpy_to_vtk_image(p["refl"]))
        self._refl_tex.Modified()
        self._refl_for = p

    def _env_code_all(self) -> str:
        """Every actor's environment shader joined: changes whenever any actor would need a new one."""
        if not self.actors:
            return self._current_env_code()
        codes = [self._current_env_code(a) for a in self.actors]
        return "\n//--\n".join(codes) if any(codes) else ""      # "" = no environment shader at all

    def _install_env(self):
        code = self._env_code_all()
        ao = self._ao_wanted()
        if ao:
            self._ao_update()
        refl = bool(code) and self._refl_wanted()
        if refl:
            self._sync_refl_tex()
        for a in self.actors:
            sp = a.GetShaderProperty()
            sp.ClearAllFragmentShaderReplacements()
            self._ao_detach(a)
            try:
                if refl and self._refl_tex is not None and self._takes_refl(a):
                    a.GetProperty().SetTexture(self.REFL_NAME, self._refl_tex)
                else:
                    a.GetProperty().RemoveTexture(self.REFL_NAME)
            except Exception:
                pass
            own = self._current_env_code(a)
            if own:                               # never install an empty replacement: it would delete the lighting
                sp.AddFragmentShaderReplacement("//VTK::Light::Impl", True, own, False)
                if self._pbr_wanted() and takes_albedo_here(self.env, self._pbr_values(a), self._albedo_here(a, self._pbr_values(a))):
                    sp.AddFragmentShaderReplacement("//VTK::TCoord::Impl", True, "\n", False)     # the shader applied the colour map itself
            cutout_attach(a)
            if ao:
                self._ao_attach(a)
        self._env_code = code

    def _sync_env_lights(self, mode=None):
        """Three scene lights carry 'world up', 'the sun' and 'world +X' into the shader (surface mode only,
        so every other mode keeps VTK's normal headlight)."""
        mode = mode or self.mode
        if mode == "matcap" and self.split_on:
            mode = "surface"                      # the 'normal' half of a split needs the scene lights
        want = (self._env_on("lighting") and mode == "surface" and bool(self.actors)
                and not self._env_view_locked)
        if want:
            if self._env_lights is None:
                self._env_lights = (vtkLight(), vtkLight(), vtkLight())
                for light in self._env_lights:
                    light.SetLightTypeToSceneLight()
                    light.SetPositional(False)
                    light.SetFocalPoint(0.0, 0.0, 0.0)
            up_l, sun_l, x_l = self._env_lights
            x_l.SetPosition(1.0, 0.0, 0.0)             # only its direction is used (panorama light)
            x_l.SetColor(0.3, 0.3, 0.3)
            x_l.SetIntensity(1.0)
            up_l.SetPosition(*((0.0, 0.0, 1.0) if self.up_axis == "Z" else (0.0, 1.0, 0.0)))
            up_l.SetColor(*[v * 0.3 for v in self.env["sky"]])
            sun_l.SetPosition(*[float(x) for x in frame_to_world(self._sun_frame_dir(), self.up_axis)])
            sun_l.SetColor(*self.env["sun_color"])
            sun_l.SetIntensity(self.env["sun_int"])
            if not self._env_lights_added:
                self.renderer.RemoveAllLights()
                self.renderer.AutomaticLightCreationOff()
                self.renderer.AddLight(up_l)
                self.renderer.AddLight(sun_l)
                self.renderer.AddLight(x_l)
                self._env_lights_added = True
        elif self._env_lights_added:
            for light in self._env_lights:
                self.renderer.RemoveLight(light)
            self.renderer.AutomaticLightCreationOn()
            self._env_lights_added = False

    def _pano_preview(self):
        """A small preview of the loaded panorama for the Environment panel (cached per file)."""
        if self._pano is None:
            return None
        if self._thumb_key != self._pano_path:
            self._thumb, self._thumb_key = panorama_thumbnail(self._pano["disp"]), self._pano_path
        return self._thumb

    def _ensure_pano(self):
        before = self._pano_path
        self._ensure_pano_inner()
        if self._pano_path != before and self._env_panel is not None:
            self._env_panel.set_pano_path(self._pano_path)       # keep the panel's name and greyed sliders right

    def _ensure_pano_inner(self):
        path = self.env.get("path") or ""
        if not path and self._pano_path:
            self._pano, self._pano_path, self._sky_key = None, "", None
            return
        if path and path != self._pano_path:
            if pano_available(path):
                try:
                    self._pano = prepare_panorama(read_panorama(path))
                    self._pano_path = path
                    self._sky_key = None
                    return
                except Exception as e:
                    self.message.emit(f"Could not load the panorama: {e}")
            self.env["path"] = ""
            self._pano, self._pano_path, self._sky_key = None, "", None

    def _sky_actor_matrix(self) -> vtkMatrix4x4:
        """The skybox actor's own transform carries the up-axis and yaw turn now (see sky_actor_matrix): a 3x3 of
        arithmetic every frame, instead of the image resample + fresh GPU upload _sync_skybox used to redo on every
        turntable step while the sky turns with the camera -- confirmed as the actual cost (independent of the
        panorama's resolution), since a texture swap makes some GPU drivers rebuild the texture object from scratch."""
        r = sky_actor_matrix(self.up_axis, self.env["yaw"])
        m = vtkMatrix4x4()
        for i in range(3):
            for j in range(3):
                m.SetElement(i, j, float(r[i, j]))
        return m

    def _sync_skybox(self):
        want = self._env_on("skybox") and self._pano is not None
        if want:
            blur = float(self.env.get("sky_blur", 0.0))      # blur = a smaller texture, smoothly enlarged
            ow = max(64, int(SKY_TEX_W * (1.0 - 0.94 * blur)) // 2 * 2)
            key = (self._pano_path, ow)               # the texture no longer bakes in up-axis or yaw -- just the
            if key != self._sky_key:                  # panorama resized, which only needs redoing when those change
                arr = reproject_panorama(self._pano["disp"], "Y", 0.0, ow)
                # reuse the same vtkImageData (and so the same GPU texture object) where the size hasn't changed,
                # rather than handing the texture a new one every time -- see numpy_to_vtk_image.
                self._sky_img = numpy_to_vtk_image(arr, reuse=self._sky_img)
                if self._sky_tex is None:
                    self._sky_tex = vtkTexture()
                    self._sky_tex.InterpolateOn()
                    self._sky_tex.MipmapOn()
                    self._sky_tex.SetColorModeToDirectScalars()
                    self._sky_tex.SetInputData(self._sky_img)
                    self._skybox = vtkSkybox()
                    self._skybox.SetProjectionToSphere()
                    self._skybox.SetTexture(self._sky_tex)
                    self._skybox.UseBoundsOff()          # never let the sky affect camera framing
                self._sky_tex.Modified()
                self._sky_key = key
            self._skybox.SetUserMatrix(self._sky_actor_matrix())
            if not self._sky_added:
                self.renderer.AddActor(self._skybox)
                self._sky_added = True
        elif self._sky_added:
            self.renderer.RemoveActor(self._skybox)
            self._sky_added = False

    def _remove_shadow(self):
        if self._blob_added:
            self.renderer.RemoveActor(self._blob)
            self._blob_added = False

    def _sync_shadow(self):
        """A soft dark blob on a plane under the model: no shadow map, no extra render pass."""
        if not (self._env_on("shadow") and self.actors):
            self._remove_shadow()
            return
        bb = self._model_bb()                              # one walk of the actors, shared by both bounds below
        lo, hi = self._model_bounds(bb)
        ext = np.maximum(hi - lo, 1e-9)
        ctr = (lo + hi) / 2
        z_up = self.up_axis == "Z"
        h0, h1, vax = (0, 1, 2) if z_up else (0, 2, 1)
        ground = self._ground_level(bb) - BLOB_DROP * float(ext.max())
        r0 = 0.5 * ext[h0] * 1.15 * self.env["shadow_size"]
        r1 = 0.5 * ext[h1] * 1.15 * self.env["shadow_size"]
        sun = frame_to_world(self._sun_frame_dir(), self.up_axis)
        sh = np.array([sun[h0], sun[h1]])
        n = float(np.linalg.norm(sh))
        off = (-(sh / n) * min(0.35 * ext[vax] * n, 0.5 * max(r0, r1))) if n > 1e-6 else np.zeros(2)
        c0, c1 = ctr[h0] + off[0], ctr[h1] + off[1]
        if self._blob is None:
            self._blob_src = vtkPlaneSource()
            m = vtkPolyDataMapper()
            m.SetInputConnection(self._blob_src.GetOutputPort())
            tex = vtkTexture()
            tex.SetInputData(numpy_to_vtk_image(blob_texture_array()))
            tex.SetColorModeToDirectScalars()
            tex.InterpolateOn()
            tex.RepeatOff()
            tex.EdgeClampOn()
            self._blob = vtkActor()
            self._blob.SetMapper(m)
            self._blob.SetTexture(tex)
            self._blob.GetProperty().LightingOff()
            self._blob.GetProperty().BackfaceCullingOn()    # only visible from above
            self._blob.UseBoundsOff()
            self._blob.SetPickable(False)
        if z_up:
            o, p1, p2 = (c0 - r0, c1 - r1, ground), (c0 + r0, c1 - r1, ground), (c0 - r0, c1 + r1, ground)
        else:
            o, p1, p2 = (c0 - r0, ground, c1 - r1), (c0 - r0, ground, c1 + r1), (c0 + r0, ground, c1 - r1)
        self._blob_src.SetOrigin(*o)
        self._blob_src.SetPoint1(*p1)
        self._blob_src.SetPoint2(*p2)
        self._blob_src.Update()
        self._blob.GetProperty().SetOpacity(self.env["shadow_opacity"])
        if not self._blob_added:
            self.renderer.AddActor(self._blob)
            self._blob_added = True

    # ----- ground floor: a flat disc in the panorama's average floor colour, fading out at the rim -----
    def _remove_floor(self):
        if self._floor_added:
            self.renderer.RemoveActor(self._floor)
            self._floor_added = False

    def _floor_color(self):
        own = ground_material.color_override(self.env)          # the ground material's colour, when it has one
        if own is not None:
            return own
        info = (self._pano or {}).get("info") or {}
        c = info.get("floor") if self._pano is not None else None
        return [float(x) for x in (c if c is not None else self.env["ground"])]

    def _sync_floor(self):
        if not (self._env_on("floor") and self.actors):
            self._remove_floor()
            return
        lo, hi = self._model_bounds()
        ext = np.maximum(hi - lo, 1e-9)
        z_up = self.up_axis == "Z"
        h0, h1, vax = (0, 1, 2) if z_up else (0, 2, 1)
        big = float(ext.max())
        r = 3.0 * big * float(self.env.get("floor_size", 1.0))
        c0, c1 = (lo[h0] + hi[h0]) / 2, (lo[h1] + hi[h1]) / 2
        self._floor_ground = self._ground_level()
        g = self._floor_ground - FLOOR_DROP * big       # below the grid and the shadow blob
        if self._floor is None:
            self._floor_src = vtkPlaneSource()
            m = vtkPolyDataMapper()
            m.SetInputConnection(self._floor_src.GetOutputPort())
            self._floor_tex = vtkTexture()
            self._floor_tex.SetColorModeToDirectScalars()
            self._floor_tex.InterpolateOn()
            self._floor_tex.RepeatOff()
            self._floor_tex.EdgeClampOn()
            self._floor = vtkActor()
            self._floor.SetMapper(m)
            self._floor.SetTexture(self._floor_tex)
            self._floor.GetProperty().LightingOff()
            self._floor.GetProperty().BackfaceCullingOn()    # invisible from below
            self._floor.SetPickable(False)
        col = tuple(round(x, 3) for x in self._floor_color())
        if col != self._floor_key:
            self._floor_tex.SetInputData(numpy_to_vtk_image(floor_texture_array(col)))
            self._floor_tex.Modified()
            self._floor_key = col
        if z_up:
            o, p1, p2 = (c0 - r, c1 - r, g), (c0 + r, c1 - r, g), (c0 - r, c1 + r, g)
        else:
            o, p1, p2 = (c0 - r, g, c1 - r), (c0 - r, g, c1 + r), (c0 + r, g, c1 - r)
        self._floor_src.SetOrigin(*o)
        self._floor_src.SetPoint1(*p1)
        self._floor_src.SetPoint2(*p2)
        self._floor_src.Update()
        if not self._floor_added:
            # translucent props draw in the order they were added: the floor goes first, under the grid and the shadow
            again = [(a, f) for a, f in ((self._grid, "_grid_added"), (self._blob, "_blob_added"))
                     if a is not None and getattr(self, f)]
            for a, _f in again:
                self.renderer.RemoveActor(a)
            self.renderer.AddActor(self._floor)
            self._floor_added = True
            for a, _f in again:
                self.renderer.AddActor(a)

    def _sync_background(self):
        """A colour-only environment can tint the background with a sky gradient."""
        if self._env_on("gradient_bg") and not self._sky_added:
            self.renderer.SetBackground(*self.env["equator"])
            self.renderer.SetBackground2(*self.env["sky"])
            self.renderer.SetGradientBackground(True)
            self._bg_from_env = True
            if self.mode == "lines_fill" and self.actors:
                self._install_view_shader("lines_fill")      # the fill follows the background
            self._style_axes()
        elif self._bg_from_env:
            self._bg_from_env = False
            self.set_background(self.bg_idx, announce=False)

    def apply_builtin_preset(self, name: str):
        ov = ENV_BUILTIN_PRESETS.get(name)
        if ov is None:
            return
        self._preset_idx = list(ENV_BUILTIN_PRESETS).index(name)
        keep = {k: self.env.get(k, ENV_DEFAULTS[k])
                for k in ("fake_ao", "ao_strength", "floor_material", "floor_rough", "floor_reflect", "floor_color")}
        self.apply_environment_preset(clean_env({**ENV_DEFAULTS, **keep, **ov, "path": ""}), "", name)
        if ov.get("pano_proc"):                     # every preset has a panorama drawn in code (procedural_pano.py)
            self.load_panorama(PROC_PREFIX + name)  # fits the lighting to it
            if ov.get("keep_sun"):                  # ...but this preset's sun is as the preset says, not as fitted to the brightest spot
                self.env.update(sun_az=float(ov["sun_az"]), sun_el=float(ov["sun_el"]), sun_int=float(ov["sun_int"]))
                self._save_env()
                if self._env_panel is not None:
                    self._env_panel.set_env(self.env, self._pano_path)
                self._env_refresh()
            self.message.emit(f"Lighting preset: {name}")

    def cycle_lighting_preset(self):
        names = list(ENV_BUILTIN_PRESETS)
        self.apply_builtin_preset(names[(self._preset_idx + 1) % len(names)])

    def _rotate_lighting(self, dx: float):
        _x0, az0, yaw0 = self._light_drag
        deg = dx * 0.4
        self.env["sun_az"] = (az0 + deg + 180.0) % 360.0 - 180.0
        if self._pano is not None:                         # the sky turns with the sun
            self.env["yaw"] = (yaw0 + deg + 180.0) % 360.0 - 180.0
        self._sync_skybox()                                 # just a matrix update now, however fast the mouse moves
        self._sync_shadow()
        self._sync_env_lights()
        self.rw.Render()

    def _finish_lighting_drag(self):
        self._light_drag = None
        self._sync_skybox()
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, self._pano_path)
        self.rw.Render()

    def _sync_env_scene(self):
        if self.env["enabled"]:
            self._ensure_pano()
        self._sync_skybox()
        self._sync_background()
        self._sync_floor()
        self._sync_shadow()
        self._sync_ground()
        self._sync_env_lights()

    def _env_refresh(self):
        """Bring sky, shadow, lights and shader in line with self.env."""
        self._sync_env_scene()
        if self.mode == "surface" and self._env_code_all() != self._env_code:
            self.set_mode("surface")              # reinstalls (or removes) the shader and renders
        elif self._split_visible():
            self._split_request_rebake()          # the 'normal' half follows the environment
            self.rw.Render()
        else:
            self.rw.Render()

    def _env_failed(self):
        """The environment shader didn't compile: drop the occlusion map first, then the panorama reflections, then PBR, then Fake AO, then follow the camera instead, then switch off."""
        if self.ao_map_on and not self._aomap_broken and any(self._ao_map_of(a) for a in self.actors):
            self._aomap_broken = True
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected the ambient occlusion map, so it is not used")
                return
        if self._pbr_wanted() and not getattr(self, "_albedo_broken", False) and any(
                self._albedo_here(a, self._pbr_values(a)) for a in self.actors):
            self._albedo_broken = True
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected reading the colour map in the PBR shader, so reflections are tinted by it")
                return
        if self._pbr_wanted() and not self._mr_broken and any(self._mr_of(a) for a in self.actors):
            self._mr_broken = True
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected the per-pixel material maps, so PBR uses one value per material")
                return
        if self._refl_wanted():
            self._refl_broken = True
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected the panorama reflections, so PBR uses the soft sky instead")
                return
        if self._pbr_wanted():
            self._pbr_broken = True
            self.env["pbr"] = False
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected the PBR look, so it was switched off")
                if self._env_panel is not None:
                    self._env_panel.set_env(self.env)
                return
        if self._ao_wanted():
            self._ao_broken = True
            self._ao_on = True
            for a in self.actors:
                self._ao_detach(a)
            self._ao_on = False
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("This GPU rejected Fake AO, so it was switched off")
                if self._env_panel is not None:
                    self._env_panel.set_env(self.env)
                return
        if not self._env_view_locked:
            self._env_view_locked = True
            self._sync_env_lights()
            after = _log_size()
            try:
                self._install_env()
                self.rw.Render()
            except Exception:
                pass
            if not _shader_error_since(after):
                self.message.emit("Environment lighting is following the camera on this GPU")
                return
        self.env["lighting"] = False
        self._clear_replacements()
        self._env_code = ""
        self._sync_env_lights()
        self.rw.Render()
        gpu = self._perf_gpu()
        from formats import log_note
        log_note(f"environment shader rejected on {gpu}; file: {self.path or '?'}")
        self.message.emit(f"This GPU ({gpu}) rejected the environment shader, so environment lighting was "
                          "switched off (details are in gleek3deek_vtk.log in your temp folder)")
        if self._env_panel is not None:
            self._env_panel.set_env(self.env)

    def _save_env(self):
        try:
            self.settings.setValue("environment", json.dumps(self.env))
        except Exception:
            pass

    def apply_environment(self, env: dict):
        """From the panel: adopt the new settings (the panorama path is managed by the viewer)."""
        path = self.env.get("path", "")
        self.env = clean_env(env)
        self.env["path"] = path
        self._sync_env_action()
        self._save_env()
        self._env_refresh()

    def _sync_env_action(self):
        self.act_env.blockSignals(True)
        self.act_env.setChecked(bool(self.env["enabled"]))
        self.act_env.blockSignals(False)

    def set_environment_enabled(self, on: bool):
        self.env["enabled"] = bool(on)
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, self._pano_path)
        self._env_refresh()
        self.message.emit("Environment: on" if on else "Environment: off")

    def toggle_environment(self):
        self.act_env.toggle()

    def load_panorama(self, path: str):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pano = prepare_panorama(read_panorama(path))
        except Exception as e:
            self.message.emit(f"Could not load the panorama: {e}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self._pano, self._pano_path, self._sky_key = pano, path, None
        self.env["path"] = path
        self.env["enabled"] = True
        self._env_view_locked = False
        self.fit_to_panorama(announce=False)
        self.message.emit(f"Panorama loaded: {Path(path).name} (lighting fitted to it)")

    def set_ground_material(self, material=None, rough=None, reflect=None, color=None):
        """The ground floor's material (render command, AI tools): a preset name (see ground_material.py), then any of roughness,
        reflectivity (0..1) and colour (r, g, b) on top of it. Raises ValueError for an unknown preset."""
        if material is not None:
            ground_material.apply_material(self.env, ground_material.resolve(material))
        if rough is not None:
            self.env["floor_rough"] = min(1.0, max(0.0, float(rough)))
        if reflect is not None:
            self.env["floor_reflect"] = min(1.0, max(0.0, float(reflect)))
        if color is not None:
            self.env["floor_color"] = ground_material.clean_color(color)
        self.env["floor_material"] = ground_material.preset_for(self.env)
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, self._pano_path)
        self._env_refresh()

    def fit_to_panorama(self, announce: bool = True):
        if self._pano is None:
            self.message.emit("Load a panorama first")
            return
        info = self._pano["info"]
        az, el = dir_to_azel(info["sun_dir"])
        self.env.update(sky=info["sky"], equator=info["equator"], ground=info["ground"],
                        sun_color=info["sun_color"], sun_int=info["sun_int"],
                        sun_az=(az + self.env["yaw"] + 180.0) % 360.0 - 180.0,
                        sun_el=min(90.0, max(-10.0, el)))
        self._sync_env_action()
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, self._pano_path)
        self._env_refresh()
        if announce:
            self.message.emit("Lighting fitted to the panorama")

    def clear_panorama(self):
        self.env["path"] = ""
        self._pano, self._pano_path, self._sky_key = None, "", None
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, "")
        self._env_refresh()

    def apply_environment_preset(self, env: dict, missing: str = "", name: str = "Environment"):
        """A preset replaces the colours, sun, shadow and (if found) the panorama."""
        self.env = clean_env(env)
        self.env["enabled"] = True
        self._env_view_locked = False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._env_refresh()                   # loads the panorama if the preset names one
        finally:
            QApplication.restoreOverrideCursor()
        self._sync_env_action()
        self._save_env()
        if self._env_panel is not None:
            self._env_panel.set_env(self.env, self._pano_path)
        note = f" (panorama '{missing}' was not found, so it uses the saved colours only)" if missing else ""
        self.message.emit(f"Environment preset loaded: {name}{note}")

    def environment_panel(self):
        if self._env_panel is None:
            self._env_panel = EnvironmentPanel(None, self.env, self._pano_path, self._pano_preview)
            self._env_panel.changed.connect(self.apply_environment)
            self._env_panel.load_requested.connect(self.load_panorama)
            self._env_panel.fit_requested.connect(self.fit_to_panorama)
            self._env_panel.clear_requested.connect(self.clear_panorama)
            self._env_panel.preset_loaded.connect(self.apply_environment_preset)
            self._env_panel.builtin_requested.connect(self.apply_builtin_preset)
            self._env_panel.floor_offset_changed.connect(self.set_floor_offset)
        return self._env_panel

    def _floor_step(self) -> float:
        """A spin-box step that suits the model's size (a hundredth of a percent of its largest dimension, rounded)."""
        try:
            lo, hi = self._model_bounds()
            big = float((np.asarray(hi) - np.asarray(lo)).max())
        except Exception:
            return 0.01
        return float(10 ** math.floor(math.log10(max(big * 0.001, 1e-6))))

    def set_floor_offset(self, value: float):
        """The Environment panel's floor height offset: raise or lower the floor, grid and shadow for the open model."""
        self.floor_offset = float(value)
        if self.actors:
            self._sync_floor()
            self._sync_shadow()
            self._sync_ground()
            self.rw.Render()

    def open_environment_panel(self):
        self.environment_panel().set_env(self.env, self._pano_path)
        self._env_panel.set_floor_offset(getattr(self, "floor_offset", 0.0), self._floor_step())
        self.panel_requested.emit("environment")
