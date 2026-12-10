import base64
import hashlib
import logging

from igloo_perk.mcp_client import iter_sse
from igloo_perk.oauth import _well_known_candidates, make_pkce
from igloo_perk.redact import RedactingFormatter, redact


def test_pkce_s256():
    v, c = make_pkce()
    assert 43 <= len(v) <= 128
    assert c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()


def test_well_known_path_insertion():
    assert _well_known_candidates("https://a.b/api/mcp/mcp", "oauth-protected-resource") == [
        "https://a.b/.well-known/oauth-protected-resource/api/mcp/mcp",
        "https://a.b/.well-known/oauth-protected-resource",
    ]


def test_redaction():
    s = redact('Authorization: Bearer abc.def-123 {"access_token": "xyz", "refresh_token":"r1"} code=C1&state=s '
               "{'client_secret': 'S3CR3T'} eyJhbGciOi.eyJzdWIi.sig")
    for secret in ("abc.def-123", "xyz", "r1", "C1", "S3CR3T", "eyJhbGciOi"):
        assert secret not in s
    assert "state=s" in s


def test_formatter_redacts_args():
    rec = logging.LogRecord("x", logging.INFO, "", 0, "token %s", ("Bearer SECRET",), None)
    assert "SECRET" not in RedactingFormatter("%(message)s").format(rec)


def test_sse_parsing_multiline_and_comments():
    lines = [": ping", "event: message", 'data: {"a":', "data: 1}", "", "data: notjson", "", 'data: {"b":2}']
    assert list(iter_sse(iter(lines))) == [{"a": 1}, {"b": 2}]


def test_payload_skips_untrusted_wrappers():
    from igloo_perk.mcp_client import tool_result_payload
    res = {"content": [{"type": "text", "text": "Perk tool result. BEGIN-UNTRUSTED"},
                       {"type": "text", "text": '[{"id": "a"}]'}, {"type": "text", "text": "END"}]}
    assert tool_result_payload(res) == [{"id": "a"}]


def test_pick_expense_prefers_latest_draft():
    from igloo_perk.cli import _pick_expense_id
    rows = [{"id": "x", "status": 6, "expenseDate": "2026-12-01"},
            {"id": "d1", "status": 0, "expenseDate": "2025-01-01"},
            {"id": "d2", "status": 0, "expenseDate": "2026-03-01"}]
    assert _pick_expense_id(rows) == "d2"
    assert _pick_expense_id([]) is None


def test_trial_content_types():
    from pathlib import Path

    import pytest

    from igloo_perk.trial import content_type_for
    assert content_type_for(Path("a.JPG")) == "image/jpeg"
    assert content_type_for(Path("a.pdf")) == "application/pdf"
    with pytest.raises(ValueError):
        content_type_for(Path("a.gif"))


def test_signed_url_redacted():
    from igloo_perk.redact import redact
    assert "abc123" not in redact("https://storage.googleapis.com/x?X-Goog-Date=1&X-Goog-Signature=abc123")


def test_option_name_parsing():
    from igloo_perk.web_participants import _option_name
    assert _option_name("P\n\nPeter Smith\npeter.smith@x.com · Igloo") == "Peter Smith"
    assert _option_name("Peter Smith\npeter@x") == "Peter Smith"
