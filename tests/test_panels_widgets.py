"""The folding sections of the UV tab. They need the real Qt, so they are skipped when Qt is replaced by stand-ins."""
import pytest

import viewer as viewer_mod

real_qt = viewer_mod._QtBase is not object
needs_qt = pytest.mark.skipif(not real_qt, reason="needs the real Qt")


class _Store:
    def __init__(self):
        self.d = {}

    def value(self, k, default=None):
        return self.d.get(k, default)

    def setValue(self, k, v):
        self.d[k] = v


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@needs_qt
def test_a_section_opens_and_folds_and_remembers(app):
    from panels_widgets import CollapsibleSection
    st = _Store()
    sec = CollapsibleSection("Heatmap", "t_heat", st, expanded=True)
    assert sec.is_expanded() and st.d["ui_section_t_heat"] == "true"
    sec.header.click()
    assert not sec.is_expanded() and not sec.body.isVisibleTo(sec) and st.d["ui_section_t_heat"] == "false"
    again = CollapsibleSection("Heatmap", "t_heat", st, expanded=True)      # a new panel starts the way it was left
    assert not again.is_expanded()


@needs_qt
def test_a_section_without_settings_uses_its_default(app):
    from panels_widgets import CollapsibleSection
    assert CollapsibleSection("A", "a", None, expanded=False).is_expanded() is False
    assert CollapsibleSection("A", "a", None, expanded=True).is_expanded() is True


@needs_qt
def test_a_note_takes_no_room_while_it_is_empty(app):
    from panels_widgets import NoteLabel
    from PySide6.QtWidgets import QWidget
    host = QWidget()
    n = NoteLabel()
    n.setParent(host)
    host.show()
    assert not n.isVisible()
    n.setText("Working…")
    assert n.isVisible()
    n.setText("")
    assert not n.isVisible()
