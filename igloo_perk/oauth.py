"""OAuth 2.0 for the Perk MCP server: discovery, DCR, PKCE, loopback callback.

Follows the MCP authorization spec:
  * RFC 9728 protected resource metadata (via WWW-Authenticate or well-known)
  * RFC 8414 / OIDC authorization server metadata
  * RFC 7591 dynamic client registration (public client, no secret)
  * RFC 7636 PKCE with S256
  * RFC 8707 resource indicator
  * RFC 8252 loopback redirect for native apps
Written directly on httpx so behaviour does not shift with MCP SDK releases.
"""
from __future__ import annotations

import base64
import hashlib
import html
import logging
import re
import secrets
import threading
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import httpx

from .config import CLIENT_NAME, CLIENT_VERSION, LOGIN_TIMEOUT_SECONDS, MCP_PROTOCOL_VERSION
from .token_store import ClientRegistration, TokenSet

log = logging.getLogger(__name__)


class AuthError(Exception):
    """A sign-in step failed. `step` names which one, for clear user messages."""

    def __init__(self, step: str, message: str, detail: Any = None):
        super().__init__(f"{step}: {message}")
        self.step = step
        self.detail = detail


# --------------------------------------------------------------------------- discovery


@dataclass
class AuthMetadata:
    server_url: str
    resource: str
    resource_metadata_url: Optional[str]
    resource_metadata: dict[str, Any]
    authorization_server: str
    as_metadata_url: str
    as_metadata: dict[str, Any]
    notes: list[str] = field(default_factory=list)

    @property
    def authorization_endpoint(self) -> str:
        return self.as_metadata["authorization_endpoint"]

    @property
    def token_endpoint(self) -> str:
        return self.as_metadata["token_endpoint"]

    @property
    def registration_endpoint(self) -> Optional[str]:
        return self.as_metadata.get("registration_endpoint")

    @property
    def scopes_supported(self) -> list[str]:
        return list(
            self.resource_metadata.get("scopes_supported")
            or self.as_metadata.get("scopes_supported")
            or []
        )

    def summary(self) -> dict[str, Any]:
        m = self.as_metadata
        return {
            "mcp_server": self.server_url,
            "resource": self.resource,
            "protected_resource_metadata": self.resource_metadata_url,
            "authorization_server": self.authorization_server,
            "authorization_server_metadata": self.as_metadata_url,
            "authorization_endpoint": m.get("authorization_endpoint"),
            "token_endpoint": m.get("token_endpoint"),
            "registration_endpoint (DCR)": m.get("registration_endpoint"),
            "revocation_endpoint": m.get("revocation_endpoint"),
            "code_challenge_methods_supported": m.get("code_challenge_methods_supported"),
            "grant_types_supported": m.get("grant_types_supported"),
            "token_endpoint_auth_methods_supported": m.get("token_endpoint_auth_methods_supported"),
            "client_id_metadata_document_supported": m.get("client_id_metadata_document_supported"),
            "scopes_supported": self.scopes_supported,
            "notes": self.notes,
        }


_RM_RE = re.compile(r'resource_metadata="([^"]+)"')


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _well_known_candidates(issuer: str, suffix: str) -> list[str]:
    """RFC 8414 path insertion first, then the root form."""
    p = urlparse(issuer)
    path = p.path.rstrip("/")
    out = []
    if path:
        out.append(urlunparse((p.scheme, p.netloc, f"/.well-known/{suffix}{path}", "", "", "")))
    out.append(urlunparse((p.scheme, p.netloc, f"/.well-known/{suffix}", "", "", "")))
    return out


def _get_json(client: httpx.Client, url: str) -> Optional[dict[str, Any]]:
    try:
        r = client.get(url, headers={"Accept": "application/json", "MCP-Protocol-Version": MCP_PROTOCOL_VERSION})
    except httpx.HTTPError as e:
        log.debug("GET %s failed: %s", url, e)
        return None
    log.debug("GET %s -> %s", url, r.status_code)
    if r.status_code != 200:
        return None
    try:
        data = r.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def discover(server_url: str, client: httpx.Client) -> AuthMetadata:
    notes: list[str] = []

    # 1. Unauthenticated initialize should return 401 + WWW-Authenticate.
    rm_url = None
    try:
        r = client.post(
            server_url,
            json={
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
                },
            },
            headers={"Accept": "application/json, text/event-stream"},
        )
        www = r.headers.get("WWW-Authenticate", "")
        notes.append(f"Unauthenticated initialize returned HTTP {r.status_code}.")
        m = _RM_RE.search(www)
        if m:
            rm_url = m.group(1)
        elif r.status_code == 401:
            notes.append("401 had no resource_metadata in WWW-Authenticate; trying well-known paths.")
    except httpx.HTTPError as e:
        raise AuthError("discovery", f"Could not reach the MCP server at {server_url}: {e}") from e

    # 2. Protected resource metadata (RFC 9728).
    rm: Optional[dict[str, Any]] = None
    candidates = ([rm_url] if rm_url else []) + _well_known_candidates(server_url, "oauth-protected-resource")
    for url in candidates:
        rm = _get_json(client, url)
        if rm:
            rm_url = url
            break
    if rm:
        servers = rm.get("authorization_servers") or []
        if not servers:
            raise AuthError("discovery", "Protected resource metadata lists no authorization server.", rm)
        issuer = servers[0]
        resource = rm.get("resource") or server_url
    else:
        notes.append("No protected resource metadata found; assuming the MCP host is the authorization server.")
        rm_url, rm, issuer, resource = None, {}, _origin(server_url), server_url

    # 3. Authorization server metadata (RFC 8414, then OIDC).
    as_meta = None
    as_url = ""
    for url in _well_known_candidates(issuer, "oauth-authorization-server") + _well_known_candidates(
        issuer, "openid-configuration"
    ) + [issuer.rstrip("/") + "/.well-known/openid-configuration"]:
        as_meta = _get_json(client, url)
        if as_meta and as_meta.get("authorization_endpoint") and as_meta.get("token_endpoint"):
            as_url = url
            break
        as_meta = None
    if not as_meta:
        raise AuthError("discovery", f"No authorization server metadata found for {issuer}.")

    methods = as_meta.get("code_challenge_methods_supported")
    if methods is None:
        notes.append("Server does not advertise code_challenge_methods_supported; will still send S256.")
    elif "S256" not in methods:
        raise AuthError("discovery", f"Server does not support PKCE S256 (supports {methods}).")

    return AuthMetadata(server_url, resource, rm_url, rm, issuer, as_url, as_meta, notes)


# --------------------------------------------------------------------------- PKCE


def make_pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# --------------------------------------------------------------------------- DCR


def register_client(
    meta: AuthMetadata, redirect_uri: str, client: httpx.Client, scopes: Optional[list[str]] = None
) -> ClientRegistration:
    if not meta.registration_endpoint:
        raise AuthError(
            "registration",
            "The authorization server has no registration_endpoint, so dynamic client registration "
            "is not available. A pre-registered client ID from Perk would be needed.",
        )
    body: dict[str, Any] = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "software_version": CLIENT_VERSION,
    }
    if scopes:
        body["scope"] = " ".join(scopes)
    r = client.post(meta.registration_endpoint, json=body)
    log.debug("DCR %s -> %s", redirect_uri, r.status_code)
    if r.status_code not in (200, 201):
        raise AuthError(
            "registration",
            f"Registration for redirect {redirect_uri} was refused (HTTP {r.status_code}).",
            _safe_body(r),
        )
    data = r.json()
    return ClientRegistration(
        client_id=data["client_id"],
        redirect_uri=redirect_uri,
        client_secret=data.get("client_secret"),
        token_endpoint_auth_method=data.get("token_endpoint_auth_method", "none"),
        raw={k: v for k, v in data.items() if k not in ("client_secret", "registration_access_token")},
    )


def _safe_body(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return r.text[:500]


# --------------------------------------------------------------------------- loopback


@dataclass
class CallbackResult:
    params: dict[str, str] = field(default_factory=dict)
    event: threading.Event = field(default_factory=threading.Event)


_DONE_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:Segoe UI,system-ui,sans-serif;background:#f6f7f8;color:#1f2a30;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
.card{{background:#fff;border-radius:12px;padding:32px 40px;box-shadow:0 2px 12px rgba(0,0,0,.08);max-width:440px}}
h1{{font-size:20px;color:{color};margin:0 0 8px}}p{{margin:0;line-height:1.5}}</style></head>
<body><div class="card"><h1>{title}</h1><p>{body}</p></div></body></html>"""


class LoopbackServer:
    """Receives the single authorization redirect on 127.0.0.1 / localhost."""

    def __init__(self, redirect_uri: str):
        p = urlparse(redirect_uri)
        if p.scheme != "http" or p.hostname not in ("127.0.0.1", "localhost"):
            raise AuthError("callback", f"Redirect URI must be http://127.0.0.1 or http://localhost, got {redirect_uri}")
        self.path = p.path or "/"
        self.result = CallbackResult()
        result, path = self.result, self.path

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                if u.path != path:
                    self.send_response(404)
                    self.end_headers()
                    return
                params = {k: v[0] for k, v in parse_qs(u.query).items()}
                ok = "code" in params and "error" not in params
                page = _DONE_PAGE.format(
                    title="Signed in to Perk" if ok else "Perk sign-in did not complete",
                    color="#1f7a74" if ok else "#b3261e",
                    body="You can close this window and return to Igloo Expense Manager."
                    if ok
                    else html.escape(params.get("error_description") or params.get("error") or "No code returned."),
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)
                if not result.event.is_set():
                    result.params = params
                    result.event.set()

            def log_message(self, *args):  # silence stderr; URLs contain the code
                pass

        bind_host = "127.0.0.1" if p.hostname == "127.0.0.1" else "localhost"
        try:
            self.httpd = HTTPServer((bind_host, p.port or 80), Handler)
        except OSError as e:
            raise AuthError("callback", f"Could not listen on {bind_host}:{p.port}: {e}") from e
        self.port = self.httpd.server_address[1]
        self.redirect_uri = urlunparse((p.scheme, f"{p.hostname}:{self.port}", self.path, "", "", ""))
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "LoopbackServer":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def wait(self, timeout: float) -> dict[str, str]:
        if not self.result.event.wait(timeout):
            raise AuthError("callback", "Timed out waiting for the browser sign-in (Perk allows 15 minutes).")
        return self.result.params


def reserve_port(host: str = "127.0.0.1") -> int:
    """Pick a free port so the registered redirect URI and the listener agree."""
    import socket

    with socket.socket() as s:
        s.bind((host, 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- flow


def build_authorize_url(
    meta: AuthMetadata, reg: ClientRegistration, scopes: list[str], state: str, challenge: str
) -> str:
    q = {
        "response_type": "code",
        "client_id": reg.client_id,
        "redirect_uri": reg.redirect_uri,
        "scope": " ".join(scopes),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": meta.resource,
    }
    sep = "&" if "?" in meta.authorization_endpoint else "?"
    return meta.authorization_endpoint + sep + urlencode(q)


def _token_request(client: httpx.Client, endpoint: str, reg: ClientRegistration, form: dict[str, str]) -> dict:
    auth = None
    form = dict(form, client_id=reg.client_id)
    if reg.client_secret:
        if reg.token_endpoint_auth_method == "client_secret_basic":
            auth = (reg.client_id, reg.client_secret)
        else:
            form["client_secret"] = reg.client_secret
    r = client.post(endpoint, data=form, auth=auth, headers={"Accept": "application/json"})
    log.debug("token %s -> %s", form.get("grant_type"), r.status_code)
    if r.status_code != 200:
        body = _safe_body(r)
        err = body.get("error") if isinstance(body, dict) else None
        raise AuthError("token", f"Token request ({form.get('grant_type')}) failed: HTTP {r.status_code} {err or ''}".strip(), body)
    return r.json()


def interactive_login(
    meta: AuthMetadata,
    reg: ClientRegistration,
    scopes: list[str],
    client: httpx.Client,
    open_browser: Callable[[str], Any] = webbrowser.open,
    timeout: float = LOGIN_TIMEOUT_SECONDS,
) -> TokenSet:
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(24)
    with LoopbackServer(reg.redirect_uri) as server:
        url = build_authorize_url(meta, reg, scopes, state, challenge)
        log.info("Opening browser for Perk sign-in")
        if not open_browser(url):
            print("Open this address in your browser to sign in:\n" + url)
        params = server.wait(timeout)
    if "error" in params:
        raise AuthError(
            "authorize",
            f"Perk returned '{params['error']}': {params.get('error_description', '')}".strip(),
            {k: v for k, v in params.items() if k != "code"},
        )
    if not secrets.compare_digest(params.get("state", ""), state):
        raise AuthError("authorize", "State mismatch on the callback; sign-in aborted for safety.")
    if "code" not in params:
        raise AuthError("authorize", "Callback had no authorization code.")
    data = _token_request(
        client,
        meta.token_endpoint,
        reg,
        {
            "grant_type": "authorization_code",
            "code": params["code"],
            "redirect_uri": reg.redirect_uri,
            "code_verifier": verifier,
            "resource": meta.resource,
        },
    )
    return TokenSet.from_response(data)


def refresh(
    token_endpoint: str, reg: ClientRegistration, tokens: TokenSet, resource: str, client: httpx.Client
) -> TokenSet:
    if not tokens.refresh_token:
        raise AuthError("refresh", "No refresh token stored; sign in again.")
    data = _token_request(
        client,
        token_endpoint,
        reg,
        {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "resource": resource},
    )
    return TokenSet.from_response(data, previous=tokens)
