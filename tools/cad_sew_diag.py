r"""Why did stitching a CAD file's loose surfaces not give a solid?  Run from the program's folder:

    .venv\Scripts\python tools\cad_sew_diag.py "D:\path\to\file.igs"

It reads the file the way the CAD reader does, then tries OpenCASCADE's sewing at several tolerances and prints, for each: how many
gaps were left (free edges), how many shells came out, how many of them closed, and the volume of the solids made. Nothing is written.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import extras_path  # noqa: E402

print("extras put first:", extras_path.prefer_extras_for_cad())

import cadquery as cq  # noqa: E402
from OCP.BRep import BRep_Tool  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing  # noqa: E402

path = sys.argv[1] if len(sys.argv) > 1 else ""
if not os.path.isfile(path):
    sys.exit("usage: python tools/cad_sew_diag.py FILE.igs|.step|.brep")
ext = os.path.splitext(path)[1].lower()
t0 = time.time()
if ext in (".igs", ".iges"):
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Reader
    r = IGESControl_Reader()
    if r.ReadFile(path) != IFSelect_RetDone:
        sys.exit("the IGES reader could not read the file")
    r.TransferRoots()
    shape = cq.Shape.cast(r.OneShape())
elif ext in (".step", ".stp"):
    shape = cq.Compound.makeCompound(list(cq.importers.importStep(path).vals()))
else:
    shape = cq.Compound.makeCompound(list(cq.importers.importBrep(path).vals()))
faces = list(shape.Faces())
bb = shape.BoundingBox()
print(f"read in {time.time() - t0:.1f}s: type {shape.ShapeType()}, {len(list(shape.Solids()))} solids, "
      f"{len(list(shape.Shells()))} shells, {len(faces)} faces, diagonal {bb.DiagonalLength:.3f}, area {shape.Area():.2f}")
print(f"the program's tolerance would be {min(max(bb.DiagonalLength * 1e-5, 0.0001), 0.05):.5f}\n")
print(f"{'tolerance':>10} {'seconds':>8} {'free edges':>11} {'faces':>6} {'shells':>7} {'closed':>7} {'volume':>14}")
for tol in (0.0001, 0.001, 0.003, 0.01, 0.05, 0.1, 0.5):
    t1 = time.time()
    try:
        sw = BRepBuilderAPI_Sewing(tol)
        for f in faces:
            sw.Add(f.wrapped)
        sw.Perform()
        sewn = cq.Shape.cast(sw.SewedShape())
        shells = list(sewn.Shells())
        closed = [s for s in shells if BRep_Tool.IsClosed_s(s.wrapped)]
        vol = 0.0
        for s in closed:
            try:
                vol += abs(cq.Solid.makeSolid(s).Volume())
            except Exception as e:
                print("   makeSolid failed:", type(e).__name__, e)
        print(f"{tol:>10g} {time.time() - t1:>8.1f} {sw.NbFreeEdges():>11} {len(list(sewn.Faces())):>6} {len(shells):>7} "
              f"{len(closed):>7} {vol:>14.1f}")
    except Exception as e:
        print(f"{tol:>10g} failed: {type(e).__name__}: {e}")
