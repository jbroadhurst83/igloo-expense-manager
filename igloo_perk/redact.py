"""Logging that never writes tokens, codes or secrets."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_KEYS = (
    "access_token",
    "refresh_token",
    "id_token",
    "code",
    "code_verifier",
    "client_secret",
    "password",
    "registration_access_token",
)

_PATTERNS = [
    # Authorization: Bearer xxx
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/=]+"), r"\1[REDACTED]"),
    # JSON "key": "value"
    (
        re.compile(r'(?i)("(?:%s)"\s*:\s*")[^"]*(")' % "|".join(_SECRET_KEYS)),
        r"\1[REDACTED]\2",
    ),
    # form / query key=value
    (
        re.compile(r"(?i)\b((?:%s)=)[^&\s\"']+" % "|".join(_SECRET_KEYS)),
        r"\1[REDACTED]",
    ),
    # Python repr 'key': 'value'
    (
        re.compile(r"(?i)('(?:%s)'\s*:\s*')[^']*(')" % "|".join(_SECRET_KEYS)),
        r"\1[REDACTED]\2",
    ),
    # Signed storage URLs
    (re.compile(r"(?i)(X-Goog-Signature=)[0-9a-f]+"), r"\1[REDACTED]"),
    # Bare JWTs
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "[REDACTED_JWT]"),
]


def redact(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(log_dir: Path, verbose: bool = False) -> Path:
    log_file = log_dir / "perk-probe.log"
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    for h in list(root.handlers):
        root.removeHandler(h)

    fh = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)

    sh = logging.StreamHandler()
    sh.setLevel(logging.DEBUG if verbose else logging.WARNING)
    sh.setFormatter(RedactingFormatter("%(levelname)s: %(message)s"))
    root.addHandler(sh)

    # httpx logs full URLs at INFO, which can contain ?code=. Keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return log_file
