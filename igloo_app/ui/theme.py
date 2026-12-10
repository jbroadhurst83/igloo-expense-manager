"""Light, neutral theme with a muted teal accent."""

TEAL = "#1f7a74"
TEAL_DARK = "#17605b"
TEAL_TINT = "#e6f2f1"
INK = "#1f2a30"
MUTED = "#6b7680"
LINE = "#dfe3e6"
BG = "#f6f7f8"
WARN = "#b26a00"
ERROR = "#b3261e"
OK = "#2e7d32"

QSS = f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; font-size: 10pt; color: {INK}; }}
QMainWindow, QDialog, QWidget#Page {{ background: {BG}; }}
QFrame#Panel {{ background: white; border: 1px solid {LINE}; border-radius: 10px; }}
QLabel#Title {{ font-size: 18pt; font-weight: 600; }}
QLabel#Subtitle {{ color: {MUTED}; }}
QLabel#Section {{ font-weight: 600; color: {MUTED}; text-transform: uppercase; font-size: 8.5pt; letter-spacing: 0.5px; }}
QLabel#FieldLabel {{ color: {MUTED}; font-size: 9pt; }}
QLabel#Help {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#Error {{ color: {ERROR}; }}
QLabel#Warn {{ color: {WARN}; }}
QPushButton {{ background: white; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {TEAL}; }}
QPushButton:disabled {{ color: #a0a8ae; background: #f0f2f3; }}
QPushButton#Primary {{ background: {TEAL}; color: white; border: none; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {TEAL_DARK}; }}
QPushButton#Primary:disabled {{ background: #9cc4c1; }}
QPushButton#Link {{ border: none; color: {TEAL}; padding: 2px; }}
QLineEdit, QComboBox, QDateEdit, QDoubleSpinBox, QPlainTextEdit {{
    background: white; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border-color: {TEAL}; }}
QTableView {{ background: white; border: none; gridline-color: transparent; selection-background-color: {TEAL_TINT};
    selection-color: {INK}; alternate-background-color: #fafbfb; }}
QHeaderView::section {{ background: white; border: none; border-bottom: 1px solid {LINE}; padding: 6px; color: {MUTED}; font-weight: 600; }}
QStatusBar, QFrame#Toolbar {{ background: white; border-top: 1px solid {LINE}; }}
QListWidget#Chips {{ border: none; background: transparent; }}
QSplitter::handle {{ background: {BG}; width: 8px; }}
QMenuBar {{ background: white; border-bottom: 1px solid {LINE}; }}
"""
