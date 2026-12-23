"""Test setup. The logic under test needs only numpy, so VTK and Qt are replaced by stand-ins when they are not
installed (as on a CI runner). With the real packages installed, the tests use them."""
import importlib.abc
import importlib.machinery
import os
import sys
from unittest.mock import MagicMock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _missing(name: str) -> bool:
    try:
        __import__(name)
        return False
    except Exception:
        return True


class _Stub(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, roots):
        self.roots = set(roots)

    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in self.roots:
            return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        m = MagicMock()
        m.__name__, m.__path__, m.__spec__, m.__loader__ = spec.name, [], spec, self
        return m

    def exec_module(self, module):
        pass


_stubbed = [r for r in ("vtkmodules", "PySide6") if _missing(r)]
if _stubbed:
    sys.meta_path.insert(0, _Stub(_stubbed))


import pytest  # noqa: E402

if "PySide6" not in _stubbed:                      # real Qt: the tests must never read or change the user's own settings
    from settings_isolation import isolate_settings
    isolate_settings("gleek_tests_")


@pytest.fixture(autouse=True)
def _fresh_settings():
    """What one test makes the program remember (a panel's last choices, say) must not decide how the next one starts."""
    yield
    if "PySide6" not in _stubbed and "PySide6.QtCore" in sys.modules:
        from settings_isolation import app_settings
        s = app_settings()
        s.clear()
        s.sync()


@pytest.fixture(autouse=True)
def _release_viewers():
    """Every Viewer owns an OpenGL context (software GL here: threads plus full-size buffers). Tests that build one and never
    close it left them all alive, so the full run grew by gigabytes and was sometimes killed. Shut down and delete whatever
    a test leaves behind."""
    yield
    if "PySide6.QtWidgets" not in sys.modules or isinstance(sys.modules["PySide6.QtWidgets"], MagicMock):
        return
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QCoreApplication, QEvent
        app = QApplication.instance()
        if app is None:
            return
        import viewer as _v
        for w in app.allWidgets():
            if isinstance(w, _v.Viewer):
                try:
                    w.shutdown()
                except Exception:
                    pass
                w.hide()
                w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    except Exception:
        pass
