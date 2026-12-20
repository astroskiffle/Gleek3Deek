"""The preview pane beside the gallery: shows what the selected file is without opening it in the viewer.
Pictures (a GIF plays), .mtl / .json text, .bin facts, and for a model its thumbnail. Under the preview an information
panel says what the file type is, the file's properties, its rating / colour / tags, quick facts read from the file
and the files it uses or is used by."""
from __future__ import annotations

import html
import os
from datetime import datetime

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont, QImageReader, QMovie, QPixmap
from PySide6.QtWidgets import (QLabel, QPlainTextEdit, QSplitter, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

import fileinfo
import filetypes
import theme
from formats import ALL_EXTS, asset_ext, human_size
from library import COLORS

DIM = "#8a929c"
MAX_LIST = 8


TAG_GAP = "&nbsp;&nbsp;"  # between chips: two non-breaking spaces, not a plain space (see _tag_chip)


def _tag_chip(text: str) -> str:
    """One tag as a small shaded chip -- thinner than the delegate-painted pills used in the gallery and the
    tag-editing dialog, since here it sits inline in a single-line info-panel row rather than its own widget.
    Qt's rich-text engine (QTextBrowser) only reliably honours "background-color" and "color" on an inline
    span -- border, border-radius, padding and margin are silently dropped, which is why an earlier version of
    this (styled with all of those) rendered as plain unshaded, ungapped text. So the shading comes from
    background-color alone, and the "padding" is literal &nbsp; characters rather than CSS padding.

    Chips are joined with TAG_GAP, not a plain space: a plain breaking space between two differently-shaded
    inline runs rendered as a visibly uneven gap (confirmed from a screenshot -- the space's width seems to
    vary with the glyphs either side of it, a Qt rich-text layout quirk rather than anything in this HTML), while
    a non-breaking space is excluded from that inter-glyph adjustment and renders at a single fixed width
    throughout."""
    return f"<span style='background-color:{theme.BORDER_HI}; color:{theme.TEXT_2}'>&nbsp;{html.escape(text)}&nbsp;</span>"


class _Signals(QObject):
    done = Signal(str, object)


class _ReportTask(QRunnable):
    def __init__(self, sig, path: str, wanted: dict):
        super().__init__()
        self.sig, self.path, self.wanted = sig, path, wanted

    def run(self):
        try:
            rep = fileinfo.report_if_wanted(self.path, lambda q: self.wanted.get('path') == q)
        except Exception:
            rep = {"facts": [], "uses": [], "used_by": []}
        if rep is not None:                          # None: the selection moved on while this waited
            self.sig.done.emit(self.path, rep)


def info_html(path: str, meta: dict | None, report: dict | None, picture_lines: list | None = None) -> str:
    """The information panel for one file, as small HTML (tested without any widget)."""
    e = html.escape
    name, what = fileinfo.type_info(path)
    out = [f"<p style='margin:0 0 4px 0'><b>{e(name)}</b></p>"]
    if what:
        out.append(f"<p style='margin:0 0 6px 0'>{e(what)}</p>")
    note = fileinfo.support_note(path)
    if note:
        out.append(f"<p style='margin:0 0 6px 0; color:{DIM}'>{e(note)}</p>")

    def section(title, rows):
        if not rows:
            return
        out.append(f"<p style='margin:8px 0 2px 0; color:{DIM}'><b>{e(title.upper())}</b></p>")
        out.append("<table cellspacing='0' cellpadding='1'>" + "".join(
            (f"<tr><td style='color:{DIM}; padding-right:10px' valign='top'>{e(k)}</td><td>{v}</td></tr>" if k else
             f"<tr><td colspan='2'>{v}</td></tr>") for k, v in rows) + "</table>")

    pr = fileinfo.properties(path)
    rows = [("Size", e(pr["size"])), ("Modified", e(pr["modified"]))]
    if pr["created"]:
        rows.append(("Created", e(pr["created"])))
    for line in picture_lines or []:
        k, _, v = line.partition(": ")
        rows.append((k, e(v)))
    rows.append(("Folder", e(pr["folder"])))
    section("Properties", rows)

    m = meta or {}
    rating = int(m.get("rating", 0) or 0)
    colour = m.get("color", "")
    tags = m.get("tags") or []
    lib = []
    stars = "<span style='color:#e0b020'>" + "★" * rating + "</span><span style='color:#4d5662'>" + "☆" * (5 - rating) + "</span>"
    lib.append(("Rating", stars if rating else f"<span style='color:{DIM}'>not rated</span>"))
    cname = next(((lab, hexc) for key, lab, hexc in COLORS if key == colour), None)
    lib.append(("Colour", f"<span style='color:{cname[1]}'>●</span> {e(cname[0])}" if cname
                else f"<span style='color:{DIM}'>none</span>"))
    lib.append(("Tags", TAG_GAP.join(_tag_chip(t) for t in tags) if tags else f"<span style='color:{DIM}'>none</span>"))
    section("Library", lib)

    rep = report or {}
    section("Contents", [("", e(x)) for x in rep.get("facts", [])])

    def names(label, lst):
        if not lst:
            return None
        shown = ", ".join(e(x) for x in lst[:MAX_LIST])
        more = f" … and {len(lst) - MAX_LIST} more" if len(lst) > MAX_LIST else ""
        return (label, shown + more)

    rel = [r for r in (names("Uses", rep.get("uses")), names("Used by", rep.get("used_by"))) if r]
    section("Related files", rel)
    if report is None:
        out.append(f"<p style='color:{DIM}'>Reading the file…</p>")
    return "".join(out)


class PreviewPane(QWidget):
    """One file at a time. `show_path("")` shows the hint. Never raises on a bad or missing file."""

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(180)
        self._path = ""
        self._meta = None
        self._movie = None
        self._pix = None                       # the picture as loaded, rescaled when the pane is resized
        self._picture_lines: list = []
        self._reports: dict = {}
        self._wanted = {"path": ""}            # what the worker thread may look at: plain data, never the widget itself
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._sig = _Signals()
        self._sig.done.connect(self._report_done)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.title = QLabel("")
        self.title.setWordWrap(True)
        self.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        f = QFont(self.title.font())
        f.setBold(True)
        self.title.setFont(f)
        self.facts = QLabel("")
        self.facts.setWordWrap(True)
        self.facts.setObjectName("barLabel")
        self.stack = QStackedWidget()
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.picture.setMinimumSize(QSize(64, 64))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.text.setFont(QFont("Monospace", 9))
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignCenter)
        for w in (self.picture, self.text, self.note):
            self.stack.addWidget(w)
        self.info = QTextBrowser()
        self.info.setFrameShape(QTextBrowser.NoFrame)
        self.info.setOpenLinks(False)
        self.info.setStyleSheet("QTextBrowser { background: transparent; }")
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.stack)
        self.split.addWidget(self.info)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        lay.addWidget(self.title)
        lay.addWidget(self.facts)
        lay.addWidget(self.split, 1)
        self.show_path("")

    # ----- public
    def current(self) -> str:
        return self._path

    def show_path(self, path: str, thumb: QPixmap | None = None, meta: dict | None = None):
        same = bool(path) and path == self._path
        self._meta = meta
        self._picture_lines = []
        if same and self.info.toPlainText():
            self._render_info()                # only the library data (rating, tags …) or the thumbnail changed
            if thumb is not None and not thumb.isNull() and asset_ext(path) in ALL_EXTS:
                self._pix = thumb
                self._fit()
                self.stack.setCurrentWidget(self.picture)
            return
        self._stop_movie()
        self._pix = None
        self._path = path or ""
        self._wanted["path"] = self._path
        if not path or not os.path.isfile(path):
            self.title.setText("")
            self.facts.setText("")
            self.info.setHtml("")
            self._show_note("Select a file to preview it." if not path else "(the file is gone)")
            return
        self.title.setText(os.path.basename(path))
        try:
            st = os.stat(path)
            self.facts.setText(f"{human_size(st.st_size)}  ·  {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}")
        except OSError:
            st = None
            self.facts.setText("")
        kind = filetypes.related_kind(path)
        if kind == "image":
            self._show_image(path)
        elif kind == "text":
            body, cut = filetypes.read_text_preview(path)
            self.text.setPlainText(body + ("\n\n… (shortened: only the start is shown)" if cut else ""))
            self.stack.setCurrentWidget(self.text)
        elif kind == "data":
            self._show_note(filetypes.describe_bin(path))
        elif asset_ext(path) in ALL_EXTS:
            if thumb is not None and not thumb.isNull():
                self._pix = thumb
                self._fit()
                self.stack.setCurrentWidget(self.picture)
            else:
                self._show_note("No thumbnail yet.")
        else:
            self._show_note("No preview for this kind of file.")
        key = (path, st.st_mtime if st else 0)
        rep = self._reports.get(key)
        self._render_info(rep)
        if rep is None:
            self._pool.start(_ReportTask(self._sig, path, self._wanted))

    # ----- internals
    def _render_info(self, report=None):
        if report is None and self._path:
            try:
                report = self._reports.get((self._path, os.stat(self._path).st_mtime))
            except OSError:
                report = None
        self.info.setHtml(info_html(self._path, self._meta, report, self._picture_lines))

    def _report_done(self, path: str, rep):
        try:
            self._reports[(path, os.stat(path).st_mtime)] = rep
        except OSError:
            return
        if len(self._reports) > 64:
            self._reports.pop(next(iter(self._reports)))
        if path == self._path:
            self._render_info(rep)

    def _show_note(self, text: str):
        self.note.setText(text)
        self.stack.setCurrentWidget(self.note)

    def _stop_movie(self):
        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        self.picture.setMovie(None)
        self.picture.setPixmap(QPixmap())

    def _show_image(self, path: str):
        rd = QImageReader(path)
        rd.setAutoTransform(True)
        size = rd.size()
        if size.isValid():
            self.facts.setText(self.facts.text() + f"  ·  {size.width()} × {size.height()} px")
            self._picture_lines.append(f"Dimensions: {size.width()} × {size.height()} px")
        fmt = bytes(rd.format()).decode("ascii", "replace").upper()
        if fmt:
            self._picture_lines.append(f"Format: {fmt}")
        frames = rd.imageCount()
        if frames > 1:
            self._picture_lines.append(f"Frames: {frames} (animated)")
        if path.lower().endswith(".gif") and rd.supportsAnimation() and frames > 1:
            self._movie = QMovie(path)
            self._movie.setCacheMode(QMovie.CacheAll)
            self.picture.setMovie(self._movie)
            self._fit_movie()
            self._movie.start()
            self.stack.setCurrentWidget(self.picture)
            return
        img = rd.read()
        if img.isNull():
            self._show_note(f"This picture could not be read ({rd.errorString()}).")
            return
        self._picture_lines.append("Transparency: " + ("yes (has an alpha channel)" if img.hasAlphaChannel() else "no"))
        self._pix = QPixmap.fromImage(img)
        self._fit()
        self.stack.setCurrentWidget(self.picture)

    def _box(self) -> QSize:
        return self.stack.size() - QSize(4, 4)

    def _fit(self):
        if self._pix is None or self._pix.isNull():
            return
        b = self._box()
        if b.width() < 8 or b.height() < 8:
            return
        pm = self._pix
        self.picture.setPixmap(pm if pm.width() <= b.width() and pm.height() <= b.height()
                               and pm.width() > 64 else pm.scaled(b, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _fit_movie(self):
        if self._movie is None:
            return
        self._movie.jumpToFrame(0)
        sz = self._movie.currentImage().size()
        b = self._box()
        if sz.isValid() and b.width() > 8 and b.height() > 8:
            sz.scale(b, Qt.KeepAspectRatio)
            self._movie.setScaledSize(sz)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._movie is not None:
            self._fit_movie()
        else:
            self._fit()
