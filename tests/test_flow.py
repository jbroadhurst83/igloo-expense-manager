from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from fake_perk import MCP, FakePerk
from igloo_perk import oauth
from igloo_perk.capabilities import READ_ONLY_TOOLS, analyse
from igloo_perk.cli import cmd_call
from igloo_perk.mcp_client import tool_result_payload
from igloo_perk.session import PerkSession
from igloo_perk.token_store import TokenStore


class MemKeyring:
    def __init__(self):
        self.d = {}

    def get_password(self, s, u):
        return self.d.get((s, u))

    def set_password(self, s, u, p):
        self.d[(s, u)] = p

    def delete_password(self, s, u):
        self.d.pop((s, u), None)


def browser_for(fake):
    """Simulates the user signing in: Perk redirects to our loopback with a code."""
    def open_browser(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        assert q["resource"] == MCP
        code = fake.authorize(q)
        with httpx.Client(trust_env=False) as c:
            r = c.get(f"{q['redirect_uri']}?code={code}&state={q['state']}")
            assert "Signed in to Perk" in r.text
        return True
    return open_browser


@pytest.fixture
def env(tmp_path):
    fake = FakePerk()
    http = httpx.Client(transport=httpx.MockTransport(fake.handler))
    store = TokenStore(tmp_path, keyring_backend=MemKeyring())
    return fake, http, store


def test_discovery(env):
    fake, http, store = env
    meta = oauth.discover(MCP, http)
    assert meta.registration_endpoint.endswith("/register")
    assert meta.resource == MCP
    assert "spend:expenses:write" in meta.scopes_supported


@pytest.mark.parametrize("sse", [True, False])
def test_full_login_and_read_only_calls(env, sse):
    fake, http, store = env
    fake.sse = sse
    ps = PerkSession(MCP, store=store, http=http)
    s = ps.login(open_browser=browser_for(fake))
    assert s.tokens.access_token.startswith("at")

    # stored encrypted, survives restart, token not in plaintext on disk
    ps2 = PerkSession(MCP, store=store, http=http)
    assert ps2.session.tokens.access_token == s.tokens.access_token
    blob = b"".join(p.read_bytes() for p in (store.dir).glob("*.bin"))
    assert s.tokens.access_token.encode() not in blob

    client = ps2.mcp()
    assert client.session_id == "sess-1"
    tools = client.list_tools()
    assert {t["name"] for t in tools} >= {"expenses_create_expense"}
    who = tool_result_payload(client.call_tool("identity_get_current_user"))
    assert who["email"] == "test@example.test"
    assert ("notifications/initialized", {}) in fake.calls


def test_token_refresh_on_401(env):
    fake, http, store = env
    ps = PerkSession(MCP, store=store, http=http)
    old = ps.login(open_browser=browser_for(fake)).tokens.access_token
    client = ps.mcp()
    fake.expire_next = True
    client.list_tools()
    assert ps.session.tokens.access_token != old
    assert PerkSession(MCP, store=store, http=http).session.tokens.access_token == ps.session.tokens.access_token


def test_redirect_refused_is_clear(env):
    fake, http, store = env
    fake.allowed = ("https://only.this/",)
    ps = PerkSession(MCP, store=store, http=http)
    with pytest.raises(oauth.AuthError) as e:
        ps.login(open_browser=browser_for(fake))
    assert e.value.step == "registration"
    assert e.value.detail == {"error": "invalid_redirect_uri"}


def test_state_mismatch_rejected(env):
    fake, http, store = env
    ps = PerkSession(MCP, store=store, http=http)

    def evil_browser(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        code = fake.authorize(q)
        with httpx.Client(trust_env=False) as c:
            c.get(f"{q['redirect_uri']}?code={code}&state=wrong")
        return True

    with pytest.raises(oauth.AuthError, match="State mismatch"):
        ps.login(open_browser=evil_browser)


def test_logout_removes_everything(env):
    fake, http, store = env
    ps = PerkSession(MCP, store=store, http=http)
    ps.login(open_browser=browser_for(fake))
    assert ps.logout()
    assert PerkSession(MCP, store=store, http=http).session is None


def test_write_tools_refused_by_cli(capsys):
    class A:
        tool = "expenses_create_expense"
        args = "{}"
    assert cmd_call(A) == 2
    assert "Refusing" in capsys.readouterr().err
    assert not any(w in READ_ONLY_TOOLS for w in ("expenses_create_expense", "expenses_submit_expense",
                                                   "expenses_update_expense", "expenses_receipt_upload"))


def test_analyse_finds_schema_evidence():
    from fake_perk import TOOLS
    f = analyse(TOOLS)
    assert any(h["path"] == "attendees" for h in f["Participants"])
    assert any("company_card" in h["detail"] for h in f["Payment method / Company Card"])
    assert f["Tax"] == []
