"""What does assimp-py hand over for a model? Run from the Gleek3Deek folder:

    .venv\\Scripts\\python diag_assimp.py path\\to\\model.fbx

Writes diag_assimp_out.txt next to this file: the shape of each mesh's attributes (vertices, normals, texture coordinates,
colours) and every material's keys, with the texture files it names and whether each exists."""
import os
import sys

import numpy as np

here = os.path.dirname(os.path.abspath(__file__))
lines = []


def say(t=""):
    print(t)
    lines.append(str(t))


def shape(x):
    try:
        a = np.asarray(x)
        return f"{type(x).__name__} -> array {a.dtype} {a.shape}"
    except Exception as e:
        try:
            return f"{type(x).__name__} len {len(x)} (not a plain array: {type(e).__name__})"
        except Exception:
            return type(x).__name__


path = sys.argv[1]
mdir = os.path.dirname(path)
say(f"model: {path}")
import assimp_py

say(f"assimp_py: {getattr(assimp_py, '__version__', '?')}")
scene = assimp_py.import_file(path, assimp_py.Process_Triangulate | assimp_py.Process_JoinIdenticalVertices)
say(f"scene attributes: {[n for n in dir(scene) if not n.startswith('_')]}")
mats = list(getattr(scene, "materials", None) or [])
say(f"{len(scene.meshes)} meshes, {len(mats)} materials")
for i, m in enumerate(scene.meshes):
    say(f"\nmesh {i}: name {getattr(m, 'name', '')!r}, material_index {getattr(m, 'material_index', None)}")
    say(f"  attributes: {[n for n in dir(m) if not n.startswith('_')]}")
    for k in ("vertices", "normals", "indices", "colors", "texcoords", "tangents"):
        v = getattr(m, k, None)
        say(f"  {k}: {'None' if v is None else shape(v)}")
    tc = getattr(m, "texcoords", None)
    if tc is not None:
        try:
            say(f"  texcoords: {len(tc)} channel(s); channel 0: {shape(tc[0])}")
        except Exception as e:
            say(f"  texcoords channel 0: {type(e).__name__}: {e}")
for i, mat in enumerate(mats):
    say(f"\nmaterial {i}:")
    items = mat.items() if hasattr(mat, "items") else []
    for k, v in items:
        if str(k).upper() == "TEXTURES" and isinstance(v, dict):
            for kind, lst in v.items():
                for name in (lst if isinstance(lst, (list, tuple)) else [lst]):
                    found = isinstance(name, str) and os.path.isfile(os.path.join(mdir, name))
                    say(f"  TEXTURES[{kind!r}] -> {name!r} (file exists next to the model: {found})")
        else:
            say(f"  {k}: {v!r}"[:160])
with open(os.path.join(here, "diag_assimp_out.txt"), "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
say("\nWritten to diag_assimp_out.txt")
