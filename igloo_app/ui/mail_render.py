"""Turn an email's HTML into a PDF receipt with Qt's built-in browser engine.

One page is rendered at a time. JavaScript is off and the page can't read local files;
remote images (Uber's logo, the trip map) are allowed so the PDF looks like the email.
"""
from __future__ import annotations

import logging
from collections import deque
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QMarginsF, QObject, QTimer
from PySide6.QtGui import QPageLayout, QPageSize

log = logging.getLogger(__name__)

LOAD_TIMEOUT_MS = 30_000
Done = Callable[[Path, bool], None]
_profile = None   # one private, off-the-record browser profile for the app's lifetime


def prepare_app() -> None:
    """Call before QApplication is created: Qt's browser engine must be loaded first."""
    from PySide6.QtCore import QCoreApplication, Qt
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    try:
        import PySide6.QtWebEngineCore  # noqa: F401
    except ImportError:
        log.info("Qt WebEngine not available: Uber emails can't be turned into PDFs")


def _shared_profile():
    global _profile
    if _profile is None:
        from PySide6.QtWebEngineCore import QWebEngineProfile
        _profile = QWebEngineProfile()   # no storage name = off the record: nothing kept on disk
    return _profile


class MailRenderer(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._queue: deque[tuple[str, Path, Done]] = deque()
        self._page = None
        self._current: tuple[str, Path, Done] | None = None
        self._job = 0   # bumped per render, so a late callback from an earlier one is ignored
        self._timer = QTimer(self, singleShot=True, interval=LOAD_TIMEOUT_MS)
        self._timer.timeout.connect(lambda: self._finish(False))

    @property
    def busy(self) -> bool:
        return self._current is not None or bool(self._queue)

    def render(self, html: str, out: Path, done: Done) -> None:
        self._queue.append((html, out, done))
        if self._current is None:
            QTimer.singleShot(0, self._next)

    def _ensure_page(self):
        if self._page is None:
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
            self._page = QWebEnginePage(_shared_profile(), self)
            s = self._page.settings()
            s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, False)
            s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, False)
            s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            s.setAttribute(QWebEngineSettings.WebAttribute.AutoLoadImages, True)
            s.setAttribute(QWebEngineSettings.WebAttribute.AutoLoadIconsForPage, False)
            self._page.loadFinished.connect(self._loaded)
            self._page.pdfPrintingFinished.connect(self._printed)
        return self._page

    def _next(self) -> None:
        if self._current is not None or not self._queue:
            return
        self._current = self._queue.popleft()
        self._job += 1
        html, out, _ = self._current
        try:
            page = self._ensure_page()
        except Exception:
            log.exception("Browser engine unavailable for email receipts")
            self._finish(False)
            return
        self._timer.start()
        page.setHtml(html)

    def _loaded(self, ok: bool) -> None:
        if self._current is None:
            return
        if not ok:   # e.g. too large for setHtml: never print an empty or error page as a receipt
            self._finish(False)
            return
        _, out, _ = self._current
        out.parent.mkdir(parents=True, exist_ok=True)
        layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                             QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
        # Images may still be arriving: give them a moment, then print, unless this job has ended.
        job = self._job
        QTimer.singleShot(1500, lambda: self._page.printToPdf(str(out), layout)
                          if self._current and self._job == job else None)

    def _printed(self, path: str, ok: bool) -> None:
        if self._current and Path(path) == self._current[1]:
            self._finish(ok)

    def _finish(self, ok: bool) -> None:
        self._timer.stop()
        cur, self._current = self._current, None
        if cur:
            _, out, done = cur
            ok = ok and out.exists() and out.stat().st_size > 0
            try:
                done(out, ok)
            except Exception:
                log.exception("Email receipt callback failed")
        QTimer.singleShot(0, self._next)
