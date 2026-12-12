"""Studio lighting for the gallery thumbnails.

The viewer lights a model with its environment shader (soft sky light, a sun, PBR highlights and reflections of a
panorama). This builds the same look for the small offscreen window that renders thumbnails, so a metal or glossy model
shows reflections in the grid instead of a flat grey. One ThumbEnv is shared by every thumbnail: the panorama is read once.
"""
from __future__ import annotations

import math
import os

from vtkmodules.vtkRenderingCore import vtkLight, vtkTexture

from procedural_pano import PROC_PREFIX, is_procedural
from environment import (takes_albedo_here, ENV_BUILTIN_PRESETS, ENV_DEFAULTS, clean_env, env_shader_code, frame_to_world,
                         numpy_to_vtk_image, pano_frame_matrix, prepare_panorama, read_panorama, sun_dir_frame)
from formats import _mapper_data, cutout_attach, has_base_texture, takes_reflection_map

REFL_NAME = "gkRefl"
LIGHTING_SLOT = "//VTK::Light::Impl"


def default_panorama() -> str:
    """The panorama the thumbnails reflect unless another is chosen: the built-in Photo Studio one, drawn in code."""
    return PROC_PREFIX + "Photo Studio"


def studio_env(pano_path: str = "") -> dict:
    """The thumbnail look: the 'Studio Soft' colours, PBR on, and the panorama as the light when there is one."""
    e = {**ENV_DEFAULTS, **ENV_BUILTIN_PRESETS["Studio Soft"]}
    e.update(enabled=True, lighting=True, pbr=True, skybox=False, shadow=False, floor=False, fake_ao=False,
             gradient_bg=False, path=pano_path or "", pano_light=1.0 if pano_path else 0.0)
    return clean_env(e)


def pbr_values(a) -> tuple:
    """(metallic, roughness) of one actor: its glTF material if it has one, else a plain non-metal whose roughness
    follows the Phong specular power (the same rule as the viewer)."""
    v = getattr(a, "_pbr", None)
    if v:
        return v
    try:
        power = float(a.GetProperty().GetSpecularPower())
    except Exception:
        power = 30.0
    return (0.0, min(1.0, max(0.35, math.sqrt(2.0 / (power + 2.0)))))


def look_signature(enabled: bool, pano_path: str) -> str:
    """Part of the thumbnail cache key: a different look gets new pictures, the same look reuses the old ones."""
    if not enabled:
        return "plain"
    if is_procedural(pano_path):
        return f"studio|{pano_path}|1"                     # change the number when that panorama's drawing changes
    if pano_path:
        try:
            st = os.stat(pano_path)
            return f"studio|{pano_path}|{st.st_mtime_ns}|{st.st_size}"
        except OSError:
            pass
    return "studio"


class ThumbEnv:
    def __init__(self, pano_path: str = ""):
        self.pano, self.tex, self.error = None, None, ""
        self._lights = None
        self._lights_on = None
        if pano_path:
            try:
                self.pano = prepare_panorama(read_panorama(pano_path))
            except Exception as e:                      # a missing or unreadable file: the built-in studio colours
                self.error = f"Could not read the thumbnail panorama: {e}"
                pano_path = ""
        self.env = studio_env(pano_path)

    # ---- one actor
    def _mr_of(self, a):
        """The material's (metallic, roughness) factors when its map can be read per pixel, else None."""
        mr = getattr(a, "_pbr_map", None)
        if mr is None:
            return None
        pd = _mapper_data(a.GetMapper())
        try:
            if pd is None or pd.GetPointData().GetTCoords() is None or a.GetProperty().GetTexture("materialTex") is None:
                return None
        except Exception:
            return None
        return mr

    def _ao_map_of(self, a) -> float:
        """Strength of the actor's ambient occlusion map ('aoTex', needs texture coordinates), 0 when it has none."""
        try:
            pd = _mapper_data(a.GetMapper())
            if pd is None or pd.GetPointData().GetTCoords() is None or a.GetProperty().GetTexture("aoTex") is None:
                return 0.0
        except Exception:
            return 0.0
        return float(getattr(a, "_ao_k", 1.0))

    def _takes_reflection(self, a) -> bool:
        return bool(self.pano is not None and self.pano.get("refl") is not None and takes_reflection_map(a))

    def code_for(self, a, up: str) -> str:
        sh = None
        if self.pano is not None and self.pano.get("sh") is not None:
            sh = (self.pano["sh"], pano_frame_matrix(up, self.env["yaw"]), self.pano.get("sh_rad"))
        sun = sun_dir_frame(math.radians(self.env["sun_az"]), math.radians(self.env["sun_el"]))
        return env_shader_code(self.env, sun, False, False, sh, up, pbr_values(a), self._takes_reflection(a) and sh is not None,
                               self._mr_of(a), self._ao_map_of(a), getattr(a, "_ao_xf", None), getattr(a, "_mr_xf", None),
                               has_base_texture(a))

    # ---- the renderer
    def _reflection_texture(self):
        if self.tex is None and self.pano is not None and self.pano.get("refl") is not None:
            t = vtkTexture()
            t.InterpolateOn()
            t.MipmapOn()
            t.SetColorModeToDirectScalars()
            t.SetInputData(numpy_to_vtk_image(self.pano["refl"]))
            self.tex = t
        return self.tex

    def _set_lights(self, ren, up: str):
        """Three scene lights carry 'world up', 'the sun' and 'world +X' into the shader."""
        if self._lights is None:
            self._lights = (vtkLight(), vtkLight(), vtkLight())
            for light in self._lights:
                light.SetLightTypeToSceneLight()
                light.SetPositional(False)
                light.SetFocalPoint(0.0, 0.0, 0.0)
        up_l, sun_l, x_l = self._lights
        x_l.SetPosition(1.0, 0.0, 0.0)
        x_l.SetColor(0.3, 0.3, 0.3)
        x_l.SetIntensity(1.0)
        up_l.SetPosition(*((0.0, 0.0, 1.0) if up == "Z" else (0.0, 1.0, 0.0)))
        up_l.SetColor(*[v * 0.3 for v in self.env["sky"]])
        sun = sun_dir_frame(math.radians(self.env["sun_az"]), math.radians(self.env["sun_el"]))
        sun_l.SetPosition(*[float(x) for x in frame_to_world(sun, up)])
        sun_l.SetColor(*self.env["sun_color"])
        sun_l.SetIntensity(self.env["sun_int"])
        if self._lights_on is not ren:
            ren.RemoveAllLights()
            ren.AutomaticLightCreationOff()
            for light in self._lights:
                ren.AddLight(light)
            self._lights_on = ren

    def apply(self, ren, actors, up: str):
        """Give each actor the environment shader (and the reflection map) and light the scene."""
        self._set_lights(ren, up)
        for a in actors:
            if getattr(a, "_unlit", False):
                continue                                  # lines only: drawn flat, no lighting shader
            code = self.code_for(a, up)
            sp = a.GetShaderProperty()
            sp.ClearAllFragmentShaderReplacements()
            sp.AddFragmentShaderReplacement(LIGHTING_SLOT, True, code, False)
            if takes_albedo_here(self.env, pbr_values(a), has_base_texture(a)):
                sp.AddFragmentShaderReplacement("//VTK::TCoord::Impl", True, "\n", False)
            cutout_attach(a)
            tex = self._reflection_texture() if self._takes_reflection(a) else None
            if tex is not None:
                a.GetProperty().SetTexture(REFL_NAME, tex)

    def release(self, ren, actors=()):
        """Back to the plain look (VTK's own headlight, no shader)."""
        for a in actors:
            try:
                a.GetShaderProperty().ClearAllFragmentShaderReplacements()
                a.GetProperty().RemoveTexture(REFL_NAME)
            except Exception:
                pass
        if self._lights_on is not None:
            for light in self._lights or ():
                ren.RemoveLight(light)
            ren.AutomaticLightCreationOn()
            self._lights_on = None
