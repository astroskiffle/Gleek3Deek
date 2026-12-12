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
                _PROBE = (False, why) if why else (True, "")           # Mitsuba then runs in a worker process, never in this one
                return _PROBE
        elif os.environ.get("GLEEK_PT_REMOTE"):
            why = _probe_in_child()
            _PROBE = (False, why) if why else (True, "")
            return _PROBE
        try:
            import mitsuba as mi
        except Exception as e:
            import sys
            if getattr(sys, "frozen", False):
                _PROBE = (False, INSTALL_HINT_EXE)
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


def null_layers(shapes) -> int:
    """Extra bounces a scene needs so a ray can pass through its cut-out sheets. A see-through texel is a bounce that
    goes straight on, and it counts against the integrator's depth: with a few doubled glow cards stacked in front of a
    model the ray ran out of bounces before it reached the polygons behind, and the sky showed through instead. Two per
    masked part (a glow card is doubled), at most 40."""
    n = 0
    for v in shapes:
        b = v.get("bsdf") if isinstance(v, dict) else None
        while isinstance(b, dict):
            if b.get("type") == "mask":
                n += 1
                break
            b = b.get("bsdf") or b.get("material")
    return min(2 * n, 40)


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
        self._deltas, self._mv = {}, {}                         # parts moved in place (see move_parts)
        self.denoise_ok = True
        self.denoise_error = ""                                 # why the denoiser switched itself off, if it did
        from pt_core import tlog
        t = tlog(f"tracer: {len(meshes)} mesh(es), {sum(len(m.verts) for m in meshes)} vertices")
        self._shapes = {f"part{i}": self._shape(i, m) for i, m in enumerate(meshes)}     # files are written once
        self._null_extra = null_layers(self._shapes.values())
        t = tlog("tracer: part files and textures written", t)
        self.scene = None
        self.relight(env_image, env_rgb, sun)
        t = tlog("tracer: scene loaded by Mitsuba", t)
        # Coverage (which pixels are model, which are sky). The path integrator reports every pixel as model while an
        # environment is lit, so a second, one-bounce pass with the emitters hidden measures it. Glowing parts count as
        # emitters there and would read as sky, and glass lets the first bounce through, so these parts get their own small
        # scene (no glow, no transparency, a plain surface) for the same pass.
        self.mask_ok = True
        # A cut-out or fringe (mask BSDF) lets rays through as null events, which do not count as a hit. At depth 1 the ray
        # then ended inside the fringe and the pixel read as part sky even with a solid surface behind it, so the background
        # colour bled into the fringe edge. A few more bounces let it reach whatever lies behind (a bounce past a real hit
        # does not change the coverage).
        self._mask_int = mi.load_dict({"type": "path", "max_depth": 6 + self._null_extra, "hide_emitters": True})
        self._twin = None
        glow = {k: _twin_shape(v) for (k, v), m in zip(self._shapes.items(), meshes) if _needs_twin(v, m)}
        if glow:
            d = {"type": "scene", "integrator": {"type": "path", "max_depth": 6 + self._null_extra, "hide_emitters": True},
                 "env": {"type": "constant", "radiance": {"type": "rgb", "value": [0.0, 0.0, 0.0]}}}
            d.update(glow)
            self._twin = mi.load_dict(d)
        tlog("tracer: coverage scene ready", t)

    def relight(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        """Load the scene again with new light (sky picture and sun), reusing the part files already written. A turntable
        whose lighting turns with the camera does this once per frame."""
        d = {"type": "scene", "integrator": {"type": "path", "max_depth": 12 + self._null_extra}}
        d["env"] = self._env(env_image, env_rgb)
        if sun is not None:
            d["sun"] = {"type": "directional", "direction": [float(x) for x in sun["direction"]],
                        "irradiance": {"type": "rgb", "value": [float(x) for x in sun["rgb"]]}}
        d.update({k: _copy_dict(v) for k, v in self._shapes.items()})            # in case the loader consumes what it is given
        self.scene = None
        self._params = None
        self._mv = {}                                                              # a fresh scene: parts are where they were built
        self._light_state = (None if env_image is None else tuple(np.shape(env_image)), sun is not None)
        self.scene = self.mi.load_dict(d)
        if getattr(self, "_deltas", None):
            self._apply_deltas()                                                   # keep parts where they were moved to

    def move_parts(self, deltas: dict) -> bool:
        """Move parts in the loaded scene without reading them again: {mesh index: (dx, dy, dz)} measured from where each was
        built (an exploded view moves parts by a plain shift). Only the vertex positions change, so a frame costs a rebuild of
        the acceleration structure and not the part files, textures and materials."""
        for i, d in deltas.items():
            self._deltas[int(i)] = tuple(float(x) for x in d)
        self._apply_deltas()
        return True

    def _apply_deltas(self):
        mi = self.mi
        for tag, sc in (("main", getattr(self, "scene", None)), ("twin", getattr(self, "_twin", None))):
            if sc is None:
                continue
            ent = self._mv.get(tag)
            if ent is None or ent[0] is not sc:
                ent = (sc, mi.traverse(sc), {})
                self._mv[tag] = ent
            _sc, params, base = ent
            for i, d in self._deltas.items():
                key = f"part{i}.vertex_positions"
                if key not in params.keys():
                    continue
                if key not in base:
                    base[key] = np.array(params[key], dtype=np.float32).reshape(-1, 3)
                params[key] = mi.Float(np.ascontiguousarray(base[key] + np.asarray(d, np.float32), dtype=np.float32).ravel())
            params.update()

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
        def tex(arr, name, mode, raw=False, xf=None, wrap=None):
            d = {"type": "bitmap", "raw": raw, "filename": self._png(arr, f"{name}{i}.png", mode)}
            if wrap in ("clamp", "mirror"):                                               # a glTF sampler that does not repeat (Mitsuba repeats by default)
                d["wrap_mode"] = wrap
            if xf is not None:                                                            # KHR_texture_transform: tiling, offset, rotation
                try:
                    d["to_uv"] = self.mi.ScalarTransform3f([[float(x) for x in row] for row in xf])
                except Exception:
                    pass                                                                  # an older Mitsuba: the plain coordinates
            return d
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

    def _depth_integrator(self, depth):
        """A path integrator limited to `depth` bounces (cached); None for the scene's own (12 bounces)."""
        if not depth or int(depth) >= 12 + getattr(self, "_null_extra", 0):
            return None
        d = int(depth)
        cache = self.__dict__.setdefault("_depth_ints", {})
        if d not in cache:
            cache[d] = self.mi.load_dict({"type": "path", "max_depth": d})
        return cache[d]

    def render(self, cam: dict, spp: int, seed: int = 0, depth=None) -> np.ndarray:
        """A linear float image (h x w x 4: red, green, blue, and how much of the pixel is model rather than sky) of `spp` samples.
        `depth` lowers the number of light bounces (faster, a little darker in glass and shadows); None = all."""
        sensor = self._sensor(cam, spp)
        ig = self._depth_integrator(depth)
        kw = {"integrator": ig} if ig is not None else {}
        out = np.array(self.mi.render(self.scene, sensor=sensor, spp=int(spp), seed=int(seed), **kw), dtype=np.float32)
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

    guided_ok = True                  # False once the albedo/normal guided denoiser failed; the plain one is used then
    guided_error = ""
    _guide = None

    def guides(self, cam: dict) -> bool:
        """Render the albedo and shading-normal pictures for `cam` (cheap, 8 samples) and keep them for the next
        denoise(guided=True). Returns False when that is not possible (the plain denoiser is then used)."""
        self._guide = None
        if not (self.guided_ok and self.denoise_ok):
            return False
        try:
            mi = self.mi
            sensor = mi.load_dict({
                "type": "perspective", "fov": cam["fov_y"], "fov_axis": "y", "near_clip": 1e-3, "far_clip": 1e6,
                "to_world": mi.ScalarTransform4f().look_at(origin=cam["origin"], target=cam["target"], up=cam["up"]),
                "sampler": {"type": "independent", "sample_count": 8},
                "film": {"type": "hdrfilm", "width": cam["w"], "height": cam["h"], "pixel_format": "rgb", "rfilter": {"type": "box"}}})
            ig = mi.load_dict({"type": "aov", "aovs": "albedo:albedo,nn:sh_normal", "img": {"type": "path", "max_depth": 1}})
            t = np.array(mi.render(self.scene, sensor=sensor, integrator=ig, spp=8, seed=7), dtype=np.float32)
            if t.ndim != 3 or t.shape[2] < 9:
                raise RuntimeError(f"guide image has {t.shape[2] if t.ndim == 3 else '?'} channels, expected 9")
            self._guide = (np.ascontiguousarray(t[..., 3:6]), np.ascontiguousarray(t[..., 6:9]), sensor.world_transform().inverse())
            return True
        except Exception as e:
            self.guided_ok = False
            self.guided_error = str(e)[:160]
            return False

    def denoise(self, arr: np.ndarray, guided: bool = False) -> np.ndarray:
        """The OptiX AI denoiser on the colour channels (the coverage channel is kept as it is); unchanged if unavailable.
        guided=True also feeds it the albedo and normals from guides() when they match the picture; if that fails the plain
        denoiser is used."""
        if not self.denoise_ok:
            return arr
        g, self._guide = (self._guide, None) if guided else (None, None)
        if g is not None and g[0].shape[:2] == arr.shape[:2] and self.guided_ok:
            try:
                h, w = arr.shape[:2]
                den = self._denoisers.get((w, h, "g"))
                if den is None:
                    den = self._denoisers[(w, h, "g")] = self.mi.OptixDenoiser(input_size=[w, h], albedo=True, normals=True, temporal=False)
                mi = self.mi
                rgb = np.array(den(mi.TensorXf(np.ascontiguousarray(arr[..., :3])), albedo=mi.TensorXf(g[0]),
                                   normals=mi.TensorXf(g[1]), to_sensor=g[2]), dtype=np.float32)
                return np.concatenate([rgb, arr[..., 3:]], -1) if arr.shape[2] > 3 else rgb
            except Exception as e:
                self.guided_ok = False
                self.guided_error = str(e)[:160]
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


def use_worker() -> bool:
    """True when the ray tracer runs in a worker process: the packaged program with an `extras` folder (Mitsuba is not loaded in
    the program's own process there), or GLEEK_PT_REMOTE=1 to try it from source."""
    import sys
    if os.environ.get("GLEEK_PT_REMOTE"):
        return True
    if getattr(sys, "frozen", False):
        from extras_path import extras_dir
        return extras_dir().is_dir()
    return False


def _spawn_worker():
    """Start `mitsuba-worker` and connect to it. Returns (connection, process)."""
    import subprocess
    import sys
    import threading
    from multiprocessing.connection import Listener
    key = os.urandom(16).hex().encode()
    lst = Listener(("127.0.0.1", 0), authkey=key)
    port = lst.address[1]
    cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")]
    log = open(os.path.join(tempfile.gettempdir(), "gleek3deek_mitsuba_worker.log"), "a")
    proc = subprocess.Popen(cmd + ["mitsuba-worker", str(port)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    proc.stdin.write(key + b"\n")
    proc.stdin.close()
    got = {}

    def accept():
        try:
            got["conn"] = lst.accept()
        except Exception as e:
            got["err"] = e
    th = threading.Thread(target=accept, daemon=True)
    th.start()
    import time
    t0 = time.time()
    while th.is_alive():
        th.join(0.2)
        if proc.poll() is not None or time.time() - t0 > 120:
            break
    try:
        lst.close()
    except Exception:
        pass
    if "conn" not in got:
        code = proc.poll()
        proc.kill()
        raise RuntimeError("The ray tracer process did not start" + (f" (exit code {code & 0xFFFFFFFF:#x})" if code is not None else "")
                           + ". Details are in gleek3deek_mitsuba_worker.log in the temp folder.")
    return got["conn"], proc


class RemotePathTracer:
    """The same interface as PathTracer, with the ray tracer running in a worker process (see mitsuba_worker.py)."""

    fast_light = None
    mask_ok = True

    def __init__(self, meshes: list, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None, _spawn=None):
        self.denoise_ok = True
        self.denoise_error = ""
        self._conn, self._proc = (_spawn or _spawn_worker)()
        import atexit
        atexit.register(self._kill)
        try:
            self._call("init", meshes, env_image, env_rgb, sun)
        except BaseException:
            self._kill()
            raise

    def _call(self, *msg):
        try:
            self._conn.send(msg)
            kind, res, state = self._conn.recv()
        except (EOFError, OSError) as e:
            code = self._proc.poll() if self._proc is not None else None
            raise RuntimeError("The ray tracer process stopped" + (f" (exit code {code & 0xFFFFFFFF:#x})" if code is not None else "")
                               + ". Details are in gleek3deek_mitsuba_worker.log in the temp folder.") from e
        for k in ("denoise_error", "fast_light", "mask_ok", "guided_ok", "guided_error"):
            if k in state:
                setattr(self, k, state[k])
        if "denoise_ok" in state:
            self.denoise_ok = state["denoise_ok"]
        if kind == "err":
            raise RuntimeError(res)
        return res

    def relight(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
        self._call("relight", env_image, env_rgb, sun)

    def set_light(self, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None) -> bool:
        return bool(self._call("set_light", env_image, env_rgb, sun))

    def move_parts(self, deltas: dict) -> bool:
        return bool(self._call("move", deltas))

    guided_ok = True
    guided_error = ""

    def render(self, cam: dict, spp: int, seed: int = 0, depth=None):
        return self._call("render", cam, spp, seed, depth) if depth else self._call("render", cam, spp, seed)

    def guides(self, cam: dict) -> bool:
        return bool(self._call("guides", cam)) if (self.denoise_ok and self.guided_ok) else False

    def denoise(self, arr, guided: bool = False):
        return self._call("denoise", arr, self.denoise_ok, bool(guided)) if self.denoise_ok else arr

    def close(self):
        try:
            if self._proc is not None and self._proc.poll() is None:
                self._call("close")
        except Exception:
            pass
        self._kill()

    def _kill(self):
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:
            pass
        try:
            if self._proc is not None and self._proc.poll() is None:
                self._proc.wait(timeout=3)
        except Exception:
            try:
                self._proc.kill()
            except Exception:
                pass


def create_tracer(meshes: list, env_image=None, env_rgb=(0.8, 0.8, 0.8), sun=None):
    """A PathTracer, or one that runs in a worker process where Mitsuba cannot be loaded into the program itself."""
    cls = RemotePathTracer if use_worker() else PathTracer
    return cls(meshes, env_image=env_image, env_rgb=env_rgb, sun=sun)
