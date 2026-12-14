"""Uber receipts: find Uber emails, keep the business ones, and import each as a PDF receipt.

Sources:
- a Dropbox folder that a Power Automate flow saves Uber emails into (.eml), watched like the
  phone folder (the main route for Outlook on the web / new Outlook);
- classic Outlook on this PC, checked every few minutes while Outlook is open;
- .eml / .msg files the user imports or drags in.

Personal-profile receipts are skipped. Copies of skipped emails in the watched folder are
deleted (the original stays in the mailbox), so personal trips don't pile up in Dropbox.
Receipts whose profile can't be told are imported with a warning, so nothing business is lost.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer

from .. import outlook_mail, phone_inbox, uber_mail
from ..models import ExpenseItem
from ..store import Store
from ..uber_mail import BUSINESS, NOT_RECEIPT, PERSONAL, UNSURE, UberMail, UberRules
from . import worker
from .mail_render import MailRenderer

log = logging.getLogger(__name__)

PREF_ON = "uber_on"                    # bool, default True
PREF_FOLDER = "uber_folder"            # watched folder for saved Uber emails
PREF_FOLDER_SEEN = "uber_folder_seen"  # path|size keys already handled
PREF_OUTLOOK = "uber_outlook"          # bool: check classic Outlook too
PREF_DAYS = "uber_days"                # how far back Outlook is searched
PREF_SEEN = "uber_seen"                # {email key: verdict}
DEFAULT_FOLDER_NAME = "Uber receipts"
OUTLOOK_EVERY_MS = 5 * 60_000
FOLDER_EVERY_MS = 30_000
UNSURE_WARNING = ("Uber receipt: couldn't tell if this was your business or personal profile. "
                  "Remove it if it was a personal trip.")

AddFn = Callable[..., int]   # MainWindow.add_paths(paths, source=..., prepare=...)
Notify = Callable[[str], None]


def default_folder(env=None) -> Path | None:
    roots = phone_inbox.dropbox_roots(env)
    return roots[0] / DEFAULT_FOLDER_NAME if roots else None


class UberInbox(QObject):
    def __init__(self, store: Store, rules: UberRules, out_dir: Path, add: AddFn, notify: Notify,
                 known_keys: Callable[[], set[str]], parent: QObject | None = None,
                 base_dir: Callable[[], Path | None] | None = None):
        super().__init__(parent)
        self.base_dir = base_dir or (lambda: None)   # project folders are made under this
        self.store, self.rules, self.out_dir = store, rules, out_dir
        self.add, self.notify, self.known_keys = add, notify, known_keys
        self.renderer = MailRenderer(self)
        self.folder: Path | None = None
        self.last_summary = ""
        self._pending: set[str] = set()      # keys being rendered
        self._reserved: set[Path] = set()    # PDF paths promised to renders still running
        self._stopped = False
        self._outlook_running = False
        self._batch: dict[str, int] = {}
        self._watch = QFileSystemWatcher(self)
        self._watch.directoryChanged.connect(lambda _: QTimer.singleShot(
            (phone_inbox.SETTLE_SECONDS + 1) * 1000, self.check_folder))
        self._folder_timer = QTimer(self, interval=FOLDER_EVERY_MS)
        self._folder_timer.timeout.connect(self.check_folder)
        self._outlook_timer = QTimer(self, interval=OUTLOOK_EVERY_MS)
        self._outlook_timer.timeout.connect(lambda: self.check_outlook(manual=False))

    # ------------------------------------------------------------------ settings
    @property
    def enabled(self) -> bool:
        return bool(self.store.get(PREF_ON, True))

    @property
    def use_outlook(self) -> bool:
        return bool(self.store.get(PREF_OUTLOOK, outlook_mail.available()))

    @property
    def days(self) -> int:
        return int(self.store.get(PREF_DAYS, 60))

    def configure(self, on: bool, folder: str, outlook: bool, days: int) -> None:
        self.store.put(PREF_ON, on)
        self.store.put(PREF_FOLDER, folder)
        self.store.put(PREF_OUTLOOK, outlook)
        self.store.put(PREF_DAYS, max(1, min(int(days), 365)))
        self.start()

    def stop(self) -> None:
        """Window closing (quit or sign-out): stop watching; renders still running import nothing."""
        self._stopped = True
        self._folder_timer.stop()
        self._outlook_timer.stop()
        if self._watch.directories():
            self._watch.removePaths(self._watch.directories())

    def start(self) -> None:
        if self._stopped:
            return
        self._folder_timer.stop()
        self._outlook_timer.stop()
        if self._watch.directories():
            self._watch.removePaths(self._watch.directories())
        if not self.enabled:
            return
        self._find_folder()
        self._folder_timer.start()
        QTimer.singleShot(0, self.check_folder)
        if self.use_outlook and outlook_mail.available():
            self._outlook_timer.start()
            QTimer.singleShot(2000, lambda: self.check_outlook(manual=False))

    def _find_folder(self) -> None:
        saved = self.store.get(PREF_FOLDER)
        found = Path(saved) if saved else default_folder()
        if found and found.is_dir():
            if found != self.folder or not self._watch.directories():
                self.folder = found
                if self._watch.directories():
                    self._watch.removePaths(self._watch.directories())
                self._watch.addPath(str(found))
        else:
            self.folder = found   # remembered; watched once Power Automate creates it

    # ------------------------------------------------------------------ sources
    def check_folder(self) -> None:
        if self._stopped or not self.enabled:
            return
        if not self.folder or not self.folder.is_dir() or not self._watch.directories():
            self._find_folder()
        if not self.folder or not self.folder.is_dir():
            return
        seen = set(self.store.get(PREF_FOLDER_SEEN, []) or [])
        new = phone_inbox.scan(self.folder, seen, uber_mail.MAIL_TYPES)
        if not new:
            return
        # Only unreadable files are remembered here. Readable ones leave the top of the folder once
        # handled (imported -> "Imported", personal -> deleted), and the email's own key in PREF_SEEN
        # stops a repeat, so a receipt still rendering when the app closes is picked up next time.
        mails: list[tuple[UberMail, Path | None]] = []
        bad = False
        for p, k in new:
            try:
                mails.append((uber_mail.read_file(p), p))
            except OSError:
                continue   # still syncing: next scan
            except Exception:
                log.warning("An email file in the Uber folder couldn't be read")
                seen.add(k)
                bad = True
        if bad:
            self.store.put(PREF_FOLDER_SEEN, sorted(seen))
        self.handle(mails, source="Dropbox")

    def check_outlook(self, manual: bool = True) -> None:
        if self._stopped:
            return
        if self._outlook_running or not outlook_mail.available():
            if manual and not outlook_mail.available():
                self.notify("Classic Outlook isn't on this PC. Use the Power Automate flow, or import saved emails.")
            return
        self._outlook_running = True

        def done(mails):
            self._outlook_running = False
            if self._stopped:
                return
            self.handle([(m, None) for m in mails], source="Outlook", manual=manual)

        def failed(e):
            self._outlook_running = False
            if isinstance(e, outlook_mail.OutlookNotRunning):
                return   # try again on the next check
            log.info("Outlook check failed: %s", type(e).__name__)
            if manual:
                self.notify("Couldn't read Outlook. Is classic Outlook installed and signed in?")

        handled = frozenset((self.store.get(PREF_SEEN, {}) or {}).keys()) | frozenset(self.known_keys())
        worker.run(outlook_mail.fetch, self.days, self.rules.sender_domains, manual, handled,
                   on_done=done, on_failed=failed)

    def import_files(self, paths: list[str]) -> None:
        """Email files the user chose or dragged in: always considered, even if seen before."""
        mails = []
        for p in paths:
            try:
                mails.append((uber_mail.read_file(p), None))
            except Exception:
                log.warning("An email file couldn't be read")
                self.notify(f"Couldn't read {os.path.basename(p)} as an email.")
        self.handle(mails, source="email files", manual=True, reimport=True)

    # ------------------------------------------------------------------ deciding + rendering
    def handle(self, mails: list[tuple[UberMail, Path | None]], source: str, manual: bool = False,
               reimport: bool = False) -> None:
        """manual: the user asked, so report "nothing found". reimport: files the user picked themselves,
        imported again even if handled before (a mailbox "Check now" still skips handled emails)."""
        seen: dict = self.store.get(PREF_SEEN, {}) or {}
        updates: dict[str, str] = {}
        counts = {BUSINESS: 0, UNSURE: 0, PERSONAL: 0, NOT_RECEIPT: 0, "dupe": 0}
        for m, copy_path in mails:
            key = m.key
            if key in self._pending or (key in seen and not reimport):
                counts["dupe"] += 1
                if copy_path and key not in self._pending:
                    if seen.get(key) in (PERSONAL, NOT_RECEIPT):
                        _delete_copy(copy_path)
                    else:
                        _file_away(copy_path)
                continue
            if key in self.known_keys():
                counts["dupe"] += 1
                continue
            v = uber_mail.classify(m, self.rules)
            counts[v.status] += 1
            log.info("Uber email from %s: %s (%s)", source, v.status, v.kind)
            if v.status in (PERSONAL, NOT_RECEIPT):
                seen[key] = updates[key] = v.status
                if copy_path:
                    _delete_copy(copy_path)   # a copy Power Automate made: the email itself stays in Outlook
                continue
            self._pending.add(key)
            out = uber_mail.unique_path(self.out_dir, uber_mail.receipt_name(m, v), key, reserved=self._reserved)
            self._reserved.add(out)
            self.renderer.render(uber_mail.print_html(m), out,
                                 lambda path, ok, m=m, v=v, key=key, cp=copy_path: self._rendered(path, ok, m, v, key, source, cp))
        if updates:   # merge: a render may already have recorded its own result meanwhile
            fresh: dict = self.store.get(PREF_SEEN, {}) or {}
            fresh.update(updates)
            self.store.put(PREF_SEEN, fresh)
        parts = []
        if counts[BUSINESS] + counts[UNSURE]:
            parts.append(f"{counts[BUSINESS] + counts[UNSURE]} Uber receipt(s) found")
        if counts[PERSONAL]:
            parts.append(f"{counts[PERSONAL]} personal trip(s) skipped")
        if counts[UNSURE]:
            parts.append(f"{counts[UNSURE]} need a check")
        if parts:
            self.last_summary = ", ".join(parts) + f" ({source})."
            self.notify(self.last_summary)
        elif manual and mails:
            self.notify("No business Uber receipts in " + source + ".")

    def _rendered(self, path: Path, ok: bool, m: UberMail, v: uber_mail.Verdict, key: str, source: str,
                  copy_path: Path | None) -> None:
        self._pending.discard(key)
        self._reserved.discard(path)
        if self._stopped:   # window closed meanwhile: nothing recorded, so the next start retries it
            return
        if not ok:
            log.warning("Uber email could not be turned into a PDF")
            self.notify("An Uber email couldn't be turned into a receipt. It will be tried again on the next check.")
            return   # nothing recorded: the next check tries this email again

        def prepare(it: ExpenseItem) -> None:
            it.source_key = key
            base = self.base_dir()
            if base:   # file into <base>/<project> like phone receipts, not the app's data folder
                it.base_dir = str(base)
            if self.rules.payment_option:
                it.tag_names["card_used"] = self.rules.payment_option
            if v.status == UNSURE:
                it.perk_warnings.append(UNSURE_WARNING)

        self.add([str(path)], source=f"Uber ({source})", prepare=prepare)
        seen: dict = self.store.get(PREF_SEEN, {}) or {}
        seen[key] = v.status
        self.store.put(PREF_SEEN, seen)
        if copy_path:
            _file_away(copy_path)


def _file_away(path: Path) -> None:
    """Move an imported email copy into 'Imported' so the watched folder only shows new ones."""
    dest = path.parent / "Imported"
    try:
        dest.mkdir(exist_ok=True)
        target = dest / path.name
        if target.exists():
            target = dest / f"{path.stem} {os.getpid()}{path.suffix}"
        os.replace(path, target)
    except OSError:
        pass


def _delete_copy(path: Path) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
