"""Probe for the path-traced sky: what does Mitsuba put in the alpha (coverage) channel, with and without hide_emitters,
for the environment, a solid sphere, a glowing sphere and a half-transparent (mask) sheet? Results: diag_ptalpha_out.txt"""
import os
import sys
import traceback

import numpy as np

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diag_ptalpha_out.txt")
lines = []
print("diag_ptalpha starting; results will be written to", OUT)


def say(s=""):
    print(s)
    lines.append(s)


def main():
    import mitsuba as mi
    mi.set_variant("cuda_ad_rgb")
    say("mitsuba " + mi.__version__)
    W = H = 64

    def sensor():
        return mi.load_dict({"type": "perspective", "fov": 40, "fov_axis": "y",
                             "to_world": mi.ScalarTransform4f().look_at(origin=[0, 0, 5], target=[0, 0, 0], up=[0, 1, 0]),
                             "sampler": {"type": "independent", "sample_count": 32},
                             "film": {"type": "hdrfilm", "width": W, "height": H, "pixel_format": "rgba", "rfilter": {"type": "box"}}})

    env = {"type": "constant", "radiance": {"type": "rgb", "value": [0.5, 0.5, 0.5]}}
    scenes = {
        "A env only": {"env": env},
        "B solid sphere": {"env": env, "s": {"type": "sphere", "radius": 1.0, "bsdf": {"type": "diffuse"}}},
        "C glowing sphere": {"env": env, "s": {"type": "sphere", "radius": 1.0, "bsdf": {"type": "diffuse"},
                                                "emitter": {"type": "area", "radiance": {"type": "rgb", "value": [3, 3, 3]}}}},
        "D mask sheet 50%": {"env": env, "q": {"type": "rectangle", "to_world": mi.ScalarTransform4f().scale([1.5, 1.5, 1.5]),
                                                "bsdf": {"type": "mask", "opacity": 0.5, "material": {"type": "diffuse"}}}},
        "E mask sheet 0%": {"env": env, "q": {"type": "rectangle", "to_world": mi.ScalarTransform4f().scale([1.5, 1.5, 1.5]),
                                               "bsdf": {"type": "mask", "opacity": 0.0, "material": {"type": "diffuse"}}}},
    }
    integrators = {"path default": {"type": "path", "max_depth": 6},
                   "path hide_emitters": {"type": "path", "max_depth": 6, "hide_emitters": True},
                   "path depth1 hide": {"type": "path", "max_depth": 1, "hide_emitters": True}}
    say("scene | integrator | centre rgb | centre alpha | corner rgb | corner alpha")
    for sn, sd in scenes.items():
        for inn, ind in integrators.items():
            try:
                d = {"type": "scene", "integrator": ind}
                d.update(sd)
                sc = mi.load_dict(d)
                img = np.array(mi.render(sc, sensor=sensor(), spp=32, seed=1))
                c, k = img[H // 2, W // 2], img[2, 2]
                say(f"{sn} | {inn} | {np.round(c[:3], 3).tolist()} | {c[3]:.3f} | {np.round(k[:3], 3).tolist()} | {k[3]:.3f}")
            except Exception as e:
                say(f"{sn} | {inn} | FAILED {e}")
    say("")
    say("rendering with a separate integrator object (mi.render(..., integrator=...)):")
    try:
        sc = mi.load_dict({"type": "scene", "integrator": {"type": "path", "max_depth": 6}, "env": env,
                           "s": {"type": "sphere", "radius": 1.0, "bsdf": {"type": "diffuse"}}})
        mask_int = mi.load_dict({"type": "path", "max_depth": 1, "hide_emitters": True})
        img = np.array(mi.render(sc, sensor=sensor(), integrator=mask_int, spp=32, seed=1))
        say(f"centre alpha {img[H // 2, W // 2, 3]:.3f}, corner alpha {img[2, 2, 3]:.3f}  (wanted 1 and 0)")
    except Exception as e:
        say(f"FAILED {e}")
        say(traceback.format_exc())


try:
    main()
except Exception:
    say(traceback.format_exc())
with open(OUT, "w") as fh:
    fh.write("\n".join(lines) + "\n")
