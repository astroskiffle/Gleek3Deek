"""A frame guide over the 3D view: the rectangle an animation (or any picture of a set shape) will be cut to.

It is four thin solid strips and a label rather than a see-through sheet, so it needs nothing special from the 3D window under it
and the mouse passes straight through to the view."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

import turntable as T

LINE = 3
COLOUR = "#ffb000"


class FrameGuide:
    def __init__(self, stage: QWidget):
        self.strips = []
        for _ in range(4):
            w = QWidget(stage)
            w.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            w.setStyleSheet(f"background:{COLOUR};")
            w.hide()
            self.strips.append(w)
        self.label = QLabel(stage)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.label.setStyleSheet(f"background:{COLOUR};color:#101010;padding:1px 6px;font-weight:bold;")
        self.label.hide()

    def place(self, ratio, x: int, y: int, w: int, h: int, text: str = ""):
        """Show the guide for `ratio` inside the view whose top-left is (x, y) and size w x h; hide it for no ratio."""
        if not ratio or w < 20 or h < 20:
            self.hide()
            return
        cx, cy, cw, ch = T.crop_rect(w, h, ratio)
        L = min(LINE, max(1, min(cw, ch) // 4))
        x0, y0 = x + cx, y + cy
        rects = ((x0, y0, cw, L), (x0, y0 + ch - L, cw, L), (x0, y0, L, ch), (x0 + cw - L, y0, L, ch))
        for s, (a, b, c, d) in zip(self.strips, rects):
            s.setGeometry(a, b, c, d)
            s.show()
            s.raise_()
        self.label.setText(text or "")
        if text:
            self.label.adjustSize()
            self.label.move(x0 + L + 4, y0 + L + 4)
            self.label.show()
            self.label.raise_()
        else:
            self.label.hide()

    def hide(self):
        for s in self.strips:
            s.hide()
        self.label.hide()
