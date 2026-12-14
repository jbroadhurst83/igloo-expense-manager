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
SEARCH_ARGS = {"search", "query", "q", "search_text", "filter_text", "tag_search", "text"}
LIMIT_ARGS = {"limit", "max_results", "page_size", "tag_limit", "tags_limit", "options_limit"}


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

    def tool_schema(self, tool: str) -> dict:
        """The tool's input schema from Perk (read once per session); {} if unavailable."""
        if not hasattr(self, "_schemas"):
            try:
                with self._lock:
                    tools = self._c().list_tools()
                self._schemas = {t.get("name"): t.get("inputSchema") or {} for t in tools}
                props = sorted((self._schemas.get("expenses_get_expense_form_options") or {}).get("properties", {}))
                log.info("Perk form options tool takes: %s", ", ".join(props) or "(no schema)")
            except Exception:   # noqa: BLE001  schema is a nicety; never block on it
                log.debug("tools/list failed", exc_info=True)
                self._schemas = {}
        return self._schemas.get(tool) or {}

    def form_options(self, expense_id: str) -> FormOptions:
        args: dict[str, Any] = {"expense_id": expense_id, "fields": ["categories", "costObjects", "tags", "currencies"]}
        # If Perk caps how many options it returns, ask for as many as it allows (e.g. every Project Name).
        props = self.tool_schema("expenses_get_expense_form_options").get("properties", {}) or {}
        for name, spec in props.items():
            if name.lower() in LIMIT_ARGS and isinstance(spec, dict) and spec.get("type") in ("integer", "number"):
                args[name] = int(spec.get("maximum") or 1000)
        payload = self.call("expenses_get_expense_form_options", args)
        fo = parse_form_options(payload, expense_id)
        log.info("Form options for %s: %d categories, %s", expense_id, len(fo.categories),
                 ", ".join(f"{len(v)} options in tag {k[:8]}" for k, v in fo.tags.items()))
        return fo

    def search_form_options(self, expense_id: str, query: str) -> Optional[FormOptions]:
        """Perk's form options filtered by text, if its tool declares a search argument; else None."""
        props = self.tool_schema("expenses_get_expense_form_options").get("properties", {}) or {}
        arg = next((n for n in props if n.lower() in SEARCH_ARGS), None)
        if not arg:
            return None
        payload = self.call("expenses_get_expense_form_options",
                            {"expense_id": expense_id, "fields": ["tags"], arg: query})
        return parse_form_options(payload, expense_id)

    def recent_expense_ids(self, limit: int = 10) -> list[str]:
        rows = self.query(limit=limit, order_by=[{"field": "expenseDate", "dir": "desc"}])
        return [str(r["id"]) for r in rows if r.get("id")]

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
