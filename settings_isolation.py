"""The app's remembered settings (QSettings), and a way to keep checks and tests away from the user's own.

Every part of the program gets its settings from app_settings(). The check, test and render modes call
isolate_settings() first, which points app_settings() at a new empty file in a temporary folder, so they start from the
defaults and never change what the app remembers. It also checks that this worked, because settings that leak make a
check depend on how the app was last used (a saved Measure tab switch once drew labels into every picture).

Why not QSettings.setDefaultFormat/setPath: Qt uses the default format only for QSettings objects made without an
organisation and application name; QSettings("Gleek3Deek", "Gleek3Deek") always uses the native store (the registry on
Windows), so that approach never isolated anything. The first CI run of the check caught it."""
from __future__ import annotations

import os
import tempfile

ORG = APP = "Gleek3Deek"
_override: str | None = None            # path of the temporary settings file while isolated


def app_settings(qsettings_cls=None):
    """The program's settings: the user's own, or the temporary file after isolate_settings()."""
    if qsettings_cls is None:
        from PySide6.QtCore import QSettings as qsettings_cls
    if _override:
        return qsettings_cls(_override, qsettings_cls.IniFormat)
    return qsettings_cls(ORG, APP)


def isolate_settings(prefix: str = "gleek_", qsettings_cls=None) -> str:
    """Make app_settings() use a new empty temporary file and return its folder. Raises RuntimeError when the settings
    the program would open are not inside it (so the caller never carries on with the user's own)."""
    global _override
    tmp = tempfile.mkdtemp(prefix=prefix)
    _override = os.path.join(tmp, "settings.ini")
    where = os.path.abspath(str(app_settings(qsettings_cls).fileName()))
    if os.path.commonpath([os.path.abspath(tmp), where]) != os.path.abspath(tmp):
        _override = None
        raise RuntimeError(f"the settings could not be isolated: they would be read from {where}, not from {tmp}")
    return tmp


def end_isolation():
    """Back to the user's own settings (for tests of this module)."""
    global _override
    _override = None
