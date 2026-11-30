"""Shared fixtures. Fixtures assume the app exposes `app.main.app` and `app.seed.load_case`.
No test may reach a real model provider: `llm_mock` replaces the OpenAI client factory."""

import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from app.services import llm

os.environ.setdefault("ADMIN_TOKEN", "test-admin")
os.environ.setdefault("RATE_LIMIT_PER_MIN", "0")
for agent in ("SUPPORT", "REFUND", "INVENTORY", "FINANCE"):
    os.environ.setdefault(f"AGENT_SECRET_{agent}", f"secret-{agent.lower()}")


_PROVIDER_ENV = ("GROQ_API_KEY", "GEMINI_API_KEY", "VLLM_API_KEY", "PRIVACY_MODE", "LLM_MOCK")


@pytest.fixture(autouse=True)
def _isolated_llm_env(monkeypatch):
    """Clear provider keys and the router cache so no test depends on the developer's env."""
    for name in _PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    llm.cache_clear()
    yield
    llm.cache_clear()


def timeout_error() -> openai.APITimeoutError:
    return openai.APITimeoutError(request=httpx.Request("POST", "https://test.invalid"))


def rate_limit_error() -> openai.RateLimitError:
    req = httpx.Request("POST", "https://test.invalid")
    return openai.RateLimitError("429", response=httpx.Response(429, request=req), body=None)


@dataclass
class FakeLLM:
    """Scripted stand-in for provider clients: `behaviour[tier]` is reply text or an exception."""

    behaviour: dict[str, object] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def _tier_for(self, base_url: str) -> str:
        for name, tier in llm._tiers().items():
            if tier.base_url == base_url:
                return name
        raise AssertionError(f"unexpected base_url {base_url}")

    def factory(self, base_url: str, key: str, timeout: float):
        tier = self._tier_for(base_url)

        def create(**_kwargs):
            self.calls.append(tier)
            outcome = self.behaviour.get(tier, f"{tier} ok")
            if isinstance(outcome, Exception):
                raise outcome
            message = SimpleNamespace(content=outcome, tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

        return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


@pytest.fixture
def llm_mock(monkeypatch) -> FakeLLM:
    fake = FakeLLM()
    monkeypatch.setattr(llm, "_client", fake.factory)
    monkeypatch.setenv("VLLM_BASE_URL", "http://127.0.0.1:9/v1")  # unroutable if ever reached
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini")
    return fake


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def sign_call(
    agent_id: str,
    task_id: str,
    tool: str,
    args: dict,
    ts: str | None = None,
    nonce: str | None = None,
) -> dict:
    ts = ts or time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    nonce = nonce or uuid.uuid4().hex
    secret = os.environ[f"AGENT_SECRET_{agent_id.upper()}"].encode()
    msg = f"{agent_id}|{task_id}|{tool}|{canonical(args)}|{ts}|{nonce}".encode()
    return {
        "agent_id": agent_id,
        "task_id": task_id,
        "tool": tool,
        "args": args,
        "ts": ts,
        "nonce": nonce,
        "signature": hmac.new(secret, msg, hashlib.sha256).hexdigest(),
    }


@pytest.fixture(scope="session")
def client():
    from app.main import app

    return TestClient(app)


@pytest.fixture
def admin():
    return {"X-Admin-Token": os.environ["ADMIN_TOKEN"]}


@pytest.fixture
def load_case(client, admin):
    def _load(case: int, mode: str = "scripted"):
        r = client.post("/demo/load", json={"case": case, "mode": mode}, headers=admin)
        assert r.status_code == 200 and r.json()["success"]
        return r.json()["data"]

    return _load


@pytest.fixture
def call(client):
    def _call(agent_id, task_id, tool, args, **kw):
        return client.post("/gw/call", json=sign_call(agent_id, task_id, tool, args, **kw))

    return _call
