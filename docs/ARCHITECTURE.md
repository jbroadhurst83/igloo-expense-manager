# Igloo Expense Manager: architecture

## Principles

- **Official Perk MCP for everything it supports**, called deterministically by tool name with
  schema-shaped arguments (no LLM). Browser automation only for Participants, which MCP cannot set.
- **Perk does the receipt reading.** Uploading a receipt creates a draft and Perk's OCR fills merchant,
  date, amount, currency, GST, and often category and cost object. The app reviews and corrects that,
  rather than running its own OCR on employee receipts.
- **Nothing is created twice.** Every remote step is recorded locally before and after it runs.
- **Drafts by default.** Submitting is a separate, explicit action.
- **Per-employee isolation.** Tokens in Windows Credential Manager (key) + encrypted file; one SQLite
  database per Perk user id.

## Workflow

```
Import (local)  ->  Read with Perk  ->  Review & bulk edit  ->  Save to Perk  ->  (optional) Submit
 files, hash,        receipt_upload       live dropdowns,         update_expense     submit_expense
 duplicate check     + signed PUT         presets, validation     + participants
                     -> draft + OCR                               (web form)
```

"Read with Perk" creates real drafts, so it is a deliberate button with a confirmation, and each
file is uploaded at most once (SHA-256 ledger).

## Field mapping (Igloo's Perk form)

| Form label | MCP argument | Source of options |
|---|---|---|
| Description (merchant), Date, Total amount, Currency | `merchant`, `expense_date`, `total_amount`, `currency` | OCR, editable |
| Category* | `category_id` | `get_expense_form_options` → `categories` |
| Cost object* | `cost_center_items` [{id, pctWeight:100}] | → `costObjects` |
| Expense Type - Company Card used? | `tags[781667f6…]` | → `tags` |
| Non-project Travel | `tags[be2245cb…]` | → `tags` |
| Project Name | `tags[0fed325f…]` | → `tags` |
| Comments* | `comment` | free text |
| Participants* | (not in MCP) | Perk web picker, verified via `query_expenses.participants` |

Tag dimension ids → labels live in `company.json` (deployment config, editable in Settings), because
MCP returns option lists but not dimension labels. Option lists themselves are always live.

`get_expense_form_options` needs an `expense_id`; the app loads catalogs from the user's most recent
open draft (or the first draft it creates) and caches them per user, refreshing on sign-in.

## Upload ledger states

`imported → upload_requested(expense_id known) → receipt_uploaded → read_by_perk → fields_saved →
participants_saved → submitted`, plus `error` / `ambiguous`.

- `receipt_upload` returns the new `expenseId` *before* the file PUT, so it is stored immediately.
- If the receipt_upload call itself fails without a response, the item becomes `ambiguous`: the app
  does not retry automatically, it checks recent drafts and asks the employee.
- A failed PUT can be retried against the same expense (`receipt_upload` with `expense_id`).

## Modules

| Path | Role |
|---|---|
| `igloo_perk/` | Auth (OAuth/PKCE/DCR), token store, MCP client, web participants step |
| `igloo_app/models.py` | Expense item, form options, presets |
| `igloo_app/company.py` | Tag-field config (labels ↔ dimension ids) |
| `igloo_app/store.py` | Per-user SQLite: items, ledger, preferences, presets, colleagues |
| `igloo_app/service.py` | High-level Perk operations over MCP |
| `igloo_app/workflow.py` | Read-with-Perk / Save-to-Perk engines with ledger |
| `igloo_app/validation.py`, `categorise.py` | Pre-upload checks, category suggestions |
| `igloo_app/ui/` | PySide6 windows |
