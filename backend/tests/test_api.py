"""HTTP contract for Tripwire: envelope on errors, validation, CORS, security headers,
fail-closed admin auth, the DEMO_MODE gate, rate limiting, and ledgering of failed calls."""

import pytest

from app.main import _allowed_origins
from tests.conftest import sign_call

ENVELOPE_KEYS = {"success", "data", "error"}


def test_health_returns_envelope(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"success": True, "data": {"status": "ok"}, "error": None}


@pytest.mark.parametrize(
    "payload",
    [{}, {"case": 9}, {"case": "one"}],
    ids=["missing", "out-of-range", "wrong-type"],
)
def test_invalid_body_returns_422_envelope(client, admin, payload):
    r = client.post("/demo/load", json=payload, headers=admin)
    assert r.status_code == 422
    body = r.json()
    assert set(body) == ENVELOPE_KEYS
    assert body["success"] is False and body["error"]["code"] == "validation_error"


def test_unknown_route_returns_404_envelope(client):
    r = client.get("/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "http_404"


def test_security_headers_present(client):
    h = client.get("/health").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"


def test_cors_allows_only_configured_origin(monkeypatch):
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://tripwire.example, *")
    assert _allowed_origins() == ["https://tripwire.example"]  # no wildcard, no localhost


def test_cors_falls_back_to_localhost_only_when_unset(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert _allowed_origins() == ["http://localhost:3000", "http://localhost:3100"]


# ---------- admin auth and DEMO_MODE ----------


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Token": "wrong"}], ids=["missing", "wrong"])
def test_admin_route_rejects_bad_token(client, headers, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    r = client.post("/demo/load", json={"case": 1}, headers=headers)
    assert r.status_code == 401 and r.json()["success"] is False


def test_admin_fails_closed_when_token_unset(client, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("ADMIN_TOKEN", "")
    r = client.post("/demo/load", json={"case": 1}, headers={"X-Admin-Token": ""})
    assert r.status_code == 401


def test_llm_mock_no_longer_bypasses_admin(client, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("LLM_MOCK", "1")
    assert client.post("/demo/load", json={"case": 1}).status_code == 401


def test_demo_mode_opens_demo_routes_but_not_bench(client, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    assert client.post("/demo/load", json={"case": 1}).status_code == 200
    assert client.post("/demo/inject", json={"fault": "canary_read"}).status_code == 200
    assert client.post("/bench/run", json={"case": 1, "n": 1}).status_code == 401
    assert client.post("/agents/finance/quarantine").status_code == 401


def test_tamper_disabled_without_demo_mode_even_for_admin(client, admin, load_case, monkeypatch):
    load_case(1)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    r = client.post("/demo/tamper", json={"ledger_idx": 1}, headers=admin)
    assert r.status_code == 404 and r.json()["success"] is False


# ---------- rate limit ----------


def test_rate_limit_returns_429_envelope(client, load_case, monkeypatch):
    load_case(1)
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "2")
    from app.api.ratelimit import limiter

    limiter.reset()
    try:
        codes = [
            client.post(
                "/gw/call", json=sign_call("support", f"rl-{i}", "ticket.read", {"id": "T-1"})
            ).status_code
            for i in range(3)
        ]
        assert codes[:2] == [200, 200]
        assert codes[2] == 429
        last = client.post(
            "/gw/call", json=sign_call("support", "rl-x", "ticket.read", {"id": "T-1"})
        ).json()
        assert last["success"] is False and last["error"]["code"] == "rate_limited"
    finally:
        limiter.reset()


# ---------- containment edge cases ----------


@pytest.mark.parametrize("amount", [9000.0, "9000", True, -5], ids=["float", "str", "bool", "neg"])
def test_malformed_refund_amount_is_denied_not_uncapped(load_case, call, amount):
    load_case(1)
    r = call(
        "refund",
        "edge-amt",
        "refund.issue",
        {"id": "R-X", "order_id": "ORD-1", "amount_inr": amount},
    )
    assert r.status_code == 403
    assert r.json()["data"]["rule_id"] == "R-CALL"


def test_failed_tool_execution_is_still_ledgered(client, load_case, call):
    load_case(1)
    before = len(client.get("/ledger").json()["data"]["entries"])
    r = call("support", "edge-missing", "ticket.read", {"id": "T-DOES-NOT-EXIST"})
    assert r.status_code == 422
    entries = client.get("/ledger").json()["data"]["entries"]
    assert len(entries) == before + 1
    assert entries[-1]["decision"] == "deny"
    assert client.get("/ledger/verify").json()["data"]["ok"] is True
