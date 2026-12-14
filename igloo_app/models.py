"""Plain data types shared by the app layers."""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass, field, fields
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class Stage(str, Enum):
    IMPORTED = "imported"
    UPLOAD_REQUESTED = "upload_requested"   # receipt_upload returned an expense id
    RECEIPT_UPLOADED = "receipt_uploaded"   # signed PUT succeeded
    READ_BY_PERK = "read_by_perk"           # OCR finished, fields pulled back
    FIELDS_SAVED = "fields_saved"           # update_expense applied
    PARTICIPANTS_SAVED = "participants_saved"
    SUBMITTED = "submitted"
    AMBIGUOUS = "ambiguous"                 # remote state unknown: never auto-retry
    ERROR = "error"

    @property
    def in_perk(self) -> bool:
        return self not in (Stage.IMPORTED, Stage.ERROR)


@dataclass
class Participant:
    email: str
    name: str = ""
    user_id: str = ""
    external: bool = False

    @property
    def label(self) -> str:
        return f"{self.name} <{self.email}>" if self.name else self.email


@dataclass
class ExpenseItem:
    path: str
    sha256: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    merchant: str = ""
    expense_date: str = ""        # ISO yyyy-mm-dd
    total_amount: Optional[float] = None
    currency: str = ""
    tax: Optional[float] = None
    category_id: str = ""
    cost_center_id: str = ""
    tags: dict[str, str] = field(default_factory=dict)   # dimension id -> option id
    comment: str = ""
    participants: list[Participant] = field(default_factory=list)
    stage: Stage = Stage.IMPORTED
    perk_expense_id: str = ""
    expense_url: str = ""
    perk_warnings: list[str] = field(default_factory=list)
    last_error: str = ""
    dirty: bool = True           # local edits not yet saved to Perk
    rotation: int = 0
    project_id: str = ""        # local travel project this receipt belongs to
    base_dir: str = ""          # folder it was imported from (project subfolders go here)
    saved_tags: dict[str, str] = field(default_factory=dict)   # tags last confirmed saved in Perk
    saved_category_id: str = ""
    saved_cost_center_id: str = ""
    tag_names: dict[str, str] = field(default_factory=dict)   # tag field key -> option name to pre-pick
    source_key: str = ""        # e.g. the Uber email it was made from, so it isn't imported twice

    @property
    def read_by_perk(self) -> bool:
        """True once Perk has read the receipt (merchant, date, amount, GST)."""
        return self.stage in (Stage.READ_BY_PERK, Stage.FIELDS_SAVED, Stage.PARTICIPANTS_SAVED, Stage.SUBMITTED)

    @property
    def file_name(self) -> str:
        return Path(self.path).name

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["stage"] = self.stage.value
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ExpenseItem":
        d = dict(d)
        d["stage"] = Stage(d.get("stage", "imported"))
        d["participants"] = [Participant(**p) for p in d.get("participants", [])]
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


@dataclass
class Option:
    id: str
    name: str


@dataclass
class FormOptions:
    categories: list[Option] = field(default_factory=list)
    cost_objects: list[Option] = field(default_factory=list)
    tags: dict[str, list[Option]] = field(default_factory=dict)
    currencies: list[str] = field(default_factory=list)
    loaded_from_expense: str = ""

    def name_of(self, kind: str, option_id: str, dimension: str = "") -> str:
        pool = self.tags.get(dimension, []) if kind == "tag" else getattr(self, kind)
        return next((o.name for o in pool if o.id == option_id), "")

    def knows(self, item: "ExpenseItem") -> bool:
        """True if every category, cost object and tag option the receipt uses is in these lists."""
        if item.category_id and self.categories and not self.name_of("categories", item.category_id):
            return False
        if item.cost_center_id and self.cost_objects and not self.name_of("cost_objects", item.cost_center_id):
            return False
        return all(not v or not self.tags.get(d) or self.name_of("tag", v, d) for d, v in item.tags.items())

    def merged(self, other: Optional["FormOptions"]) -> "FormOptions":
        """Both lists together. Perk offers each expense its own lists (categories depend on the
        expense), so options loaded from one draft can lack a category Perk gave another."""
        if not other:
            return self

        def union(a: list[Option], b: list[Option], sort: bool) -> list[Option]:
            seen, out = set(), []
            for o in a + b:
                if o.id not in seen:
                    seen.add(o.id)
                    out.append(o)
            return sorted(out, key=lambda o: o.name.lower()) if sort else out

        tags = {d: union(self.tags.get(d, []), other.tags.get(d, []), False)
                for d in list(self.tags) + [d for d in other.tags if d not in self.tags]}
        return FormOptions(
            categories=union(self.categories, other.categories, True),
            cost_objects=union(self.cost_objects, other.cost_objects, True),
            tags=tags,
            currencies=list(dict.fromkeys(self.currencies + other.currencies)),
            loaded_from_expense=self.loaded_from_expense or other.loaded_from_expense,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "FormOptions":
        return cls(
            categories=[Option(**o) for o in d.get("categories", [])],
            cost_objects=[Option(**o) for o in d.get("cost_objects", [])],
            tags={k: [Option(**o) for o in v] for k, v in d.get("tags", {}).items()},
            currencies=list(d.get("currencies", [])),
            loaded_from_expense=d.get("loaded_from_expense", ""),
        )


@dataclass
class Preset:
    name: str
    category_id: str = ""
    cost_center_id: str = ""
    tags: dict[str, str] = field(default_factory=dict)
    comment: str = ""
    participants: list[Participant] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
