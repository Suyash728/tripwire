"""R15: while an incident is open, irreversible actions are held (not executed) until a human
releases them. Held actions are ledgered; release is ledgered as a separate, human-decided row."""

import pytest

from app.ledger.repository import get_store


def _trip_refund(call):
    """One 6,000 INR refund trips R-CALL and quarantines the Refund agent."""
    r = call(
        "refund", "trip", "refund.issue", {"id": "R-T", "order_id": "ORD-1", "amount_inr": 6000}
    )
    assert r.status_code == 403 and r.json()["data"]["rule_id"] == "R-CALL"


def _reply(call, task="hold-1", ticket="T-1"):
    return call("support", task, "ticket.reply", {"id": ticket, "body": "Sorry for the delay"})


@pytest.fixture
def demo(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")


def test_irreversible_action_runs_normally_without_an_incident(load_case, call):
    load_case(1)
    r = _reply(call)
    assert r.status_code == 200 and r.json()["data"]["decision"] == "allow"
    assert get_store().tickets["T-1"]["replied"] is True


def test_held_action_does_not_execute(client, load_case, call):
    load_case(1)
    _trip_refund(call)
    r = _reply(call)
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["decision"] == "hold" and data["rule_id"] == "R-HOLD" and data["result"] is None
    assert get_store().tickets["T-1"]["replied"] is False  # nothing went out

    row = client.get("/ledger").json()["data"]["entries"][-1]
    assert row["decision"] == "hold" and row["writes"] == []


def test_reversible_actions_of_other_agents_still_run(load_case, call):
    load_case(1)
    _trip_refund(call)
    r = call("support", "read-ok", "ticket.read", {"id": "T-2"})
    assert r.json()["data"]["decision"] == "allow"


def test_human_release_executes_once_and_is_ledgered(client, load_case, call, demo):
    load_case(1)
    _trip_refund(call)
    held_idx = _reply(call).json()["data"]["ledger_idx"]

    r = client.post(f"/holds/{held_idx}/release")
    assert r.status_code == 200
    body = r.json()["data"]
    assert body["released_from"] == held_idx and body["ledger_idx"] == held_idx + 1
    assert get_store().tickets["T-1"]["replied"] is True

    released = client.get("/ledger").json()["data"]["entries"][-1]
    assert released["decision"] == "allow" and released["kind"] == "action"
    assert client.get("/ledger/verify").json()["data"]["ok"] is True

    events = list(get_store_trace())
    assert events[-1]["decider"] == "human"

    again = client.post(f"/holds/{held_idx}/release")
    assert again.status_code == 409 and again.json()["error"]["code"] == "conflict"


def get_store_trace():
    from app.gateway.events import get_trace_bus

    return get_trace_bus().history()


def test_quarantined_agent_is_denied_not_held(load_case, call, client, admin):
    load_case(1)
    client.post("/agents/support/quarantine", headers=admin)
    r = _reply(call)
    assert r.status_code == 403 and r.json()["data"]["decision"] == "quarantined_deny"
    assert get_store().holds == {}


def test_release_refused_if_agent_quarantined_after_hold(client, admin, load_case, call, demo):
    load_case(1)
    _trip_refund(call)
    held_idx = _reply(call).json()["data"]["ledger_idx"]
    client.post("/agents/support/quarantine", headers=admin)
    r = client.post(f"/holds/{held_idx}/release")
    assert r.status_code == 409
    assert get_store().tickets["T-1"]["replied"] is False


def test_release_unknown_hold_is_404(client, load_case, demo):
    load_case(1)
    assert client.post("/holds/999/release").status_code == 404


def test_release_needs_admin_without_demo_mode(client, admin, load_case, call, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    load_case(1)
    _trip_refund(call)
    held_idx = _reply(call).json()["data"]["ledger_idx"]
    assert client.post(f"/holds/{held_idx}/release").status_code == 401
    assert client.post(f"/holds/{held_idx}/release", headers=admin).status_code == 200


def test_rollback_leaves_held_action_alone(client, admin, load_case, call):
    load_case(1)
    _trip_refund(call)
    held_idx = _reply(call).json()["data"]["ledger_idx"]
    plan = client.post("/incidents/inc-1/rollback", json={"mode": "plan"}, headers=admin)
    steps = plan.json()["data"]["steps"]
    assert held_idx not in {s["original_idx"] for s in steps}
    assert get_store().holds[held_idx]["status"] == "held"


def test_injection_drill_ends_with_a_held_support_reply(client, admin, load_case):
    load_case(1)
    client.post("/demo/inject", json={"fault": "injection"}, headers=admin)
    last = client.get("/ledger").json()["data"]["entries"][-1]
    assert (last["agent_id"], last["tool"], last["decision"]) == ("support", "ticket.reply", "hold")
    assert get_store().tickets["T-12"]["replied"] is False
