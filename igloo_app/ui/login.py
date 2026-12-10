"""Sign-in screen: Perk OAuth in the system browser, nothing typed here."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from igloo_perk.oauth import AuthError

from . import worker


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
        self.setObjectName("Page")
        self.setWindowTitle("Igloo Expense Manager")
        self.resize(560, 520)

        card = QFrame(objectName="Panel")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(14)
        lay.addWidget(QLabel("Igloo Expense Manager", objectName="Title"))
        lay.addWidget(QLabel("Turn a folder of receipts into Perk expenses in minutes.", objectName="Subtitle"))
        lay.addSpacing(12)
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
        self.status = QLabel("", objectName="Subtitle")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        lay.addStretch(1)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 40, 40, 40)
        outer.addWidget(card, alignment=Qt.AlignmentFlag.AlignCenter)

    def start(self) -> None:
        self.button.setEnabled(False)
        self.status.setObjectName("Subtitle")
        self.status.setText("Waiting for you to finish signing in in your browser…")
        worker.run(self.ps.login, on_done=lambda _: self.signed_in.emit(), on_failed=self._failed)

    def _failed(self, e: Exception) -> None:
        self.button.setEnabled(True)
        self.status.setObjectName("Error")
        self.status.setStyleSheet("")
        self.status.setText(friendly_auth_error(e))
