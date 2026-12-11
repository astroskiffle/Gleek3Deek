import os
import pytest

pytest.importorskip("PySide6")
if not os.environ.get("DISPLAY") and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
    pytest.skip("needs a display", allow_module_level=True)


def test_export_dialog_scope_and_separate_options():
    from PySide6.QtWidgets import QApplication
    import panels_dialogs
    if not isinstance(panels_dialogs.QDialog, type) or not hasattr(panels_dialogs.ExportDialog, "separate"):
        pytest.skip("no Qt")
    app = QApplication.instance() or QApplication([])
    d = panels_dialogs.ExportDialog(None, "Kit", 1000, 3, True, 50, True, selected=2, only_selected=True,
                                    separate=True, origin="base")
    try:
        assert d.only_selected() and d.separate() and d.origin_mode() == "base"
        assert not d.simp.isChecked() and not d.simp.isEnabled()        # nothing is simplified in a per-part export
        d.sep.setChecked(False)
        assert d.origin_mode() == "keep"
        none = panels_dialogs.ExportDialog(None, "Kit", 1000, 3, False, 50, True, selected=0, only_selected=True)
        assert not none.only_selected()
        none.deleteLater()
    finally:
        d.deleteLater()


def test_file_menu_export_does_not_hand_the_checked_flag_to_the_dialog():
    """Regression: File > Export / convert passed Qt's `checked` (False) as `only`, giving "'bool' object is not iterable"."""
    import re
    src = open(os.path.join(os.path.dirname(__file__), "..", "main.py"), encoding="utf-8").read()
    assert "act_export.triggered.connect(self.viewer.open_export_dialog)" not in src
    assert re.search(r"act_export\.triggered\.connect\(lambda[^)]*\)?:\s*self\.viewer\.open_export_dialog\(\)", src)
    v = open(os.path.join(os.path.dirname(__file__), "..", "viewer.py"), encoding="utf-8").read()
    assert "if not isinstance(only, (list, tuple, set, frozenset)):" in v
