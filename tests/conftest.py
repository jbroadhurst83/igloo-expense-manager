import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")   # CI containers run as root
try:   # the browser engine (Uber email -> PDF) must load before any QApplication
    from igloo_app.ui.mail_render import prepare_app
    prepare_app()
except ImportError:
    pass


@pytest.fixture(autouse=True)
def _no_modal_info_boxes(monkeypatch):
    """Messages pop up in the middle of the window; in tests record them instead of blocking."""
    shown = []
    try:
        from PySide6.QtWidgets import QMessageBox
    except Exception:   # noqa: BLE001  (no Qt in this environment)
        yield shown
        return
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2] if len(a) > 2 else ""))
    from igloo_app.ui.main_window import MainWindow
    monkeypatch.setattr(MainWindow, "_phone_notice", lambda self, text: shown.append(text) or False)
    yield shown
