"""Sign-in screen: Perk OAuth in the system browser, nothing typed here."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from igloo_perk.oauth import AuthError

from . import theme, worker


def friendly_auth_error(e: Exception) -> str:
    if isinstance(e, AuthError):
        return {
            "discovery": "Couldn't reach Perk. Check your internet connection or proxy, then try again.",
            "registration": "Perk didn't accept this app's sign-in settings. Send the diagnostic log to IT.",
            "callback": "The sign-in window was closed or timed out. Please try again.",
            "authorize": "Perk sign-in was cancelled or refused.",
            "token": "Perk sign-in couldn't be completed. Please try again.",
            "refresh": "Your Perk session expired. Please sign in again.",
            "session": "Please sign in to Perk.",
        }.get(e.step, str(e))
    return f"Sign-in failed ({type(e).__name__}). See the diagnostic log for details."


class LoginWindow(QWidget):
    signed_in = Signal()

    def __init__(self, perk_session):
        super().__init__()
        self.ps = perk_session
        self.setObjectName("Hero")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("Igloo Expense Manager")
        self.resize(560, 600)

        logo = QLabel()
        logo.setPixmap(theme.logo_pixmap(96))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title = QLabel("Expense Manager", objectName="Title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("Turn a folder of receipts into Perk expenses in minutes.", objectName="Subtitle")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame(objectName="Panel")
        card.setFixedWidth(440)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(32, 32, 32, 32)
        lay.setSpacing(14)
        self.button = QPushButton("Sign in with Perk", objectName="Primary")
        self.button.setMinimumHeight(40)
        self.button.clicked.connect(self.start)
        lay.addWidget(self.button)
        note = QLabel(
            "You'll sign in on Perk's own page in your browser, with SSO and MFA as usual. "
            "This app never sees your password. Your session is kept securely in Windows Credential "
            "Manager so you stay signed in.", objectName="Help")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.status = QLabel("", objectName="Help")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 48, 40, 40)
        outer.setSpacing(10)
        outer.addStretch(1)
        outer.addWidget(logo)
        outer.addWidget(title)
        outer.addWidget(sub)
        outer.addSpacing(24)
        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)
        outer.addStretch(2)

    def start(self) -> None:
        self.button.setEnabled(False)
        self.status.setObjectName("Help")
        self.status.setText("Waiting for you to finish signing in in your browser…")
        worker.run(self.ps.login, on_done=lambda _: self.signed_in.emit(), on_failed=self._failed)

    def _failed(self, e: Exception) -> None:
        self.button.setEnabled(True)
        self.status.setObjectName("Error")
        self.status.setStyleSheet("")
        self.status.setText(friendly_auth_error(e))
