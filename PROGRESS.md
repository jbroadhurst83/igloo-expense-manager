# Development progress

## Status (2026-12-10)

Phase 1, integration feasibility. Research done; sign-in and discovery utility
built, and live sign-in plus read-only discovery confirmed on Jesse's account.
**Option B confirmed for everything except participants.**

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

Sign-in worked end to end on Windows. Role `traveler`; 19 tools visible, including all expense write tools.

| Igloo field | How Perk MCP represents it | Settable via MCP? |
|---|---|---|
| Receipt | `expenses_receipt_upload` (no `expense_id`) creates a new draft expense from the file; Perk OCR fills merchant, amount, date, tax. Signed-URL PUT to Google storage; base64 fallback up to 5 MB. JPEG/PNG/HEIC/HEIF/WEBP/PDF, 10 MB max. | Yes |
| Merchant, date, amount, currency | `merchant`, `expense_date`, `total_amount`, `currency` | Yes (create and update) |
| Tax | `taxItems` (e.g. rate AUSR 10%) from OCR only | Read only; comes from Perk OCR |
| Category | `category_id` (e.g. "Project - Breakfast") | Yes |
| Cost object | `cost_center_items` [{id, pctWeight}] (e.g. "Project Delivery", "IT") | Yes |
| Comment | `comment` | Yes |
| "Company Card" | **Not** Perk's `payment_method`: all 100 recent expenses are `paidPrivately`, and "Company Credit Card" appears as a **tag** (52/100). No Perk-issued cards on the account. | Yes, via `tags` {dimensionId: optionId}, pending dimension names |
| Project code / Yes-No field | Also tags (e.g. "MK153 Integrate 2026", "Yes"/"No") | Yes, via `tags` |
| Expense type | Not a native field. Likely a tag dimension or custom field; confirm from form options. | Probably, via `tags` |
| Participants | Every expense has `participants: [{id, isExternal}]` (defaults to submitter). Form options can list participants. **No participants argument on create or update.** | **No** |
| Drafts | Create and receipt upload both produce drafts (status 0); submit is a separate tool. | Yes |
| Employee directory | `identity_search_users` visible to a traveler; result pending. | TBC |

## Open questions

1. Tag dimension names and custom fields: which tag is "Payment method", "Expense type", project? (Report v2 loads form options from an existing draft.)
2. Participants: not writable via MCP. Options: ask Perk to expose it on `expenses_update_expense`, or set it via Playwright for that one field (Option D), or leave participants to the Perk web UI.
3. Does the employee directory search work for a traveler?
4. Can the corporate network PUT to Google storage for signed-URL uploads?

## Next steps

1. Jesse re-runs the report (v2) to capture form options, tag dimensions and directory search.
2. Map Igloo's five company fields to real schema fields; decide B vs D.
3. With Jesse's explicit approval, create one test expense (sandbox if Perk provides one), upload a receipt, confirm it stays a draft, then delete or edit it.
4. Then Phase 2: PySide6 app on top of `igloo_perk`.
