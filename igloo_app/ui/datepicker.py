"""Branded date field with a custom calendar popup (replaces QDateEdit's stock calendar).

DateField mirrors the bits of QDateEdit the app uses: date(), setDate(), dateChanged,
setDisplayFormat(). The popup is a rounded white card with round day cells, a
blue selected day, a ringed "today", and an optional highlighted range (trip dates).
"""
from __future__ import annotations

from PySide6.QtCore import QDate, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from . import theme

CELL = 36
WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]


class _MonthGrid(QWidget):
    picked = Signal(QDate)

    def __init__(self):
        super().__init__()
        self.month = QDate.currentDate()
        self.selected = QDate()
        self.range: tuple[QDate, QDate] | None = None
        self.hover = QDate()
        self.setMouseTracking(True)
        self.setFixedSize(CELL * 7, CELL * 7 - 6)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def rows(self) -> int:
        first = QDate(self.month.year(), self.month.month(), 1)
        return -(-((first.dayOfWeek() - 1) + first.daysInMonth()) // 7)

    def fit(self) -> None:
        self.setFixedHeight((CELL - 6) + CELL * self.rows())

    def first_cell(self) -> QDate:
        first = QDate(self.month.year(), self.month.month(), 1)
        return first.addDays(-(first.dayOfWeek() - 1))     # Monday-start weeks

    def date_at(self, pos: QPoint) -> QDate:
        row = int((pos.y() - (CELL - 6)) // CELL)
        col = int(pos.x() // CELL)
        if row < 0 or not (0 <= col < 7) or row > 5:
            return QDate()
        d = self.first_cell().addDays(row * 7 + col)
        return d if d.month() == self.month.month() else QDate()

    def cell_rect(self, i: int) -> QRectF:
        row, col = divmod(i, 7)
        return QRectF(col * CELL, (CELL - 6) + row * CELL, CELL, CELL)

    def paintEvent(self, _e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        for c, name in enumerate(WEEKDAYS):
            p.drawText(QRectF(c * CELL, 0, CELL, CELL - 10), Qt.AlignmentFlag.AlignCenter, name)

        start = self.first_cell()
        today = QDate.currentDate()
        f.setPointSizeF(9.5)
        for i in range(42):
            d = start.addDays(i)
            if d.month() != self.month.month():
                continue
            r = self.cell_rect(i)
            dot = r.adjusted(3, 3, -3, -3)
            # trip range band
            if self.range and self.range[0] <= d <= self.range[1]:
                band = r.adjusted(0, 4, 0, -4)
                if d == self.range[0]:
                    band.setLeft(r.center().x())
                if d == self.range[1]:
                    band.setRight(r.center().x())
                if self.range[0] != self.range[1]:
                    p.fillRect(band, QColor(theme.BLUE_TINT))
            # Both ends of a trip get the solid circle; the date being edited is the selected one.
            sel = d == self.selected or bool(self.range and d in self.range)
            if sel:
                p.setBrush(QColor(theme.BLUE))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(dot)
            elif d == self.hover:
                p.setBrush(QColor(theme.BLUE_TINT))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(dot)
            if d == today and not sel:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(theme.BLUE), 1.4))
                p.drawEllipse(dot.adjusted(1, 1, -1, -1))
            f.setWeight(QFont.Weight.Bold if (sel or d == today) else QFont.Weight.Normal)
            p.setFont(f)
            weekend = d.dayOfWeek() >= 6
            p.setPen(QColor("white") if sel else QColor(theme.BLUE if d == today else
                                                        (theme.MUTED if weekend else theme.INK)))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(d.day()))
        p.end()

    def mouseMoveEvent(self, e):  # noqa: N802
        d = self.date_at(e.position().toPoint())
        if d != self.hover:
            self.hover = d
            self.update()

    def leaveEvent(self, _e):  # noqa: N802
        self.hover = QDate()
        self.update()

    def mouseReleaseEvent(self, e):  # noqa: N802
        d = self.date_at(e.position().toPoint())
        if d.isValid():
            self.picked.emit(d)


class CalendarPopup(QFrame):
    picked = Signal(QDate)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        card = QFrame(objectName="CalendarCard")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 32, 50, 60))
        card.setGraphicsEffect(shadow)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 18)
        outer.addWidget(card)

        self.grid = _MonthGrid()
        self.grid.picked.connect(self._pick)
        self.title = QLabel("", objectName="CalendarTitle")
        prev, nxt = QPushButton(objectName="CalendarNav"), QPushButton(objectName="CalendarNav")
        prev.setIcon(QIcon(str(theme.ASSETS / "chevron-left.svg")))
        nxt.setIcon(QIcon(str(theme.ASSETS / "chevron-right.svg")))
        for b, step in ((prev, -1), (nxt, 1)):
            b.setFixedSize(30, 30)
            b.setIconSize(QSize(12, 12))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, s=step: self._shift(s))
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(prev)
        head.addWidget(nxt)
        today = QPushButton("Today", objectName="CalendarToday")
        today.setCursor(Qt.CursorShape.PointingHandCursor)
        today.clicked.connect(lambda: self._pick(QDate.currentDate()))

        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addWidget(self.grid)
        lay.addWidget(today, alignment=Qt.AlignmentFlag.AlignLeft)

    def open_at(self, anchor: QWidget, date: QDate, rng: tuple[QDate, QDate] | None = None) -> None:
        self.grid.selected = date
        self.grid.month = date if date.isValid() else QDate.currentDate()
        self.grid.range = rng
        self._title()
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(-14, anchor.height() - 6))
        scr = anchor.screen().availableGeometry() if anchor.screen() else None
        if scr and pos.y() + self.height() > scr.bottom():
            pos.setY(anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() + 10)
        if scr and pos.x() + self.width() > scr.right():
            pos.setX(scr.right() - self.width())
        self.move(pos)
        self.show()

    def _title(self) -> None:
        self.title.setText(self.grid.month.toString("MMMM yyyy"))
        self.grid.fit()
        self.grid.update()
        self.adjustSize()

    def _shift(self, months: int) -> None:
        self.grid.month = self.grid.month.addMonths(months)
        self._title()

    def _pick(self, d: QDate) -> None:
        self.picked.emit(d)
        self.hide()


class DateField(QPushButton):
    """Looks like the app's input fields; click to open the calendar card."""
    dateChanged = Signal(QDate)

    def __init__(self, parent=None, calendarPopup: bool = True):  # noqa: N803 - QDateEdit-compatible
        super().__init__(parent)
        self.setObjectName("DateField")
        self._date = QDate.currentDate()
        self._fmt = "d MMM yyyy"
        self.range_partner: "DateField | None" = None   # highlights a trip's start..end
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(QIcon(str(theme.ASSETS / "calendar.svg")))
        self.setIconSize(QSize(16, 16))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._popup = CalendarPopup(self)
        self._popup.picked.connect(self.setDate)
        self.clicked.connect(self._open)
        self._render()

    def date(self) -> QDate:
        return self._date

    def setDate(self, d: QDate) -> None:  # noqa: N802
        if not d.isValid() or d == self._date:
            return
        self._date = d
        self._render()
        self.dateChanged.emit(d)

    def setDisplayFormat(self, fmt: str) -> None:  # noqa: N802
        self._fmt = fmt
        self._render()

    def calendarWidget(self):  # noqa: N802 - kept for QDateEdit-style callers
        return self._popup

    def _render(self) -> None:
        self.setText(self._date.toString(self._fmt))

    def _open(self) -> None:
        rng = None
        if self.range_partner is not None:
            a, b = sorted([self._date, self.range_partner.date()], key=lambda x: x.toJulianDay())
            rng = (a, b)
        self._popup.open_at(self, self._date, rng)
