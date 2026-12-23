"""Small widgets shared by the panels."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget


class CollapsibleSection(QWidget):
    """A titled block of controls that folds away: a flat header button with an arrow, and a body below it.
    Put the controls in `.body_layout`. Whether it is open is remembered in `settings` under ui_section_<key>."""

    def __init__(self, title: str, key: str, settings=None, expanded: bool = True, tip: str = ""):
        super().__init__()
        self._settings, self._key = settings, f"ui_section_{key}"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 0)
        outer.setSpacing(2)
        self.header = QToolButton()
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setAutoRaise(True)
        self.header.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.header.setStyleSheet("QToolButton { border: none; background: transparent; font-weight: 600; text-align: left; padding: 3px 2px; } "
                                  "QToolButton:hover { background: rgba(128, 128, 128, 45); }")
        self.header.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        if tip:
            self.header.setToolTip(tip)
        outer.addWidget(self.header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(14, 0, 0, 4)
        outer.addWidget(self.body)
        self.header.toggled.connect(self.set_expanded)
        self.header.setChecked(self._remembered(expanded))
        self.set_expanded(self.header.isChecked())

    def _remembered(self, default: bool) -> bool:
        try:
            if self._settings is not None:
                return str(self._settings.value(self._key, "true" if default else "false")).lower() in ("1", "true")
        except Exception:
            pass
        return default

    def is_expanded(self) -> bool:
        return self.header.isChecked()

    def set_expanded(self, on: bool):
        on = bool(on)
        self.body.setVisible(on)
        self.header.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        if self.header.isChecked() != on:
            self.header.setChecked(on)
        try:
            if self._settings is not None:
                self._settings.setValue(self._key, "true" if on else "false")
        except Exception:
            pass


class NoteLabel(QLabel):
    """A small wrapped status line that takes no room while it is empty."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("barLabel")
        self.setWordWrap(True)
        self.setVisible(bool(text))

    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))


def hint_label(text: str) -> QLabel:
    """A small grey note under or beside a control."""
    lab = QLabel(text)
    lab.setObjectName("barLabel")
    lab.setTextFormat(Qt.PlainText)                     # text such as <ref_image_0> must show as typed
    lab.setWordWrap(True)
    return lab


def stacked_form() -> QFormLayout:
    """A form for narrow panels: each label sits above its field, so neither is cut off."""
    f = QFormLayout()
    f.setRowWrapPolicy(QFormLayout.WrapAllRows)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    f.setContentsMargins(0, 0, 0, 0)
    f.setVerticalSpacing(4)
    return f
