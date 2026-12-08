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


def add_extras() -> str | None:
    """Make the `extras` folder importable. Returns its path, or None when there is none."""
    d = extras_dir()
    if not d.is_dir():
        return None
    s = str(d)
    if s not in sys.path:
        sys.path.append(s)
    add = getattr(os, "add_dll_directory", None)          # Windows: let the packages' own DLLs be found
    if add is not None:
        for sub in ("", "mitsuba", "drjit"):
            p = d / sub if sub else d
            if p.is_dir():
                try:
                    add(str(p))
                except OSError:
                    pass
    return s
