import os
import pytest

pytest.importorskip("PySide6")
if not os.environ.get("DISPLAY") and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
    pytest.skip("needs a display", allow_module_level=True)


def test_folder_tree_hides_in_viewer_and_returns(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    import main
    if not isinstance(main.QMainWindow, type) or not hasattr(main.MainWindow, "_apply_left"):
        pytest.skip("no Qt")
    app = QApplication.instance() or QApplication([])
    w = main.MainWindow(None)
    try:
        w.show()
        w.settings.setValue("viewer_tree_open", "false")
        assert w.left_panel.isVisible() and not w.left_btn.isVisible()
        w.stack.setCurrentWidget(w.viewer)
        w._apply_left()
        assert not w.left_panel.isVisible() and w.left_btn.isVisible()
        w._toggle_left()
        assert w.left_panel.isVisible()
        w._toggle_left()
        w.close_viewer()
        assert w.left_panel.isVisible() and not w.left_btn.isVisible()
    finally:
        w.close()
        w.deleteLater()
