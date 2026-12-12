"""Uber receipt emails: read them, keep the Uber for Business ones, and name the receipt.

Uber sends a business-profile trip or Uber Eats order receipt to the employee's work
email, usually as an HTML email with no PDF attached. The app turns each business
receipt email into a PDF (see ui/mail_render.py) and imports that like any other receipt.

Emails reach this module three ways, all ending up as an `UberMail`:
- classic Outlook on the PC (outlook_mail.py reads the mailbox through Outlook itself),
- an .eml file (saved from new Outlook / Outlook on the web, or forwarded into Dropbox),
- an .msg file (dragged out of, or saved from, classic Outlook).

Business vs personal is decided from the email's own text. Uber's wording is matched
by phrases that can be changed in company.json (key "uber") without a new release.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import html as htmllib
import re
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable

MAIL_TYPES = {".eml", ".msg"}

BUSINESS = "business"
PERSONAL = "personal"
UNSURE = "unsure"
NOT_RECEIPT = "not_receipt"

# Phrases that mark a receipt as charged to the Uber for Business profile.
# Checked against real Igloo receipts (Dec 2026): business ones say "Trip type Business" or
# "Order type Business" and list the company under Payments; personal ones have neither.
DEFAULT_BUSINESS_MARKERS = [
    "trip type business", "order type business", "business profile", "profile: business", "uber for business", "uber business",
    "expense code", "expense memo", "billed to your organisation", "billed to your organization",
    "centralised billing", "centralized billing", "business account", "igloo vision",
]
# Phrases that mark a personal-profile receipt.
DEFAULT_PERSONAL_MARKERS = ["trip type personal", "order type personal", "personal profile", "profile: personal"]
# Uber puts the profile name in front of the subject: "[Igloo Vision] Your Thursday afternoon trip with Uber",
# "[Personal] Your Thursday evening trip with Uber".
SUBJECT_TAGS = re.compile(r"^\s*((?:\[[^\]]{1,60}\]\s*)+)")
# Labels mail systems add in front of subjects; never an Uber profile name.
GATEWAY_LABELS = {"external", "ext", "external email", "external sender", "caution", "warning", "spam",
                  "suspicious", "suspected spam", "phishing", "bulk", "fw", "fwd", "secure", "encrypt"}


def subject_profile(subject: str) -> str:
    """Uber's profile name from the subject prefix, skipping labels a mail gateway put in front."""
    m = SUBJECT_TAGS.match(subject or "")
    if not m:
        return ""
    tags = [t.strip() for t in re.findall(r"\[([^\]]{1,60})\]", m.group(1))]
    tags = [t for t in tags if t.lower().strip(" :!") not in GATEWAY_LABELS]
    return tags[-1] if tags else ""
# Footer/marketing lines that mention Uber for Business on personal receipts too. Removed first.
DEFAULT_IGNORE_PHRASES = [
    "try uber for business", "learn more about uber for business", "sign up for uber for business",
    "get uber for business", "uber for business for your", "set up a business profile",
    "create a business profile", "add a business profile", "switch to your business profile",
]

RECEIPT_SUBJECT = re.compile(
    r"\b(trip|ride|receipt|order|uber eats|your .*day (morning|afternoon|evening|night)?\s*(trip|order))\b", re.I)
NOT_RECEIPT_SUBJECT = re.compile(
    r"\b(promo|offer|% off|discount|welcome|verify|verification|sign[- ]?in|password|security|"
    r"survey|rate your|newsletter|update to our|terms|privacy|code)\b", re.I)
TOTAL = re.compile(
    r"\btotal\b[^0-9A-Z$€£₹]{0,20}(A\$|AU\$|AUD|US\$|USD|S\$|SGD|NZ\$|NZD|RM|MYR|₹|INR|€|EUR|£|GBP|CHF|\$)?\s*"
    r"([0-9]{1,3}(?:[,.\u00a0 ][0-9]{3})*[.,][0-9]{2}|[0-9]+[.,][0-9]{2})(?![0-9])", re.I)
CURRENCY = {
    "A$": "AUD", "AU$": "AUD", "AUD": "AUD", "US$": "USD", "USD": "USD", "S$": "SGD", "SGD": "SGD",
    "NZ$": "NZD", "NZD": "NZD", "RM": "MYR", "MYR": "MYR", "₹": "INR", "INR": "INR",
    "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP", "CHF": "CHF",
}


@dataclass
class UberRules:
    business_markers: list[str] = field(default_factory=lambda: list(DEFAULT_BUSINESS_MARKERS))
    personal_markers: list[str] = field(default_factory=lambda: list(DEFAULT_PERSONAL_MARKERS))
    ignore_phrases: list[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_PHRASES))
    sender_domains: list[str] = field(default_factory=lambda: ["uber.com"])
    default_currency: str = "AUD"   # a bare "$" on an Australian account
    payment_option: str = "Uber Business Account"   # "Expense Type - Company Card used?" option

    @classmethod
    def from_dict(cls, d: dict | None) -> "UberRules":
        r = cls()
        for k, v in (d or {}).items():
            if hasattr(r, k):
                setattr(r, k, [s.lower() for s in v] if isinstance(v, list) else v)
        return r


@dataclass
class UberMail:
    subject: str
    sender: str
    received: datetime | None
    html: str = ""
    text: str = ""
    message_id: str = ""
    to: str = ""
    source: str = ""   # where it came from, for messages only (never logged with content)

    @property
    def key(self) -> str:
        """Stable id, so the same email from Outlook and from a saved file is imported once."""
        base = id_base(self.message_id)
        if not base:
            when = self.received.isoformat(timespec="minutes") if self.received else ""
            base = f"{self.sender.lower()}|{self.subject}|{when}"
        return hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]

    @staticmethod
    def key_for(message_id: str) -> str:
        """The key of an email from its Message-ID alone, so a mailbox scan can skip it before reading it."""
        return hashlib.sha256(id_base(message_id).encode("utf-8")).hexdigest()[:24]

    @property
    def plain(self) -> str:
        """The HTML's text (the real receipt), then the plain-text part, which may be only a stub."""
        return "\n".join(t for t in (html_to_text(self.html), self.text) if t)


@dataclass
class Verdict:
    status: str
    reason: str
    kind: str = "trip"              # trip | eats
    amount: float | None = None
    currency: str = ""


def id_base(message_id: str) -> str:
    return (message_id or "").strip().strip("<>").lower()


# ---------------------------------------------------------------------- reading
def from_eml(data: bytes, source: str = "") -> UberMail:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    # A forward "as attachment" wraps the original: use the Uber email inside it.
    for part in msg.walk():
        if part.get_content_type() == "message/rfc822":
            inner = part.get_payload(0) if part.is_multipart() else part.get_content()
            if isinstance(inner, email.message.Message) and _is_uber_sender(_addr(inner.get("From", ""))):
                msg = inner
                break
    html_body, text_body = "", ""
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        try:
            content = part.get_content()
        except (LookupError, ValueError):
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if ctype == "text/html" and not html_body:
            html_body = content
        elif ctype == "text/plain" and not text_body:
            text_body = content
    received = None
    try:
        received = parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
    except (TypeError, ValueError):
        pass
    return UberMail(subject=str(msg.get("Subject", "")), sender=_addr(msg.get("From", "")), received=received,
                    html=html_body, text=text_body, message_id=str(msg.get("Message-ID", "")),
                    to=str(msg.get("To", "")), source=source)


def from_msg(path: Path, source: str = "") -> UberMail:
    """Outlook .msg file. Needs the extract-msg package (in requirements.txt)."""
    import extract_msg   # imported here so the rest of the app works without it
    m = extract_msg.openMsg(str(path))
    try:
        body_html = m.htmlBody or b""
        if isinstance(body_html, bytes):
            body_html = body_html.decode("utf-8", "replace")
        received = m.date if isinstance(m.date, datetime) else None
        return UberMail(subject=m.subject or "", sender=_addr(m.sender or ""), received=received,
                        html=body_html, text=m.body or "", message_id=m.messageId or "",
                        to=m.to or "", source=source)
    finally:
        m.close()


def read_file(path: str | Path) -> UberMail:
    p = Path(path)
    if p.suffix.lower() == ".msg":
        return from_msg(p, source=p.name)
    return from_eml(p.read_bytes(), source=p.name)


# ---------------------------------------------------------------------- deciding
def classify(m: UberMail, rules: UberRules | None = None) -> Verdict:
    rules = rules or UberRules()
    text = _normalise(m.plain)
    kind = "eats" if ("uber eats" in text or "ubereats" in m.sender.lower() or "order" in m.subject.lower()) else "trip"
    amount, currency = find_total(m.plain, rules.default_currency)
    if not _is_uber_sender(m.sender, rules.sender_domains):
        return Verdict(NOT_RECEIPT, "Not from Uber.", kind)
    if NOT_RECEIPT_SUBJECT.search(m.subject) and not RECEIPT_SUBJECT.search(m.subject):
        return Verdict(NOT_RECEIPT, "Uber email that isn't a receipt.", kind)
    for phrase in rules.ignore_phrases:
        text = text.replace(phrase.lower(), " ")
    personal = [p for p in rules.personal_markers if p.lower() in text]
    business = [b for b in rules.business_markers if b.lower() in text]
    name = subject_profile(m.subject)
    if name:
        (personal if name.lower() == "personal" else business).append(f"[{name}]")
    if amount is None and not business:   # a business receipt in an unexpected format is still kept
        return Verdict(NOT_RECEIPT, "No total found, so not a receipt.", kind)
    if personal and not business:
        return Verdict(PERSONAL, f"Says “{personal[0]}”.", kind, amount, currency)
    if business and not personal:
        return Verdict(BUSINESS, f"Says “{business[0]}”.", kind, amount, currency)
    if business and personal:
        return Verdict(UNSURE, "Mentions both a business and a personal profile.", kind, amount, currency)
    return Verdict(UNSURE, "Doesn't say which Uber profile was used.", kind, amount, currency)


def parse_amount(num: str) -> float:
    """'1,234.50', '1.234,50', '34,27' -> float. The last separator before two digits is the decimal mark."""
    whole, frac = num[:-3], num[-2:]
    return float(re.sub(r"[^0-9]", "", whole) + "." + frac)


def find_total(text: str, default_currency: str = "AUD") -> tuple[float | None, str]:
    """Largest 'Total' on the receipt (the grand total, not a subtotal line)."""
    best: tuple[float | None, str] = (None, "")
    for sym, num in TOTAL.findall(_normalise(text, lower=False)):
        try:
            v = parse_amount(num)
        except ValueError:
            continue
        cur = CURRENCY.get(sym.upper() if sym and sym.isalpha() else sym, default_currency) if sym else default_currency
        if best[0] is None or v > best[0]:
            best = (v, cur)
    return best


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
BODY_DATE = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?,? (20\d\d)\b", re.I)


def trip_date(m: UberMail) -> str:
    """The trip / order date printed at the top of the receipt (ISO). A resent receipt's email date is later."""
    match = BODY_DATE.search(_normalise(m.plain, lower=False))
    if match:
        d, mon, y = match.groups()
        try:
            return datetime(int(y), MONTHS[mon[:3].lower()], int(d)).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return m.received.strftime("%Y-%m-%d") if m.received else ""


def receipt_name(m: UberMail, v: Verdict) -> str:
    """File name for the PDF, e.g. 'Uber trip 2026-12-10 AUD 23.45'."""
    what = "Uber Eats" if v.kind == "eats" else "Uber trip"
    day = trip_date(m)
    amt = f"{v.currency} {v.amount:.2f}" if v.amount is not None else ""
    name = " ".join(s for s in (what, day, amt) if s)
    return re.sub(r'[<>:"/\\|?*]+', " ", name).strip()


def print_html(m: UberMail) -> str:
    """The email as one HTML page with a small header (from, to, subject) for the PDF."""
    # No email date here: a resent receipt is emailed months later, and Perk must read the trip date.
    rows = "".join(
        f"<tr><td style='color:#666;padding:1px 10px 1px 0'>{k}</td><td>{htmllib.escape(v)}</td></tr>"
        for k, v in (("From", m.sender), ("To", m.to), ("Subject", m.subject)) if v)
    header = (f"<div style='font:12px Arial,sans-serif;border-bottom:1px solid #ccc;margin:0 0 12px;"
              f"padding:8px 0'><table>{rows}</table></div>")
    body = m.html or f"<pre style='font:13px Arial,sans-serif;white-space:pre-wrap'>{htmllib.escape(m.text)}</pre>"
    match = re.search(r"<body[^>]*>", body, re.I)
    if match:
        return body[:match.end()] + header + body[match.end():]
    return f"<html><head><meta charset='utf-8'></head><body>{header}{body}</body></html>"


def unique_path(folder: Path, name: str, key: str, ext: str = ".pdf", reserved: Iterable[Path] = ()) -> Path:
    """A free file name. `reserved` holds paths already promised to renders that haven't finished."""
    reserved = set(reserved)
    p = folder / f"{name}{ext}"
    if not p.exists() and p not in reserved:
        return p
    p = folder / f"{name} {key[:8]}{ext}"
    n = 2
    while p.exists() or p in reserved:
        p = folder / f"{name} {key[:8]} {n}{ext}"
        n += 1
    return p


# ---------------------------------------------------------------------- helpers
class _Text(HTMLParser):
    BLOCK = {"p", "div", "tr", "br", "li", "h1", "h2", "h3", "h4", "table", "td", "th"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head", "title"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head", "title"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    try:
        p.feed(html or "")
        p.close()
    except Exception:   # malformed markup: keep what was read
        pass
    return re.sub(r"[ \t\xa0]+", " ", "".join(p.out))


def _normalise(text: str, lower: bool = True) -> str:
    t = re.sub(r"\s+", " ", (text or "").replace(" ", " "))
    return t.lower() if lower else t


def _addr(value: str) -> str:
    return parseaddr(str(value))[1] or str(value)


def _is_uber_sender(sender: str, domains: Iterable[str] = ("uber.com",)) -> bool:
    dom = sender.rsplit("@", 1)[-1].lower().strip(">")
    return any(dom == d or dom.endswith("." + d) for d in domains)
