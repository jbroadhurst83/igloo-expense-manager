"""High-level Perk operations over the official MCP tools (deterministic, no LLM)."""
from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import httpx

from igloo_perk.mcp_client import McpClient, McpError, tool_result_payload

from .models import FormOptions, Option

log = logging.getLogger(__name__)

RECEIPT_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".heic": "image/heic",
    ".heif": "image/heif", ".webp": "image/webp", ".pdf": "application/pdf",
}
MAX_RECEIPT_BYTES = 10 * 1024 * 1024


class PerkToolError(Exception):
    """Perk answered, but the tool reported an error (validation, permission...)."""


def _error_text(res: dict[str, Any]) -> str:
    texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    texts = [t for t in texts if "UNTRUSTED-DATA" not in t]
    return " ".join(texts)[:500] or "Perk reported an error."


def parse_form_options(payload: Any, expense_id: str = "") -> FormOptions:
    fo = (payload or {}).get("formOptions", payload or {})
    opts = lambda rows: [Option(id=str(r["id"]), name=str(r.get("name", r["id"]))) for r in rows or [] if "id" in r]
    return FormOptions(
        categories=opts(fo.get("categories")),
        cost_objects=opts(fo.get("costObjects")),
        tags={dim: opts(rows) for dim, rows in (fo.get("tags") or {}).items()},
        currencies=[str(c) for c in fo.get("currencies") or []],
        loaded_from_expense=expense_id,
    )


class PerkService:
    """Thread-safe wrapper: one MCP session, calls serialised with a lock."""

    def __init__(self, client_factory, http: Optional[httpx.Client] = None):
        self._factory = client_factory
        self._client: Optional[McpClient] = None
        self._lock = threading.RLock()
        self._http = http or httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0), trust_env=True)

    # -- plumbing -------------------------------------------------------------
    def _c(self) -> McpClient:
        if self._client is None:
            self._client = self._factory()
        return self._client

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        with self._lock:
            try:
                res = self._c().call_tool(tool, args)
            except McpError as e:
                if "session expired" in str(e).lower():
                    self._client = None
                    res = self._c().call_tool(tool, args)
                else:
                    raise
        if res.get("isError"):
            raise PerkToolError(_error_text(res))
        return tool_result_payload(res)

    def close(self) -> None:
        with self._lock:
            if self._client:
                self._client.close()
                self._client = None

    # -- reads ----------------------------------------------------------------
    def current_user(self) -> dict[str, Any]:
        return self.call("identity_get_current_user", {})

    def query(self, filters: list[dict] | None = None, limit: int = 100, order_by: list[dict] | None = None) -> list[dict]:
        args: dict[str, Any] = {"limit": limit}
        if filters:
            args["filters"] = filters
        if order_by:
            args["order_by"] = order_by
        rows = self.call("expenses_query_expenses", args)
        return rows if isinstance(rows, list) else (rows or {}).get("expenses", [])

    def get_expense(self, expense_id: str) -> Optional[dict]:
        rows = self.query([{"field": "id", "comp": "==", "value": expense_id}], limit=1)
        return rows[0] if rows else None

    def recent_open_draft_id(self) -> Optional[str]:
        rows = self.query([{"field": "status", "comp": "in", "value": [0, 1]}], limit=1,
                          order_by=[{"field": "expenseDate", "dir": "desc"}])
        if not rows:
            rows = self.query(limit=1, order_by=[{"field": "expenseDate", "dir": "desc"}])
        return rows[0]["id"] if rows else None

    def form_options(self, expense_id: str) -> FormOptions:
        payload = self.call("expenses_get_expense_form_options", {
            "expense_id": expense_id,
            "fields": ["categories", "costObjects", "tags", "currencies"],
        })
        return parse_form_options(payload, expense_id)

    # -- writes ---------------------------------------------------------------
    def request_receipt_upload(self, file_name: str, content_type: str, size: int, expense_id: str = "") -> dict:
        args: dict[str, Any] = {"file_name": file_name, "content_type": content_type, "file_size": size}
        if expense_id:
            args["expense_id"] = expense_id
        return self.call("expenses_receipt_upload", args)

    def put_signed(self, url: str, headers: dict[str, str], data: bytes) -> None:
        r = self._http.put(url, content=data, headers=headers)
        if r.status_code not in (200, 201, 204):
            raise PerkToolError(f"Receipt upload to storage failed (HTTP {r.status_code}).")

    def update_expense(self, expense_id: str, patch: dict[str, Any]) -> dict:
        return self.call("expenses_update_expense", dict(patch, expense_id=expense_id))

    def submit_expense(self, expense_id: str) -> dict:
        return self.call("expenses_submit_expense", {"expense_id": expense_id})
