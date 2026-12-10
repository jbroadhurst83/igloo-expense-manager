"""One controlled live write test: upload ONE receipt as a new draft expense.

Only run with the employee's explicit approval. Never submits. There is no
delete tool in Perk MCP, so the test draft must be deleted in the Perk web app.
"""
from __future__ import annotations

import json
import mimetypes
import time
from pathlib import Path
from typing import Any

import httpx

from .mcp_client import McpClient, tool_result_payload

ALLOWED_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".heic": "image/heic",
    ".heif": "image/heif", ".webp": "image/webp", ".pdf": "application/pdf",
}
MAX_BYTES = 10 * 1024 * 1024


def content_type_for(path: Path) -> str:
    ct = ALLOWED_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0]
    if ct not in ALLOWED_TYPES.values():
        raise ValueError(f"Perk accepts JPEG, PNG, HEIC, HEIF, WEBP or PDF; got {path.suffix}")
    return ct


def _find(d: Any, *keys: str) -> Any:
    if isinstance(d, dict):
        for k in keys:
            if d.get(k) is not None:
                return d[k]
        for v in d.values():
            r = _find(v, *keys)
            if r is not None:
                return r
    return None


def upload_receipt(client: McpClient, path: Path, log: list) -> dict[str, Any]:
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise ValueError("Receipt is larger than Perk's 10 MB limit.")
    ct = content_type_for(path)
    res = client.call_tool("expenses_receipt_upload", {"file_name": path.name, "content_type": ct, "file_size": len(data)})
    log.append({"step": "receipt_upload", "result": res})
    if res.get("isError"):
        raise RuntimeError(f"receipt_upload failed: {res.get('content')}")
    payload = tool_result_payload(res)
    url = _find(payload, "signedUrl", "signed_url", "uploadUrl")
    headers = _find(payload, "requiredHeaders", "required_headers") or {"Content-Type": ct}
    if not url:
        raise RuntimeError("receipt_upload returned no signed URL; see trial-log.json")
    with httpx.Client(timeout=120, trust_env=True) as h:
        r = h.put(url, content=data, headers=headers)
    log.append({"step": "signed_put", "status": r.status_code, "body": r.text[:500]})
    if r.status_code not in (200, 201, 204):
        raise RuntimeError(f"Upload to storage failed: HTTP {r.status_code}. If blocked, allow storage.googleapis.com.")
    return payload


def wait_for_ocr(client: McpClient, expense_id: str, log: list, timeout: float = 180) -> dict[str, Any] | None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        res = client.call_tool("expenses_query_expenses", {"filters": [{"field": "id", "comp": "==", "value": expense_id}], "limit": 1})
        rows = tool_result_payload(res)
        rows = rows if isinstance(rows, list) else (rows or {}).get("expenses", [])
        if rows:
            last = rows[0]
            if not last.get("isProcessing"):
                break
        time.sleep(5)
    log.append({"step": "after_ocr", "expense": last})
    return last


def summarise(e: dict[str, Any] | None) -> str:
    if not e:
        return "(expense not visible yet)"
    keys = ["id", "status", "isProcessing", "merchant", "expenseDate", "totalAmount", "currency", "taxItems",
            "categoryName", "costCenterNames", "tagNames", "paymentMethod", "participants", "expenseUrl"]
    return json.dumps({k: e.get(k) for k in keys}, indent=2, ensure_ascii=False)
