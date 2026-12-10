"""`Gleek3Deekc.exe formats-check [usd|cad]`: do the optional USD and CAD packages (installed beside the program by
install_formats_exe.bat) load and work inside the program itself? Used by that script, so a problem shows when installing and
not later when a file will not open. Prints one line per part and returns 0 only when every part asked for works."""
from __future__ import annotations

import sys


def _version(dist: str) -> str:
    try:
        from importlib.metadata import version
        return " " + version(dist)
    except Exception:
        return ""


def check_usd() -> str | None:
    """None when usd-core loads here, else the reason."""
    try:
        from pxr import Usd, UsdGeom  # noqa: F401
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.Mesh.Define(stage, "/m")
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return None


def check_cad() -> str | None:
    """None when cadquery and OpenCASCADE load here and can mesh a box, else the reason."""
    try:
        import cadquery as cq
        from OCP.IFSelect import IFSelect_RetDone  # noqa: F401
        from OCP.IGESControl import IGESControl_Reader  # noqa: F401
        import formats
        pd = formats._cq_polydata(cq.Workplane("XY").box(1, 1, 1).val())
        if pd.GetNumberOfPoints() == 0:
            return "a test box came out of the mesher empty"
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return None


def main(argv: list) -> int:
    want = [a.lower() for a in argv if a.lower() in ("usd", "cad")] or ["usd", "cad"]
    bad = 0
    if "usd" in want:
        why = check_usd()
        if why is None:
            print(f"USD: usd-core{_version('usd-core')} loads: OK")
        else:
            bad += 1
            print(f"USD: usd-core is installed but does not work in the program: {why}", file=sys.stderr)
    if "cad" in want:
        why = check_cad()
        if why is None:
            print(f"CAD: cadquery{_version('cadquery')} loads and meshes a test shape: OK")
        else:
            bad += 1
            print(f"CAD: cadquery is installed but does not work in the program: {why}", file=sys.stderr)
    if bad:
        print("Run install_formats_exe.bat again (it must use the same Python version as the program), or delete the 'extras' "
              "folder and run it afresh. A 'No module named ...' line names a standard-library module the program lacks: tell the "
              "author.", file=sys.stderr)
    return 1 if bad else 0
