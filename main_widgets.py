"""Widgets of the main window: the About dialog, the dark style sheet, the dock panel classes, the toolbar icons,
the pane frame, the folder tree and its favourite-star delegate.
(Split out of main.py.)"""

from __future__ import annotations

import html
import os
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtCore import QPointF, QRectF, QSize
from PySide6.QtWidgets import QTextBrowser, QDialog, QPushButton, QSizePolicy
from PySide6.QtWidgets import QDockWidget, QTabBar
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QToolButton, QTreeView, QVBoxLayout, QStyle, QStyledItemDelegate, QStyleOptionViewItem
from gallery import Gallery, asset_icon, drop_plan
from thumb_env import default_panorama

from viewer import ABOUT, APP_NAME, Viewer
import theme


# ---------------------------------------------------------------------------
# About dialog (all wording lives in the ABOUT dictionary at the top of viewer.py)
# ---------------------------------------------------------------------------
def about_html() -> str:
    a, esc = ABOUT, html.escape
    items = "".join(
        f"<li><b>{esc(n)}</b> &mdash; {esc(lic)}"
        + (f' <span style="color:#7c8794">({esc(url)})</span>' if url else "") + "</li>"
        for n, lic, url in a["third_party"])
    licence = esc(a["licence_text"].format(copyright=a["copyright"]))
    h = "color:#6aa8e8; margin:14px 0 4px 0;"
    return (f'<h4 style="{h}">{esc(a["legal_heading"])}</h4>'
            f'<p>{esc(a["copyright"])}</p><p>{esc(a["legal_notice"])}</p>'
            f'<h4 style="{h}">{esc(a["licence_heading"])}</h4>'
            f'<p>{esc(a["licence_intro"])}</p>'
            f'<pre style="white-space:pre-wrap; font-size:11px; color:#aeb8c4;">{licence}</pre>'
            f'<h4 style="{h}">{esc(a["third_party_heading"])}</h4>'
            f'<p>{esc(a["third_party_intro"])}</p><ul>{items}</ul>'
            f'<p style="color:#7c8794;">{esc(a["third_party_note"])}</p>')


class AboutDialog(QDialog):
    """Closes with the title-bar X, the ✕ button, the Close button, or Esc."""

    def __init__(self, parent=None):
        super().__init__(parent)
        a, esc = ABOUT, html.escape
        self.setWindowTitle(f"About {a['app_name']}")
        self.setModal(True)
        self.setMinimumSize(540, 580)
        root = QVBoxLayout(self)
        root.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel(a["app_name"] + (f"  {a['version']}" if a.get("version") else ""))
        title.setObjectName("aboutTitle")
        head.addWidget(title, 1)
        x = QToolButton()
        x.setText("✕")
        x.setToolTip("Close (Esc)")
        x.setObjectName("aboutClose")
        x.clicked.connect(self.close)
        head.addWidget(x)
        root.addLayout(head)
        tag = QLabel(a["tagline"])
        tag.setObjectName("aboutTagline")
        tag.setWordWrap(True)
        root.addWidget(tag)

        heading = QLabel(a["author_heading"])
        heading.setObjectName("aboutHeading")
        root.addWidget(heading)
        who = QLabel(f"<span style='font-size:15px'><b>{esc(a['author_name'])}</b>"
                     f" &nbsp;/&nbsp; {esc(a['author_alias'])}</span>"
                     + (f"<br><span style='color:#8d99a8'>{esc(a['author_note'])}</span>"
                        if a.get("author_note") else ""))
        who.setTextFormat(Qt.RichText)
        who.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(who)

        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(about_html())
        root.addWidget(browser, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton(a["close_label"])
        close.setDefault(True)
        close.clicked.connect(self.close)
        row.addWidget(close)
        root.addLayout(row)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
DARK_QSS = """
* { font-family: 'Segoe UI', 'Inter', 'Ubuntu', sans-serif; }
QMainWindow, QWidget { background:@BG@; color:#d5dbe3; }
QTreeView, QListWidget { background:@BG@; border:none; outline:0; }
QTreeView::item { padding:3px 0; }
QTreeView::item:selected, QListWidget::item:selected { background:#27486b; color:#fff; border-radius:6px; }
QTreeView::item:hover, QListWidget::item:hover { background:#1f2630; border-radius:6px; }
QListWidget::item { color:#c3cad4; padding:4px; }
QSplitter::handle { background:#0e1116; width:2px; }
QScrollBar:vertical { background:#0b0e12; width:16px; margin:0; border-left:1px solid #1c232c; }
QScrollBar::handle:vertical { background:#6f86a3; border-radius:6px; margin:2px 3px; min-height:48px; }
QScrollBar::handle:vertical:hover { background:#8fa8c6; }
QScrollBar::handle:vertical:pressed { background:@ACCENT@; }
QScrollBar:horizontal { background:#0b0e12; height:16px; margin:0; border-top:1px solid #1c232c; }
QScrollBar::handle:horizontal { background:#6f86a3; border-radius:6px; margin:3px 2px; min-width:48px; }
QScrollBar::handle:horizontal:hover { background:#8fa8c6; }
QScrollBar::handle:horizontal:pressed { background:@ACCENT@; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; background:none; border:none; }
QScrollBar::add-page, QScrollBar::sub-page { background:none; }
QAbstractScrollArea::corner { background:#0b0e12; }
QToolTip { background:#1b2028; color:#e0e6ed; border:1px solid #3a4656; }
#hud { background:#1b2028; border:1px solid @BORDER@; border-radius:10px; }
#hudTitle { color:@MUTED@; font-size:11px; padding:0 8px; background:transparent; }
#hud QToolButton { background:#252d38; border:none; border-radius:6px; padding:4px 9px; color:#d5dbe3; }
#hud QToolButton:hover { background:#34506f; }
#hud QToolButton:checked { background:#3d6fa5; color:#fff; }
#hud QToolButton::menu-indicator { image:none; }
#hudClose { color:#9aa5b2; } #hudClose:hover { background:#8e2a2a !important; color:#fff; }
QMenu { background:#1b2028; border:1px solid @BORDER@; color:#d5dbe3; padding:4px; }
QMenu::item { padding:5px 24px 5px 12px; border-radius:4px; }
QMenu::item:selected { background:#34506f; }
QMenu::separator { height:1px; background:@BORDER@; margin:4px 8px; }
#galleryBar { background:#10141a; border-bottom:1px solid #0b0e12; }
QLineEdit, QComboBox { background:#1b2028; border:1px solid @BORDER@; border-radius:6px; padding:4px 8px; color:#d5dbe3; }
QLineEdit:focus, QComboBox:focus { border-color:#3d6fa5; }
QLineEdit#addressBar[bad="true"] { border-color:#c0504d; color:#f0b4b2; }
QToolButton#upBtn { background:#1b2028; border:1px solid @BORDER@; border-radius:6px; padding:3px 6px; }
QToolButton#upBtn:hover { background:#252d38; }
QToolButton#upBtn:disabled { background:#161a20; border-color:#232932; }
QToolButton#paneBtn { background:#1b2028; border:1px solid @BORDER@; border-radius:6px; padding:3px 7px; }
QToolButton#paneBtn:hover { background:#252d38; }
QToolButton#paneBtn:checked { background:#2f7de1; border-color:#4da3ff; }
QToolButton#toggleBtn { background:#1b2028; border:1px solid @BORDER@; border-radius:6px; padding:3px 9px; }
QToolButton#toggleBtn:hover { background:#252d38; }
QToolButton#toggleBtn:checked { background:#2f7de1; border-color:#4da3ff; color:#fff; }
QToolButton#paneBtn:disabled { background:#161a20; border-color:#232932; }
QComboBox QAbstractItemView { background:#1b2028; selection-background-color:#34506f; border:1px solid @BORDER@; }
QSlider::groove:horizontal { height:4px; background:#2c3542; border-radius:2px; }
QSlider::handle:horizontal { width:12px; margin:-5px 0; background:@ACCENT@; border-radius:6px; }
QSlider::groove:horizontal:disabled { background:#1b2028; }
QSlider::handle:horizontal:disabled { background:#3a424e; }
QLabel:disabled { color:#5c6672; }
#barLabel { color:#7c8794; background:transparent; }
QFrame#pane { border:1px solid transparent; }
QFrame#pane[active="true"] { border:1px solid #4da3ff; }
QLabel#paneTitle { color:#9aa6b2; background:#0e1116; padding:3px 8px; border:none; }
#drawerBtn { background:#10141a; border:none; border-left:1px solid #1c232c; color:#aeb8c4; }
#drawerBtn:hover { background:#27486b; }
#leftBtn { background:#10141a; border:none; border-right:1px solid #1c232c; color:#aeb8c4; }
#leftBtn:hover { background:#27486b; }
QDockWidget { color:#d5dbe3; }
QDockWidget::title { background:#10141a; padding:6px 8px; border-bottom:1px solid #1c232c; }
QMainWindow::separator { background:#0e1116; width:4px; height:4px; }
QMainWindow::separator:hover { background:#34506f; }
QTabBar::tab { background:#1b2028; color:#aeb8c4; padding:6px 12px; border:1px solid @BORDER@; border-bottom:none; border-top-left-radius:6px; border-top-right-radius:6px; margin-right:2px; }
QTabBar::tab:selected { background:#27486b; color:#ffffff; }
QTabBar::tab:hover:!selected { background:#252d38; }
QTabWidget::pane { border:1px solid @BORDER@; border-radius:4px; top:-1px; }
QScrollArea { background:@BG@; border:none; }
QMenuBar { background:#10141a; color:#d5dbe3; }
QMenuBar::item { padding:4px 10px; background:transparent; }
QMenuBar::item:selected { background:#34506f; border-radius:4px; }
QTextBrowser { background:#10141a; border:1px solid @BORDER@; border-radius:6px; padding:8px; color:#d5dbe3; }
#aboutTitle { color:#e6ebf1; font-size:22px; font-weight:700; background:transparent; }
#aboutTagline { color:@MUTED@; background:transparent; }
#aboutHeading { color:@ACCENT@; font-weight:600; font-size:12px; background:transparent; }
#aboutClose { background:transparent; border:none; color:#9aa5b2; font-size:14px; padding:4px 9px; }
#aboutClose:hover { background:#8e2a2a; color:#fff; border-radius:6px; }
#infoTitle { color:#e6ebf1; font-weight:600; background:transparent; }
#infoKey { color:#7c8794; font-size:11px; background:transparent; }
#infoVal { color:#d5dbe3; font-size:11px; background:transparent; }
QPushButton { background:#252d38; border:1px solid @BORDER@; border-radius:6px; padding:5px 12px; color:#d5dbe3; }
QPushButton:hover { background:#34506f; }
QPushButton:disabled { color:#5c6672; background:#1b2028; }
QDialog { background:@BG@; }
QCheckBox { color:#d5dbe3; spacing:6px; }
QCheckBox::indicator { width:14px; height:14px; border:1px solid #3a4656; border-radius:3px; background:#1b2028; }
QCheckBox::indicator:checked { background:#3d6fa5; }
"""
for _tok, _val in (("@BG@", theme.BG), ("@BORDER@", theme.BORDER), ("@MUTED@", theme.MUTED), ("@ACCENT@", theme.ACCENT)):
    DARK_QSS = DARK_QSS.replace(_tok, _val)


class PanelDock(QDockWidget):
    """A dock for one side panel. Tells us when the user closes it with its own title-bar button
    (hiding it from code does not count)."""
    closed = Signal(str)

    def __init__(self, key: str, title: str, parent=None):
        super().__init__(title, parent)
        self.key = key

    def closeEvent(self, e):
        self.closed.emit(self.key)
        super().closeEvent(e)


class TabDragOut(QObject):
    """Lets a panel be torn off by dragging its TAB out of the tab strip (Qt only does this itself
    with 'grouped dragging', which we keep off because it merges overlapping floating panels).
    Reordering tabs inside the strip is left entirely to Qt."""
    MARGIN = 36                                      # px beyond the tab strip before we tear off

    def __init__(self, window):
        super().__init__(window)
        self.win = window
        self.bar = None
        self.start = None
        self.text = ""
        self.done = False

    def _is_panel_bar(self, obj) -> bool:
        return (isinstance(obj, QTabBar) and obj.metaObject().className() == "QMainWindowTabBar"
                and obj.window() is self.win)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            return False
        if not self._is_panel_bar(obj):
            return False
        try:
            if t == QEvent.Type.MouseButtonPress:
                self.done = False
                self.bar = None
                if ev.button() == Qt.MouseButton.LeftButton:
                    i = obj.tabAt(ev.position().toPoint())
                    if i >= 0:
                        self.bar, self.start, self.text = obj, ev.position().toPoint(), obj.tabText(i)
                return False
            if t == QEvent.Type.MouseButtonRelease:
                swallow = self.done
                self.bar = None
                self.done = False
                return swallow
            # mouse move
            if self.done:
                return True
            if self.bar is obj and (ev.buttons() & Qt.MouseButton.LeftButton):
                zone = obj.rect().adjusted(-self.MARGIN, -self.MARGIN, self.MARGIN, self.MARGIN)
                if not zone.contains(ev.position().toPoint()):
                    self.done = True
                    text = self.text
                    QTimer.singleShot(0, lambda: self._tear_off(obj, text))
                    return True
        except RuntimeError:
            pass
        return False

    def _tear_off(self, bar, text):
        """Runs after the current event, because floating the panel can delete the tab strip."""
        from PySide6.QtGui import QCursor, QMouseEvent
        dock = next((d for d in self.win.docks.values() if d.windowTitle().replace("&", "") == text.replace("&", "")), None)
        if dock is None or dock.isFloating():
            return
        try:
            pos = bar.mapFromGlobal(QCursor.pos())
            QApplication.sendEvent(bar, QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(pos),
                                   Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        except RuntimeError:
            pass
        w, h = max(dock.width(), 340), max(dock.height(), 480)
        dock.setFloating(True)
        c = QCursor.pos()
        dock.setGeometry(c.x() - w // 2, c.y() - 14, w, h)      # title bar under the pointer
        dock.show()
        dock.raise_()
        dock.activateWindow()
        h_ = dock.windowHandle()
        if h_ is not None:
            try:
                h_.startSystemMove()                 # keep dragging the new window with the mouse
            except Exception:
                pass


def _draw_tool_icon(p: QPainter, kind: str):
    """The line drawings for the toolbar buttons, on a 22 x 22 grid."""
    if kind == "split":
        p.drawRoundedRect(QRectF(3, 4.5, 16, 13), 2, 2)
        p.drawLine(QPointF(11, 4.5), QPointF(11, 17.5))
    elif kind == "preview":                                      # a window with a side panel holding a picture and its caption
        p.drawRoundedRect(QRectF(3, 4.5, 16, 13), 2, 2)
        p.drawLine(QPointF(12.5, 4.5), QPointF(12.5, 17.5))
        p.drawRoundedRect(QRectF(14.4, 7, 3.2, 3), 0.6, 0.6)
        p.drawLine(QPointF(14.4, 12.6), QPointF(17.6, 12.6))
        p.drawLine(QPointF(14.4, 14.8), QPointF(16.6, 14.8))
    elif kind == "swap":
        p.drawLine(QPointF(4, 8), QPointF(18, 8))
        p.drawPolyline([QPointF(15, 5), QPointF(18, 8), QPointF(15, 11)])
        p.drawLine(QPointF(18, 14), QPointF(4, 14))
        p.drawPolyline([QPointF(7, 11), QPointF(4, 14), QPointF(7, 17)])
    else:                                                        # "copy" or "move": a file square, an arrow, a target square
        pen = p.pen()
        if kind == "move":
            dashed = QPen(pen)
            dashed.setStyle(Qt.DashLine)
            p.setPen(dashed)                                    # a dashed square: the file leaves its place
        p.drawRoundedRect(QRectF(1.5, 7, 6, 8), 1, 1)
        p.setPen(pen)
        p.drawLine(QPointF(9.5, 11), QPointF(13.5, 11))
        p.drawPolyline([QPointF(11.5, 9), QPointF(13.5, 11), QPointF(11.5, 13)])
        p.drawRoundedRect(QRectF(14.5, 7, 6, 8), 1, 1)


_ICON_CACHE: dict = {}


def tool_icon(kind: str, flip: bool = False) -> QIcon:
    """A toolbar icon drawn in code (grey, white when the button is checked, dim when disabled). flip points it left."""
    key = (kind, flip)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    icon, size = QIcon(), 22
    for color, mode, state in (("#c9d1da", QIcon.Normal, QIcon.Off), ("#ffffff", QIcon.Normal, QIcon.On),
                               ("#4d5662", QIcon.Disabled, QIcon.Off), ("#4d5662", QIcon.Disabled, QIcon.On)):
        pm = QPixmap(size * 2, size * 2)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if flip:
            p.translate(size, 0)
            p.scale(-1, 1)
        _draw_tool_icon(p, kind)
        p.end()
        icon.addPixmap(pm, mode, state)
    _ICON_CACHE[key] = icon
    return icon


class Pane(QFrame):
    """One gallery with a thin title line above it. In dual-pane mode the active pane has a blue outline."""

    def __init__(self, gallery):
        super().__init__()
        self.setObjectName("pane")
        self.gallery = gallery
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.title = QLabel("")
        self.title.setObjectName("paneTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.title.hide()
        lay.addWidget(self.title)
        lay.addWidget(gallery, 1)

    def show_title(self, on: bool, text: str = ""):
        self.title.setVisible(on)
        self.title.setText(text)
        self.title.setToolTip(text)

    def set_active(self, on: bool):
        self.setProperty("active", bool(on))
        self.style().unpolish(self)
        self.style().polish(self)


class FolderTree(QTreeView):
    """The folder tree. Model files can be dropped on a folder (from the gallery or from Explorer)."""
    files_dropped = Signal(list, str, bool)          # files, folder, move (True) or copy (False)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self._drop_idx = None

    def _folder_at(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            path = self.model().filePath(idx)
            if os.path.isdir(path):
                return idx, path
        return None, ""

    def _over(self, event):
        md = event.mimeData()
        pos = event.position().toPoint()
        idx, dest = self._folder_at(pos)
        internal = md.hasFormat(Gallery.DRAG_MIME)
        files, move = drop_plan(md, dest, event.modifiers(), internal)
        bar = self.verticalScrollBar()                         # near the top or bottom edge: scroll
        if pos.y() < 24:
            bar.setValue(bar.value() - 24)
        elif pos.y() > self.viewport().height() - 24:
            bar.setValue(bar.value() + 24)
        if not files:
            self._set_drop(None)
            event.ignore()
            return None
        self._set_drop(idx)
        event.setDropAction(Qt.MoveAction if move else Qt.CopyAction)
        event.accept()
        return files, dest, move

    def _set_drop(self, idx):
        key = None if idx is None else idx.sibling(idx.row(), 0)
        if key != self._drop_idx:
            self._drop_idx = key
            self.viewport().update()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            self._over(event)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self._over(event)

    def dragLeaveEvent(self, event):
        self._set_drop(None)

    def dropEvent(self, event):
        got = self._over(event)
        self._set_drop(None)
        if got:
            files, dest, move = got
            QTimer.singleShot(0, lambda: self.files_dropped.emit(files, dest, move))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._drop_idx is not None and self._drop_idx.isValid():
            p = QPainter(self.viewport())
            p.setPen(QPen(QColor("#4da3ff"), 2))
            p.setBrush(QColor(77, 163, 255, 40))
            p.drawRect(self.visualRect(self._drop_idx).adjusted(1, 1, -1, -1))
            p.end()


class FavouriteDelegate(QStyledItemDelegate):
    """Paints a small yellow star over the icon of favourite folders in the tree (the model itself is untouched)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.favs: set = set()

    def _folder_path(self, index) -> str:
        """The path of a real folder row in column 0 ('' for files, drive roots and other columns)."""
        if index.column() != 0:
            return ""
        model = index.model()
        path = model.filePath(index) if hasattr(model, "filePath") else ""
        if not path or not os.path.isdir(path) or os.path.dirname(path.rstrip("\\/")) in ("", path):
            return ""                                    # drives keep the system icon
        return path

    def initStyleOption(self, option, index):
        """Folders use the same two icons as the gallery: gold for a favourite, greyish blue for the rest."""
        super().initStyleOption(option, index)
        path = self._folder_path(index)
        if path:
            fav = os.path.normcase(os.path.normpath(path)) in self.favs
            option.icon = asset_icon("favfolder" if fav else "folder")
            option.features |= QStyleOptionViewItem.HasDecoration        # also when the model supplies no icon of its own
            if not option.decorationSize.isValid() or option.decorationSize.width() < 4:
                option.decorationSize = QSize(16, 16)

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if not self.favs or index.column() != 0:
            return
        model = index.model()
        path = model.filePath(index) if hasattr(model, "filePath") else ""
        if not path or os.path.normcase(os.path.normpath(path)) not in self.favs:
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = option.widget.style() if option.widget else QApplication.style()
        icon = style.subElementRect(QStyle.SE_ItemViewItemDecoration, opt, option.widget)
        painter.save()
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        f = QFont(painter.font())
        f.setPixelSize(12)
        f.setBold(True)
        painter.setFont(f)
        box = QRectF(icon.right() - 9, icon.bottom() - 11, 13, 13)
        painter.setPen(QColor(0, 0, 0, 200))
        painter.drawText(box.translated(0.7, 0.7), Qt.AlignCenter, "★")
        painter.setPen(QColor("#ffd23f"))
        painter.drawText(box, Qt.AlignCenter, "★")
        painter.restore()


def fileops_companion_count(res) -> int:
    """Files moved or copied besides the models themselves."""
    models = {d for _s, d, _m in res.models}
    return len([d for _s, d in res.moves if d not in models]) + len([d for d in res.copies if d not in models])
