"""Throwaway prototype: how does a GPU path tracer (Mitsuba 3 on OptiX) look and perform on a glTF model?
Not part of the app. Run with run_rt_proto.bat. Writes PNGs and results.txt to rt_proto_out/.
Usage: python rt_proto.py [model.glb] [environment image] [width] [height]"""
import os, sys, time, subprocess, tempfile, traceback

import numpy as np
from PIL import Image
import trimesh

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "rt_proto_out")
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "results.txt"), "w", encoding="utf-8")


def say(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LOG.write(s + "\n"); LOG.flush()


model = sys.argv[1] if len(sys.argv) > 1 else r"D:\Documents\Blender\DamagedHelmet.glb"
env = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "env.webp")
W = int(sys.argv[3]) if len(sys.argv) > 3 else 1280
H = int(sys.argv[4]) if len(sys.argv) > 4 else 720

try:
    say("GPU:", subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                               capture_output=True, text=True).stdout.strip() or "nvidia-smi not found")
except Exception as e:
    say("GPU: could not run nvidia-smi:", e)

import mitsuba as mi
import drjit as dr

variant = None
for v in ("cuda_ad_rgb", "llvm_ad_rgb", "scalar_rgb"):
    try:
        mi.set_variant(v); variant = v; break
    except Exception as e:
        say("variant", v, "not available:", str(e)[:100])
say("Mitsuba", mi.__version__, "variant:", variant, "(cuda = GPU through OptiX; llvm = CPU)")

tmp = tempfile.mkdtemp(prefix="g3d_rt_")


def save_tex(img, name, mode=None):
    if img is None:
        return None
    im = img if isinstance(img, Image.Image) else Image.fromarray(img)
    if mode:
        im = im.convert(mode)
    p = os.path.join(tmp, name)
    im.save(p)
    return p


def tex(path, raw=False):
    return {"type": "bitmap", "filename": path, "raw": raw}


scene_in = trimesh.load(model, force="scene")
say("Loaded", os.path.basename(model), "with", len(scene_in.geometry), "mesh(es)")
shapes = {}
lo, hi = scene_in.bounds
for i, (node, geom_name) in enumerate((n, scene_in.graph[n][1]) for n in scene_in.graph.nodes_geometry):
    mesh = scene_in.geometry[geom_name].copy()
    mesh.apply_transform(scene_in.graph[node][0])
    obj = os.path.join(tmp, f"m{i}.obj")
    uv = getattr(mesh.visual, "uv", None)
    with open(obj, "w") as f:                    # our own OBJ writer: one UV per vertex, exactly as in the glTF
        for v in mesh.vertices:
            f.write("v %.7g %.7g %.7g\n" % tuple(v))
        if uv is not None:
            for t in uv:
                f.write("vt %.7g %.7g\n" % (t[0], t[1]))
        for n in mesh.vertex_normals:
            f.write("vn %.7g %.7g %.7g\n" % tuple(n))
        for a, b, c in mesh.faces + 1:
            if uv is not None:
                f.write(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}\n")
            else:
                f.write(f"f {a}//{a} {b}//{b} {c}//{c}\n")
    mat = getattr(mesh.visual, "material", None)
    bsdf = {"type": "principled", "base_color": {"type": "rgb", "value": [0.8, 0.8, 0.8]}, "roughness": 0.5}
    emit = None
    try:
        if mat is not None:
            base = getattr(mat, "baseColorTexture", None)
            if base is not None:
                bsdf["base_color"] = tex(save_tex(base, f"b{i}.png", "RGB"))
            elif getattr(mat, "baseColorFactor", None) is not None:
                bsdf["base_color"] = {"type": "rgb", "value": [float(x) / 255 for x in mat.baseColorFactor[:3]]}
            mr = getattr(mat, "metallicRoughnessTexture", None)
            if mr is not None:
                a = np.asarray(mr.convert("RGB"))
                bsdf["roughness"] = tex(save_tex(a[..., 1], f"r{i}.png", "L"), raw=True)
                bsdf["metallic"] = tex(save_tex(a[..., 2], f"mt{i}.png", "L"), raw=True)
            else:
                bsdf["roughness"] = float(getattr(mat, "roughnessFactor", 0.5) or 0.5)
                bsdf["metallic"] = float(getattr(mat, "metallicFactor", 0.0) or 0.0)
            nrm = getattr(mat, "normalTexture", None)
            if nrm is not None:
                bsdf = {"type": "normalmap", "normalmap": tex(save_tex(nrm, f"n{i}.png", "RGB"), raw=True), "bsdf": bsdf}
            em = getattr(mat, "emissiveTexture", None)
            if em is not None:
                ef = getattr(mat, "emissiveFactor", None)
                k = float(np.max(ef)) if ef is not None else 1.0
                emit = {"type": "area", "radiance": {"type": "bitmap", "filename": save_tex(em, f"e{i}.png", "RGB"),
                                                      "raw": False}}
                say(f"  mesh {i}: has an emissive map (factor {k:g})")
    except Exception:
        say(f"  mesh {i}: material conversion problem, using a grey material"); say(traceback.format_exc()[-400:])
        bsdf = {"type": "principled", "base_color": {"type": "rgb", "value": [0.8, 0.8, 0.8]}}
    d = {"type": "obj", "filename": obj, "flip_tex_coords": False, "bsdf": bsdf}
    if emit:
        d["emitter"] = emit
    shapes[f"s{i}"] = d

centre = (lo + hi) / 2
size = float(np.linalg.norm(hi - lo))
T = mi.ScalarTransform4f
# glTF is Y-up; look at the front three-quarter view
eye = centre + np.array([0.55, 0.25, 1.0]) * size * 0.9


def build(spp):
    d = {"type": "scene",
         "integrator": {"type": "path", "max_depth": 8},
         "sensor": {"type": "perspective", "fov": 40,
                    "to_world": T().look_at(origin=[float(x) for x in eye], target=[float(x) for x in centre], up=[0, 1, 0]),
                    "sampler": {"type": "independent", "sample_count": spp},
                    "film": {"type": "hdrfilm", "width": W, "height": H, "pixel_format": "rgb", "rfilter": {"type": "box"}}}}
    try:
        e = Image.open(env).convert("RGB"); ep = os.path.join(tmp, "env.png"); e.save(ep)
        d["env"] = {"type": "envmap", "filename": ep, "scale": 1.0}
    except Exception as ex:
        say("environment image not used:", ex)
        d["env"] = {"type": "constant", "radiance": {"type": "rgb", "value": [0.8, 0.8, 0.8]}}
    d.update(shapes)
    return d


def save(img, name):
    bmp = mi.Bitmap(img).convert(mi.Bitmap.PixelFormat.RGB, mi.Struct.Type.UInt8, srgb_gamma=True)
    bmp.write(os.path.join(OUT, name))


try:
    sc = mi.load_dict(build(1))
    say(f"Scene built: {W}x{H}")
    for spp in (1, 4, 16, 64, 256):
        mi.render(sc, spp=spp)                                 # warm-up (kernel compile) for this spp
        dr.sync_thread(); t = time.perf_counter()
        n = 3 if spp <= 16 else 1
        for k in range(n):
            img = mi.render(sc, spp=spp, seed=k)
            dr.eval(img); dr.sync_thread()
        dt = (time.perf_counter() - t) / n
        say(f"{spp:4d} samples/pixel: {dt * 1000:8.1f} ms per image  ({1 / dt:6.1f} images/s)")
        save(img, f"render_{spp:03d}spp.png")
        if spp == 1 and variant.startswith("cuda"):
            try:
                den = mi.OptixDenoiser(input_size=[W, H], albedo=False, normals=False, temporal=False)
                dr.sync_thread(); t = time.perf_counter()
                out = den(img); dr.eval(out); dr.sync_thread()
                say(f"   OptiX AI denoiser on the 1spp image: {(time.perf_counter() - t) * 1000:.1f} ms")
                save(out, "render_001spp_denoised.png")
                out4 = den(mi.render(sc, spp=4)); save(out4, "render_004spp_denoised.png")
            except Exception as ex:
                say("   denoiser not available:", str(ex)[:150])
    say("Done. Pictures are in", OUT)
except Exception:
    say("FAILED:"); say(traceback.format_exc())
LOG.close()
