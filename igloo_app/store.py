"""Per-user local storage (SQLite). One database file per Perk user id."""
from __future__ import annotations

import json
import re
import functools
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import ExpenseItem, FormOptions, Participant, Preset, Stage


def _locked(fn):
    """Run a whole store operation under the store's lock: worker and UI threads share one connection."""
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        with self._lock:
            return fn(self, *a, **k)
    return wrapper

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ledger (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL, sha256 TEXT NOT NULL,
    stage TEXT NOT NULL, expense_id TEXT, detail TEXT, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS uploaded (
    sha256 TEXT PRIMARY KEY, expense_id TEXT NOT NULL, file_name TEXT, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS merchant_prefs (
    merchant_key TEXT NOT NULL, category_id TEXT NOT NULL, uses INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (merchant_key, category_id));
CREATE TABLE IF NOT EXISTS presets (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS colleagues (
    email TEXT PRIMARY KEY, name TEXT, user_id TEXT, uses INTEGER NOT NULL DEFAULT 0, last_used REAL);
CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, data TEXT NOT NULL);
"""


def merchant_key(merchant: str) -> str:
    """Normalise 'UBER *TRIP 1234' and 'Uber Trip' to 'uber trip'."""
    s = re.sub(r"[^a-z ]+", " ", merchant.lower())
    words = [w for w in s.split() if len(w) > 1][:3]
    return " ".join(words)


UNCONFIRMED = "unconfirmed"   # upload request whose outcome is unknown


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.commit()

    @classmethod
    def for_user(cls, data_dir: Path, user_id: str) -> "Store":
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(user_id))
        return cls(data_dir / "users" / safe / "expenses.db")

    @_locked
    def close(self) -> None:
        self.db.close()

    # -- items --------------------------------------------------------------
    @_locked
    def save_item(self, item: ExpenseItem) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO items (id, data, updated) VALUES (?, ?, ?)",
            (item.id, json.dumps(item.to_dict()), time.time()),
        )
        self.db.commit()

    @_locked
    def save_items(self, items: Iterable[ExpenseItem]) -> None:
        for i in items:
            self.save_item(i)

    @_locked
    def load_items(self) -> list[ExpenseItem]:
        rows = self.db.execute("SELECT data FROM items ORDER BY updated").fetchall()
        return [ExpenseItem.from_dict(json.loads(r[0])) for r in rows]

    @_locked
    def delete_item(self, item_id: str) -> None:
        self.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self.db.commit()

    # -- ledger / duplicate prevention --------------------------------------
    @_locked
    def record(self, item: ExpenseItem, stage: Stage, detail: str = "") -> None:
        """Write-ahead record of a remote step, committed before moving on."""
        item.stage = stage
        self.db.execute(
            "INSERT INTO ledger (item_id, sha256, stage, expense_id, detail, ts) VALUES (?,?,?,?,?,?)",
            (item.id, item.sha256, stage.value, item.perk_expense_id, detail[:500], time.time()),
        )
        if stage == Stage.AMBIGUOUS and not item.perk_expense_id:
            # Quarantine the file itself: removing and re-importing it must not lead to a second draft.
            self.db.execute("INSERT OR IGNORE INTO uploaded (sha256, expense_id, file_name, ts) VALUES (?,?,?,?)",
                            (item.sha256, UNCONFIRMED, item.file_name, time.time()))
        elif stage in (Stage.ERROR, Stage.IMPORTED) and not item.perk_expense_id:
            # Perk refused it outright, or the user checked Perk and found no draft: lift the quarantine.
            self.db.execute("DELETE FROM uploaded WHERE sha256 = ? AND expense_id = ?", (item.sha256, UNCONFIRMED))
        if item.perk_expense_id and stage == Stage.UPLOAD_REQUESTED:
            self.db.execute(
                "INSERT OR REPLACE INTO uploaded (sha256, expense_id, file_name, ts) VALUES (?,?,?,?)",
                (item.sha256, item.perk_expense_id, item.file_name, time.time()),
            )
        self.save_item(item)

    @_locked
    def uploaded_expense_for(self, sha256: str) -> Optional[str]:
        row = self.db.execute("SELECT expense_id FROM uploaded WHERE sha256 = ?", (sha256,)).fetchone()
        return row[0] if row else None

    @_locked
    def history(self, limit: int = 500) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT item_id, sha256, stage, expense_id, detail, ts FROM ledger ORDER BY seq DESC LIMIT ?", (limit,)
        ).fetchall()
        keys = ("item_id", "sha256", "stage", "expense_id", "detail", "ts")
        return [dict(zip(keys, r)) for r in rows]

    # -- learning -----------------------------------------------------------
    @_locked
    def learn_category(self, merchant: str, category_id: str) -> None:
        k = merchant_key(merchant)
        if not k or not category_id:
            return
        self.db.execute(
            "INSERT INTO merchant_prefs (merchant_key, category_id, uses) VALUES (?,?,1) "
            "ON CONFLICT(merchant_key, category_id) DO UPDATE SET uses = uses + 1",
            (k, category_id),
        )
        self.db.commit()

    @_locked
    def preferred_category(self, merchant: str) -> Optional[str]:
        row = self.db.execute(
            "SELECT category_id FROM merchant_prefs WHERE merchant_key = ? ORDER BY uses DESC LIMIT 1",
            (merchant_key(merchant),),
        ).fetchone()
        return row[0] if row else None

    # -- presets ------------------------------------------------------------
    @_locked
    def save_preset(self, p: Preset) -> None:
        from dataclasses import asdict

        self.db.execute("INSERT OR REPLACE INTO presets (id, data) VALUES (?, ?)", (p.id, json.dumps(asdict(p))))
        self.db.commit()

    @_locked
    def load_presets(self) -> list[Preset]:
        out = []
        for (data,) in self.db.execute("SELECT data FROM presets").fetchall():
            d = json.loads(data)
            d["participants"] = [Participant(**x) for x in d.get("participants", [])]
            out.append(Preset(**d))
        return sorted(out, key=lambda p: p.name.lower())

    # -- travel projects ------------------------------------------------------
    @_locked
    def save_project(self, p) -> None:
        from dataclasses import asdict
        self.db.execute("INSERT OR REPLACE INTO projects (id, data) VALUES (?, ?)", (p.id, json.dumps(asdict(p))))
        self.db.commit()

    @_locked
    def load_projects(self) -> list:
        from .projects import Project
        out = [Project.from_dict(json.loads(d)) for (d,) in self.db.execute("SELECT data FROM projects").fetchall()]
        return sorted(out, key=lambda p: (p.start, p.name.lower()), reverse=True)

    @_locked
    def delete_project(self, project_id: str) -> None:
        self.db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        self.db.commit()

    @_locked
    def delete_preset(self, preset_id: str) -> None:
        self.db.execute("DELETE FROM presets WHERE id = ?", (preset_id,))
        self.db.commit()

    # -- colleagues (participants) ------------------------------------------
    @_locked
    def remember_colleague(self, p: Participant, used: bool = False) -> None:
        self.db.execute(
            "INSERT INTO colleagues (email, name, user_id, uses, last_used) VALUES (?,?,?,?,?) "
            "ON CONFLICT(email) DO UPDATE SET name = COALESCE(NULLIF(excluded.name,''), name), "
            "user_id = COALESCE(NULLIF(excluded.user_id,''), user_id), uses = uses + excluded.uses, "
            "last_used = COALESCE(excluded.last_used, last_used)",
            (p.email.lower(), p.name, p.user_id, 1 if used else 0, time.time() if used else None),
        )
        self.db.commit()

    @_locked
    def colleagues(self, query: str = "", limit: int = 20) -> list[Participant]:
        q = f"%{query.lower()}%"
        rows = self.db.execute(
            "SELECT email, name, user_id FROM colleagues WHERE lower(email) LIKE ? OR lower(name) LIKE ? "
            "ORDER BY uses DESC, name LIMIT ?",
            (q, q, limit),
        ).fetchall()
        return [Participant(email=e, name=n or "", user_id=u or "") for e, n, u in rows]

    # -- cached form options --------------------------------------------------
    @_locked
    def put(self, key: str, value: Any) -> None:
        self.db.execute("INSERT OR REPLACE INTO kv (key, data) VALUES (?, ?)", (key, json.dumps(value)))
        self.db.commit()

    @_locked
    def get(self, key: str, default: Any = None) -> Any:
        row = self.db.execute("SELECT data FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @_locked
    def cached_form_options(self) -> Optional[FormOptions]:
        d = self.get("form_options")
        return FormOptions.from_dict(d) if d else None

    @_locked
    def cache_form_options(self, fo: FormOptions) -> None:
        self.put("form_options", fo.to_dict())
