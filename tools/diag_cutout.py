"""Diagnostic for cut-out (leaf) textures. Run from the Gleek3Deek folder:

    .venv\\Scripts\\python diag_cutout.py path\\to\\model.glb

It loads the model the way the viewer does and writes what it found about every part (texture, alpha, transparency flags,
whether it is treated as a cut-out) to diag_cutout_out.txt next to this file."""
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import formats

here = os.path.dirname(os.path.abspath(__file__))
lines = []


def say(t=""):
    print(t)
    lines.append(str(t))


path = sys.argv[1]
say(f"model: {path}")
actors = formats.load_scene(path)
say(f"{len(actors)} parts")
for i, a in enumerate(actors):
    prop = a.GetProperty()
    m = a.GetMapper()
    ds = formats._mapper_data(m)
    say("")
    say(f"part {i}: faces {getattr(a, '_faces', '?')}, name {getattr(a, '_name', '')!r}")
    say(f"  opacity {prop.GetOpacity():.3f}, force opaque {bool(a.GetForceOpaque())}, force translucent {bool(a.GetForceTranslucent())}")
    try:
        say(f"  has translucent geometry (VTK): {bool(a.HasTranslucentPolygonalGeometry())}")
    except Exception as e:
        say(f"  has translucent geometry: ? ({e})")
    tex = a.GetTexture()
    say(f"  actor texture: {'yes' if tex is not None else 'NO'}")
    if tex is not None:
        img = tex.GetInput()
        sc = img.GetPointData().GetScalars() if img is not None else None
        if sc is not None:
            arr = formats.numpy_support.vtk_to_numpy(sc)
            say(f"  texture {img.GetDimensions()[:2]}, {sc.GetNumberOfComponents()} components, dtype {arr.dtype}")
            if sc.GetNumberOfComponents() in (2, 4):
                al = arr[:, -1]
                say(f"  alpha: min {al.min()} max {al.max()} mean {al.mean():.1f}; clear(<128) {np.mean(al < 128):.3f}, "
                    f"binary share {np.mean((al <= 16) | (al >= 239)):.3f}")
                say(f"  detect_cutout says: {formats.detect_cutout(al)}")
    try:
        names = [prop.GetTextureName(k) if hasattr(prop, 'GetTextureName') else '?' for k in range(0)]
    except Exception:
        names = []
    for tn in ("albedoTex", "materialTex", "normalTex", "emissiveTex", "aoTex", "occlusionTex", "ormTex", "anisotropyTex", "coatTex"):
        try:
            say(f"  property texture {tn}: {'yes' if prop.GetTexture(tn) is not None else 'no'}")
        except Exception:
            pass
    if ds is not None:
        pd = ds.GetPointData()
        say(f"  tcoords: {'yes' if pd.GetTCoords() is not None else 'NO'}; point arrays: "
            f"{[pd.GetArrayName(k) for k in range(pd.GetNumberOfArrays())]}")
        say(f"  scalar visibility: {bool(m.GetScalarVisibility())}, colour mode {m.GetColorModeAsString()}, "
            f"scalar mode {m.GetScalarModeAsString()}, interpolate scalars before mapping {bool(m.GetInterpolateScalarsBeforeMapping())}")
        for k in range(pd.GetNumberOfArrays()):
            ar = pd.GetArray(k)
            if ar is not None and ar.GetNumberOfComponents() in (3, 4) and (ar.GetName() or "").lower() in ("colors", "color_0", "color", "rgba", "rgb"):
                v = formats.numpy_support.vtk_to_numpy(ar).astype(float)
                top = 255.0 if v.max() > 1.5 else 1.0
                say(f"  colour array {ar.GetName()!r}: mean rgb {(v[:, :3].mean(0) / top).round(3).tolist()}, min {v[:, :3].min() / top:.3f}")
        say(f"  property colour {tuple(round(c, 3) for c in prop.GetColor())}, interpolation {prop.GetInterpolationAsString()}, "
            f"ambient {prop.GetAmbient():.2f}, specular {prop.GetSpecular():.2f}, metallic {prop.GetMetallic():.2f}, roughness {prop.GetRoughness():.2f}")
        say(f"  _pbr {getattr(a, '_pbr', None)}, _pbr_map {getattr(a, '_pbr_map', None)}, _emis_flat {getattr(a, '_emis_flat', None)}")
    tr = getattr(a, "_tr", None)
    if tr is None:
        say("  _tr: none (no transparency record)")
    else:
        say(f"  _tr: has_effect {tr.has_effect}, cutout {getattr(tr, 'cutout', '?')}, layers {len(tr.layers)}, saved opacity {tr.opacity:.3f}, stray alpha {getattr(tr, 'stray_alpha', '?')}, opaque material {getattr(tr, 'opaque_material', '?')}")
        for _i, (_arr, _own, _view, _orig) in enumerate(tr.layers):
            say(f"  original alpha of layer {_i}: min {int(_orig.min())}, share below 250: {float((_orig < 250).mean()):.4f}")
        tr.apply(a, solid=False)
        say(f"  after 'respect transparency': _cutout {getattr(a, '_cutout', '?')}, force opaque {bool(a.GetForceOpaque())}, "
            f"force translucent {bool(a.GetForceTranslucent())}, opacity {prop.GetOpacity():.3f}")
with open(os.path.join(here, "diag_cutout_out.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
say("")
say("Written to diag_cutout_out.txt")
