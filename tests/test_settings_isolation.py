import os

import pytest

from settings_isolation import isolate_settings


class _FakeSettings:
    """Stands in for QSettings: opens its file under the folder set with setPath, or under `leak` when set."""
    IniFormat, UserScope = 1, 0
    folder = "/home/user/.config"
    leak = None

    @classmethod
    def setDefaultFormat(cls, fmt):
        cls.fmt = fmt

    @classmethod
    def setPath(cls, fmt, scope, path):
        cls.folder = path

    def __init__(self, org, app):
        self._where = os.path.join(self.leak or self.folder, org, app + ".ini")

    def fileName(self):
        return self._where


def test_settings_are_moved_to_a_temporary_folder():
    _FakeSettings.leak = None
    tmp = isolate_settings("gleek_test_", _FakeSettings)
    assert os.path.isdir(tmp) and os.path.basename(tmp).startswith("gleek_test_")
    assert _FakeSettings("Gleek3Deek", "Gleek3Deek").fileName().startswith(tmp)


def test_leaking_settings_are_refused():
    _FakeSettings.leak = "/home/user/.config"
    try:
        with pytest.raises(RuntimeError, match="could not be isolated"):
            isolate_settings("gleek_test_", _FakeSettings)
    finally:
        _FakeSettings.leak = None
