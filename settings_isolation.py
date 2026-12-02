"""Keep the viewer's remembered settings (QSettings) away from the user's own: the check, test and render modes call
isolate_settings() before anything else creates a QSettings, so they start from the defaults and never change what the
app remembers. It also checks that this worked, because settings that leak make a check depend on how the app was last
used (a saved Measure tab switch once drew labels into every picture)."""
from __future__ import annotations

import os
import tempfile


def isolate_settings(prefix: str = "gleek_", qsettings_cls=None) -> str:
    """Point QSettings at a new temporary folder and return its path. Raises RuntimeError when the settings the
    program would open are not inside it (so the caller never carries on with the user's own)."""
    if qsettings_cls is None:
        from PySide6.QtCore import QSettings as qsettings_cls
    tmp = tempfile.mkdtemp(prefix=prefix)
    qsettings_cls.setDefaultFormat(qsettings_cls.IniFormat)
    qsettings_cls.setPath(qsettings_cls.IniFormat, qsettings_cls.UserScope, tmp)
    where = os.path.abspath(str(qsettings_cls("Gleek3Deek", "Gleek3Deek").fileName()))
    if os.path.commonpath([os.path.abspath(tmp), where]) != os.path.abspath(tmp):
        raise RuntimeError(f"the settings could not be isolated: they would be read from {where}, not from {tmp}")
    return tmp
