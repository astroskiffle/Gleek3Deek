"""The Details view of the gallery: one row per file with columns (Name, Type, Size, Modified, Rating, Tags), like
Windows Explorer's Details view. It reuses the gallery's own items, selection, drag and drop, menus and keys: the
rows are only painted differently (DetailsDelegate) and a header (DetailsHeader) sits above them."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QStandardItemModel
from PySide6.QtWidgets import QHeaderView, QStyle, QStyledItemDelegate

from formats import human_size
from tag_pills import draw_pill, layout_pills_in_width, pill_size

ROLE_COLS = Qt.UserRole + 4          # the row's text cells after the name: (type, size, modified, rating, tags)
ROLE_COLOR_ = Qt.UserRole + 2        # the colour label (the same number as gallery.ROLE_COLOR)
COLUMNS = ["Name", "Type", "Size", "Modified", "Rating", "Tags"]
DEFAULT_WIDTHS = [220, 100, 70, 125, 70, 120]
ROW_H = 26
ICON_PX = 20
# header column -> (sort index when first clicked, sort index when clicked again); None = not sortable
SORT_BY_COLUMN = {0: (0, 1), 1: (6, 6), 2: (4, 5), 3: (2, 3)}
COLUMN_OF_SORT = {0: (0, Qt.AscendingOrder), 1: (0, Qt.DescendingOrder), 2: (3, Qt.DescendingOrder),
                  3: (3, Qt.AscendingOrder), 4: (2, Qt.DescendingOrder), 5: (2, Qt.AscendingOrder),
                  6: (1, Qt.AscendingOrder)}


def type_label(entry: dict) -> str:
    if entry.get("dir"):
        return "Folder"
    ext = (entry.get("ext") or "").lstrip(".").upper()
    kind = entry.get("kind") if entry.get("related") else ""
    noun = {"image": "image", "text": "text", "data": "data"}.get(kind, "model")
    return f"{ext} {noun}".strip()


def row_cells(entry: dict, meta: dict | None) -> tuple:
    """The text of the cells after the name."""
    m = meta or {}
    if entry.get("dir"):
        return ("Folder", "", "", "", "")
    fixed = entry.get("_cells")                         # what only depends on the file is worked out once
    if fixed is None:
        when = datetime.fromtimestamp(entry["mtime"]).strftime("%Y-%m-%d %H:%M") if entry.get("mtime") else ""
        fixed = entry["_cells"] = (type_label(entry), human_size(entry["size"]), when)
    stars = "★" * int(m.get("rating", 0) or 0)
    return (*fixed, stars, ", ".join(m.get("tags") or []))


def parse_widths(text, count: int = len(COLUMNS)) -> list:
    try:
        w = [int(x) for x in str(text).split(",")]
    except ValueError:
        return list(DEFAULT_WIDTHS)
    if len(w) != count or any(x < 30 or x > 2000 for x in w):
        return list(DEFAULT_WIDTHS)
    return w


class DetailsHeader(QHeaderView):
    """The column headings. A click on Name, Type, Size or Modified asks for that sort (a second click reverses it)."""
    sort_wanted = Signal(int)

    def __init__(self, parent):
        super().__init__(Qt.Horizontal, parent)
        model = QStandardItemModel(0, len(COLUMNS), self)
        model.setHorizontalHeaderLabels(COLUMNS)
        self.setModel(model)
        self.setSectionsClickable(True)
        self.setSectionsMovable(False)
        self.setStretchLastSection(True)
        self.setHighlightSections(False)
        self.setSortIndicatorShown(True)
        self.setMinimumSectionSize(40)
        self.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sectionClicked.connect(self._clicked)
        self._sort = 0

    def show_sort(self, idx: int):
        self._sort = idx
        col, order = COLUMN_OF_SORT.get(idx, (0, Qt.AscendingOrder))
        self.setSortIndicator(col, order)

    def _clicked(self, col: int):
        pair = SORT_BY_COLUMN.get(col)
        if pair is None:
            return
        first, second = pair
        self.sort_wanted.emit(second if self._sort == first else first)

    def widths(self) -> list:
        return [self.sectionSize(i) for i in range(len(COLUMNS))]

    def set_widths(self, widths: list):
        for i, w in enumerate(widths[:len(COLUMNS)]):
            self.resizeSection(i, w)


class DetailsDelegate(QStyledItemDelegate):
    """Paints a whole row: a small icon, the name, then the other cells under the header's columns. The colour label
    shows as a stripe on the left edge; the selection fills the whole row."""

    def __init__(self, view, header):
        super().__init__(view)
        self.header = header

    def sizeHint(self, option, index):
        return QSize(max(200, self.parent().viewport().width()), ROW_H)

    def paint(self, painter, option, index):
        rect = option.rect
        selected = bool(option.state & QStyle.State_Selected)
        pal = option.palette
        painter.save()
        if selected:
            painter.fillRect(rect, pal.highlight())
        elif index.row() % 2:
            c = QColor(pal.base().color())
            painter.fillRect(rect, c.lighter(108) if c.lightness() < 128 else c.darker(104))
        col = index.data(ROLE_COLOR_)
        if col:
            painter.fillRect(QRect(rect.left(), rect.top(), 4, rect.height()), QColor(col))
        painter.setPen(pal.highlightedText().color() if selected else pal.text().color())
        fm = QFontMetrics(painter.font())
        h = self.header
        x0 = h.sectionViewportPosition(0)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(painter, QRect(x0 + 8, rect.top() + (rect.height() - ICON_PX) // 2, ICON_PX, ICON_PX))
        pad = 8 + ICON_PX + 6
        ud = index.data(Qt.UserRole)
        favs = getattr(self.parent(), "favs", None)
        if ud and ud[1] and favs:
            from gallery import draw_fav_star, fav_key        # imported here: gallery imports this module
            if fav_key(ud[0]) in favs:
                draw_fav_star(painter, QRectF(x0 + pad - 3, rect.top(), 14, rect.height()), 13)
                pad += 15
        name = index.data(Qt.DisplayRole) or ""
        w0 = h.sectionSize(0) - pad - 6
        painter.drawText(QRect(x0 + pad, rect.top(), max(0, w0), rect.height()), Qt.AlignVCenter | Qt.AlignLeft,
                         fm.elidedText(name, Qt.ElideMiddle, max(0, w0)))
        cells = index.data(ROLE_COLS) or ()
        for i, text in enumerate(cells, start=1):
            if i >= len(COLUMNS):
                break
            w = h.sectionSize(i) - 12
            if w <= 0 or not text:
                continue
            x0i = h.sectionViewportPosition(i) + 6
            if i == 5:
                # Tags: discrete pill badges instead of one elided ", "-joined string, with a final "+N" chip for
                # whatever doesn't fit -- drawn in their normal (not selection-tinted) colours even on a selected or
                # highlighted row, the same way the colour-label stripe and the row's alternating shade don't change
                # the star rating's colour either: a pill is a distinct badge, not row text, so it stays legible
                # against either background rather than blending into pal.highlight().
                tags_list = [t for t in text.split(", ") if t]
                fitting, remaining = layout_pills_in_width(fm, tags_list, w, spacing=4)
                x = x0i
                for t in fitting:
                    pw = pill_size(fm, t).width()
                    draw_pill(painter, QRect(x, rect.top() + 2, pw, rect.height() - 4), t)
                    x += pw + 4
                if remaining:
                    label = f"+{remaining}"
                    draw_pill(painter, QRect(x, rect.top() + 2, pill_size(fm, label).width(), rect.height() - 4),
                             label)
                continue
            if i == 4:
                # Rating: at the normal row font size, 5 stars don't fit this column's usual width and got
                # elided to "★★★…", hiding exactly the rating a 5-star file most needs to show. Stars don't need
                # to read at body-text size to be legible, so draw them a size smaller instead -- that's enough
                # for all 5 to always fit the column as shipped, however narrow a user has resized it.
                orig_font = painter.font()                 # QFontMetrics has no .font() accessor -- keep the
                star_font = QFont(orig_font)                # real original QFont to restore, and mutate a copy
                base_pt = star_font.pointSizeF() if star_font.pointSizeF() > 0 else star_font.pointSize()
                star_font.setPointSizeF(max(6.0, base_pt * 0.7))
                painter.setFont(star_font)
                star_fm = QFontMetrics(star_font)
                painter.setPen(QColor("#e0b020") if not selected else pal.highlightedText().color())
                painter.drawText(QRect(x0i, rect.top(), w, rect.height()),
                                 Qt.AlignVCenter | Qt.AlignLeft, star_fm.elidedText(text, Qt.ElideRight, w))
                painter.setFont(orig_font)
                painter.setPen(pal.highlightedText().color() if selected else pal.text().color())
                continue
            align = Qt.AlignRight if i == 2 else Qt.AlignLeft          # sizes line up on the right
            painter.drawText(QRect(x0i, rect.top(), w, rect.height()),
                             Qt.AlignVCenter | align, fm.elidedText(text, Qt.ElideRight, w))
        painter.restore()
