"""Diagnostic for the UV heatmap look on the model. Run from the Gleek3Deek folder:

    .venv\\Scripts\\python diag_heat.py path\\to\\model.glb

It opens the model in a real viewer window, runs the UV analysis, switches the texel-density heatmap on and measures how
much of every part comes out near-black (the heatmap should be smooth green/blue/red), then tries a few switches on the
worst part. It writes diag_heat_out.txt and some pictures into the folder diag_heat_out next to this file."""
import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
here = os.path.dirname(os.path.abspath(__file__))
out_dir = os.path.join(here, "diag_heat_out")
os.makedirs(out_dir, exist_ok=True)
lines = []


def say(t=""):
    print(t)
    lines.append(str(t))


def _nrep(sp):
    try:
        return sp.GetNumberOfShaderReplacements()
    except Exception:
        return "?"


def main():
    path = sys.argv[1]
    from PySide6.QtCore import Qt
    from settings_isolation import isolate_settings
    settings_dir = isolate_settings("gleek_diagheat_")
    from PySide6.QtWidgets import QApplication
    import formats
    from gpucheck import _save_png, _to_array, _wait
    from viewer import Viewer

    app = QApplication(sys.argv[:1])
    v = Viewer()
    v.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    v.resize(1100, 800)
    v.move(0, 0)
    v.show()
    v.shot_scale = 1
    _wait(app, 0.3)
    say(f"model: {path}")
    actors = formats.load_scene(path)
    v.show_model(actors, os.path.basename(path), "")
    v.set_view("front")
    v.set_background(3, announce=False)                  # white: anything that is not white belongs to the model
    v.set_grid(False)
    v.set_axes(False)
    v.set_info_visible(False)
    _wait(app, 0.3)
    say(f"{len(v.actors)} parts; Fake AO {v.env.get('fake_ao')}, AO map {v.ao_map_on}, vertex tint {v.vertex_tint}, "
        f"environment {v.env.get('enabled')}, surface lighting {v.env.get('lighting', '?')}")

    data = v._uv_collect()
    v._uv_token += 1
    v._uv_task = None
    v._uv_done(v._uv_token, data)
    v.set_uv_heat("density")
    _wait(app, 0.5)
    v.rw.Render()

    def shot(name=None):
        v.rw.Render()
        _wait(app, 0.2)
        arr = _to_array(v.grab_image())
        if name:
            _save_png(arr, os.path.join(out_dir, name))
        return arr

    def dark_share(arr):
        model = arr.min(axis=2) < 235                    # not the white background
        if not model.any():
            return 0.0, 0
        dark = arr.max(axis=2) < 45
        return float((dark & model).sum()) / float(model.sum()), int(model.sum())

    shot("heat_all.png")
    say("")
    say("Per part (heatmap on):")
    worst, worst_share = None, -1.0
    for i, a in enumerate(v.actors):
        pd = formats._mapper_data(a.GetMapper())
        m = a.GetMapper()
        d = v._uv_data[i] if i < len(v._uv_data) else None
        prop = a.GetProperty()
        cd = pd.GetCellData().GetScalars() if pd is not None else None
        pdsc = pd.GetPointData().GetScalars() if pd is not None else None
        sp = a.GetShaderProperty()
        say(f"part {i} {getattr(a, '_name', '')!r}: cells {pd.GetNumberOfCells() if pd else '?'}, "
            f"UV data {'none' if d is None else 'first %s npoly %s tris %s' % (d['first'], d['npoly'], len(d['tris']))}")
        say(f"   heat applied {id(a) in v._uv_saved}; scalar visibility {m.GetScalarVisibility()}, mode {m.GetScalarMode()}, "
            f"colour mode {m.GetColorMode()}; cell scalars {None if cd is None else (cd.GetName(), cd.GetNumberOfComponents(), cd.GetNumberOfTuples())}; "
            f"point scalars {None if pdsc is None else (pdsc.GetName(), pdsc.GetNumberOfComponents())}")
        say(f"   opacity {prop.GetOpacity():.2f}, lighting {prop.GetLighting()}, interpolation {prop.GetInterpolation()}, "
            f"texture {'yes' if a.GetTexture() is not None else 'no'}, force translucent {bool(a.GetForceTranslucent())}, "
            f"translucent geometry {bool(a.HasTranslucentPolygonalGeometry())}, shader replacements {_nrep(sp)}")
        say(f"   cutout {getattr(a, '_cutout', False)}, emissive k {getattr(a, '_emis_k', 0)}, emissive only {getattr(a, '_emis_only', False)}, "
            f"vertex colours {getattr(a, '_vcol', False)}, AO map xf {getattr(a, '_ao_xf', None) is not None}, AO arr {getattr(a, '_ao_arr', None) is not None}")
        try:
            names = [tn for tn in ("albedoTex", "materialTex", "normalTex", "emissiveTex", "aoTex", "anisotropyTex", "coatNormalTex")
                     if prop.GetTexture(tn) is not None]
        except Exception:
            names = "?"
        say(f"   material textures still bound: {names}")
        v.isolate_part(i)
        arr = shot()
        share, px = dark_share(arr)
        say(f"   alone on screen: {px} model pixels, {100 * share:.1f}% near-black")
        if px > 500 and share > worst_share:
            worst, worst_share = i, share
    v.show_all_parts()
    say("")
    if worst is None or worst_share < 0.02:
        say("No part has a noticeable share of near-black pixels.")
    else:
        say(f"Worst part: {worst} ({100 * worst_share:.1f}% near-black). Switching things off one after another on it:")
        v.isolate_part(worst)
        steps = [("as it is", lambda: None),
                 ("AO map off", lambda: v.set_ao_map(False)),
                 ("Fake AO off", lambda: (v.env.update(fake_ao=False), v._install_env())),
                 ("environment lighting off", lambda: v.set_environment_enabled(False)),
                 ("material transparency off", lambda: (setattr(v, "transparent", False), v._sync_transp_action(False), v._install_env()))]
        for n, (label, fn) in enumerate(steps):
            try:
                fn()
            except Exception as e:
                say(f"   {label}: could not switch ({e})")
            arr = shot(f"worst_{n}_{label.replace(' ', '_')}.png")
            share, px = dark_share(arr)
            say(f"   {label}: {100 * share:.1f}% near-black")
    with open(os.path.join(here, "diag_heat_out.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    say("")
    say("Written: diag_heat_out.txt and the folder diag_heat_out (pictures).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
