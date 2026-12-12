"""Read Uber receipt emails from classic Outlook on this PC.

Classic Outlook for Windows lets other programs on the same PC read the mailbox through
its own automation interface, signed in as the user, so this needs no Microsoft 365
admin rights, app registration or email forwarding. New Outlook and Outlook on the
web don't offer it; for those, save the email as a file and import it instead.

Only Uber emails are read: Outlook filters by sender before anything reaches the app.
Nothing from the mailbox is logged.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timedelta, timezone

from .uber_mail import UberMail

log = logging.getLogger(__name__)

OL_FOLDER_INBOX = 6
OL_MAIL_CLASS = 43
PR_INTERNET_MESSAGE_ID = "http://schemas.microsoft.com/mapi/proptag/0x1035001F"
MAX_FOLDER_DEPTH = 3
MAX_ITEMS = 500


class OutlookUnavailable(Exception):
    """Classic Outlook isn't installed or can't be reached (e.g. the user runs new Outlook)."""


class OutlookNotRunning(OutlookUnavailable):
    """Outlook is closed; background checks wait for it rather than starting it."""


def available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        return False
    return True


def dasl_filter(since: datetime, domains: list[str]) -> str:
    """Outlook search: from an Uber address, received since `since` (DASL compares in UTC)."""
    utc = since.astimezone(timezone.utc) if since.tzinfo else since
    senders = " OR ".join(f"\"urn:schemas:httpmail:fromemail\" LIKE '%{d}'" for d in domains)
    return (f"@SQL=({senders}) AND "
            f"\"urn:schemas:httpmail:datereceived\" >= '{utc:%Y-%m-%d %H:%M}'")


def fetch(since_days: int = 60, domains: list[str] | None = None, start_outlook: bool = False,
          skip_keys: frozenset[str] | set[str] = frozenset()) -> list[UberMail]:
    """Uber emails in the Inbox (Focused and Other) and its subfolders from the last `since_days` days.

    Runs on a worker thread. Background checks pass start_outlook=False so Outlook is never opened
    behind the user's back; "Check now" may start it. Emails whose key is in `skip_keys` (handled before)
    are passed over without reading them, so they never use up the MAX_ITEMS budget."""
    if not available():
        raise OutlookUnavailable("Classic Outlook isn't available on this PC.")
    import pythoncom
    import win32com.client

    domains = domains or ["uber.com"]
    pythoncom.CoInitialize()
    try:
        try:
            try:
                app = win32com.client.GetActiveObject("Outlook.Application")
            except Exception:
                if not start_outlook:
                    raise OutlookNotRunning("Outlook isn't open.") from None
                app = win32com.client.Dispatch("Outlook.Application")
            ns = app.GetNamespace("MAPI")
            inbox = ns.GetDefaultFolder(OL_FOLDER_INBOX)
        except OutlookNotRunning:
            raise
        except Exception as e:   # pywintypes.com_error: not installed, new Outlook only, profile not set up
            raise OutlookUnavailable("Couldn't open classic Outlook.") from e
        since = datetime.now(timezone.utc) - timedelta(days=since_days)
        flt = dasl_filter(since, domains)
        out: list[UberMail] = []
        for folder in _folders(inbox, MAX_FOLDER_DEPTH):
            try:
                items = folder.Items.Restrict(flt)
                items.Sort("[ReceivedTime]", True)   # newest first
            except Exception:
                log.debug("Outlook folder could not be searched")
                continue
            for item in items:
                if len(out) >= MAX_ITEMS:
                    break
                mid = _message_id(item)
                if mid and UberMail.key_for(mid) in skip_keys:
                    continue
                m = _to_mail(item, mid)
                if m:
                    out.append(m)
        log.info("Outlook check: %d Uber email(s) in the last %d days", len(out), since_days)
        return out
    finally:
        pythoncom.CoUninitialize()


def _folders(root, depth: int):
    yield root
    if depth <= 0:
        return
    try:
        subs = list(root.Folders)
    except Exception:
        return
    for f in subs:
        yield from _folders(f, depth - 1)


def _message_id(item) -> str:
    try:
        return item.PropertyAccessor.GetProperty(PR_INTERNET_MESSAGE_ID) or ""
    except Exception:
        return ""


def _to_mail(item, mid: str) -> UberMail | None:
    try:
        if item.Class != OL_MAIL_CLASS:
            return None
        received = item.ReceivedTime
        received = datetime(received.year, received.month, received.day, received.hour, received.minute,
                            received.second) if received else None
        return UberMail(subject=item.Subject or "", sender=item.SenderEmailAddress or "", received=received,
                        html=item.HTMLBody or "", text=item.Body or "", message_id=mid or item.EntryID,
                        to=item.To or "", source="Outlook")
    except Exception:
        log.debug("Skipped an Outlook item that couldn't be read")
        return None
