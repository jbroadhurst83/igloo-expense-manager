"""Minimal, deterministic MCP client over Streamable HTTP.

Implements exactly what the app needs (initialize, tools/list, tools/call) on
httpx, with automatic token refresh. No LLM is involved: tools are called by
name with arguments built from their published JSON schemas.
"""
from __future__ import annotations

import itertools
import json
import logging
from typing import Any, Callable, Iterator, Optional

import httpx

from .config import CLIENT_NAME, CLIENT_VERSION, MCP_PROTOCOL_VERSION

log = logging.getLogger(__name__)


class McpError(Exception):
    def __init__(self, message: str, code: Optional[int] = None, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


class Unauthorized(McpError):
    pass


def iter_sse(lines: Iterator[str]) -> Iterator[dict[str, Any]]:
    """Yield JSON payloads from an SSE stream (data: lines, blank-line separated)."""
    buf: list[str] = []
    for line in itertools.chain(lines, [""]):
        line = line.rstrip("\r")
        if line == "":
            if buf:
                payload = "\n".join(buf)
                buf = []
                try:
                    yield json.loads(payload)
                except ValueError:
                    log.debug("Ignoring non-JSON SSE event")
            continue
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            buf.append(line[5:].lstrip(" "))


class McpClient:
    def __init__(
        self,
        server_url: str,
        get_token: Callable[[], str],
        on_unauthorized: Callable[[], str],
        http: Optional[httpx.Client] = None,
    ):
        self.url = server_url
        self._get_token = get_token
        self._on_unauthorized = on_unauthorized
        self._owns_http = http is None
        self.http = http or httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0), trust_env=True)
        self._ids = itertools.count(1)
        self.session_id: Optional[str] = None
        self.protocol_version: Optional[str] = None
        self.server_info: dict[str, Any] = {}
        self.capabilities: dict[str, Any] = {}

    # ----------------------------------------------------------------- transport

    def _headers(self, token: str) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            h["MCP-Protocol-Version"] = self.protocol_version
        return h

    def _post(self, message: dict[str, Any], expect_id: Optional[int]) -> Optional[dict[str, Any]]:
        token = self._get_token()
        for attempt in (1, 2):
            with self.http.stream("POST", self.url, json=message, headers=self._headers(token)) as r:
                if r.status_code == 401 and attempt == 1:
                    log.info("MCP returned 401; refreshing token once")
                    token = self._on_unauthorized()
                    continue
                if r.status_code == 401:
                    raise Unauthorized("Perk rejected the access token. Sign in again.")
                if r.status_code == 403:
                    r.read()
                    raise McpError(f"Perk refused the request (HTTP 403): {r.text[:300]}")
                if r.status_code == 404 and self.session_id:
                    raise McpError("The MCP session expired on the server (HTTP 404). Reconnect.")
                sid = r.headers.get("Mcp-Session-Id")
                if sid:
                    self.session_id = sid
                if expect_id is None:
                    if r.status_code not in (200, 202, 204):
                        r.read()
                        raise McpError(f"Notification rejected: HTTP {r.status_code} {r.text[:200]}")
                    return None
                if r.status_code != 200:
                    r.read()
                    raise McpError(f"HTTP {r.status_code}: {r.text[:300]}")
                ctype = r.headers.get("Content-Type", "")
                if "text/event-stream" in ctype:
                    for msg in iter_sse(r.iter_lines()):
                        if msg.get("id") == expect_id and ("result" in msg or "error" in msg):
                            return msg
                        log.debug("Ignoring SSE message: %s", msg.get("method") or msg.get("id"))
                    raise McpError("Stream ended without a response.")
                r.read()
                data = r.json()
                if isinstance(data, list):  # batched
                    data = next((m for m in data if m.get("id") == expect_id), None)
                return data
        raise McpError("unreachable")

    def request(self, method: str, params: Optional[dict[str, Any]] = None) -> Any:
        rid = next(self._ids)
        msg = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        resp = self._post(msg, rid)
        if resp is None:
            raise McpError(f"No response to {method}")
        if "error" in resp:
            e = resp["error"]
            raise McpError(f"{method} failed: {e.get('message')}", e.get("code"), e.get("data"))
        return resp.get("result")

    def notify(self, method: str, params: Optional[dict[str, Any]] = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._post(msg, None)

    # ----------------------------------------------------------------- MCP

    def initialize(self) -> dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
            },
        )
        self.protocol_version = result.get("protocolVersion", MCP_PROTOCOL_VERSION)
        self.server_info = result.get("serverInfo", {})
        self.capabilities = result.get("capabilities", {})
        self.notify("notifications/initialized")
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        while True:
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools", []))
            cursor = result.get("nextCursor")
            if not cursor:
                return tools

    def call_tool(self, name: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})

    def close(self) -> None:
        if self.session_id:
            try:
                self.http.delete(self.url, headers=self._headers(self._get_token()))
            except Exception:
                pass
            self.session_id = None
        if self._owns_http:
            self.http.close()


def tool_result_payload(result: dict[str, Any]) -> Any:
    """Best-effort decode of a tools/call result into data.

    Perk wraps results in untrusted-data marker text parts, so take
    structuredContent when present, else the first text part that is JSON.
    """
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
    for t in texts:
        if t.lstrip().startswith(("{", "[")):
            try:
                return json.loads(t)
            except ValueError:
                pass
    return texts[0] if len(texts) == 1 else result.get("content")
