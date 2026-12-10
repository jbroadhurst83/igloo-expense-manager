# Development progress

## Status (2026-12-10)

Phase 1, integration feasibility. Research done; sign-in and discovery utility
built and tested offline. Live OAuth discovery and redirect checks passed against
production Perk (no sign-in). **Waiting on a live sign-in and report run.**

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

## Open questions (need a live account)

1. Participants: not mentioned anywhere in the docs; `expenses_update_expense` lists memo, category, cost object and trip only.
2. Expense type: create supports receipt / mileage / per diem; is Igloo's "Expense type" that, or a custom field or tag?
3. Cost object vs "cost centers" in form options: same thing?
4. Company Card: form options return payment methods and cards; how create accepts them.
5. Drafts: create and submit are separate tools, so created expenses are probably unsubmitted, but unconfirmed.
6. Receipt recognition: does create-from-receipt run Perk's OCR?
7. Employee directory: `identity_search_users` is described as admin-oriented; may be refused for normal employees.
8. Receipt formats accepted by the signed-URL upload (PDF, JPG, PNG, HEIC?).

## Next steps

1. Jesse runs `login` then `report` on Windows and shares `REPORT.md` and `tools.json`.
2. Map Igloo's five company fields to real schema fields; decide B vs D.
3. With Jesse's explicit approval, create one test expense (sandbox if Perk provides one), upload a receipt, confirm it stays a draft, then delete or edit it.
4. Then Phase 2: PySide6 app on top of `igloo_perk`.
