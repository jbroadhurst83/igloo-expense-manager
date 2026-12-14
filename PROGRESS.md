# Development progress

## Status (2026-12-10)

Phase 1, integration feasibility. Research done; sign-in and discovery utility
built, and live sign-in plus read-only discovery confirmed on Jesse's account.
**Phase 1 complete: Option B confirmed live for everything except participants.**

## Live checks against mcp.perk.com (2026-12-10, no account used)

- Unauthenticated initialize returns 401 with RFC 9728 metadata. Authorization server `https://mcp.perk.com/api/mcp`
  (authorize, token, register, revoke under it). PKCE `S256` only. Public clients (`none`) allowed.
  Also supports client ID metadata documents.
- DCR accepted `http://127.0.0.1:<port>/callback`, `http://localhost:<port>/callback`, portless and other paths.
- The authorize step accepted the loopback redirects too (302 to `https://app.perk.com/oauth2/mcp-authorize/`).
- A non-loopback redirect (`https://evil.example.com/callback`) is refused at registration: `invalid_redirect_uri`.
- So **a custom desktop client with a localhost callback is supported**, and callback allowlisting was not the cause
  of the prototype's `TypeError`.

## Recommended approach: Option B, official Perk MCP server

| Option | Verdict | Why |
|---|---|---|
| A. REST API | Rejected for employee use | Travel API OAuth is for Perk partners: no PKCE, needs a server-held client secret, production access via a partner manager ([docs](https://developers.perk.com/reference/oauth)). Spend API (ex-Yokoy) uses organisation-wide admin client credentials, "valid for the entire organization, regardless of the user" ([docs](https://help.yokoy.ai/en/articles/110470-get-access-credentials-for-yokoy-api)), so expenses would not be created as the signed-in employee without a backend. Its public expense endpoints are read-only. |
| B. MCP server | **Recommended** | Per-user OAuth 2.0 auth code + PKCE + DCR, so no API keys and no backend ([docs](https://developers.perk.com/docs/authenticate-with-the-perk-mcp-server)). Exposes create, update, submit, receipt upload (signed URL, plus base64 fallback) and form options under `spend:expenses:write` ([tools](https://developers.perk.com/docs/perk-mcp-tools-reference)). Tools are called deterministically; no LLM. |
| C. Playwright | Fallback only | Fragile against UI changes; must respect SSO/MFA; only where policy allows. |
| D. Hybrid | Only if B lacks a mandatory field | Most likely candidate: participants (see open questions). |

## Documented facts (from Perk docs)

- Endpoint `https://mcp.perk.com/api/mcp/mcp`, Streamable HTTP.
- Access token 1 hour, refreshed automatically; tokens and registration kept by Perk up to 60 days, renewed on each refresh.
- In-progress sign-in expires after 15 minutes.
- Scopes: `user:read`, `trip:read` (required), `expenses:read`, `spend:expenses:write`, others for travel. Perk grants only scopes matching the user's role.
- Redirect destinations must be on Perk's allowlist. Which ones is undocumented.
- A test environment exists; its URL must be requested from the Perk API team.
- Card and transaction tools need a Spend subscription.
- Data processed in AWS eu-west-1; Perk does not cache tool results or train on them.

## Decisions

- **No MCP SDK for transport or auth.** The SDK is at 2.x with breaking changes from 1.x; a version mismatch in its auth helper is the most likely cause of the prototype's `TypeError`. The few MCP calls needed are implemented on httpx (`mcp_client.py`), so behaviour is pinned and testable.
- **Token storage:** Fernet-encrypted file, key in Windows Credential Manager (via `keyring`). Credential Manager caps a secret at 2,560 bytes, which OAuth tokens can exceed.
- **Loopback redirect** on `http://127.0.0.1:<port>/callback` (RFC 8252). Override with `--redirect-uri` if Perk only allows specific ones.
- **Read-only allowlist** in the probe; write tools cannot be called from it.

## Live results from Jesse's account (2026-12-10, read-only)

Sign-in works end to end on Windows. Role `traveler`; 19 tools visible, including all expense write tools.
Form options were loaded for an existing draft (`n1GbfprTQn`).

| Igloo field | Perk representation (confirmed) | Settable via MCP |
|---|---|---|
| Receipt | `expenses_receipt_upload` (no `expense_id`) creates a draft; Perk OCR fills merchant, date, amount, currency, tax. Signed-URL PUT to Google storage; base64 fallback ≤ 5 MB. JPEG/PNG/HEIC/HEIF/WEBP/PDF ≤ 10 MB. | Yes |
| Merchant, date, amount, currency | `merchant`, `expense_date`, `total_amount`, `currency`. Currencies offered: AUD, INR, SGD, MYR, USD, EUR, CHF. | Yes |
| Tax | `taxItems` from OCR; `vatRates` catalog (AUSR 10% etc.) | No (OCR only) |
| Category | `category_id`, e.g. `ProjectLunch` = "Project - Lunch". **Catalog returned only 6 categories for one draft** while history uses 22: may be filtered per expense. | Yes |
| Cost object | `cost_center_items` [{id, pctWeight:100}]: "Project Delivery", "IT" | Yes |
| Payment method ("Company Card") | Tag dimension `781667f6…`: Company Credit Card, Uber Business Account, Personal Expense. Perk's own `payment_method` is only `paidPrivately` here. | Yes, `tags` |
| Expense type | Tag dimension `be2245cb…`: Customer Meeting, Director Travel, Inter Office Travel, N/A, Sales Travel, Supplier Meeting, Training | Yes, `tags` |
| Project / job code | Tag dimension `0fed325f…`: IGV1146, MK153, E7051, E7276, E7300, IGV-585A, IGV1004 … | Yes, `tags` |
| Comment | `comment` | Yes |
| Participants | `participants` [{id,isExternal}]; catalog lists only the user themself | **No** |
| Employee directory | `identity_search_users` → "You do not have permission to search users." | **No** (traveler role) |
| Draft / submit | Create and upload give status 0 (draft); `expenses_submit_expense` separate | Yes |
| Delete | No delete tool | **No** |

Perk form labels (from Jesse's screenshot): `781667f6…` = **"Expense Type - Company Card used?"**,
`be2245cb…` = **"Non-project Travel"**, `0fed325f…` = **"Project Name"**. Required (*): Participants, Category,
Cost object, Comments.

Tag dimension *labels* are not returned, only ids: the app needs a small mapping of dimension id → label (company setting, not options).

## Live write trial (2026-12-10, approved by Jesse)

One receipt (JPG) uploaded with `trial-upload.bat`. Result: **end-to-end success.**
- `expenses_receipt_upload` returned `expenseId`, `signedUrl` (10 min), `requiredHeaders` (`Content-Type`, `x-goog-content-length-range`), `expenseUrl`.
- PUT to `storage.googleapis.com` from Jesse's network: HTTP 200.
- Perk OCR finished within one poll: merchant "MEL T4 Quickshots", 2026-09-17, AUD 17.75, GST AUSR 1.61; it also auto-picked category "Project - Lunch" and default cost object "Project Delivery".
- `expenses_update_expense` with `tags` {payment dimension: Company Credit Card} and `comment` applied; `tagNames` shows "Company Credit Card".
- Status stayed 0 (draft). `meta.allowedActions` = ["delete"] (UI only; no MCP delete tool).
- **Perk flags duplicates itself**: `notifications` code 15 `potentialDuplicate` with `duplicateIds`. The app should surface these.
- Payment method stays `paidPrivately` with the tag set, matching Igloo's existing expenses.

## Participants via Perk web form (Option D)

Read-only probe on the test draft (Edge, persistent profile, Jesse signed in once):
- Accessible combobox **"Participants*"**; typing "Pete" queried `GET /api/spend/expense-service/app/v1/participants`
  and showed option "Peter Smith · peter.smith@… · Igloo Vision PTY LTD" plus button "Add external participant".
- Opening the picker with no text lists colleagues, so the web UI exposes the directory the MCP denies.
- Chips expose "Remove <Name>" buttons; footer has "Save draft", "Submit", "Delete" (changes are not autosaved).
- Plan: app collects participants (search via the picker, remembered colleagues), then a background step
  opens each created draft, adds them, clicks Save draft, and verifies through MCP `participants`.
- `participants-trial.bat` (live, needs approval) adds one colleague to the test draft and verifies.

## Open questions

2. Category catalog: full list or filtered? Check on a fresh draft during the trial.
3. Participants: Jesse wants them set in-app. MCP can't, so Option D: Playwright drives only the Participants picker on the Perk web form. `participants-probe` (read-only) checks feasibility. Also request the field from Perk (`feedback_get_feedback_link`).

## Next steps

1. Jesse deletes the test draft `Xajv4xQhAb` in Perk. ✔ trial done.
2. Map Igloo's five company fields to real schema fields; decide B vs D.
3. With Jesse's explicit approval, create one test expense (sandbox if Perk provides one), upload a receipt, confirm it stays a draft, then delete or edit it.
4. Then Phase 2: PySide6 app on top of `igloo_perk`.

## Uber receipts (2026-12-12)

- Uber doesn't feed Perk, and business receipts arrive as HTML emails (no PDF) at the work address.
- Jesse uses Outlook on the web, so the app can't read the mailbox itself. Route: Power Automate flow
  (new email → From contains uber.com → Export email (V2) → Dropbox Create file `.eml` in `/Uber receipts`).
  No forwarding (M365 blocks external auto-forward by default) and no admin rights. Email to Dropbox rejected:
  paid plans only and relies on forwarding.
- App: `uber_mail.py` (parse .eml/.msg, business/personal/unsure, total, name), `outlook_mail.py` (classic Outlook
  via COM, for colleagues), `ui/uber_inbox.py` (folder watch, Outlook timer, dedupe by Message-ID),
  `ui/mail_render.py` (email → PDF with Qt WebEngine, JavaScript off), Tools › Uber receipts.
- Business receipts get tag "Uber Business Account"; unsure ones import with a warning; personal copies deleted.
- Filter checked against Jesse's real emails (Dec 12): subject prefix `[Igloo Vision]` / `[Personal]`, body "Trip type Business" /
  "Order type Business", company under Payments. Personal receipts also reach the work inbox. Trip date taken from the body
  (resent receipts carry a later email date). Set-up guide: docs/UBER_RECEIPTS.md.

## Receipt states in the list (2026-12-14)

- **Draft**: Perk has read the receipt and its details show in the app (also after an edit that isn't saved yet).
- **Green tick**: Save to Perk succeeded and every field and participant was confirmed. Editing it again turns it back to Draft.
- **Submitted**: after Submit, the app re-reads the expense and only counts it as submitted once Perk's status has left
  Draft / Needs revision (status 0 or 1). Then the file moves to a `Submitted` subfolder and the receipt leaves the main
  list (kept in the local database, so it's never re-imported). If Perk still shows a draft, or the file can't be moved,
  the receipt stays in the list with the error.
- Assumption to confirm live: Perk's numeric status for "In approval" is 2 or above (0 = Draft, 1 = Needs revision).

## Working indicator (2026-12-14)

While Read Receipts, Save to Perk or Submit runs, the totals in the bottom bar are replaced by a spinning ring and
"Perk is reading your receipts… 2 of 5 · <receipt> · 0:42" (elapsed time ticks every second). The receipt being
worked on shows a spinner with "Reading… / Saving… / Submitting…", the ones still to do show "Waiting…", and each
receipt's details appear in the list as soon as Perk finishes it. The cursor shows the busy arrow.

## Fix: "Category is no longer available in Perk" (2026-12-14)

Perk gives each draft its own form options (categories depend on the expense), and the app cached one draft's lists.
When Perk auto-picked a category for another receipt (e.g. WHSmith) that wasn't in those cached lists, the app
wrongly blocked Save. Now the dropdowns are the union of every draft's lists: each receipt's lists are loaded after
Perk reads it, "Refresh Perk dropdowns" and start-up load them for every draft in the list, and Save to Perk asks
Perk for a draft's lists before calling one of its values unavailable.

## Select all / Deselect all (2026-12-14)

The tick-box column header is a tick box itself: click it to tick every receipt, click again to untick all (it shows a
dash when only some are ticked). Also Edit › Select all receipts (Ctrl+A) and Deselect all receipts (Ctrl+Shift+A).

## Project Name dropdown: every Perk option (2026-12-14)

Perk returns form options per expense, so one draft's list can miss project codes. "Refresh Perk dropdowns" (and
start-up) now joins the lists of the drafts in the app, a recent draft and the 10 most recent expenses. The receipt's
Project Name dropdown is sorted A-Z and searchable, and its tooltip shows how many came from Perk. If Perk's tool
declares a limit argument, the app asks for its maximum; the log records which arguments the tool takes and how many
options each list returned (Tools › Connection diagnostics shows the totals).

## Full Project Name list from the Perk web form (2026-12-14)

Jesse's Perk web form lists many more Project Names (IGV1211 RMIT, IGV1216 Shell…) than the MCP form options return.
New read-only web step (`igloo_perk/web_tags.py`, same Edge profile as participants): opens one draft, opens the
"Project Name" dropdown, scrolls it to the end, reads every option, and takes each option's id from the JSON the page
loaded. Never selects an option or clicks Save/Submit/Delete. Run from the link under the receipt's Project Name
("Missing a project? Load Perk's full list") or Tools › Load all Perk project names. The list is saved and added to
Perk's MCP lists on every refresh. Safety: if any name has a different id in the web data than in Perk's MCP list,
the web list is not used (ids must be the ones the expense tools accept).

## Messages pop up (2026-12-14)

Messages that answer something the user did (nothing to send, save first, results, imports, saved locally…) now
appear as a box in the middle of the window. Background events (phone/Uber arrivals) and progress stay in the bar.

## Project Name: search Perk instead of loading the whole list (2026-12-14)

Jesse tried the full-list loader: it found more, but Perk's web list keeps loading and refreshing, so scrolling it
isn't reliable. Perk's own dropdown search does find any project. So the app now searches the same way: the link under
a receipt's Project Name ("Can't find the project? Search Perk") or Tools › Search Perk projects opens a search window.
It uses Perk's MCP search if the form options tool ever declares a search argument, else types the keyword into Perk's
Project Name dropdown on one draft (hidden Edge window; visible only if Perk wants a sign-in), reads the matches and
their ids from the page's JSON, and presses Escape. The pick is set on the receipt and kept in the dropdown. Safety:
results whose ids differ from Perk's MCP ids for the same name are refused.

## Search Perk from the Projects window (Dec 14)
- Projects window: "Can't find the project? Search Perk by project number" under Perk Project Name. The search starts from the number in the project's name (IGV-1216 Shell → 1216). The pick goes into the dropdown; Save project keeps it.
- When a project's Perk project changes, its receipts that aren't submitted get it too, unless one was set by hand.
- Search window prompts for the project number (works better in Perk); a name search with several or no hits suggests the number.

## Presets removed (Dec 14)
- Jesse: not needed, Projects cover it. Button, Tools menu entry, dialog, model and store table code removed. Old databases keep an unused presets table.

## Phone receipts folder setting removed (Dec 14)
- Jesse: not needed. The app always finds Dropbox › Apps › Igloo Receipts through Dropbox's info.json. If it can't, a pop-up at start says why (no Dropbox, or the folder hasn't synced yet) and the app keeps looking.

## Submit button green (Dec 14)
- Jesse: Submit for approval gets its own colour. Green (#1e7d45, the tick colour) marks the final step; Read Receipts and Save to Perk stay blue. Confirmation prompt unchanged.

## Open receipts folder (Dec 14)
- File › Open receipts folder: lists the folders receipts are filed under (phone folder first, then import folders by receipt count), plus the selected receipt's own folder. Opens in Explorer. Project and Submitted subfolders are inside.

## Save locally removed (Dec 14)
- Jesse: not needed. Every form edit is saved to the per-user database as it happens (form.changed -> store.save_item), and everything is saved again on close; test covers it.
