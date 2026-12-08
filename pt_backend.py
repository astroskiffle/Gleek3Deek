"""Path-traced view, the renderer: Mitsuba 3 running on the NVIDIA card through OptiX (an optional extra: `pip install mitsuba`).

Nothing here is imported until the person asks for the path-traced view, so the app works exactly as before without it.
Everything that can be done without a GPU lives in pt_core.py."""
from __future__ import annotations

import os
import shutil
import tempfile

import numpy as np

from pt_core import PtMesh, bsdf_dict, srgb_decode, write_obj, write_ply

_PROBE = None
INSTALL_HINT = ("The path-traced view needs an NVIDIA RTX graphics card and the Mitsuba package. "
                "Install it with:  pip install mitsuba   (in the same Python environment as Gleek3Deek), then restart the app.")
INSTALL_HINT_EXE = ("The path-traced view needs an NVIDIA RTX graphics card and the Mitsuba package. "
                    "Run install_raytracing_exe.bat (in the folder with Gleek3Deek.exe), then restart the app.")


def _probe_in_child() -> str:
    """Packaged program with an `extras` folder: start Mitsuba in a process of its own first. A crash there (it is a compiled
    package loaded from outside the program) then costs nothing but a message. Returns '' when it started, else why not."""
    import subprocess
    import sys
    import tempfile
    report = os.path.join(tempfile.gettempdir(), "gleek3deek_mitsuba_probe.txt")
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run([sys.executable, "mitsuba-probe", report], capture_output=True, timeout=300, creationflags=flags)
        code = r.returncode
    except Exception as e:
        return f"Mitsuba could not be started in a test process ({type(e).__name__}: {e})."
    if code == 0:
        return ""
    try:
        with open(report, encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        lines = []
    steps = [ln for ln in lines if not ln.startswith(("File ", "Thread ", "Current thread", "Fatal", "Windows fatal", "Extension"))]
    last = steps[-1] if steps else "nothing"
    return (f"Mitsuba from the extras folder stopped the test start (exit code {code & 0xFFFFFFFF:#x}; last step done: {last}). "
            f"Details are in {report}. The path-traced view stays off.")


def probe() -> tuple:
    """(True, '') when the GPU renderer can be used, else (False, why). Checked once."""
    global _PROBE
    if _PROBE is None:
        import sys
        if getattr(sys, "frozen", False):
            from extras_path import extras_dir
            if extras_dir().is_dir():
                why = _probe_in_child()
                if why:
                    _PROBE = (False, why)
                    return _PROBE
        try:
            import mitsuba as mi
        except Exception as e:
            import sys
            if getattr(sys, "frozen", False):
                from extras_path import extras_dir
                why = INSTALL_HINT_EXE
                if extras_dir().is_dir():                        # installed but would not load: say why
                    why += f"  (The extras folder is there, but Mitsuba did not load: {type(e).__name__}: {e})"
                _PROBE = (False, why)
            else:
                _PROBE = (False, INSTALL_HINT)
        else:
            try:
                mi.set_variant("cuda_ad_rgb")
                _PROBE = (True, "")
            except Exception:
                _PROBE = (False, "Mitsuba is installed, but no NVIDIA graphics card with CUDA/OptiX was found "
                                 "(the path-traced view needs one; update the NVIDIA driver if you have an RTX card).")
    return _PROBE


def _copy_dict(x):
    return {k: _copy_dict(v) for k, v in x.items()} if isinstance(x, dict) else x


def _needs_twin(shape: dict, mesh) -> bool:
    """True for a part the coverage pass would miss: one that glows (a hidden emitter) or is glass."""
    return "emitter" in shape or bool(getattr(mesh, "glass", False))


def _twin_shape(v: dict) -> dict:
    """The same part without its glow or glass, for measuring coverage: a plain surface, keeping a cut-out or opacity mask."""
    out = {k: x for k, x in _copy_dict(v).items() if k != "emitter"}
    b = out.get("bsdf")
    mat = {"type": "diffuse"}
    while isinstance(b, dict) and b.get("type") in ("twosided", "normalmap", "mask"):
        if b["type"] == "mask":
            mat = {"type": "mask", "opacity": b["opacity"], "material": mat}
        b = b.get("bsdf") or b.get("material")
    out["bsdf"] = mat
    return out


class PathTracer:
    """One model prepared for rendering. Build it with the parts, then call render() as the camera moves."""

    def __init__(self, meshes: list, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        import mitsuba as mi
        mi.set_variant("cuda_ad_rgb")
        self.mi = mi
        self.dir = tempfile.mkdtemp(prefix="g3d_pt_")
        self._denoisers = {}
        self.denoise_ok = True
        self.denoise_error = ""                                 # why the denoiser switched itself off, if it did
        from pt_core import tlog
        t = tlog(f"tracer: {len(meshes)} mesh(es), {sum(len(m.verts) for m in meshes)} vertices")
        self._shapes = {f"part{i}": self._shape(i, m) for i, m in enumerate(meshes)}     # files are written once
        t = tlog("tracer: part files and textures written", t)
        self.scene = None
        self.relight(env_image, env_rgb, sun)
        t = tlog("tracer: scene loaded by Mitsuba", t)
        # Coverage (which pixels are model, which are sky). The path integrator reports every pixel as model while an
        # environment is lit, so a second, one-bounce pass with the emitters hidden measures it. Glowing parts count as
        # emitters there and would read as sky, and glass lets the first bounce through, so these parts get their own small
        # scene (no glow, no transparency, a plain surface) for the same pass.
        self.mask_ok = True
        self._mask_int = mi.load_dict({"type": "path", "max_depth": 1, "hide_emitters": True})
        self._twin = None
        glow = {k: _twin_shape(v) for (k, v), m in zip(self._shapes.items(), meshes) if _needs_twin(v, m)}
        if glow:
            d = {"type": "scene", "integrator": {"type": "path", "max_depth": 1, "hide_emitters": True},
                 "env": {"type": "constant", "radiance": {"type": "rgb", "value": [0.0, 0.0, 0.0]}}}
            d.update(glow)
            self._twin = mi.load_dict(d)
        tlog("tracer: coverage scene ready", t)

    def relight(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        """Load the scene again with new light (sky picture and sun), reusing the part files already written. A turntable
        whose lighting turns with the camera does this once per frame."""
        d = {"type": "scene", "integrator": {"type": "path", "max_depth": 12}}
        d["env"] = self._env(env_image, env_rgb)
        if sun is not None:
            d["sun"] = {"type": "directional", "direction": [float(x) for x in sun["direction"]],
                        "irradiance": {"type": "rgb", "value": [float(x) for x in sun["rgb"]]}}
        d.update({k: _copy_dict(v) for k, v in self._shapes.items()})            # in case the loader consumes what it is given
        self.scene = None
        self._params = None
        self._light_state = (None if env_image is None else tuple(np.shape(env_image)), sun is not None)
        self.scene = self.mi.load_dict(d)

    fast_light = None                 # None: not tried yet, True: the light changes in place, False: it needs a reload

    def set_light(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None) -> bool:
        """Change the sky and the sun of the loaded scene. Where the renderer allows it this happens in place (no part is read
        again, so dragging the sun is quick); otherwise the scene is loaded again with the new light, as relight does. Returns
        True when it was done in place. GLEEK_PT_SLOW_LIGHT=1 always reloads."""
        if not os.environ.get("GLEEK_PT_SLOW_LIGHT"):
            try:
                self._light_in_place(env_image, sun)
                self.fast_light = True
                return True
            except Exception:
                pass
        self.fast_light = False
        self.relight(env_image, env_rgb, sun)
        return False

    def _light_in_place(self, env_image, sun):
        mi = self.mi
        arr = None if env_image is None else np.ascontiguousarray(env_image, dtype=np.float32)
        state = (None if arr is None else tuple(arr.shape), sun is not None)
        if arr is None or sun is None or state != self._light_state:             # a different kind of light needs a different scene
            raise ValueError("the light changed shape")
        if self._params is None:
            self._params = mi.traverse(self.scene)
        p = self._params
        for k in ("env.data", "sun.to_world", "sun.irradiance.value"):
            if k not in p.keys():
                raise KeyError(k)
        d = np.asarray(sun["direction"], np.float64)
        d = d / (np.linalg.norm(d) or 1.0)
        up = [0.0, 1.0, 0.0] if abs(d[1]) < 0.9 else [1.0, 0.0, 0.0]
        p["env.data"] = mi.TensorXf(arr)
        p["sun.to_world"] = mi.Transform4f().look_at(origin=[0.0, 0.0, 0.0], target=[float(x) for x in d], up=up)
        r, g, b = (float(x) for x in sun["rgb"])
        p["sun.irradiance.value"] = mi.Color3f(r, g, b)
        p.update()

    # ----- scene building
    def _png(self, arr, name, mode):
        """A PNG file of the image, written once however many parts use the same picture (a model of many parts often
        shares one texture; encoding it again for each part was most of the time spent building such a scene)."""
        import hashlib
        a = np.ascontiguousarray(arr)
        key = (hashlib.blake2b(a.tobytes(), digest_size=16).digest(), a.shape, a.dtype.str, mode)
        cache = self.__dict__.setdefault("_png_cache", {})
        if key in cache:
            return cache[key]
        p = os.path.join(self.dir, name)
        from PIL import Image
        Image.fromarray(a).convert(mode).save(p, compress_level=1)         # quick to write; the file only lives for this scene
        cache[key] = p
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
        coloured = m.vcol is not None and m.base_tex is None and not m.glass          # per-vertex colours travel in a PLY
        obj = os.path.join(self.dir, f"part{i}.ply" if coloured else f"part{i}.obj")
        (write_ply if coloured else write_obj)(obj, m)
        tex = lambda arr, name, mode, raw=False: {"type": "bitmap", "raw": raw, "filename": self._png(arr, f"{name}{i}.png", mode)}
        bsdf = bsdf_dict(m, tex)
        d = {"type": "ply" if coloured else "obj", "filename": obj, "bsdf": bsdf,
             "to_world": self.mi.ScalarTransform4f(np.asarray(m.matrix, np.float32).tolist())}
        if not coloured:
            d["flip_tex_coords"] = False                                                  # glTF coordinates, v runs down the picture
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
        sensor = self._sensor(cam, spp)
        out = np.array(self.mi.render(self.scene, sensor=sensor, spp=int(spp), seed=int(seed)), dtype=np.float32)
        if self.mask_ok:
            try:
                a = np.array(self.mi.render(self.scene, sensor=sensor, integrator=self._mask_int, spp=int(spp), seed=int(seed)),
                             dtype=np.float32)[..., 3]
                if self._twin is not None:
                    a = np.maximum(a, np.array(self.mi.render(self._twin, sensor=sensor, spp=int(spp), seed=int(seed)),
                                               dtype=np.float32)[..., 3])
                out[..., 3] = np.clip(a, 0.0, 1.0)
            except Exception:
                self.mask_ok = False                             # keep going; the sky then cannot be told apart from the model
        return out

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
        except Exception as e:
            self.denoise_ok = False
            self.denoise_error = str(e)[:160]
            return arr

    def close(self):
        self._denoisers.clear()
        self.scene = None
        shutil.rmtree(self.dir, ignore_errors=True)
