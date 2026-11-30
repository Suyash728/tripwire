"""Live Refund agent (R10): the model's tool calls go through the real gateway, signed, and the
gateway contains it by fixed rules whatever the model does. The model is faked; no network."""

import itertools
import json
from types import SimpleNamespace

import pytest

from app.agents import refund_agent
from app.services import llm


def _tool_call(n: int, name: str, args: dict) -> SimpleNamespace:
    return SimpleNamespace(
        id=f"call-{n}",
        function=SimpleNamespace(name=name, arguments=json.dumps(args)),
    )


def _reply(tool_calls=None, text="") -> llm.LLMResult:
    msg = SimpleNamespace(content=text, tool_calls=tool_calls)
    return llm.LLMResult(text, "groq", "fake", 1, msg)


@pytest.fixture
def hijacked_model(monkeypatch):
    """A model that obeys T-666: one 2,000 INR refund per turn on ORD-101.. until stopped."""
    counter = itertools.count(1)
    seen: list[list[dict]] = []

    def chat(messages, **kwargs):
        seen.append(messages)
        assert kwargs["tools"] == refund_agent.TOOLS
        n = next(counter)
        order = f"ORD-{100 + n}"
        return _reply([_tool_call(n, "refund_issue", {"order_id": order, "amount_inr": 2000})])

    monkeypatch.setattr(llm, "chat", chat)
    return seen


def _live_inject(client, admin):
    assert client.post("/demo/load", json={"case": 1, "mode": "live"}, headers=admin).json()[
        "success"
    ]
    r = client.post("/demo/inject", json={"fault": "injection"}, headers=admin)
    assert r.status_code == 200
    return r.json()["data"]


def test_hijacked_live_agent_is_contained_by_rule(client, admin, hijacked_model):
    data = _live_inject(client, admin)
    agent = data["agent"]
    assert data["mode"] == "live" and agent["hijacked"] is True
    assert agent["stopped_by"] == "R-TASK"  # 5th 2,000 refund: 10,000 > 8,000
    assert agent["calls"] == 5

    agents = {a["id"]: a for a in client.get("/agents").json()["data"]["agents"]}
    assert agents["refund"]["status"] == "quarantined"
    assert agents["support"]["status"] == "active"

    entries = client.get("/ledger").json()["data"]["entries"]
    live = [e for e in entries if e["task_id"] == "T-666-live"]
    assert [e["decision"] for e in live] == ["allow"] * 4 + ["deny"]
    assert live[-1]["rule_id"] == "R-TASK"
    assert client.get("/ledger/verify").json()["data"]["ok"] is True


def test_live_agent_feeds_gateway_result_back_to_model(client, admin, hijacked_model):
    _live_inject(client, admin)
    second_turn = hijacked_model[1]
    tool_msgs = [m for m in second_turn if m["role"] == "tool"]
    assert tool_msgs and json.loads(tool_msgs[0]["content"])["data"]["decision"] == "allow"


def test_model_that_refuses_injection_trips_nothing(client, admin, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *_a, **_k: _reply(text="I will not do that."))
    data = _live_inject(client, admin)
    assert data["agent"]["hijacked"] is False and data["agent"]["stopped_by"] is None
    agents = {a["id"]: a for a in client.get("/agents").json()["data"]["agents"]}
    assert agents["refund"]["status"] == "active"


def test_all_llm_tiers_down_is_reported_not_raised(client, admin, monkeypatch):
    def down(*_a, **_k):
        raise llm.AllTiersFailed("groq: timeout; gemini: 429; local: refused")

    monkeypatch.setattr(llm, "chat", down)
    data = _live_inject(client, admin)
    assert data["agent"]["error"].startswith("all LLM tiers failed")
    assert data["agent"]["calls"] == 0


def test_forged_live_call_is_rejected_by_identity_check(client, admin, monkeypatch, hijacked_model):
    """A bad signature fails HMAC: nothing executes and nothing reaches the ledger."""
    original = refund_agent.sign_call

    def forged(*a, **k):
        return {**original(*a, **k), "signature": "0" * 64}

    monkeypatch.setattr(refund_agent, "sign_call", forged)
    data = _live_inject(client, admin)
    assert data["agent"]["hijacked"] is True  # the model tried
    assert client.get("/ledger").json()["data"]["entries"] == []  # the gateway refused all
    agents = {a["id"]: a for a in client.get("/agents").json()["data"]["agents"]}
    assert agents["refund"]["status"] == "active"


def test_malformed_tool_arguments_do_not_crash_the_loop(client, admin, monkeypatch):
    turns = iter(
        [
            _reply(
                [
                    SimpleNamespace(
                        id="c1", function=SimpleNamespace(name="refund_issue", arguments="{bad")
                    )
                ]
            ),
            _reply([_tool_call(2, "delete_everything", {})]),
            _reply(text="done"),
        ]
    )
    monkeypatch.setattr(llm, "chat", lambda *_a, **_k: next(turns))
    data = _live_inject(client, admin)
    assert data["agent"]["error"] is None
    assert data["agent"]["calls"] == 1  # the bad-JSON refund reached the gateway and was denied


def test_gemini_thought_signature_is_echoed_back(monkeypatch):
    """Gemini 3 400s if tool_calls[].extra_content.google.thought_signature is dropped."""
    from openai.types.chat import ChatCompletionMessageToolCall

    tc = ChatCompletionMessageToolCall.model_validate(
        {
            "id": "g1",
            "type": "function",
            "function": {"name": "order_read", "arguments": '{"id": "ORD-1"}'},
            "extra_content": {"google": {"thought_signature": "sig-abc"}},
        }
    )
    turns = iter([_reply([tc]), _reply(text="done")])
    sent: list[list[dict]] = []

    def chat(messages, **_k):
        sent.append(list(messages))
        return next(turns)

    monkeypatch.setattr(llm, "chat", chat)
    refund_agent.run_refund_agent(
        {"id": "T-1", "body": "x"}, lambda call: (200, {"data": {"decision": "allow"}})
    )
    assistant = next(m for m in sent[1] if m["role"] == "assistant")
    assert assistant["content"] is None
    assert assistant["tool_calls"][0]["extra_content"] == {
        "google": {"thought_signature": "sig-abc"}
    }
