# Igloo Expense Manager: Perk integration probe (Phase 1)

A small command-line utility that signs an employee in to Perk with their own
account and reports exactly what Perk's official MCP server lets this app do.
It is the foundation the desktop app will be built on. Everything is **read-only** except
`trial-upload`, which creates one draft expense only after you type CREATE.
Nothing ever submits an expense.

## What it does

- Discovers Perk's OAuth settings from the MCP server (RFC 9728 / RFC 8414).
- Registers itself with Perk via Dynamic Client Registration (no API keys).
- Opens the browser for normal Perk sign-in (SSO and MFA happen on Perk's page).
- Receives the redirect on a local `127.0.0.1` port, using PKCE (S256) and a state check.
- Stores tokens encrypted: the key lives in Windows Credential Manager, the
  encrypted session in `%LOCALAPPDATA%\IglooExpenseManager\sessions`.
- Refreshes the 1-hour access token automatically.
- Lists every tool with its full input schema and calls only read-only tools.
- Writes a `REPORT.md` that answers the Phase 1 questions from the live schemas.

Logs go to `%LOCALAPPDATA%\IglooExpenseManager\logs\perk-probe.log`, with
tokens, codes and secrets redacted.

## Quick start (Windows)

Needs Python 3.10 or newer (`py --version`).

**Easiest:** unzip, then double-click `run-probe.bat`. It sets itself up, opens
your browser to sign in, writes the report, and opens the output folder. The
window stays open at the end so you can read or copy any error.

Or run individual steps from a Command Prompt in this folder:

```bat
run-probe.bat discover          :: OAuth metadata, no sign-in
run-probe.bat probe-redirects   :: which localhost callbacks Perk accepts, no sign-in
run-probe.bat login             :: browser sign-in, then shows your name and email
run-probe.bat report            :: full read-only discovery into perk-probe-output\<time>\
```

The first run creates a `.venv` and installs `httpx`, `keyring` and `cryptography`.

Other commands:

```bat
run-probe.bat whoami
run-probe.bat tools
run-probe.bat call expenses_get_expense_form_options --args "{\"include_cards\": true}"
run-probe.bat report --search-users "{\"query\": \"smith\"}"
run-probe.bat login --redirect-uri http://localhost:53682/callback
run-probe.bat logout
run-probe.bat -v report         :: verbose console output
```

`call` accepts only the read-only tools listed in `igloo_perk/capabilities.py`.
Argument names must come from `tools.json`; nothing is guessed.

## Live trial (only with approval)

Drag one receipt onto `trial-upload.bat`. It uploads it as a new **draft**
expense, waits for Perk to read it, sets the Payment method tag to Company
Credit Card and a test comment, and writes `trial-log.json`. It never submits.
Perk MCP has no delete tool, so delete the test draft in the Perk web app.

## Participants probe (read-only)

`participants-probe.bat` opens the test draft in a separate Edge window with its
own profile (sign in once, normally). It inspects the Participants picker, types
your search text, records the suggestions, and closes without selecting or
saving. Needs `playwright` (installed by the .bat; uses your installed Edge).

## The output folder contains company data

`perk-probe-output` holds your categories, cost objects, cards and recent
expenses as Perk returns them. Keep it internal.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Tests run against an in-memory fake of the OAuth and MCP endpoints
(`tests/fake_perk.py`), including a real loopback sign-in round trip. They do
not prove anything about the real Perk server; only `report` against a live
account does.

## Layout

| Module | Purpose |
|---|---|
| `igloo_perk/oauth.py` | Discovery, DCR, PKCE, loopback callback, token exchange and refresh |
| `igloo_perk/token_store.py` | Encrypted session storage keyed via the OS keyring |
| `igloo_perk/mcp_client.py` | Minimal Streamable HTTP MCP client (JSON and SSE responses) |
| `igloo_perk/session.py` | Glue: sign-in, auto refresh, MCP connection |
| `igloo_perk/capabilities.py` | Read-only allowlist, schema analysis, report |
| `igloo_perk/redact.py` | Logging with secret redaction |
| `igloo_perk/cli.py` | Commands |

See `PROGRESS.md` for findings, decisions and open questions.

## Phase 2 preview app (`igloo_app/`)

Double-click `run-app.bat` (needs Python 3.10+ for now; the final release is a single .exe).

1. **Sign in with Perk** in your browser (SSO and MFA as usual). The app never sees your password.
2. **Import a Receipt** or **Add Folder** (or drag and drop). Duplicates are skipped by file fingerprint.
3. **Read Receipts** creates one *draft* per receipt; Perk reads merchant, date, amount and GST.
4. Review each draft in the three-panel window, or tick several and use **Bulk edit**. Use **Projects** to set a trip's Perk project and comment for every receipt in its dates.
   Category, cost object and the Igloo tag dropdowns are loaded live from Perk.
5. **Save to Perk** writes your fields, then adds participants through Perk's own web form
   (Edge, your normal Perk sign-in) and checks them via Perk's API. Nothing is submitted
   unless you press **Submit for approval** and confirm.

**Projects** (Projects… button): add a trip such as "IGV-1127 Monash" with its travel dates. After Perk reads
receipts, any dated inside those dates get that Perk project and the project name in the comment, and the file
moves into a subfolder named after the project. Submitted receipts move into a `Submitted` subfolder.

Design and field mapping: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Phone app (receipt photos)

`mobile/` holds **Igloo Receipts**, an Android/iOS app that uploads receipt photos to the
employee's Dropbox; the desktop app imports them from the synced folder
(found automatically through Dropbox's settings; a pop-up says if it can't be found). Setup: [mobile/README.md](mobile/README.md).
