"""Animated 'working' indicators, so the app never looks frozen while Perk is busy."""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from . import theme

FRAME_MS = 33   # ~30 frames a second
TURN_S = 1.0    # one full turn per second


def angle_now() -> float:
    """Shared rotation (degrees) so every spinner on screen turns in step."""
    return (time.monotonic() % TURN_S) / TURN_S * 360.0


def paint_spinner(p: QPainter, box: QRectF, colour: str = theme.BLUE, width: float = 2.5) -> None:
    """A light ring with a darker 100° arc that rotates."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = box.adjusted(width / 2, width / 2, -width / 2, -width / 2)
    track = QColor(colour)
    track.setAlpha(45)
    pen = QPen(track, width)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(r)
    pen = QPen(QColor(colour), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    # Qt angles: 1/16 degree, counter-clockwise; negate to turn clockwise.
    p.drawArc(r, int(-angle_now() * 16) + 90 * 16, -100 * 16)
    p.restore()


class Spinner(QWidget):
    def __init__(self, size: int = 20, parent=None):
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.update)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._size, self._size)

    def start(self) -> None:
        self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    @property
    def spinning(self) -> bool:
        return self._timer.isActive()

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        paint_spinner(p, QRectF(1, 1, self._size - 2, self._size - 2))
        p.end()


class BusyBar(QWidget):
    """Spinner + 'Reading receipts with Perk… 2 of 5 · Shop · 0:42'. Shown in place of the totals."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.spinner = Spinner(20, self)
        self.label = QLabel("", self)
        self.label.setObjectName("BusyText")
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.spinner)
        lay.addWidget(self.label, 1)
        self._text = ""
        self._started = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._render)
        self.hide()

    def start(self, text: str) -> None:
        self._started = time.monotonic()
        self._text = text
        self.spinner.start()
        self._clock.start()
        self._render()
        self.show()

    def set_text(self, text: str) -> None:
        self._text = text
        self._render()

    def stop(self) -> None:
        self.spinner.stop()
        self._clock.stop()
        self.hide()

    def _render(self) -> None:
        s = int(time.monotonic() - self._started)
        self.label.setText(f"<b>{self._text}</b> <span style='color:{theme.MUTED}'>· {s // 60}:{s % 60:02d}</span>")
