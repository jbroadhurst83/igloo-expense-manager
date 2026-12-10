"""Turn live tool schemas into answers for the Phase 1 feasibility questions.

This reads only what Perk publishes in tools/list. It never guesses argument
names: every finding cites the tool and schema path it came from.
"""
from __future__ import annotations

from typing import Any, Iterator

# Tools safe to call during discovery. Anything else is refused by the CLI.
READ_ONLY_TOOLS = frozenset(
    {
        "identity_get_current_user",
        "identity_search_users",
        "expenses_get_expense_form_options",
        "expenses_query_expenses",
        "transactions_list_available_cards",
        "transactions_list_pending",
        "policies_get_travel_policy",
    }
)

# question -> (keywords matched against schema paths/descriptions, tools to look in; None = all expense tools)
QUESTIONS: dict[str, tuple[list[str], list[str] | None]] = {
    "Payment method / Company Card": (["payment", "paid", "card", "funding", "reimburs"], None),
    "Expense type": (["expense_type", "expensetype", "type", "kind"], None),
    "Category": (["categor"], None),
    "Cost object": (["cost_object", "costobject", "cost_center", "costcenter", "cost"], None),
    "Comment / memo": (["memo", "comment", "description", "note", "justification"], None),
    "Participants": (["participant", "attendee", "guest", "people", "colleague"], None),
    "Tax": (["tax", "vat", "gst"], None),
    "Currency": (["currency"], None),
    "Draft vs submit": (["draft", "status", "submit"], None),
    "Receipt file format": (
        ["file", "base64", "mime", "content_type", "contenttype", "filename", "url", "upload"],
        ["expenses_receipt_upload", "expenses_receipt_upload_fallback", "expenses_create_expense"],
    ),
    "Receipt recognition (OCR)": (["ocr", "extract", "scan", "recogni", "parse", "auto"], None),
}


def walk_schema(schema: Any, path: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (dotted.path, node) for every property node in a JSON schema."""
    if not isinstance(schema, dict):
        return
    for name, node in (schema.get("properties") or {}).items():
        p = f"{path}.{name}" if path else name
        if isinstance(node, dict):
            yield p, node
            yield from walk_schema(node, p)
    items = schema.get("items")
    if isinstance(items, dict):
        yield from walk_schema(items, path + "[]")
    for key in ("anyOf", "oneOf", "allOf"):
        for sub in schema.get(key) or []:
            yield from walk_schema(sub, path)
    for name, node in (schema.get("$defs") or schema.get("definitions") or {}).items():
        yield from walk_schema(node, f"{path}#{name}" if path else f"#{name}")


def _describe(node: dict[str, Any]) -> str:
    bits = []
    t = node.get("type")
    if t:
        bits.append(str(t))
    if "enum" in node:
        bits.append("enum=" + ", ".join(map(str, node["enum"]))[:200])
    d = (node.get("description") or "").strip().replace("\n", " ")
    if d:
        bits.append(d[:220])
    return " | ".join(bits)


def analyse(tools: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    by_name = {t["name"]: t for t in tools}
    expense_tools = [n for n in by_name if n.startswith(("expenses_", "transactions_"))]
    findings: dict[str, list[dict[str, str]]] = {}
    for question, (keywords, only) in QUESTIONS.items():
        hits = []
        for name in only or expense_tools:
            tool = by_name.get(name)
            if not tool:
                continue
            desc = (tool.get("description") or "").lower()
            if any(k in desc for k in keywords):
                hits.append({"tool": name, "path": "(description)", "detail": _snippet(tool["description"], keywords)})
            for path, node in walk_schema(tool.get("inputSchema") or {}):
                hay = (path + " " + (node.get("description") or "")).lower()
                if any(k in hay for k in keywords):
                    hits.append({"tool": name, "path": path, "detail": _describe(node)})
        findings[question] = hits
    return findings


def _snippet(text: str, keywords: list[str], width: int = 200) -> str:
    low = text.lower()
    for k in keywords:
        i = low.find(k)
        if i >= 0:
            start = max(0, i - width // 2)
            return ("…" if start else "") + text[start : start + width].replace("\n", " ") + "…"
    return text[:width]


def required_args(tool: dict[str, Any]) -> list[str]:
    return list((tool.get("inputSchema") or {}).get("required") or [])


def render_report(
    server: dict[str, Any],
    user: Any,
    tools: list[dict[str, Any]],
    expected: list[str],
    findings: dict[str, list[dict[str, str]]],
    calls: list[dict[str, Any]],
) -> str:
    names = sorted(t["name"] for t in tools)
    lines = ["# Perk MCP capability report", ""]
    lines += [f"- Server: `{server.get('name')}` {server.get('version', '')}", f"- Protocol: `{server.get('protocol')}`"]
    lines += [f"- Signed-in user: {user}", f"- Tools visible to this user: {len(names)}", ""]

    missing = [n for n in expected if n not in names]
    lines += ["## Previously identified tools", ""]
    for n in expected:
        lines.append(f"- {'✅' if n in names else '❌ missing'} `{n}`")
    if missing:
        lines += ["", "Missing tools may mean the token lacks `spend:expenses:write`, the user's role lacks access, "
                  "or the tool was renamed. Reconnect after scopes change."]
    lines += ["", "## Expense and transaction tools", ""]
    for t in sorted(tools, key=lambda t: t["name"]):
        if not t["name"].startswith(("expenses_", "transactions_", "identity_")):
            continue
        ann = t.get("annotations") or {}
        flags = ", ".join(k for k in ("readOnlyHint", "destructiveHint", "idempotentHint") if ann.get(k))
        req = ", ".join(required_args(t)) or "none"
        lines.append(f"### `{t['name']}`" + (f"  ({flags})" if flags else ""))
        lines.append("")
        lines.append((t.get("description") or "").strip())
        lines.append("")
        lines.append(f"Required arguments: {req}")
        lines.append("")
        for path, node in walk_schema(t.get("inputSchema") or {}):
            lines.append(f"- `{path}`: {_describe(node)}")
        lines.append("")

    lines += ["## Phase 1 questions: schema evidence", ""]
    for q, hits in findings.items():
        lines.append(f"### {q}")
        lines.append("")
        if not hits:
            lines.append("No matching field or description in any expense tool. Treat as **not exposed** until shown otherwise.")
        for h in hits[:15]:
            lines.append(f"- `{h['tool']}` → `{h['path']}`: {h['detail']}")
        lines.append("")

    lines += ["## Read-only calls made", ""]
    for c in calls:
        lines.append(f"- `{c['tool']}` {c.get('args') or '{}'}: **{c['status']}** {c.get('note', '')}")
    lines.append("")
    return "\n".join(lines)
