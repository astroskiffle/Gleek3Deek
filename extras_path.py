"""Optional packages kept beside the program: the packaged .exe has its own Python, so `pip install mitsuba` in some other
environment never reaches it. Whatever is installed into an `extras` folder next to the .exe (see install_raytracing_exe.bat)
is made importable here. It is added at the END of the search path, so the packages inside the .exe always win."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def extras_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return base / "extras"


def read_pth(d: Path) -> tuple:
    """What the `.pth` files in `d` ask for, as Python's own site module reads them: (folders to add to the search path, import lines
    to run). pip puts these beside a package that needs more than its own folder importable (pywin32, which the MCP package uses
    on Windows, lists `win32`, `win32\\lib` and `Pythonwin` this way); a plain `pip install --target` folder is never read by
    `site`, so it is done here."""
    paths, imports = [], []
    try:
        files = sorted(d.glob("*.pth"))
    except OSError:
        return paths, imports
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            ln = ln.strip()
            if not ln or ln.startswith("#"):
                continue
            if ln.startswith(("import ", "import\t")):
                imports.append(ln)
            else:
                p = Path(ln) if os.path.isabs(ln) else d / ln
                if p.is_dir():
                    paths.append(str(p))
    return paths, imports


DLL_FOLDERS = ("", "mitsuba", "drjit", "pywin32_system32", "torch/lib", "torchvision")      # folders whose DLLs a package here may need
SEARCH_DLL_FOLDERS = ("pywin32_system32",)                        # ... and which must also be on sys.path: in a frozen program,
#   pywintypes looks for pywintypes313.dll in the sys.path folders (it ignores add_dll_directory) and fails with "isn't in frozen sys.path"


def add_extras() -> str | None:
    """Make the `extras` folder importable. Returns its path, or None when there is none."""
    d = extras_dir()
    if not d.is_dir():
        return None
    s = str(d)
    if s not in sys.path:
        sys.path.append(s)
    paths, imports = read_pth(d)
    for p in paths:
        if p not in sys.path:
            sys.path.append(p)
    for sub in SEARCH_DLL_FOLDERS:
        p = str(d / sub)
        if (d / sub).is_dir() and p not in sys.path:
            sys.path.append(p)
    add = getattr(os, "add_dll_directory", None)          # Windows: let the packages' own DLLs be found
    if add is not None:
        for sub in DLL_FOLDERS:
            p = d / sub if sub else d
            if p.is_dir():
                try:
                    add(str(p))
                except OSError:
                    pass
    for ln in imports:                                    # e.g. "import pywin32_bootstrap": a package's own set-up; never fatal
        try:
            exec(ln, {})
        except Exception:
            pass
    return s


def prefer_extras_for_cad() -> bool:
    """Run from source (run.bat), for the CAD reader's own process only. cadquery's OpenCASCADE package is built for one exact VTK
    (9.6.2) while the program needs a newer one, so in the same environment the two cannot both be installed and cadquery fails to
    load. `pip install --target extras cadquery` gives cadquery its own matching VTK; this puts that folder FIRST for the reader
    (a process with no window, which only writes the mesh to a file), so it sees a matching set. The packaged program is left as it is.
    Returns True when it did."""
    if getattr(sys, "frozen", False):
        return False
    d = extras_dir()
    if not (d / "cadquery_ocp.libs").is_dir() and not (d / "OCP").is_dir():
        return False
    s = str(d)
    if s in sys.path:
        sys.path.remove(s)
    sys.path.insert(0, s)
    add = getattr(os, "add_dll_directory", None)
    if add is not None:
        for sub in ("", "vtkmodules", "vtk.libs", "cadquery_ocp.libs", "OCP", "numpy.libs", "scipy.libs"):
            p = d / sub if sub else d
            if p.is_dir():
                try:
                    add(str(p))
                except OSError:
                    pass
    return True

