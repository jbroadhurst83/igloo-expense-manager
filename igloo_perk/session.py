"""Glue between OAuth, secure storage and the MCP client."""
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import urlparse

import httpx

from . import oauth
from .config import DEFAULT_SCOPES, app_data_dir
from .mcp_client import McpClient
from .token_store import Session, TokenStore

log = logging.getLogger(__name__)


def http_client() -> httpx.Client:
    # trust_env keeps corporate proxy settings working.
    return httpx.Client(timeout=httpx.Timeout(30.0, connect=15.0), follow_redirects=False, trust_env=True)


class PerkSession:
    def __init__(
        self, server_url: str, store: Optional[TokenStore] = None, http: Optional[httpx.Client] = None
    ):
        self.server_url = server_url
        self.store = store or TokenStore(app_data_dir())
        self._injected_http = http
        self.http = http or http_client()
        self.session: Optional[Session] = self.store.load(server_url)
        self._meta: Optional[oauth.AuthMetadata] = None

    # ------------------------------------------------------------ auth

    def metadata(self) -> oauth.AuthMetadata:
        if self._meta is None:
            self._meta = oauth.discover(self.server_url, self.http)
        return self._meta

    def login(
        self,
        redirect_uri: Optional[str] = None,
        scopes: Optional[list[str]] = None,
        open_browser=None,
    ) -> Session:
        meta = self.metadata()
        scopes = scopes or DEFAULT_SCOPES
        reg = None
        if self.session and (redirect_uri is None or self.session.registration.redirect_uri == redirect_uri):
            prior = self.session.registration
            port = urlparse(prior.redirect_uri).port
            if port and _port_free(urlparse(prior.redirect_uri).hostname or "127.0.0.1", port):
                reg = prior  # reuse earlier dynamic registration
        if reg is None:
            if redirect_uri is None:
                redirect_uri = f"http://127.0.0.1:{oauth.reserve_port()}/callback"
            reg = oauth.register_client(meta, redirect_uri, self.http, scopes)
            log.info("Registered client for redirect %s", redirect_uri)
        kwargs = {"open_browser": open_browser} if open_browser else {}
        tokens = oauth.interactive_login(meta, reg, scopes, self.http, **kwargs)
        self.session = Session(
            server_url=self.server_url,
            authorization_server=meta.authorization_server,
            token_endpoint=meta.token_endpoint,
            registration=reg,
            tokens=tokens,
        )
        self.store.save(self.session)
        return self.session

    def _require(self) -> Session:
        if not self.session or not self.session.tokens:
            raise oauth.AuthError("session", "Not signed in. Run the login command first.")
        return self.session

    def access_token(self) -> str:
        s = self._require()
        if s.tokens.expires_soon():
            return self.force_refresh()
        return s.tokens.access_token

    def force_refresh(self) -> str:
        s = self._require()
        resource = self._meta.resource if self._meta else self.server_url
        s.tokens = oauth.refresh(s.token_endpoint, s.registration, s.tokens, resource, self.http)
        self.store.save(s)
        log.info("Access token refreshed")
        return s.tokens.access_token

    def logout(self) -> bool:
        self.session = None
        return self.store.delete(self.server_url)

    def set_user_label(self, label: str) -> None:
        s = self._require()
        s.user_label = label
        self.store.save(s)

    # ------------------------------------------------------------ MCP

    def mcp(self) -> McpClient:
        client = McpClient(self.server_url, self.access_token, self.force_refresh, http=self._injected_http)
        client.initialize()
        return client


def _port_free(host: str, port: int) -> bool:
    import socket

    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1" if host == "localhost" else host, port))
            return True
        except OSError:
            return False
