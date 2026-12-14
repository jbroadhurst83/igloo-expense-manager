"""Igloo Expense Manager entry point.

Start-up: resume the saved Perk session (refreshing silently) or show the
sign-in screen; then open the main window for that user's own local data.
"""
from __future__ import annotations

import importlib.util
import logging
import logging.handlers
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from igloo_perk.config import DEFAULT_SERVER_URL, app_data_dir, logs_dir
from igloo_perk.redact import RedactingFormatter
from igloo_perk.session import PerkSession

from . import company
from .models import Participant
from .service import PerkService
from .store import Store
from .ui import mail_render, theme, worker
from .ui.login import LoginWindow, friendly_auth_error
from .ui.main_window import MainWindow

log = logging.getLogger("igloo_app")


def setup_logging() -> None:
    d = logs_dir()
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(d / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(h)
    # Never log request bodies/headers from the HTTP stack.
    for noisy in ("httpx", "httpcore", "urllib3", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def participants_writer():
    """Perk web step for participants, if the browser component is installed."""
    if importlib.util.find_spec("playwright") is None:
        return None
    from igloo_perk.web_participants import add_participants

    def write(expense_url: str, emails: list[str]):
        res = add_participants(expense_url, emails)
        if res.not_found:
            log.info("Participants not found in Perk: %d", len(res.not_found))
        return res
    return write


def tag_searcher():
    """Perk's dropdown search on the web form (read-only), if the browser component is installed."""
    if importlib.util.find_spec("playwright") is None:
        return None
    from igloo_perk.web_tags import search_tag_options

    def search(expense_url: str, query: str, label: str):
        return search_tag_options(expense_url, query, label)
    return search


class Controller:
    def __init__(self, app: QApplication):
        self.app = app
        self.cfg = company.load(app_data_dir())
        self.ps = PerkSession(DEFAULT_SERVER_URL)
        self.svc = PerkService(self.ps.mcp)
        self.login: LoginWindow | None = None
        self.main: MainWindow | None = None

    def start(self) -> None:
        if self.ps.session and self.ps.session.tokens:
            # Resume quietly; fall back to sign-in if the saved session no longer works.
            worker.run(self.svc.current_user, on_done=self.open_main, on_failed=self._resume_failed)
        else:
            self.show_login()

    def _resume_failed(self, e: Exception) -> None:
        log.info("Saved session could not be resumed: %s", type(e).__name__)
        self.show_login(friendly_auth_error(e))

    def show_login(self, message: str = "") -> None:
        self.login = LoginWindow(self.ps)
        self.login.signed_in.connect(self._signed_in)
        if message:
            self.login.status.setText(message)
        self.login.show()

    def _signed_in(self) -> None:
        self.svc.close()
        worker.run(self.svc.current_user, on_done=self.open_main,
                   on_failed=lambda e: self.login and self.login._failed(e))

    def open_main(self, user: dict) -> None:
        user = user or {}
        email = user.get("email") or user.get("emailAddress") or ""
        uid = str(user.get("id") or user.get("user_id") or user.get("userId") or email or "default")
        first = user.get("first_name") or user.get("firstName") or ""
        last = user.get("last_name") or user.get("lastName") or ""
        name = f"{first} {last}".strip() or email
        me = Participant(email=email, name=name, user_id=uid)
        try:
            self.ps.set_user_label(name)
        except Exception:
            log.debug("could not store user label", exc_info=True)
        store = Store.for_user(app_data_dir(), uid)
        self.main = MainWindow(self.svc, store, self.cfg, me, name or "Account", self.sign_out,
                               participants_writer=participants_writer(),
                               tag_searcher=tag_searcher())
        self.main.show()
        if self.login:
            self.login.close()
            self.login = None

    def sign_out(self) -> None:
        self.svc.close()
        self.ps.logout()
        if self.main:
            self.main.close()
            self.main = None
        self.show_login("You're signed out.")


def main() -> int:
    setup_logging()
    mail_render.prepare_app()   # Uber emails -> PDF need the browser engine loaded before the app object
    app = QApplication(sys.argv)
    app.setApplicationName("Igloo Expense Manager")
    theme.apply(app)
    app.setWindowIcon(theme.app_icon())
    ctl = Controller(app)

    def excepthook(t, v, tb):
        logging.getLogger("igloo_app").error("Unhandled error", exc_info=(t, v, tb))
        QMessageBox.critical(None, "Something went wrong",
                             f"{t.__name__}. Details were written to the log in {logs_dir()} "
                             "(no passwords or tokens).")
    sys.excepthook = excepthook
    ctl.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
