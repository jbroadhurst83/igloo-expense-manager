"""Travel projects: a name and travel dates. Receipts dated inside a project's dates are
assigned to it (Perk "Project Name" dropdown + comment) and filed in a subfolder named
after it; submitted receipts move into a "Submitted" subfolder beneath that.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Optional

from .company import CompanyConfig
from .models import ExpenseItem, FormOptions

log = logging.getLogger(__name__)
SUBMITTED_DIR = "Submitted"


@dataclass
class Project:
    name: str                       # e.g. "IGV-1127 Monash"
    start: str                      # ISO date, inclusive
    end: str                        # ISO date, inclusive
    perk_project_id: str = ""       # option id in Perk's "Project Name" dropdown
    comment: str = ""               # text written into the comment (defaults to the name)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def comment_text(self) -> str:
        return (self.comment or self.name).strip()

    def covers(self, iso_date: str) -> bool:
        return bool(iso_date) and self.start <= iso_date[:10] <= self.end

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def problems(p: Project) -> list[str]:
    errs = []
    if not p.name.strip():
        errs.append("Give the project a name.")
    try:
        if dt.date.fromisoformat(p.start) > dt.date.fromisoformat(p.end):
            errs.append("The end date is before the start date.")
    except ValueError:
        errs.append("Set the travel start and end dates.")
    return errs


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def guess_perk_project(name: str, fo: Optional[FormOptions], cfg: CompanyConfig) -> str:
    """Match a project name like "IGV-1127 Monash" to Perk's option "IGV1127" (by code)."""
    tf = cfg.field("project")
    if not fo or not tf:
        return ""
    opts = fo.tags.get(tf.dimension, [])
    tokens = [_norm(t) for t in re.split(r"[\s,/]+", name) if _norm(t)]
    joined = _norm(name)
    for o in opts:   # an exact code ("IGV-1127" -> "IGV1127") always wins
        if _norm(o.name) and _norm(o.name) in tokens:
            return o.id
    # Otherwise the longest code the name starts with, ending at a boundary:
    # "IGV1127MONASH" matches IGV1127, never IGV112.
    best, best_len = "", 0
    for o in opts:
        on = _norm(o.name)
        if on and joined.startswith(on) and len(on) > best_len:
            nxt = joined[len(on):len(on) + 1]
            if not (nxt.isdigit() and on[-1].isdigit()):
                best, best_len = o.id, len(on)
    return best


def matches(projects: list[Project], iso_date: str) -> list[Project]:
    return [p for p in projects if p.covers(iso_date)]


def assign(item: ExpenseItem, project: Project, cfg: CompanyConfig) -> None:
    """Set the Perk project dropdown and put the project into the comment."""
    item.project_id = project.id
    tf = cfg.field("project")
    if tf and project.perk_project_id:
        item.tags[tf.dimension] = project.perk_project_id
    text = project.comment_text
    if text and text.lower() not in item.comment.lower():
        item.comment = f"{text} - {item.comment}" if item.comment.strip() else text
    item.dirty = True


def auto_assign(item: ExpenseItem, projects: list[Project], cfg: CompanyConfig) -> Optional[Project]:
    """Assign by receipt date. Only for receipts Perk has read and that have no project yet."""
    if item.project_id or not item.read_by_perk:
        return None
    hits = matches(projects, item.expense_date)
    if len(hits) == 1:
        assign(item, hits[0], cfg)
        return hits[0]
    if len(hits) > 1:
        note = "Receipt date falls in several projects (" + ", ".join(p.name for p in hits) + "). Choose one."
        if note not in item.perk_warnings:
            item.perk_warnings.append(note)
    return None


# -- files ------------------------------------------------------------------
def folder_name(name: str) -> str:
    """Safe Windows folder name for a project."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip().rstrip(".")
    return s or "Project"


def _unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suf, n = dest.stem, dest.suffix, 2
    while (dest.parent / f"{stem} ({n}){suf}").exists():
        n += 1
    return dest.parent / f"{stem} ({n}){suf}"


def move_file(item: ExpenseItem, folder: Path) -> bool:
    """Move the receipt into folder (created if needed); updates item.path. False if not moved."""
    src = Path(item.path)
    if src.parent.resolve() == folder.resolve():
        return False
    if not src.exists():
        return False
    folder.mkdir(parents=True, exist_ok=True)
    dest = _unique(folder / src.name)
    shutil.move(str(src), str(dest))
    item.path = str(dest)
    return True


def project_folder(item: ExpenseItem, project: Project) -> Path:
    base = Path(item.base_dir or os.path.dirname(item.path))
    return base / folder_name(project.name)


def file_into_project(item: ExpenseItem, project: Project) -> Optional[str]:
    """Move into the project's folder. Returns an error message instead of raising."""
    try:
        move_file(item, project_folder(item, project))
        return None
    except OSError as e:
        log.debug("move failed", exc_info=True)
        return f"Couldn't move the receipt into the project folder ({e.strerror or e})."


def file_as_submitted(item: ExpenseItem) -> Optional[str]:
    if not Path(item.path).exists():   # moved, renamed or folder offline: nothing was filed
        return f"Couldn't find the receipt file to move it into the Submitted folder ({item.path})."
    try:
        move_file(item, Path(item.path).parent / SUBMITTED_DIR)
        return None
    except OSError as e:
        log.debug("move failed", exc_info=True)
        return f"Couldn't move the receipt into the Submitted folder ({e.strerror or e})."
