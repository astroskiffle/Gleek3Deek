"""Command-line helpers shared by every mode: --version, --list-formats and the extra detail of --verbose.

Nothing here needs a window. --version needs nothing but app_info; --list-formats reads the format tables in formats.py.
"""
from __future__ import annotations

import os
import sys

from app_info import ABOUT, APP_NAME


def version_text() -> str:
    return f"{APP_NAME} {ABOUT.get('version') or '(unversioned)'}"


def formats_text() -> str:
    """The file types the app recognises, by how they are read."""
    import formats as F
    groups = [
        ("Built in", sorted(F.NATIVE)),
        ("USD (needs: pip install usd-core)", sorted(F.USD)),
        ("CAD (read with OpenCASCADE)", sorted(F.CAD)),
        ("Through Assimp", sorted(F.ASSIMP - F.USD)),
        ("Blender (needs Blender installed)", sorted(F.BLENDER)),
        ("Motion only, nothing to draw", sorted(F.NO_MESH)),
        ("Recognised, not readable", sorted(F.UNSUPPORTED_PROPRIETARY)),
    ]
    lines = [f"{APP_NAME} file types (.mesh.xml counts as one extension):"]
    for title, exts in groups:
        if exts:
            lines.append(f"  {title}:")
            lines.append("    " + " ".join(exts))
    lines.append("")
    lines.append("Readable: " + str(len(F.NATIVE | F.USD | F.CAD | (F.ASSIMP) | F.BLENDER)) + " types; "
                 "every one of them can be audited and rendered from the command line.")
    return "\n".join(lines)


def libs_line() -> str:
    """Python and the main libraries, for a bug report."""
    bits = [f"Python {sys.version.split()[0]}"]
    for mod, label in (("PySide6", "PySide6"), ("vtkmodules.vtkCommonCore", "VTK"), ("numpy", "numpy"), ("mitsuba", "Mitsuba")):
        try:
            m = __import__(mod, fromlist=["x"])
            ver = getattr(m, "__version__", None)
            if ver is None and label == "VTK":
                ver = m.vtkVersion.GetVTKVersion()
            bits.append(f"{label} {ver}" if ver else label)
        except Exception:
            pass
    return ", ".join(bits)


def log_pos() -> int:
    try:
        import formats
        return os.path.getsize(formats._VTK_LOG_PATH)
    except Exception:
        return 0


def log_since(pos: int, limit: int = 40) -> list:
    """Lines the graphics library wrote to its log since `pos`: warnings and errors it did not otherwise report."""
    try:
        import formats
        with open(formats._VTK_LOG_PATH, "rb") as fh:
            fh.seek(pos)
            text = fh.read().decode("utf-8", "replace")
    except Exception:
        return []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-limit:]


class Verbose:
    """Extra detail on stderr (so a JSON or CSV result on stdout stays clean)."""

    def __init__(self, on: bool):
        self.on = bool(on)
        self.start = log_pos() if on else 0

    def say(self, text: str):
        if self.on:
            print("[verbose] " + text, file=sys.stderr, flush=True)

    def header(self, *extra):
        self.say(version_text() + ", " + libs_line())
        for e in extra:
            self.say(e)

    def finish(self):
        if not self.on:
            return
        lines = log_since(self.start)
        self.say(f"graphics log: {len(lines)} line(s)" + (" (last shown)" if lines else ""))
        for ln in lines:
            print("[verbose]   " + ln, file=sys.stderr, flush=True)


def handle_info_flags(argv) -> bool:
    """--version / --list-formats anywhere on the command line: print the answer and say so (the caller then exits 0)."""
    argv = list(argv)
    if "--version" in argv:
        print(version_text())
        return True
    if "--list-formats" in argv:
        print(formats_text())
        return True
    return False
