"""An in-memory stand-in for Perk's MCP + OAuth endpoints, for offline tests only."""
from __future__ import annotations

import base64
import hashlib
import json
from urllib.parse import parse_qs

import httpx

MCP = "https://mcp.example.test/api/mcp/mcp"
AS = "https://mcp.example.test"


class FakePerk:
    def __init__(self, allowed_redirect_prefixes=("http://127.0.0.1:", "http://localhost:"), sse=True):
        self.allowed = allowed_redirect_prefixes
        self.sse = sse
        self.clients: dict[str, dict] = {}
        self.codes: dict[str, dict] = {}
        self.valid_tokens = set()
        self.refresh_tokens = {}
        self.n = 0
        self.calls: list[tuple[str, dict]] = []
        self.expire_next = False

    def _id(self, prefix):
        self.n += 1
        return f"{prefix}{self.n}"

    # issue a code as the authorization endpoint would after user consent
    def authorize(self, query: dict[str, str]) -> str:
        c = self.clients[query["client_id"]]
        assert query["redirect_uri"] in c["redirect_uris"]
        assert query["code_challenge_method"] == "S256"
        code = self._id("code")
        self.codes[code] = query
        return code

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        if url == MCP and request.method == "POST":
            return self._mcp(request)
        if url == MCP and request.method == "DELETE":
            return httpx.Response(204)
        if url == f"{AS}/.well-known/oauth-protected-resource/api/mcp/mcp":
            return httpx.Response(200, json={"resource": MCP, "authorization_servers": [AS],
                                             "scopes_supported": ["user:read", "spend:expenses:write"]})
        if url == f"{AS}/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={
                "issuer": AS, "authorization_endpoint": f"{AS}/authorize", "token_endpoint": f"{AS}/token",
                "registration_endpoint": f"{AS}/register", "code_challenge_methods_supported": ["S256"]})
        if url == f"{AS}/register":
            body = json.loads(request.content)
            uri = body["redirect_uris"][0]
            if not uri.startswith(self.allowed):
                return httpx.Response(400, json={"error": "invalid_redirect_uri"})
            cid = self._id("client")
            self.clients[cid] = body
            return httpx.Response(201, json={"client_id": cid, **body})
        if url == f"{AS}/token":
            return self._token(request)
        return httpx.Response(404)

    def _token(self, request):
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form["grant_type"] == "authorization_code":
            q = self.codes.pop(form["code"], None)
            if not q or q["redirect_uri"] != form["redirect_uri"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            chal = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if chal != q["code_challenge"]:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "pkce"})
        elif form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.refresh_tokens:
                return httpx.Response(400, json={"error": "invalid_grant"})
            del self.refresh_tokens[form["refresh_token"]]
        at, rt = self._id("at"), self._id("rt")
        self.valid_tokens.add(at)
        self.refresh_tokens[rt] = True
        return httpx.Response(200, json={"access_token": at, "refresh_token": rt, "expires_in": 3600,
                                         "token_type": "Bearer", "scope": "user:read spend:expenses:write"})

    def _mcp(self, request):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or auth[7:] not in self.valid_tokens:
            return httpx.Response(401, headers={"WWW-Authenticate":
                f'Bearer resource_metadata="{AS}/.well-known/oauth-protected-resource/api/mcp/mcp"'})
        if self.expire_next:
            self.expire_next = False
            self.valid_tokens.discard(auth[7:])
            return httpx.Response(401)
        msg = json.loads(request.content)
        self.calls.append((msg["method"], msg.get("params") or {}))
        if "id" not in msg:
            return httpx.Response(202)
        m = msg["method"]
        if m == "initialize":
            result = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake-perk", "version": "1"}, "capabilities": {"tools": {}}}
        elif m == "tools/list":
            result = {"tools": TOOLS}
        elif m == "tools/call":
            name = msg["params"]["name"]
            data = {"identity_get_current_user": {"name": "Test User", "email": "test@example.test"}}.get(name, {"ok": name})
            result = {"content": [{"type": "text", "text": json.dumps(data)}], "isError": False}
        else:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "nope"}})
        body = {"jsonrpc": "2.0", "id": msg["id"], "result": result}
        headers = {"Mcp-Session-Id": "sess-1"}
        if self.sse:
            text = ": keepalive\n\nevent: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"}) + "\n\n" \
                   + "event: message\ndata: " + json.dumps(body) + "\n\n"
            return httpx.Response(200, text=text, headers={**headers, "Content-Type": "text/event-stream"})
        return httpx.Response(200, json=body, headers=headers)


TOOLS = [
    {"name": "identity_get_current_user", "description": "Current user", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "expenses_get_expense_form_options", "description": "Form options incl. payment methods",
     "inputSchema": {"type": "object", "properties": {"include_cards": {"type": "boolean"}}}},
    {"name": "expenses_create_expense", "description": "Create an expense from a receipt",
     "inputSchema": {"type": "object", "required": ["amount"], "properties": {
         "amount": {"type": "number"}, "currency": {"type": "string"},
         "category_id": {"type": "string", "description": "Expense category"},
         "payment_method": {"type": "string", "enum": ["company_card", "private"]},
         "attendees": {"type": "array", "items": {"type": "object", "properties": {"user_id": {"type": "string"}}}}}}},
]
