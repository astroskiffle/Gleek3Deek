"""Probe for a 'bloom at rest' glow: can the viewer render its Emissive channel alone, read it back, blur it and add it
to the normal picture, and how long does that take?  Writes diag_bloom_out/*.png and prints the timings.
Run it with diag_bloom.bat (Windows) or: xvfb-run -a python diag_bloom.py"""
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)   # the project folder: this script lives in tools/
OUT = os.path.join(HERE, "diag_bloom_out")


def box_blur(img, radius, passes=3):
    """Separable box blur (repeated passes approximate a gaussian); img is H x W x 3 float32."""
    out = img
    for _ in range(passes):
        for axis in (0, 1):
            c = np.cumsum(np.pad(out, [(radius + 1, radius) if a == axis else (0, 0) for a in range(3)], mode="edge"), axis=axis, dtype=np.float32)
            n = 2 * radius + 1
            hi = np.take(c, np.arange(n, c.shape[axis]), axis=axis)
            lo = np.take(c, np.arange(0, c.shape[axis] - n), axis=axis)
            out = (hi - lo) / n
    return out


def downsize(a, f):
    h, w, c = a.shape
    return a[: h // f * f, : w // f * f].reshape(h // f, f, w // f, f, c).mean(axis=(1, 3))


def upsize(a, f, shape):
    big = np.repeat(np.repeat(a, f, axis=0), f, axis=1)
    out = np.zeros(shape, np.float32)
    h, w = min(shape[0], big.shape[0]), min(shape[1], big.shape[1])
    out[:h, :w] = big[:h, :w]
    return out


def main():
    from PySide6.QtCore import Qt
    from settings_isolation import isolate_settings
    isolate_settings("gleek_bloom_")
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QImage
    import formats
    from viewer import Viewer
    import gpucheck

    os.makedirs(OUT, exist_ok=True)
    app = QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(*gpucheck.WINDOW)
    v.show()
    v.shot_scale = 1
    gpucheck._wait(app, 0.3)
    path = os.path.join(HERE, "gpu_fixtures", "lantern_synth.glb")
    parts = formats.load_scene(path)
    v.show_model(parts, "bloom probe", path)
    v.set_view("front")
    v.rw.Render()

    def save(arr, name):
        a = np.ascontiguousarray(np.clip(arr, 0, 255).astype(np.uint8))
        h, w, _ = a.shape
        QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy().save(os.path.join(OUT, name))

    t = time.perf_counter()
    base = gpucheck._to_array(v.grab_image()).astype(np.float32)
    t_base = time.perf_counter() - t
    save(base, "1_normal.png")

    # 1. the emissive channel alone on black (what the Emissive view channel draws)
    prev_mode = v.mode
    bg = v.renderer.GetBackground()
    bg2 = v.renderer.GetBackground2()
    grad = v.renderer.GetGradientBackground()
    sky = v._sky_added
    t = time.perf_counter()
    v.set_view_channel("emissive")
    v.renderer.SetBackground(0, 0, 0)
    v.renderer.SetBackground2(0, 0, 0)
    v.renderer.SetGradientBackground(False)
    if sky:
        v.renderer.RemoveActor(v._skybox)
    v.rw.Render()
    glow = gpucheck._to_array(v.grab_image()).astype(np.float32)
    t_emis = time.perf_counter() - t
    save(glow, "2_emissive_on_black.png")
    lit = float((glow.max(axis=2) > 40).mean())

    # 2. put the viewer back
    v.renderer.SetBackground(*bg)
    v.renderer.SetBackground2(*bg2)
    v.renderer.SetGradientBackground(grad)
    if sky:
        v.renderer.AddActor(v._skybox)
    v.set_mode(prev_mode, force=True)
    v.rw.Render()
    after = gpucheck._to_array(v.grab_image()).astype(np.float32)
    restored = float(np.abs(after - base).mean())
    save(np.abs(after - base) * 8, "4_restore_difference_x8.png")
    print("mode before/after:", prev_mode, v.mode, "| sky", sky, "| bg", bg, v.renderer.GetBackground(), "| gradient", grad, v.renderer.GetGradientBackground())

    # 3. blur at quarter size and add, for a few strengths and radii
    results = []
    for f, rad, strength in ((4, 3, 1.0), (4, 6, 1.5), (4, 10, 2.0)):
        t = time.perf_counter()
        small = downsize(glow, f)
        blurred = box_blur(small, rad)
        halo = upsize(blurred, f, base.shape)
        out = 255.0 - (255.0 - base) * (255.0 - np.clip(halo * strength, 0, 255)) / 255.0   # screen blend
        t_blur = time.perf_counter() - t
        save(out, f"3_bloom_q{f}_r{rad}_s{strength}.png")
        results.append((f, rad, strength, t_blur))

    print("Graphics:", "; ".join(x.strip() for x in v.rw.ReportCapabilities().splitlines() if x.strip().startswith(("OpenGL renderer", "OpenGL version")))[:200])
    print(f"window {base.shape[1]} x {base.shape[0]}")
    print(f"normal render + read-back: {t_base * 1000:.0f} ms")
    print(f"emissive-only render + read-back (incl. switching the channel): {t_emis * 1000:.0f} ms")
    print(f"emissive pixels above 40/255: {lit * 100:.1f}% of the picture ({'glow found' if lit > 0.001 else 'NOTHING GLOWS - probe not valid'})")
    print(f"viewer restored after the hidden render: mean difference {restored:.2f} (0 = identical)")
    for f, rad, s, tb in results:
        print(f"blur at 1/{f} size, radius {rad}, strength {s}: {tb * 1000:.0f} ms (numpy)")
    print(f"pictures are in {OUT}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    sys.exit(main())
