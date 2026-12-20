"""Pill-badge (chip) rendering for tags, the rounded-rect style used by commercial DAM/asset-manager apps (and
Gmail-style token fields), instead of plain comma text or a plain row label.

One pure drawing primitive (`draw_pill`) is shared by two different consumers, because the two places tags show up
in this app have genuinely different layout needs:

- The tag-*browsing* menus (gallery.py's `TagColumnList`, and the "Existing tags" picker in panels_dialogs.py's
  `TagsDialog`) live in a fixed-size popup or a capped list, specifically built (see TagColumnList's own docstring)
  to wrap into columns rather than scroll. That uniform-grid/column-wrap layout is left completely alone here --
  only how each cell is *painted* changes, via `PillItemDelegate`, which reuses `draw_pill`.
- The tag-*editing* field in `TagsDialog` (what used to be a comma-separated QLineEdit) is the one place a true,
  Gmail-style flowing row of removable chips -- wrapping by each chip's own text width, not a uniform grid -- makes
  sense, since it's a small, growable field in a resizable dialog, not a fixed popup. `TagPillEdit` below is a real
  widget tree (`FlowLayout` + `TagPill`), and `TagPill.paintEvent` also calls `draw_pill`, so both paths look the
  same pill, even though one is delegate-painted list cells and the other is real child widgets.
"""
from __future__ import annotations

import theme
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLayout, QLineEdit, QPushButton, QStyle, QStyledItemDelegate,
                                QVBoxLayout, QWidget, QWidgetItem)

PILL_BG = theme.RAISED_2
PILL_BORDER = theme.BORDER_HI
PILL_TEXT = theme.TEXT_2
PILL_SELECTED_BG = theme.SELECT_BG
PILL_SELECTED_BORDER = theme.SELECT_EDGE
PILL_SELECTED_TEXT = theme.WHITE


def pill_size(fm, text: str, h_pad: int = 10, height: int = None) -> QSize:
    """The size a pill needs to show `text` in full (no eliding)."""
    h = height if height is not None else fm.height() + 8
    return QSize(fm.horizontalAdvance(text) + 2 * h_pad, h)


def draw_pill(painter: QPainter, rect: QRect, text: str, selected: bool = False, margin: int = 2):
    """Paints one rounded-rect chip filling `rect` (inset by `margin`), eliding `text` if it doesn't fit. Used both
    by TagPill.paintEvent (a real widget) and PillItemDelegate.paint (a QListWidget cell) -- a plain function, not a
    widget method, so both can call it without one depending on the other."""
    r = rect.adjusted(margin, margin, -margin, -margin)
    if not r.isValid():
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    bg = QColor(PILL_SELECTED_BG if selected else PILL_BG)
    border = QColor(PILL_SELECTED_BORDER if selected else PILL_BORDER)
    fg = QColor(PILL_SELECTED_TEXT if selected else PILL_TEXT)
    painter.setPen(QPen(border, 1))
    painter.setBrush(QBrush(bg))
    radius = r.height() / 2
    painter.drawRoundedRect(r, radius, radius)
    painter.setPen(QPen(fg))
    fm = painter.fontMetrics()
    elided = fm.elidedText(text, Qt.ElideRight, max(0, r.width() - 14))
    painter.drawText(r, Qt.AlignCenter, elided)
    painter.restore()


def layout_pills_in_width(fm, tags: list, available_width: int, spacing: int = 4):
    """Greedily fits as many whole pills (left to right) as will fit `available_width`, leaving room for a final
    "+N" overflow chip if anything is left over. Returns (fitting_tags, remaining_count). Used by a delegate that
    draws a single row of pills in a fixed-width cell (the Details view's Tags column), which can't wrap onto a
    second line the way a free-flowing widget can."""
    fitting, used = [], 0
    for i, t in enumerate(tags):
        remaining_after = len(tags) - i - 1
        w = pill_size(fm, t).width()
        overflow_w = pill_size(fm, f"+{remaining_after}").width() if remaining_after else 0
        budget = available_width - (overflow_w + spacing if remaining_after else 0)
        if used + w > budget and fitting:
            return fitting, len(tags) - len(fitting)
        used += w + spacing
        fitting.append(t)
    return fitting, 0


class PillItemDelegate(QStyledItemDelegate):
    """Paints each row of a QListWidget as a rounded-rect pill (its DisplayRole text) instead of plain row text --
    the list's own layout (uniform grid, column-wrap, selection, no scrolling) is untouched; only the paint changes.
    Used by gallery.py's TagColumnList and TagsDialog's "Existing tags" picker."""

    def paint(self, painter, option, index):
        painter.save()
        selected = bool(option.state & QStyle.State_Selected)
        draw_pill(painter, option.rect, index.data(Qt.DisplayRole) or "", selected=selected)
        painter.restore()


class FlowLayout(QLayout):
    """The standard Qt "flow layout" recipe: lays out its children left to right, wrapping onto a new line when the
    next child would overflow the available width -- unlike a grid, each child keeps its own natural width, so
    short and long tags pack in rather than each taking a uniform cell."""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h_spacing, self._v_spacing = h_spacing, v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def addWidget(self, widget):
        widget.setParent(self.parentWidget())
        self.addChildWidget(widget)
        self.addItem(QWidgetItem(widget))

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        left, top, right, bottom = self.getContentsMargins()
        size += QSize(left + right, top + bottom)
        return size

    def _do_layout(self, rect, apply: bool):
        left, top, right, bottom = self.getContentsMargins()
        effective = rect.adjusted(left, top, -right, -bottom)
        x, y = effective.x(), effective.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() and line_height > 0:
                x = effective.x()
                y += line_height + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + bottom


class TagPill(QWidget):
    """One rounded-rect tag chip as a real widget (so it can sit inside a FlowLayout): paints itself with
    draw_pill, and when `removable`, shows a small x button that emits `removed`."""
    clicked = Signal(str)
    removed = Signal(str)

    def __init__(self, tag: str, removable: bool = False, parent=None):
        super().__init__(parent)
        self.tag = tag
        self._removable = removable
        fm = self.fontMetrics()
        extra = 20 if removable else 0
        self._base_size = pill_size(fm, tag, h_pad=12)
        self.setFixedSize(self._base_size.width() + extra, self._base_size.height())
        if removable:
            close = QPushButton("\u00d7", self)
            close.setFlat(True)
            close.setCursor(Qt.PointingHandCursor)
            close.setFixedSize(16, self._base_size.height() - 4)
            close.move(self._base_size.width() - 2, 2)
            close.setStyleSheet(f"QPushButton {{ border:none; background:transparent; color:{PILL_TEXT}; "
                                f"font-weight:bold; }} QPushButton:hover {{ color:{theme.DANGER_TEXT}; }}")
            close.clicked.connect(lambda: self.removed.emit(self.tag))
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, ev):
        painter = QPainter(self)
        draw_pill(painter, self.rect(), self.tag)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.clicked.emit(self.tag)
        super().mousePressEvent(ev)


class TagPillEdit(QWidget):
    """An editable, tokenized tag field: committed tags show as removable pills in a flowing row, with a plain text
    box below to type a new one -- replaces the old comma-separated QLineEdit in the Edit Tags dialog. Enter or a
    comma commits the typed text as a new pill (splitting on commas, so pasting "a, b, c" adds three); Backspace in
    an empty box removes the last pill; a pill's own x removes it. Tags are de-duplicated case-insensitively and
    cleaned the same way library.clean_tag() does everywhere else."""
    changed = Signal()

    def __init__(self, tags=None, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        self._pills_host = QWidget()
        self._flow = FlowLayout(self._pills_host, margin=0, h_spacing=6, v_spacing=6)
        outer.addWidget(self._pills_host)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Type a tag and press Enter…")
        self.entry.installEventFilter(self)
        self.entry.returnPressed.connect(self._commit_typed)
        outer.addWidget(self.entry)
        self._tags = []
        self.set_tags(tags or [])

    def set_tags(self, tags):
        self._tags = []
        for t in tags:
            self._add(t)
        self._relayout()

    def tags(self) -> list:
        return list(self._tags)

    def _add(self, raw: str):
        import library
        t = library.clean_tag(raw)
        if t and not any(x.lower() == t.lower() for x in self._tags):
            self._tags.append(t)

    def _remove(self, tag: str):
        self._tags = [t for t in self._tags if t != tag]
        self._relayout()
        self.changed.emit()

    def _relayout(self):
        while self._flow.count():
            item = self._flow.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for t in self._tags:
            pill = TagPill(t, removable=True)
            pill.removed.connect(self._remove)
            self._flow.addWidget(pill)

    def _commit_typed(self):
        text = self.entry.text()
        if not text.strip():
            return
        before = set(self._tags)
        for part in text.split(","):
            self._add(part)
        self.entry.clear()
        if set(self._tags) != before:
            self._relayout()
            self.changed.emit()

    def eventFilter(self, obj, ev):
        if obj is self.entry and ev.type() == QEvent.Type.KeyPress:
            if ev.key() == Qt.Key_Comma:
                self._commit_typed()
                return True
            if ev.key() == Qt.Key_Backspace and not self.entry.text() and self._tags:
                self._remove(self._tags[-1])
                return True
        return super().eventFilter(obj, ev)
