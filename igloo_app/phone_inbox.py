"""Phone receipts: pick up photos the Igloo Receipts mobile app saved to OneDrive.

The mobile app uploads each photo into a OneDrive folder (by default "Igloo Receipts").
OneDrive syncs that folder to the laptop, and the desktop app imports new files from it.

Only the top level of the folder is scanned: the app files imported receipts into
project and "Submitted" subfolders underneath, and those must not come back in.
Each file is remembered by path + size once it has been offered, so a receipt the
user removes from the list is not imported again on the next scan.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Iterable, Mapping

DEFAULT_FOLDER_NAME = "Igloo Receipts"
SETTLE_SECONDS = 5          # skip files OneDrive is still writing
PREF_FOLDER = "phone_inbox_folder"
PREF_SEEN = "phone_inbox_seen"


def onedrive_roots(env: Mapping[str, str] | None = None) -> list[Path]:
    """OneDrive folders on this PC, work/school account first."""
    env = os.environ if env is None else env
    out: list[Path] = []
    for key in ("OneDriveCommercial", "OneDrive", "OneDriveConsumer"):
        v = env.get(key)
        if v and Path(v).is_dir() and Path(v) not in out:
            out.append(Path(v))
    return out


def default_folder(env: Mapping[str, str] | None = None, name: str = DEFAULT_FOLDER_NAME) -> Path | None:
    """The phone folder inside OneDrive if it already exists (it appears after the first upload)."""
    for root in onedrive_roots(env):
        if (root / name).is_dir():
            return root / name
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
