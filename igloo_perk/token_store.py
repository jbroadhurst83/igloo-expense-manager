"""Secure storage for OAuth tokens and the dynamic client registration.

Windows Credential Manager caps a secret at 2,560 bytes, which OAuth tokens can
exceed. So the OS keyring holds only a random encryption key, and the session
itself is written to a Fernet-encrypted file in the app data folder. Without
access to the user's Credential Manager entry the file is unreadable.
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

import keyring
from cryptography.fernet import Fernet, InvalidToken

from .config import APP_NAME

log = logging.getLogger(__name__)

KEYRING_SERVICE = APP_NAME


@dataclass
class ClientRegistration:
    client_id: str
    redirect_uri: str
    client_secret: Optional[str] = None
    token_endpoint_auth_method: str = "none"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class TokenSet:
    access_token: str
    token_type: str = "Bearer"
    refresh_token: Optional[str] = None
    expires_at: Optional[float] = None
    scope: Optional[str] = None

    @classmethod
    def from_response(cls, data: dict[str, Any], previous: "TokenSet | None" = None) -> "TokenSet":
        expires_in = data.get("expires_in")
        return cls(
            access_token=data["access_token"],
            token_type=data.get("token_type", "Bearer"),
            # Some servers omit refresh_token on refresh: keep the old one.
            refresh_token=data.get("refresh_token") or (previous.refresh_token if previous else None),
            expires_at=(time.time() + float(expires_in)) if expires_in else None,
            scope=data.get("scope") or (previous.scope if previous else None),
        )

    def expires_soon(self, margin: float = 60.0) -> bool:
        return self.expires_at is not None and time.time() > self.expires_at - margin


@dataclass
class Session:
    server_url: str
    authorization_server: str
    token_endpoint: str
    registration: ClientRegistration
    tokens: Optional[TokenSet] = None
    user_label: Optional[str] = None  # e.g. "Name <email>", filled after whoami

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text: str) -> "Session":
        d = json.loads(text)
        d["registration"] = ClientRegistration(**d["registration"])
        if d.get("tokens"):
            d["tokens"] = TokenSet(**d["tokens"])
        return cls(**d)


def _slot(server_url: str) -> str:
    return "perk-" + hashlib.sha256(server_url.encode()).hexdigest()[:16]


class TokenStore:
    """One stored session per MCP server URL for this Windows user."""

    def __init__(self, data_dir: Path, keyring_backend: Any = None):
        self.dir = data_dir / "sessions"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._kr = keyring_backend or keyring

    def _key(self, slot: str, create: bool) -> Optional[bytes]:
        key = self._kr.get_password(KEYRING_SERVICE, slot)
        if key is None and create:
            key = Fernet.generate_key().decode()
            self._kr.set_password(KEYRING_SERVICE, slot, key)
        return key.encode() if key else None

    def save(self, session: Session) -> None:
        slot = _slot(session.server_url)
        key = self._key(slot, create=True)
        assert key
        (self.dir / f"{slot}.bin").write_bytes(Fernet(key).encrypt(session.to_json().encode()))
        log.debug("Session saved for %s", session.server_url)

    def load(self, server_url: str) -> Optional[Session]:
        slot = _slot(server_url)
        path = self.dir / f"{slot}.bin"
        if not path.exists():
            return None
        key = self._key(slot, create=False)
        if key is None:
            log.warning("Session file exists but its key is missing from the keyring; ignoring it.")
            return None
        try:
            return Session.from_json(Fernet(key).decrypt(path.read_bytes()).decode())
        except (InvalidToken, ValueError, KeyError, TypeError):
            log.warning("Stored session could not be decrypted or parsed; ignoring it.")
            return None

    def delete(self, server_url: str) -> bool:
        slot = _slot(server_url)
        path = self.dir / f"{slot}.bin"
        existed = path.exists()
        if existed:
            path.unlink()
        try:
            self._kr.delete_password(KEYRING_SERVICE, slot)
        except Exception:  # keyring raises PasswordDeleteError if absent
            pass
        return existed
