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
