"""Pins, measure points and size labels drawn over the path-traced picture.

The ray-traced picture covers the 3D view, and the pins and measure markers live in the 3D view's annotation layer, so
they would be hidden under it. The picture's own label paints them on top of itself with Qt (no separate widget, so
the mouse reaches the 3D view exactly as before):
the same colours, the same one size on screen, the same positions (projected through the same camera). Like the
annotation layer in the normal view, nothing here is hidden by the model."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

PIN_DOT, PIN_UP, MARK_R = 4.0, 16, 5.0
MARK_COLS = [(1.0, 0.55, 0.1), (0.1, 0.85, 0.95), (0.95, 0.3, 0.8)]


def _qc(c, a=255):
    return QColor(int(c[0] * 255), int(c[1] * 255), int(c[2] * 255), a)


def label_box(p: QPainter, x: float, y: float, text: str, fg, bg, bg_alpha=255, pt=11):
    """Bold text centred on (x, y) on a filled box."""
    f = QFont(p.font())
    f.setBold(True)
    f.setPointSizeF(pt)
    p.setFont(f)
    fm = QFontMetricsF(f)
    w, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
    r = QRectF(x - w / 2, y - h / 2, w, h)
    p.setPen(Qt.NoPen)
    p.setBrush(_qc(bg, bg_alpha))
    p.drawRoundedRect(r, 3, 3)
    p.setPen(_qc(fg))
    p.drawText(r, Qt.AlignCenter, text)


def paint_items(p: QPainter, items) -> None:
    """Draw the annotation items ([(kind, data)] in view pixels) with `p`."""
    p.setRenderHint(QPainter.Antialiasing, True)
    for kind, a in items:
        if kind == "line":
            p.setPen(QPen(_qc(a["col"]), a.get("w", 2.5)))
            p.drawLine(QPointF(*a["p0"]), QPointF(*a["p1"]))
        elif kind == "dot":
            x, y = a["p"]
            p.setPen(QPen(QColor(0, 0, 0, 160), 1))
            p.setBrush(_qc(a["col"]))
            p.drawEllipse(QPointF(x, y), a["r"], a["r"])
        elif kind == "text":
            x, y = a["p"]
            label_box(p, x, y, a["text"], a["fg"], a["bg"], a.get("alpha", 255), a.get("pt", 11))
