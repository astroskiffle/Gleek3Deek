"""Compares how an OBJ and a GLB (or any models) are lit: the material numbers each part ends up with. Run from the
Gleek3Deek folder:

    .venv\\Scripts\\python diag_obj.py model.obj model.glb [more models]

For every part it prints the strengths VTK will use (ambient, diffuse, specular, specular power), the colours, the
opacity and the shading type, and for an OBJ the Ka / Kd / Ks / Ns lines its .mtl file holds. Ideally give it an OBJ and a
GLB made from the same model. No window opens. The text is also written to diag_obj_out.txt."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder: this script lives in tools/
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
here = os.path.dirname(os.path.abspath(__file__))
lines = []


def say(t=""):
    print(t)
    lines.append(str(t))


def f3(c):
    try:
        return "(" + ", ".join(f"{float(x):.2f}" for x in c) + ")"
    except Exception:
        return str(c)


def mtl_numbers(obj_path: str):
    """The Ka, Kd, Ks, Ns and d lines of each material in the OBJ's .mtl, or None when there is no such file."""
    mtl = os.path.splitext(obj_path)[0] + ".mtl"
    if not os.path.exists(mtl):
        return None
    mats, cur = {}, None
    with open(mtl, encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            w = raw.split()
            if not w:
                continue
            k = w[0].lower()
            if k == "newmtl":
                cur = " ".join(w[1:])
                mats[cur] = {}
            elif cur is not None and k in ("ka", "kd", "ks", "ns", "d", "tr", "illum"):
                mats[cur][k] = " ".join(w[1:])
    return mats


def main():
    paths = sys.argv[1:]
    if not paths:
        print("usage: diag_obj.bat model.obj model.glb [...]")
        return 1
    import formats
    for path in paths:
        say("=" * 78)
        say(path)
        if path.lower().endswith(".obj"):
            mats = mtl_numbers(path)
            if mats is None:
                say("  no .mtl file next to it")
            else:
                say(f"  .mtl materials ({len(mats)}):")
                for name, d in list(mats.items())[:12]:
                    say(f"    {name}: " + "  ".join(f"{k.upper()} {v}" for k, v in d.items()))
        try:
            actors = formats.load_scene(path)
        except Exception as e:
            say(f"  could not be loaded: {type(e).__name__}: {e}")
            continue
        say(f"  {len(actors)} parts as loaded by the program")
        for i, a in enumerate(actors[:12]):
            p = a.GetProperty()
            name = getattr(a, "_name", "") or f"part {i + 1}"
            tex = "texture" if a.GetTexture() is not None else "no texture"
            say(f"  [{name}] {tex}, shading {'PBR' if p.GetInterpolation() == 3 else 'Phong' if p.GetInterpolation() == 2 else 'Gouraud/flat'}")
            say(f"      strength: ambient {p.GetAmbient():.2f}  diffuse {p.GetDiffuse():.2f}  specular {p.GetSpecular():.2f}"
                f"  specular power {p.GetSpecularPower():.1f}  opacity {p.GetOpacity():.2f}")
            say(f"      colour:   ambient {f3(p.GetAmbientColor())}  diffuse {f3(p.GetDiffuseColor())}  specular {f3(p.GetSpecularColor())}")
        if len(actors) > 12:
            say(f"  ... {len(actors) - 12} more parts")
    say("")
    say("What to look for: for the same model, an OBJ with ambient and specular strength 1.00 and a GLB with about 0.15 and 0.20")
    say("is the difference that makes the OBJ look flatter and shinier.")
    with open(os.path.join(here, "diag_obj_out.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
