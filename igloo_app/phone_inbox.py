"""Phone receipts: pick up photos the Igloo Receipts mobile app saved to Dropbox.

The mobile app is a Dropbox "App folder" app: each photo goes into Dropbox/Apps/<app name>
(by default "Igloo Receipts"). Dropbox syncs that folder to the laptop, and the desktop app
imports new files from it.

Only the top level of the folder is scanned: the app files imported receipts into
project and "Submitted" subfolders underneath, and those must not come back in.
Each file is remembered by path + size once it has been offered, so a receipt the
user removes from the list is not imported again on the next scan.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Iterable, Mapping

DEFAULT_APP_NAME = "Igloo Receipts"
SETTLE_SECONDS = 5          # skip files Dropbox is still writing
PREF_FOLDER = "phone_inbox_folder"
PREF_SEEN = "phone_inbox_seen"


def dropbox_roots(env: Mapping[str, str] | None = None) -> list[Path]:
    """Dropbox folders on this PC (from Dropbox's own info.json), business account first."""
    env = os.environ if env is None else env
    out: list[Path] = []
    home = Path(env.get("USERPROFILE") or env.get("HOME") or Path.home())
    for base in (env.get("LOCALAPPDATA"), env.get("APPDATA"), str(home / ".dropbox")):
        if not base:
            continue
        info = Path(base) / ("info.json" if base.endswith(".dropbox") else "Dropbox/info.json")
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for kind in ("business", "personal"):
            p = (data.get(kind) or {}).get("path")
            if p and Path(p).is_dir() and Path(p) not in out:
                out.append(Path(p))
    if not out and (home / "Dropbox").is_dir():
        out.append(home / "Dropbox")
    return out


def default_folder(env: Mapping[str, str] | None = None, app_name: str = DEFAULT_APP_NAME) -> Path | None:
    """Dropbox/Apps/<app name> if it exists (Dropbox creates it when the phone first signs in)."""
    for root in dropbox_roots(env):
        if (root / "Apps" / app_name).is_dir():
            return root / "Apps" / app_name
    return None


def file_key(path: Path, size: int) -> str:
    """Full path + size, so switching to another folder never hides a same-named receipt."""
    return f"{os.path.normcase(os.path.abspath(path))}|{size}"


def scan(folder: Path, seen: Iterable[str], exts: Iterable[str], now: float | None = None,
         settle: float = SETTLE_SECONDS) -> list[tuple[Path, str]]:
    """New receipt files at the top of `folder`, oldest first, as (path, key)."""
    now = time.time() if now is None else now
    seen, exts = set(seen), {e.lower() for e in exts}
    found: list[tuple[float, Path, str]] = []
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return []
    for e in entries:
        if not e.is_file() or e.name.startswith((".", "~")):
            continue
        p = Path(e.path)
        if p.suffix.lower() not in exts:
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        if st.st_size == 0 or now - st.st_mtime < settle:
            continue
        k = file_key(p, st.st_size)
        if k not in seen:
            found.append((st.st_mtime, p, k))
    return [(p, k) for _, p, k in sorted(found)]


def is_inside(path: str | Path, folder: Path | None) -> bool:
    """True if `path` is in `folder` (or a subfolder of it)."""
    if not folder:
        return False
    try:
        Path(os.path.abspath(path)).relative_to(os.path.abspath(folder))
        return True
    except ValueError:
        return False
