"""Path-traced view, the renderer: Mitsuba 3 running on the NVIDIA card through OptiX (an optional extra: `pip install mitsuba`).

Nothing here is imported until the person asks for the path-traced view, so the app works exactly as before without it.
Everything that can be done without a GPU lives in pt_core.py."""
from __future__ import annotations

import os
import shutil
import tempfile

import numpy as np
from PIL import Image

from pt_core import PtMesh, srgb_decode, write_obj

_PROBE = None
INSTALL_HINT = ("The path-traced view needs an NVIDIA RTX graphics card and the Mitsuba package. "
                "Install it with:  pip install mitsuba   (in the same Python environment as Gleek3Deek), then restart the app.")


def probe() -> tuple:
    """(True, '') when the GPU renderer can be used, else (False, why). Checked once."""
    global _PROBE
    if _PROBE is None:
        try:
            import mitsuba as mi
        except Exception:
            _PROBE = (False, INSTALL_HINT)
        else:
            try:
                mi.set_variant("cuda_ad_rgb")
                _PROBE = (True, "")
            except Exception:
                _PROBE = (False, "Mitsuba is installed, but no NVIDIA graphics card with CUDA/OptiX was found "
                                 "(the path-traced view needs one; update the NVIDIA driver if you have an RTX card).")
    return _PROBE


class PathTracer:
    """One model prepared for rendering. Build it with the parts, then call render() as the camera moves."""

    def __init__(self, meshes: list, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        import mitsuba as mi
        mi.set_variant("cuda_ad_rgb")
        self.mi = mi
        self.dir = tempfile.mkdtemp(prefix="g3d_pt_")
        self._denoisers = {}
        self.denoise_ok = True
        d = {"type": "scene", "integrator": {"type": "path", "max_depth": 8}}
        d["env"] = self._env(env_image, env_rgb)
        if sun is not None:
            d["sun"] = {"type": "directional", "direction": [float(x) for x in sun["direction"]],
                        "irradiance": {"type": "rgb", "value": [float(x) for x in sun["rgb"]]}}
        for i, m in enumerate(meshes):
            d[f"part{i}"] = self._shape(i, m)
        self.scene = mi.load_dict(d)

    # ----- scene building
    def _png(self, arr, name, mode):
        p = os.path.join(self.dir, name)
        Image.fromarray(arr).convert(mode).save(p)
        return p

    def _env(self, img, rgb):
        """`img` is linear light (already turned to the app's up axis and yaw, see environment.mitsuba_envmap)."""
        if img is not None:
            arr = np.ascontiguousarray(img, dtype=np.float32)
            try:
                return {"type": "envmap", "bitmap": self.mi.Bitmap(arr)}
            except Exception:                                    # an older Mitsuba: through an 8-bit file instead
                from pt_core import to_uint8
                p = self._png(to_uint8(np.power(np.clip(arr, 0, 1), 1 / 2.2)), "env.png", "RGB")
                return {"type": "envmap", "filename": p}
        return {"type": "constant", "radiance": {"type": "rgb", "value": [float(x) for x in rgb]}}

    def _shape(self, i, m: PtMesh):
        obj = os.path.join(self.dir, f"part{i}.obj")
        write_obj(obj, m)
        tex = lambda arr, name, mode, raw=False: {"type": "bitmap", "raw": raw, "filename": self._png(arr, name, mode)}
        bsdf = {"type": "principled",
                "base_color": tex(m.base_tex, f"b{i}.png", "RGB") if m.base_tex is not None
                else {"type": "rgb", "value": [float(x) for x in srgb_decode(np.array(m.base_rgb))]}}      # colours are display values
        if m.orm_tex is not None:
            a = np.asarray(m.orm_tex)
            bsdf["roughness"] = tex(a[..., 1], f"r{i}.png", "L", True)
            bsdf["metallic"] = tex(a[..., 2], f"m{i}.png", "L", True)
        else:
            bsdf["roughness"] = float(m.rough)
            bsdf["metallic"] = float(m.metal)
        if m.normal_tex is not None:
            bsdf = {"type": "normalmap", "normalmap": tex(m.normal_tex, f"n{i}.png", "RGB", True), "bsdf": bsdf}
        if m.two_sided:
            bsdf = {"type": "twosided", "bsdf": bsdf}
        if m.opacity < 0.999:
            bsdf = {"type": "mask", "opacity": float(m.opacity), "material": bsdf}
        d = {"type": "obj", "filename": obj, "bsdf": bsdf, "flip_tex_coords": False,      # glTF coordinates, v runs down the picture
             "to_world": self.mi.ScalarTransform4f(np.asarray(m.matrix, np.float32).tolist())}
        if m.emissive_tex is not None:
            d["emitter"] = {"type": "area", "radiance": {"type": "bitmap", "filename": self._png(m.emissive_tex, f"e{i}.png", "RGB")}}
        elif m.emissive_rgb is not None and max(m.emissive_rgb) > 0:
            d["emitter"] = {"type": "area", "radiance": {"type": "rgb", "value": [float(x) * float(m.emissive_k) for x in srgb_decode(np.array(m.emissive_rgb))]}}
        return d

    # ----- rendering
    def _sensor(self, cam: dict, spp: int):
        mi = self.mi
        return mi.load_dict({
            "type": "perspective", "fov": cam["fov_y"], "fov_axis": "y", "near_clip": 1e-3, "far_clip": 1e6,
            "to_world": mi.ScalarTransform4f().look_at(origin=cam["origin"], target=cam["target"], up=cam["up"]),
            "sampler": {"type": "independent", "sample_count": int(spp)},
            "film": {"type": "hdrfilm", "width": cam["w"], "height": cam["h"], "pixel_format": "rgba", "rfilter": {"type": "box"}}})

    def render(self, cam: dict, spp: int, seed: int = 0) -> np.ndarray:
        """A linear float image (h x w x 4: red, green, blue, and how much of the pixel is model rather than sky) of `spp` samples."""
        img = self.mi.render(self.scene, sensor=self._sensor(cam, spp), spp=int(spp), seed=int(seed))
        return np.array(img, dtype=np.float32)

    def denoise(self, arr: np.ndarray) -> np.ndarray:
        """The OptiX AI denoiser on the colour channels (the coverage channel is kept as it is); unchanged if unavailable."""
        if not self.denoise_ok:
            return arr
        try:
            h, w = arr.shape[:2]
            den = self._denoisers.get((w, h))
            if den is None:
                den = self._denoisers[(w, h)] = self.mi.OptixDenoiser(input_size=[w, h], albedo=False, normals=False, temporal=False)
            rgb = np.array(den(self.mi.TensorXf(np.ascontiguousarray(arr[..., :3]))), dtype=np.float32)
            return np.concatenate([rgb, arr[..., 3:]], -1) if arr.shape[2] > 3 else rgb
        except Exception:
            self.denoise_ok = False
            return arr

    def close(self):
        self._denoisers.clear()
        self.scene = None
        shutil.rmtree(self.dir, ignore_errors=True)
