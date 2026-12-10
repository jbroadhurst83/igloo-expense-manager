"""perk-probe: sign in to Perk and discover what the MCP server exposes.

Every command is read-only except `trial-upload`, which creates one draft
expense after you type CREATE. Nothing here ever submits an expense.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from pathlib import Path
from typing import Any

from . import capabilities as cap
from . import oauth
from .config import DEFAULT_SCOPES, DEFAULT_SERVER_URL, PREVIOUSLY_SEEN_TOOLS, logs_dir
from .mcp_client import McpError, tool_result_payload
from .redact import setup_logging
from .session import PerkSession

log = logging.getLogger("perk-probe")


def _out_dir(args) -> Path:
    path = Path(args.out or f"perk-probe-output/{time.strftime('%Y%m%d-%H%M%S')}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _dump(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _pick_expense_id(expenses: Any) -> str | None:
    """An id from the user's own expenses, preferring open drafts (status 0/1)."""
    if isinstance(expenses, dict):
        expenses = expenses.get("expenses") or expenses.get("items") or []
    if not isinstance(expenses, list):
        return None
    rows = [e for e in expenses if isinstance(e, dict) and e.get("id")]
    drafts = [e for e in rows if e.get("status") in (0, 1)] or rows
    if not drafts:
        return None
    return max(drafts, key=lambda e: str(e.get("expenseDate", "")))["id"]


def _user_label(payload: Any) -> str:
    if isinstance(payload, dict):
        d = payload.get("user") if isinstance(payload.get("user"), dict) else payload
        name = d.get("name") or d.get("full_name") or " ".join(
            x for x in (d.get("first_name") or d.get("firstName"), d.get("last_name") or d.get("lastName")) if x
        )
        email = d.get("email") or d.get("email_address") or d.get("emailAddress")
        if name or email:
            return f"{name or '?'} <{email or '?'}>"
    return str(payload)[:120]


# --------------------------------------------------------------------------- commands


def cmd_discover(args) -> int:
    ps = PerkSession(args.server)
    meta = ps.metadata()
    _print(meta.summary())
    if args.out:
        _dump(_out_dir(args) / "auth-metadata.json", {"resource": meta.resource_metadata, "as": meta.as_metadata})
    return 0


def cmd_probe_redirects(args) -> int:
    """Try dynamic registration with each candidate redirect URI. No sign-in needed."""
    ps = PerkSession(args.server)
    meta = ps.metadata()
    port = oauth.reserve_port()
    candidates = args.redirect_uri or [
        f"http://127.0.0.1:{port}/callback",
        f"http://localhost:{port}/callback",
        "http://127.0.0.1/callback",
        "http://localhost:6274/oauth/callback",  # MCP Inspector's default: tests exact-match allowlisting
    ]
    results = []
    for uri in candidates:
        try:
            reg = oauth.register_client(meta, uri, ps.http, DEFAULT_SCOPES)
            results.append({"redirect_uri": uri, "registration": "accepted", "client_id_issued": bool(reg.client_id)})
        except oauth.AuthError as e:
            results.append({"redirect_uri": uri, "registration": "refused", "error": str(e), "detail": e.detail})
    _print(results)
    print(
        "\nNote: registration acceptance does not prove the authorize step will accept the redirect. "
        "Run `login` to confirm end to end.",
        file=sys.stderr,
    )
    if args.out:
        _dump(_out_dir(args) / "redirect-probe.json", results)
    return 0


def cmd_login(args) -> int:
    ps = PerkSession(args.server)
    scopes = args.scopes.split() if args.scopes else None
    print("Opening your browser to sign in to Perk (use your normal Perk/SSO sign-in)...")
    s = ps.login(redirect_uri=args.redirect_uri, scopes=scopes)
    print(f"Signed in. Redirect used: {s.registration.redirect_uri}")
    print(f"Granted scopes: {s.tokens.scope or '(server did not say)'}")
    return cmd_whoami(args, ps)


def cmd_whoami(args, ps: PerkSession | None = None) -> int:
    ps = ps or PerkSession(args.server)
    client = ps.mcp()
    try:
        res = client.call_tool("identity_get_current_user", {})
        payload = tool_result_payload(res)
        label = _user_label(payload)
        ps.set_user_label(label)
        print(f"Signed in as: {label}")
        print(f"Server: {client.server_info.get('name')} {client.server_info.get('version', '')}, protocol {client.protocol_version}")
        if args.verbose:
            _print(payload)
    finally:
        client.close()
    return 0


def cmd_tools(args) -> int:
    ps = PerkSession(args.server)
    client = ps.mcp()
    try:
        tools = client.list_tools()
    finally:
        client.close()
    out = _out_dir(args)
    _dump(out / "tools.json", tools)
    for t in sorted(tools, key=lambda t: t["name"]):
        print(f"{t['name']:45s} required: {', '.join(cap.required_args(t)) or '-'}")
    print(f"\n{len(tools)} tools. Full schemas written to {out / 'tools.json'}")
    return 0


def cmd_call(args) -> int:
    if args.tool not in cap.READ_ONLY_TOOLS:
        print(
            f"Refusing to call '{args.tool}': this utility only calls read-only tools "
            f"({', '.join(sorted(cap.READ_ONLY_TOOLS))}).",
            file=sys.stderr,
        )
        return 2
    arguments = json.loads(args.args) if args.args else {}
    ps = PerkSession(args.server)
    client = ps.mcp()
    try:
        res = client.call_tool(args.tool, arguments)
    finally:
        client.close()
    payload = tool_result_payload(res)
    if res.get("isError"):
        print("Tool reported an error:", file=sys.stderr)
    _print(payload)
    if args.out:
        _dump(_out_dir(args) / f"{args.tool}.json", res)
    return 1 if res.get("isError") else 0


def cmd_report(args) -> int:
    """Full read-only capability discovery, written to a folder."""
    ps = PerkSession(args.server)
    out = _out_dir(args)
    client = ps.mcp()
    calls: list[dict[str, Any]] = []
    user: Any = "(unknown)"
    try:
        server = dict(client.server_info, protocol=client.protocol_version)
        tools = client.list_tools()
        by_name = {t["name"]: t for t in tools}
        _dump(out / "tools.json", tools)

        def run(name: str, arguments: dict) -> Any:
            entry: dict[str, Any] = {"tool": name, "args": arguments}
            calls.append(entry)
            tool = by_name.get(name)
            if not tool:
                entry.update(status="not available")
                return None
            missing = [r for r in cap.required_args(tool) if r not in arguments]
            if missing:
                entry.update(status="skipped", note=f"needs {missing}; see tools.json and pass them explicitly")
                return None
            try:
                res = client.call_tool(name, arguments)
            except McpError as e:
                entry.update(status="failed", note=str(e))
                return None
            suffix = "" if not arguments else "-" + hashlib.sha1(json.dumps(arguments, sort_keys=True).encode()).hexdigest()[:6]
            _dump(out / f"{name}{suffix}.json", res)
            entry.update(status="error" if res.get("isError") else "ok", note=f"→ {name}{suffix}.json")
            return None if res.get("isError") else tool_result_payload(res)

        me = run("identity_get_current_user", {})
        if me is not None:
            user = _user_label(me)
            ps.set_user_label(user)
        run("transactions_list_available_cards", {})
        run("transactions_list_pending", {})
        expenses = run("expenses_query_expenses", {"limit": 100})
        sample_id = _pick_expense_id(expenses)
        if sample_id:
            # Form options are per expense; use one of the user's own open expenses (read-only).
            run("expenses_get_expense_form_options", {"expense_id": sample_id, "include_cards": True})
            run("expenses_get_expense_form_options", {
                "expense_id": sample_id,
                "fields": ["participants", "customFields", "paymentMethods", "tags", "vatRates", "currencies"],
            })
        else:
            calls.append({"tool": "expenses_get_expense_form_options", "status": "skipped",
                          "note": "no existing expense to load options for"})
        if isinstance(me, dict) and me.get("last_name"):
            run("identity_search_users", {"filter_text": me["last_name"], "limit": 5})
        if args.search_users:
            run("identity_search_users", json.loads(args.search_users))
        for extra in args.form_options_args or []:
            run("expenses_get_expense_form_options", json.loads(extra))
    finally:
        client.close()

    findings = cap.analyse(tools)
    _dump(out / "findings.json", findings)
    (out / "REPORT.md").write_text(
        cap.render_report(server, user, tools, PREVIOUSLY_SEEN_TOOLS, findings, calls), encoding="utf-8"
    )
    print(f"Report written to {out.resolve() / 'REPORT.md'}")
    print("This folder contains your company's Perk data (categories, cost objects, your expenses). Share it only internally.")
    return 0


def cmd_trial_upload(args) -> int:
    """Create ONE draft expense from a receipt, optionally set fields, never submit."""
    from . import trial

    path = Path(args.file)
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 2
    trial.content_type_for(path)
    print("This creates ONE real DRAFT expense in your Perk account from:", path.name)
    print("It will not be submitted. Perk MCP has no delete tool, so delete it afterwards in the Perk web app.")
    if input('Type CREATE to continue: ').strip() != "CREATE":
        print("Cancelled; nothing was created.")
        return 0
    out = _out_dir(args)
    log: list = []
    ps = PerkSession(args.server)
    client = ps.mcp()
    try:
        payload = trial.upload_receipt(client, path, log)
        expense_id = trial._find(payload, "expenseId", "expense_id")
        print("Receipt uploaded. Waiting for Perk to read it...")
        expense = trial.wait_for_ocr(client, expense_id, log) if expense_id else None
        print("\nAs read by Perk:\n" + trial.summarise(expense))
        patch: dict[str, Any] = {}
        if args.category:
            patch["category_id"] = args.category
        if args.cost_center:
            patch["cost_center_items"] = [{"id": args.cost_center, "pctWeight": 100}]
        if args.comment:
            patch["comment"] = args.comment
        if args.tag:
            patch["tags"] = dict(t.split("=", 1) for t in args.tag)
        if patch and expense_id:
            res = client.call_tool("expenses_update_expense", dict(patch, expense_id=expense_id))
            log.append({"step": "update", "args": patch, "result": res})
            print("\nUpdate " + ("FAILED: " + json.dumps(res.get("content"))[:400] if res.get("isError") else "applied."))
            expense = trial.wait_for_ocr(client, expense_id, log, timeout=20)
            print("\nAfter update:\n" + trial.summarise(expense))
        elif patch:
            print("No expense id in the upload response, so fields were not set. See trial-log.json.")
    except Exception as e:
        print(f"\nTrial stopped: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    finally:
        client.close()
        from .redact import redact
        (out / "trial-log.json").write_text(redact(json.dumps(log, indent=2, ensure_ascii=False, default=str)), encoding="utf-8")
        print(f"\nFull log: {out / 'trial-log.json'} (send this to Claude)")
    return 0


def cmd_participants_probe(args) -> int:
    """Read-only: inspect the Perk web form's Participants picker."""
    try:
        from . import web_probe
    except ImportError:
        print("Playwright is not installed. Run participants-probe.bat, which installs it.", file=sys.stderr)
        return 2
    url = args.expense_url or f"https://app.perk.com/expenses/{args.expense_id}"
    out = _out_dir(args)
    print("Opening the expense in a separate Edge window. Nothing will be selected or saved.")
    res = web_probe.run(url, args.search, out)
    print(f"\nDone. Send Claude the folder: {out.resolve()}")
    return 0 if res.get("steps") and res["steps"][-1]["step"].startswith("closed") else 1


def cmd_participants_trial(args) -> int:
    """LIVE: add participants to one DRAFT via the Perk web form, then verify via MCP."""
    from dataclasses import asdict

    from . import web_participants

    url = f"https://app.perk.com/expenses/{args.expense_id}"
    print(f"This adds {', '.join(args.add)} as participant(s) to draft {args.expense_id} and clicks Save draft.")
    print("It never submits. You can remove them again in Perk.")
    if input("Type ADD to continue: ").strip() != "ADD":
        print("Cancelled; nothing changed.")
        return 0
    out = _out_dir(args)
    res = web_participants.add_participants(url, args.add)
    print(json.dumps(asdict(res), indent=2))
    # Independent check through the official connection.
    ps = PerkSession(args.server)
    client = ps.mcp()
    try:
        q = client.call_tool("expenses_query_expenses", {
            "filters": [{"field": "id", "comp": "==", "value": args.expense_id}], "limit": 1})
        rows = tool_result_payload(q)
        exp = rows[0] if isinstance(rows, list) and rows else {}
    finally:
        client.close()
    parts = exp.get("participants") or []
    print("\nParticipants according to Perk's official connection:")
    for p_ in parts:
        print(f"  - {p_.get('firstName', '')} {p_.get('lastName', '')} <{p_.get('email', p_.get('id'))}> status={exp.get('status')}")
    _dump(out / "participants-trial.json", {"web": asdict(res), "mcp_expense": {k: exp.get(k) for k in ("id", "status", "participants")}})
    print(f"\nLog: {out / 'participants-trial.json'} (send this to Claude)")
    return 0 if res.saved else 1


def cmd_logout(args) -> int:
    existed = PerkSession(args.server).logout()
    print("Signed out and removed stored tokens." if existed else "No stored session.")
    return 0


# --------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="perk-probe", description=__doc__)
    p.add_argument("--server", default=DEFAULT_SERVER_URL, help="Perk MCP URL (default: production)")
    p.add_argument("--out", help="output folder for exported JSON/report")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("discover", help="read OAuth metadata (no sign-in)").set_defaults(fn=cmd_discover)

    s = sub.add_parser("probe-redirects", help="test which localhost redirect URIs Perk accepts at registration")
    s.add_argument("--redirect-uri", action="append", help="candidate to try (repeatable)")
    s.set_defaults(fn=cmd_probe_redirects)

    s = sub.add_parser("login", help="sign in through the browser")
    s.add_argument("--redirect-uri", help="e.g. http://127.0.0.1:53682/callback (default: random loopback port)")
    s.add_argument("--scopes", help=f"space-separated (default: {' '.join(DEFAULT_SCOPES)})")
    s.set_defaults(fn=cmd_login)

    sub.add_parser("whoami", help="show the signed-in Perk user").set_defaults(fn=cmd_whoami)
    sub.add_parser("tools", help="list tools and export schemas").set_defaults(fn=cmd_tools)

    s = sub.add_parser("call", help="call one READ-ONLY tool")
    s.add_argument("tool")
    s.add_argument("--args", help="JSON object of arguments")
    s.set_defaults(fn=cmd_call)

    s = sub.add_parser("report", help="full read-only capability discovery")
    s.add_argument("--search-users", help='JSON args for identity_search_users, e.g. \'{"query": "smith"}\'')
    s.add_argument("--form-options-args", action="append", help="extra JSON args to try for form options (repeatable)")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("trial-upload", help="LIVE: create one draft expense from a receipt (asks to confirm)")
    s.add_argument("file")
    s.add_argument("--category", help="category id from form options, e.g. ProjectLunch")
    s.add_argument("--cost-center", help="cost object id from form options")
    s.add_argument("--comment")
    s.add_argument("--tag", action="append", help="dimensionId=optionId (repeatable)")
    s.set_defaults(fn=cmd_trial_upload)

    s = sub.add_parser("participants-probe", help="read-only look at the Perk web Participants picker")
    s.add_argument("--expense-id", default="Xajv4xQhAb")
    s.add_argument("--expense-url")
    s.add_argument("--search", default="", help="text to type into the picker, e.g. a colleague's surname")
    s.set_defaults(fn=cmd_participants_probe)

    s = sub.add_parser("participants-trial", help="LIVE: add participants to one draft via the Perk web form")
    s.add_argument("--expense-id", default="Xajv4xQhAb")
    s.add_argument("--add", action="append", required=True, help="participant email (repeatable)")
    s.set_defaults(fn=cmd_participants_trial)

    sub.add_parser("logout", help="remove stored tokens").set_defaults(fn=cmd_logout)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_file = setup_logging(logs_dir(), args.verbose)
    try:
        return args.fn(args)
    except oauth.AuthError as e:
        print(f"\nSign-in problem at step '{e.step}': {e}", file=sys.stderr)
        if e.detail is not None:
            print("Server said: " + json.dumps(e.detail, default=str)[:800], file=sys.stderr)
        log.debug("AuthError", exc_info=True)
        print(f"Full diagnostic log (tokens redacted): {log_file}", file=sys.stderr)
        return 1
    except McpError as e:
        print(f"\nPerk MCP error: {e}", file=sys.stderr)
        log.debug("McpError", exc_info=True)
        print(f"Full diagnostic log (tokens redacted): {log_file}", file=sys.stderr)
        return 1
    except Exception as e:  # show the real type and traceback location, unlike the old prototype
        print(f"\nUnexpected {type(e).__name__}: {e}", file=sys.stderr)
        log.debug("Unexpected error", exc_info=True)
        print(f"Full traceback in: {log_file}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
