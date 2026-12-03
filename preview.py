"""The preview pane beside the gallery: shows what the selected file is without opening it in the viewer.
Pictures (a GIF plays), .mtl / .json text, .bin facts, and for a model its thumbnail and a few facts."""
from __future__ import annotations

import os
from datetime import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont, QImageReader, QMovie, QPixmap
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget

import filetypes
from formats import ALL_EXTS, asset_ext, human_size


class PreviewPane(QWidget):
    """One file at a time. `show_path("")` shows the hint. Never raises on a bad or missing file."""

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(180)
        self._path = ""
        self._movie = None
        self._pix = None                       # the picture as loaded, rescaled when the pane is resized
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.title = QLabel("")
        self.title.setWordWrap(True)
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
        lay.addWidget(self.title)
        lay.addWidget(self.facts)
        lay.addWidget(self.stack, 1)
        self.show_path("")

    # ----- public
    def current(self) -> str:
        return self._path

    def show_path(self, path: str, thumb: QPixmap | None = None):
        self._stop_movie()
        self._pix = None
        self._path = path or ""
        if not path or not os.path.isfile(path):
            self.title.setText("")
            self.facts.setText("")
            self._show_note("Select a file to preview it." if not path else "(the file is gone)")
            return
        self.title.setText(os.path.basename(path))
        try:
            st = os.stat(path)
            self.facts.setText(f"{human_size(st.st_size)}  ·  {datetime.fromtimestamp(st.st_mtime):%Y-%m-%d %H:%M}")
        except OSError:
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

    # ----- internals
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
        if path.lower().endswith(".gif") and rd.supportsAnimation() and rd.imageCount() > 1:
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
