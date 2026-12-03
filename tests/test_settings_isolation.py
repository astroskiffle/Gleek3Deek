import os

import pytest

import settings_isolation
from settings_isolation import app_settings, end_isolation, isolate_settings


class _FakeSettings:
    """Stands in for QSettings: QSettings(org, app) opens the user's own file; QSettings(path, IniFormat) that file
    (or, when `leak` is set, still the user's own, as the broken approach did)."""
    IniFormat = 1
    user_file = "/home/user/.config/Gleek3Deek/Gleek3Deek.conf"
    leak = False

    def __init__(self, a, b=None):
        self._where = a if (b == self.IniFormat and not self.leak) else self.user_file

    def fileName(self):
        return self._where


@pytest.fixture(autouse=True)
def _back_to_normal():
    end_isolation()                       # another test may have left the settings isolated
    yield
    end_isolation()
    _FakeSettings.leak = False


def test_settings_are_the_users_own_until_isolated():
    assert app_settings(_FakeSettings).fileName() == _FakeSettings.user_file


def test_isolated_settings_live_in_a_temporary_folder():
    tmp = isolate_settings("gleek_test_", _FakeSettings)
    assert os.path.isdir(tmp) and os.path.basename(tmp).startswith("gleek_test_")
    assert app_settings(_FakeSettings).fileName() == os.path.join(tmp, "settings.ini")
    end_isolation()
    assert app_settings(_FakeSettings).fileName() == _FakeSettings.user_file


def test_leaking_settings_are_refused_and_nothing_stays_isolated():
    _FakeSettings.leak = True
    with pytest.raises(RuntimeError, match="could not be isolated"):
        isolate_settings("gleek_test_", _FakeSettings)
    assert settings_isolation._override is None


def test_every_part_of_the_program_gets_its_settings_from_app_settings():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name in os.listdir(root):
        if name.endswith(".py") and name != "settings_isolation.py":
            with open(os.path.join(root, name), encoding="utf-8") as f:
                assert 'QSettings("Gleek3Deek"' not in f.read(), name
