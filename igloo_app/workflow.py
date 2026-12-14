"""Remote steps with a write-ahead ledger so nothing is ever created twice.

read_with_perk: upload a receipt -> Perk creates a draft and reads it (OCR).
save_to_perk:   apply reviewed fields (idempotent PATCH), then participants.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from typing import Callable, Optional

import httpx

from igloo_perk.mcp_client import McpError

from . import categorise
from .company import CompanyConfig
from .models import ExpenseItem, FormOptions, Participant, Stage, sha256_file
from .service import RECEIPT_TYPES, PerkService, PerkToolError
from .store import Store
from .validation import file_problems, validate

log = logging.getLogger(__name__)

CHANGED = ("This receipt file was changed after it was imported. Put the original back, "
           "or remove it and import the new file.")

ParticipantsWriter = Callable[[str, list[str]], object]   # (expense_url, emails) -> result


class DuplicateReceipt(Exception):
    def __init__(self, expense_id: str):
        if expense_id == "unconfirmed":
            msg = ("This receipt file may already be in Perk: the connection dropped while it was being sent. "
                   "Check Perk for a draft before sending it again.")
        else:
            msg = f"This receipt file was already sent to Perk (expense {expense_id})."
        super().__init__(msg)
        self.expense_id = expense_id


class Workflow:
    def __init__(self, service: PerkService, store: Store, cfg: CompanyConfig, me: Optional[Participant] = None,
                 participants_writer: Optional[ParticipantsWriter] = None, sleep=time.sleep):
        self.svc = service
        self.store = store
        self.cfg = cfg
        self.me = me
        self.participants_writer = participants_writer
        self._sleep = sleep

    # ------------------------------------------------------------------ read
    def read_with_perk(self, item: ExpenseItem, fo: Optional[FormOptions] = None, allow_duplicate: bool = False,
                       ocr_timeout: float = 180) -> ExpenseItem:
        if item.stage in (Stage.AMBIGUOUS,):
            raise PerkToolError("This receipt's upload state is unknown. Check it in Perk before retrying.")
        item.last_error = ""   # a fresh attempt; any problem below sets it again
        if item.stage == Stage.IMPORTED:
            problems = file_problems(item.path)
            if problems:
                raise PerkToolError(problems[0])
            if sha256_file(item.path) != item.sha256:
                raise PerkToolError(CHANGED)
            existing = self.store.uploaded_expense_for(item.sha256)
            if existing and not allow_duplicate:
                raise DuplicateReceipt(existing)
            self._request_upload(item)
        if item.stage == Stage.UPLOAD_REQUESTED:
            self._put_file(item)
        if item.stage == Stage.RECEIPT_UPLOADED:
            self._pull_ocr(item, fo, ocr_timeout)
        return item

    def allow_retry(self, item: ExpenseItem) -> None:
        """Make a failed or unknown upload sendable again. For AMBIGUOUS the user must
        first have checked Perk (the UI asks) that no draft was created for it."""
        if item.stage not in (Stage.ERROR, Stage.AMBIGUOUS):
            return
        if item.perk_expense_id:   # a draft exists: carry on with that same draft
            self.store.record(item, Stage.UPLOAD_REQUESTED, "retry: re-use existing draft")
        else:
            self.store.record(item, Stage.IMPORTED, "retry after user check")
        item.last_error = ""
        self.store.save_item(item)

    def _request_upload(self, item: ExpenseItem, attach_to: str = "") -> dict:
        ct = RECEIPT_TYPES[os.path.splitext(item.path)[1].lower()]
        size = os.path.getsize(item.path)
        if not attach_to:
            # Write-ahead: if the app dies before Perk answers, the receipt restarts as
            # "check in Perk" rather than "not sent", so it can never be sent twice blindly.
            self.store.record(item, Stage.AMBIGUOUS, "creating draft: request in flight")
        try:
            resp = self.svc.request_receipt_upload(item.file_name, ct, size, expense_id=attach_to)
        except PerkToolError as e:
            item.last_error = str(e)
            self.store.record(item, Stage.ERROR if not attach_to else item.stage, str(e))
            raise
        except (httpx.TransportError, McpError) as e:
            # The request may or may not have reached Perk: never retry blindly.
            item.last_error = "Connection lost while creating the expense. Check Perk before retrying."
            if not attach_to:
                self.store.record(item, Stage.AMBIGUOUS, repr(e))
            raise
        expense_id = resp.get("expenseId") or item.perk_expense_id
        if not expense_id or not resp.get("signedUrl"):
            item.last_error = "Perk did not return an upload link."
            self.store.record(item, Stage.AMBIGUOUS if not attach_to else item.stage, str(resp)[:300])
            raise PerkToolError(item.last_error)
        item.perk_expense_id = expense_id
        item.expense_url = resp.get("expenseUrl", item.expense_url)
        item._signed = resp  # type: ignore[attr-defined]  # not persisted: expires in 10 min
        self.store.record(item, Stage.UPLOAD_REQUESTED, "receipt_upload ok")
        return resp

    def _put_file(self, item: ExpenseItem) -> None:
        resp = getattr(item, "_signed", None)
        if not resp:
            # Resumed later: ask for a fresh link to the SAME expense, never a new one.
            resp = self._request_upload(item, attach_to=item.perk_expense_id)
        with open(item.path, "rb") as f:
            data = f.read()
        if hashlib.sha256(data).hexdigest() != item.sha256:
            item.last_error = CHANGED
            self.store.save_item(item)
            raise PerkToolError(CHANGED)
        try:
            self.svc.put_signed(resp["signedUrl"], resp.get("requiredHeaders") or {}, data)
        except (PerkToolError, httpx.HTTPError) as e:
            item.__dict__.pop("_signed", None)   # links expire after 10 min: a retry asks for a fresh one
            item.last_error = f"{e} The draft exists in Perk; retrying re-uses it."
            self.store.record(item, Stage.UPLOAD_REQUESTED, f"put failed: {e}")
            raise PerkToolError(item.last_error) from e
        item.__dict__.pop("_signed", None)
        self.store.record(item, Stage.RECEIPT_UPLOADED, "signed PUT ok")

    def _pull_ocr(self, item: ExpenseItem, fo: Optional[FormOptions], timeout: float) -> None:
        deadline = time.time() + timeout
        exp = None
        while True:
            exp = self.svc.get_expense(item.perk_expense_id)
            if exp and not exp.get("isProcessing"):
                break
            if time.time() > deadline:
                item.last_error = "Perk is still reading this receipt. Try 'Refresh from Perk' shortly."
                self.store.save_item(item)
                return
            self._sleep(4)
        self.apply_remote(item, exp, fo, overwrite=False)
        self.store.record(item, Stage.READ_BY_PERK, "ocr done")

    def apply_remote(self, item: ExpenseItem, exp: dict, fo: Optional[FormOptions], overwrite: bool) -> None:
        """Copy Perk's values into the item; keep local edits unless overwrite."""
        def take(attr, value):
            if value in (None, "", []):
                return
            if overwrite or not getattr(item, attr):
                setattr(item, attr, value)

        take("merchant", exp.get("merchant"))
        take("expense_date", (exp.get("expenseDate") or "")[:10])
        take("total_amount", exp.get("totalAmount"))
        take("currency", exp.get("currency"))
        tax = sum(float(t.get("tax") or 0) for t in exp.get("taxItems") or [])
        if exp.get("taxItems"):
            item.tax = round(tax, 2)
        take("category_id", exp.get("categoryId"))
        cc = exp.get("costCenterItems") or []
        if cc:
            take("cost_center_id", cc[0].get("id"))
        if exp.get("comment"):
            take("comment", exp.get("comment"))
        item.expense_url = exp.get("expenseUrl", item.expense_url)
        kept = [w for w in item.perk_warnings if w.startswith("Uber receipt:")]   # our own, not Perk's
        item.perk_warnings = kept + [
            "Perk flags this as a possible duplicate of an existing expense."
            if (n.get("code") == 15 or "Duplicate" in str(n.get("title", "")))
            else str(n.get("title", "Perk notification"))
            for n in exp.get("notifications") or []
        ]
        # Learned / keyword category suggestion only if Perk left it empty.
        if not item.category_id:
            s = categorise.suggest(item.merchant, fo, self.store)
            if s:
                item.category_id = s
        self.apply_defaults(item, fo)

    def apply_defaults(self, item: ExpenseItem, fo: Optional[FormOptions]) -> None:
        if not fo:
            return
        for tf in self.cfg.tag_fields:
            want = item.tag_names.get(tf.key) or tf.default_option_name
            if want and not item.tags.get(tf.dimension):
                opt = next((o for o in fo.tags.get(tf.dimension, []) if o.name == want), None)
                if opt:
                    item.tags[tf.dimension] = opt.id

    # ------------------------------------------------------------------ save
    def build_patch(self, item: ExpenseItem) -> dict:
        patch: dict = {
            "merchant": item.merchant.strip(),
            "expense_date": item.expense_date,
            "total_amount": item.total_amount,
            "currency": item.currency,
            "comment": item.comment.strip(),
        }
        if item.category_id:
            patch["category_id"] = item.category_id
        if item.cost_center_id:
            patch["cost_center_items"] = [{"id": item.cost_center_id, "pctWeight": 100}]
        tags = {d: o for d, o in item.tags.items() if o}
        if tags:
            patch["tags"] = tags
        return patch

    def save_to_perk(self, item: ExpenseItem, fo: Optional[FormOptions]) -> ExpenseItem:
        if item.stage not in (Stage.READ_BY_PERK, Stage.FIELDS_SAVED, Stage.PARTICIPANTS_SAVED):
            raise PerkToolError("Press Read Receipts first, so Perk can read this receipt.")
        errs = validate(item, fo, self.cfg)
        if errs:
            raise PerkToolError(errs[0])
        item.last_error = ""
        patch = self.build_patch(item)
        people = [p.email.lower() for p in item.participants]
        self.svc.update_expense(item.perk_expense_id, patch)   # idempotent PATCH
        self.store.learn_category(item.merchant, item.category_id)
        item.saved_tags = dict(patch.get("tags") or {})
        item.saved_category_id = patch.get("category_id", item.saved_category_id)
        item.saved_cost_center_id = (patch.get("cost_center_items") or [{}])[0].get("id", item.saved_cost_center_id)
        # Edits made while the request was running were not in this PATCH: keep them unsaved.
        if self.build_patch(item) != patch or [p.email.lower() for p in item.participants] != people:
            self.store.record(item, Stage.FIELDS_SAVED, "update_expense ok; newer local edits pending")
            item.last_error = "You changed this while it was saving. Save to Perk again."
            self.store.save_item(item)
            return item
        item.dirty = False
        self.store.record(item, Stage.FIELDS_SAVED, "update_expense ok")
        self.save_participants(item)
        return item

    def extra_participants(self, item: ExpenseItem) -> list[Participant]:
        me = (self.me.email.lower() if self.me else "")
        return [p for p in item.participants if p.email.lower() != me]

    @staticmethod
    def _key(email: str = "", user_id: str = "") -> str:
        return email.lower() if email else (f"user:{user_id}" if user_id else "")

    def _remote_participants(self, item: ExpenseItem) -> set[str]:
        """Participants Perk holds, keyed by email (as Perk's query returns it), else by user id."""
        exp = self.svc.get_expense(item.perk_expense_id) or {}
        keys = {self._key(str(p.get("email") or ""), str(p.get("userId") or "")) for p in exp.get("participants") or []}
        keys.discard("")
        # Also index known people by user id so either form matches.
        for p in list(item.participants) + ([self.me] if self.me else []):
            if p.user_id and f"user:{p.user_id}" in keys:
                keys.add(p.email.lower())
        return keys

    def _unwanted(self, item: ExpenseItem, remote: set[str]) -> list[str]:
        mine = {self._key(self.me.email, ""), f"user:{self.me.user_id}"} if self.me else set()
        want = {p.email.lower() for p in item.participants} | {f"user:{p.user_id}" for p in item.participants if p.user_id}
        return sorted(remote - want - mine)

    def save_participants(self, item: ExpenseItem) -> None:
        extra = self.extra_participants(item)
        have = self._remote_participants(item)
        missing = [p for p in extra if p.email.lower() not in have]
        # The browser step is needed only for people Perk doesn't have yet (e.g. none if they
        # were added in Perk directly, or on a re-save).
        if missing:
            if not self.participants_writer:
                item.last_error = ("Add these participants in Perk (Open in Perk), then save again: " +
                                   ", ".join(p.email for p in missing) + ".")
                self.store.save_item(item)
                return
            self.participants_writer(item.expense_url, [p.email for p in missing])
            have = self._remote_participants(item)
            missing = [p for p in extra if p.email.lower() not in have]
        unwanted = self._unwanted(item, have)
        if missing or unwanted:
            parts = []
            if missing:
                parts.append("Not added in Perk yet: " + ", ".join(p.email for p in missing) + ".")
            if unwanted:
                parts.append("Still on the expense in Perk: " + ", ".join(unwanted) +
                             ". Remove them in Perk (Open in Perk), then save again.")
            item.last_error = " ".join(parts)
            self.store.save_item(item)
            return
        for p in extra:
            self.store.remember_colleague(p, used=True)
        item.last_error = ""
        self.store.record(item, Stage.PARTICIPANTS_SAVED, f"{len(extra)} verified" if extra else "only submitter")

    def submit(self, item: ExpenseItem) -> None:
        if item.stage != Stage.PARTICIPANTS_SAVED or item.dirty:
            raise PerkToolError("Save all fields and participants to Perk before submitting.")
        item.last_error = ""
        resp = self.svc.submit_expense(item.perk_expense_id)
        # Only count it as submitted once Perk shows it has left draft (it is with the approver).
        status = (resp or {}).get("status") if isinstance(resp, dict) else None
        if not is_submitted_status(status):
            try:
                exp = self.svc.get_expense(item.perk_expense_id) or {}
            except Exception as e:   # noqa: BLE001  (network, session): the submit may have gone through
                log.debug("submit confirm failed", exc_info=True)
                item.last_error = (f"Sent to Perk, but couldn't confirm it was submitted ({e}). "
                                   "Check it in Perk (Open in Perk).")
                self.store.save_item(item)
                raise PerkToolError(item.last_error) from e
            status = exp.get("status")
        if not is_submitted_status(status):
            item.last_error = ("Perk still shows this expense as a draft, so it wasn't submitted. "
                               "Check it in Perk (Open in Perk), then try again.")
            self.store.record(item, item.stage, f"submit not confirmed: status {status!r}")
            raise PerkToolError(item.last_error)
        self.store.record(item, Stage.SUBMITTED, f"submitted: status {status!r}")


# Perk expense statuses: 0 = Draft, 1 = Needs revision (both still with the employee). Anything
# else (in approval, in review, approved, exported...) means Perk has it submitted.
OPEN_STATUSES = {0, 1}


def is_submitted_status(status) -> bool:
    if status is None or status == "":
        return False
    if isinstance(status, str):
        if status.strip().lstrip("-").isdigit():
            return int(status) not in OPEN_STATUSES
        s = status.lower()
        return not any(w in s for w in ("draft", "revision", "open"))
    try:
        return int(status) not in OPEN_STATUSES
    except (TypeError, ValueError):
        return False
