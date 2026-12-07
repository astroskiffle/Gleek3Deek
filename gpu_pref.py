"""Windows: ask for the high-performance graphics card for this program.

On a laptop with two graphics cards, Windows picks one per program (Settings > System > Display > Graphics). A program Windows has
not seen before usually gets the integrated card. The choice is stored per user in HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences,
keyed by the path of the program's .exe. That is what the Settings page writes; this module writes the same value, for the
program that is actually running (the real interpreter behind a virtual environment or a Microsoft Store Python, whose path
cannot be browsed to in Settings)."""

from __future__ import annotations

import ntpath
import os
import sys

KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
HIGH = "GpuPreference=2;"


def running_exe() -> str:
    """The .exe of this very process (not a launcher or a Store alias)."""
    if os.name != "nt":
        return sys.executable
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1040)
        ctypes.windll.kernel32.GetModuleFileNameW(None, buf, 1040)
        return buf.value or sys.executable
    except Exception:
        return sys.executable


def candidate_paths() -> list:
    """Every .exe path that could stand for this program: the running one, the interpreter and its windowless twin."""
    found = []
    for p in (running_exe(), sys.executable, getattr(sys, "_base_executable", "")):
        if not p:
            continue
        mod = ntpath if "\\" in p else os.path                  # Windows paths, also when judged on another system
        for q in (p, mod.join(mod.dirname(p), "pythonw.exe") if mod.basename(p).lower() == "python.exe" else ""):
            if q and q not in found:
                found.append(q)
    return found


def set_high_performance(paths: list) -> list:
    """Write the preference for each path; returns the paths written. Windows only (an empty list elsewhere)."""
    try:
        import winreg
    except ImportError:
        return []
    done = []
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        for p in paths:
            winreg.SetValueEx(k, p, 0, winreg.REG_SZ, HIGH)
            done.append(p)
    return done


def current_preference(path: str) -> str:
    """The stored preference text for a path ('' when none)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return str(winreg.QueryValueEx(k, path)[0])
    except Exception:
        return ""


def already_high(paths: list) -> bool:
    return bool(paths) and all("GpuPreference=2" in current_preference(p) for p in paths)


STORE_NOTE = ("This copy of Python comes from the Microsoft Store. Windows often ignores the graphics-card setting for Store "
              "programs, so Gleek3Deek can stay on the integrated card even though the setting is saved. The fix is to run it "
              "on Python from python.org: install it from https://www.python.org/downloads/, then run use_pythonorg.bat in "
              "the Gleek3Deek folder (or delete the .venv folder and start run.bat again with that Python first on your PATH).")


def is_store_python() -> bool:
    """True when this program runs on the Microsoft Store's Python (a packaged app, which Windows treats apart from ordinary programs)."""
    if os.name != "nt":
        return False
    for p in (running_exe(), sys.executable, getattr(sys, "_base_executable", "")):
        if p and "\\windowsapps\\" in p.lower().replace("/", "\\"):
            return True
    return False
