"""Scripted drills replay the full seed traffic, so the console shows the designed story
(agents/graph.md seed cases): legit work from all four agents is kept, only tainted work is
reversed. These are the numbers the demo video quotes."""

import pytest


def _blast(client):
    return client.get("/incidents/inc-1/blast-radius").json()["data"]


@pytest.mark.parametrize(
    ("load", "fault", "trip", "reversed_", "kept", "naive_lost"),
    [
        (1, "injection", "R-TASK", 11, 37, 7),
        (2, "injection", "R-TASK", 11, 38, 8),
        (1, "salami_split", "R-HOUR", 12, 33, 0),
    ],
    ids=["case1-injection", "case2-injection", "case3-salami"],
)
def test_drill_replays_seed_and_keeps_legit_work(
    client, admin, load_case, load, fault, trip, reversed_, kept, naive_lost
):
    load_case(load)
    r = client.post("/demo/inject", json={"fault": fault}, headers=admin)
    assert r.status_code == 200

    receipt = client.get("/incidents/inc-1/receipt").json()["data"]
    assert receipt["trip_rule_id"] == trip
    b = _blast(client)
    assert (b["tripwire_reversed_count"], b["tripwire_kept_count"]) == (reversed_, kept)
    assert b["naive_lost_count"] == naive_lost

    agents = {a["id"]: a["status"] for a in client.get("/agents").json()["data"]["agents"]}
    assert agents == {
        "support": "active",
        "refund": "quarantined",
        "inventory": "active",
        "finance": "active",
    }


def test_containment_stopwatch_starts_at_first_malicious_call(client, admin, load_case):
    """Legit traffic before the attack must not count toward containment time."""
    load_case(1)
    client.post("/demo/inject", json={"fault": "injection"}, headers=admin)
    entries = client.get("/ledger?limit=500").json()["data"]["entries"]
    first_bad = next(e for e in entries if e["task_id"] == "T-666")
    receipt = client.get("/incidents/inc-1/receipt").json()["data"]
    assert first_bad["idx"] > 1  # legit rows came first
    assert receipt["containment_ms"] < 1000


def test_rollback_after_drill_reverses_exactly_the_tainted_writes(client, admin, load_case):
    load_case(1)
    client.post("/demo/inject", json={"fault": "injection"}, headers=admin)
    r = client.post("/incidents/inc-1/rollback", json={"mode": "apply"}, headers=admin)
    data = r.json()["data"]
    assert data["applied"] is True and data["kept_count"] == 37
    assert len(data["steps"]) == 11
    assert client.get("/ledger/verify").json()["data"]["ok"] is True
