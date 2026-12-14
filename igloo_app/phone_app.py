"""Where staff download the Igloo Receipts phone app (Android only for now).

The download link is set at build time in ``assets/phone-app.json`` (the
Windows build writes it from the repository variable ``ANDROID_APP_URL``) and
the installer shows it as a QR code. An admin can change it without a new
release with ``{"phone_app": {"android_url": "..."}}`` in company.json.
iPhone users have no app yet: they save receipt photos to a synced folder and
use File › Add Folder.
"""
from __future__ import annotations

import json
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "assets" / "phone-app.json"


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def android_url(data_dir: Path | None = None) -> str:
    """The Android download link, or "" if none has been set up."""
    if data_dir is not None:
        url = str((_read(data_dir / "company.json").get("phone_app") or {}).get("android_url") or "").strip()
        if url:
            return url
    return str(_read(BUNDLED).get("android_url") or "").strip()


def qr_png(url: str, scale: int = 6) -> bytes:
    """QR code for ``url`` as PNG bytes (dark navy on white, quiet zone included)."""
    import io

    import segno

    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=scale, border=4, dark="#002032", light="#ffffff")
    return buf.getvalue()
