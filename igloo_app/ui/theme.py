"""Igloo Vision brand theme (colours, type and shapes from igloovision.com).

Navy #002032 and accent blue #0043BF are the site's own values; buttons are pills
like the site's CTAs. Proxima Nova is the brand typeface (Adobe Fonts, licensed),
so it's used when installed and falls back to Segoe UI.
"""
from pathlib import Path

NAVY = "#002032"
NAVY_2 = "#0a2d42"
BLUE = "#0043bf"          # site --acc
BLUE_DARK = "#00359a"
BLUE_LIGHT = "#6f8dd3"
BLUE_TINT = "#e8eefb"
INK = "#0d1b24"
MUTED = "#6b7480"
LINE = "#e2e5e9"
BG = "#f6f6f6"            # site --grey
WARN = "#b26a00"
ERROR = "#c0262d"
OK = "#1e7d45"

ASSETS = Path(__file__).resolve().parent.parent / "assets"
LOGO_WHITE = ASSETS / "igloo-logo-white.png"
A = ASSETS.as_posix()   # QSS url() needs forward slashes, also on Windows
FONT = '"Proxima Nova", "proxima-nova", "Segoe UI", sans-serif'

QSS = f"""
* {{ font-family: {FONT}; font-size: 10pt; color: {INK}; }}
QMainWindow, QDialog, QWidget#Page {{ background: {BG}; }}
QFrame#Panel {{ background: white; border: 1px solid {LINE}; border-radius: 8px; }}
QFrame#Brand {{ background: {NAVY}; }}
QFrame#Brand QLabel {{ color: white; background: transparent; }}
QLabel#BrandTitle {{ font-size: 13pt; font-weight: 600; color: white; }}
QLabel#BrandUser {{ color: {BLUE_LIGHT}; }}
QWidget#Hero {{ background: {NAVY}; }}
QWidget#Hero QLabel {{ color: white; background: transparent; }}
QLabel#Title {{ font-size: 20pt; font-weight: 700; }}
QLabel#Subtitle {{ color: {MUTED}; }}
QWidget#Hero QLabel#Subtitle {{ color: {BLUE_LIGHT}; }}
QWidget#Hero QFrame#Panel QLabel {{ color: {MUTED}; }}
QWidget#Hero QFrame#Panel QLabel#Error {{ color: {ERROR}; }}
QLabel#Section {{ font-weight: 700; color: {NAVY}; text-transform: uppercase; font-size: 8.5pt; letter-spacing: 1px; }}
QLabel#FieldLabel {{ color: {MUTED}; font-size: 9pt; }}
QLabel#Help {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#Error {{ color: {ERROR}; }}
QLabel#Warn {{ color: {WARN}; }}
QPushButton {{ background: white; border: 1px solid {LINE}; border-radius: 15px; padding: 6px 16px; min-height: 18px; }}
QPushButton:hover {{ border-color: {BLUE}; color: {BLUE}; }}
QPushButton:disabled {{ color: #a0a8ae; background: #f0f1f2; }}
QPushButton#Primary {{ background: {BLUE}; color: white; border: none; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {BLUE_DARK}; color: white; }}
QPushButton#Primary:disabled {{ background: #9fb3df; }}
QPushButton#Link {{ border: none; color: {BLUE}; padding: 2px; text-decoration: underline; }}
QLineEdit, QComboBox, QDateEdit, QDoubleSpinBox, QPlainTextEdit {{
    background: white; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border-color: {BLUE}; }}
QTableView {{ background: white; border: none; gridline-color: transparent; selection-background-color: {BLUE_TINT};
    selection-color: {INK}; alternate-background-color: #fafafa; }}
QHeaderView::section {{ background: white; border: none; border-bottom: 2px solid {NAVY}; padding: 6px; color: {NAVY}; font-weight: 700; }}
QStatusBar, QFrame#Toolbar {{ background: white; border-top: 1px solid {LINE}; }}
QListWidget#Chips {{ border: none; background: transparent; }}
QSplitter::handle {{ background: {BG}; width: 8px; }}
QMenuBar {{ background: {NAVY}; color: white; padding: 2px 6px; }}
QMenuBar::item {{ color: white; background: transparent; padding: 4px 10px; }}
QMenuBar::item:selected {{ background: {NAVY_2}; border-radius: 4px; }}
QMenu {{ background: white; border: 1px solid {LINE}; }}
QMenu::item:selected {{ background: {BLUE_TINT}; color: {INK}; }}
/* Dropdowns: flat field, navy chevron, branded popup list */
QComboBox {{ padding-right: 28px; combobox-popup: 0; }}
QComboBox:hover, QDateEdit:hover, QDoubleSpinBox:hover {{ border-color: {BLUE_LIGHT}; }}
QComboBox:on {{ border-color: {BLUE}; border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
QComboBox::drop-down, QDateEdit::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right;
    width: 26px; border: none; background: transparent; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: url({A}/chevron-down.svg); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled, QDateEdit::down-arrow:disabled {{ image: url({A}/chevron-down-disabled.svg); }}
QComboBox QAbstractItemView, QListView#ComboPopup, QCompleter QAbstractItemView {{
    background: white; border: 1px solid {BLUE}; border-top: none; outline: 0; padding: 4px;
    selection-background-color: {BLUE_TINT}; selection-color: {INK}; }}
QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 0 8px; border-radius: 4px; }}
QComboBox QAbstractItemView::item:hover, QComboBox QAbstractItemView::item:selected {{
    background: {BLUE_TINT}; color: {INK}; }}

/* Number box: chevrons instead of Windows spin arrows */
QDoubleSpinBox {{ padding-right: 24px; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; width: 22px; border: none;
    background: transparent; }}
QDoubleSpinBox::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
QDoubleSpinBox::up-arrow {{ image: url({A}/chevron-up.svg); width: 10px; height: 10px; }}
QDoubleSpinBox::down-arrow {{ image: url({A}/chevron-down.svg); width: 10px; height: 10px; }}
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {BLUE_TINT}; border-radius: 4px; }}

/* Calendar popup */
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {NAVY}; }}
QCalendarWidget QToolButton {{ color: white; background: transparent; border: none; padding: 4px 8px; font-weight: 600; }}
QCalendarWidget QToolButton:hover {{ background: {NAVY_2}; border-radius: 4px; }}
QCalendarWidget QAbstractItemView {{ selection-background-color: {BLUE}; selection-color: white; outline: 0; }}

QCalendarWidget QToolButton#qt_calendar_prevmonth {{ qproperty-icon: url({A}/chevron-left-white.svg); }}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{ qproperty-icon: url({A}/chevron-right-white.svg); }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; }}
QCalendarWidget QSpinBox {{ background: {NAVY_2}; color: white; border: none; selection-background-color: {BLUE}; }}
QCalendarWidget QAbstractItemView:enabled {{ color: {INK}; background: white; }}
QCalendarWidget QAbstractItemView:disabled {{ color: #b5bcc4; }}

/* Lists (projects, presets) */
QListWidget#CardList {{ background: transparent; border: none; outline: 0; }}
QListWidget#CardList::item {{ background: white; border: 1px solid {LINE}; border-radius: 8px; margin: 0 0 6px 0; }}
QListWidget#CardList::item:hover {{ border-color: {BLUE_LIGHT}; }}
QListWidget#CardList::item:selected {{ background: {BLUE_TINT}; border: 1px solid {BLUE}; }}
QLabel#CardTitle {{ font-weight: 700; color: {NAVY}; background: transparent; }}
QLabel#CardSub {{ color: {MUTED}; font-size: 9pt; background: transparent; }}

/* Checkboxes */
QCheckBox::indicator, QTableView::indicator {{ width: 16px; height: 16px; border: 1.5px solid #aab2bb;
    border-radius: 4px; background: white; }}
QCheckBox::indicator:hover, QTableView::indicator:hover {{ border-color: {BLUE}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked {{ background: {BLUE}; border-color: {BLUE};
    image: url({A}/check.svg); }}

/* Slim scroll bars: no arrows, rounded thumb that darkens on hover */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #cdd3da; border-radius: 3px; min-height: 32px; margin: 0 1px; }}
QScrollBar::handle:horizontal {{ background: #cdd3da; border-radius: 3px; min-width: 32px; margin: 1px 0; }}
QScrollBar::handle:hover {{ background: {BLUE_LIGHT}; }}
QScrollBar::handle:pressed {{ background: {BLUE}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QAbstractScrollArea::corner {{ background: transparent; }}
"""


def apply(app) -> None:
    """Fusion base style so every control takes the brand styling instead of native Windows chrome."""
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)


def style_calendar(cal) -> None:
    """Weekends in muted grey rather than Qt's default red; today in bold blue."""
    from PySide6.QtCore import QDate, Qt
    from PySide6.QtGui import QColor, QTextCharFormat
    wk = QTextCharFormat()
    wk.setForeground(QColor(MUTED))
    for d in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        cal.setWeekdayTextFormat(d, wk)
    hdr = QTextCharFormat()
    hdr.setForeground(QColor(MUTED))
    hdr.setFontWeight(600)
    cal.setHeaderTextFormat(hdr)
    today = QTextCharFormat()
    today.setForeground(QColor(BLUE))
    today.setFontWeight(700)
    cal.setDateTextFormat(QDate.currentDate(), today)
    cal.setVerticalHeaderFormat(cal.VerticalHeaderFormat.NoVerticalHeader)


def logo_pixmap(height: int):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    pm = QPixmap(str(LOGO_WHITE))
    return pm.scaledToHeight(height, Qt.TransformationMode.SmoothTransformation) if not pm.isNull() else pm


def app_icon():
    """White Igloo mark on brand navy, for the window and taskbar."""
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
    from PySide6.QtCore import Qt
    src = QPixmap(str(LOGO_WHITE))
    pm = QPixmap(256, 256)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(NAVY))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, 256, 256, 48, 48)
    if not src.isNull():
        s = src.scaled(200, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p.drawPixmap((256 - s.width()) // 2, (256 - s.height()) // 2, s)
    p.end()
    return QIcon(pm)
