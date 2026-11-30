"""Run store selection, the Supabase store (mocked client, no network) and the memory fallback."""

from unittest.mock import MagicMock

import pytest

from app.services import store as store_mod

URL = "https://example.supabase.co"
KEY = "sb_publishable_test"
JWT = "header.payload.signature"
AUTH = {"Authorization": f"Bearer {JWT}"}


@pytest.fixture
def supabase_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", KEY)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)


@pytest.fixture(autouse=True)
def _no_supabase_env(monkeypatch):
    for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_ANON_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_client(monkeypatch):
    """Swaps the Supabase client factory; records (url, key, jwt), returns a MagicMock client."""
    client = MagicMock(name="supabase_client")
    seen: list[tuple[str, str, str]] = []

    def factory(url, key, jwt):
        seen.append((url, key, jwt))
        return client

    monkeypatch.setattr(store_mod, "_default_client_factory", factory)
    client.seen = seen
    return client


def _select_chain(client):
    """client.table(...).select(...).eq(...).maybe_single() on a MagicMock client."""
    return client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value


def _interrupted(data):
    return any(e["status"] == "interrupted" for e in data["events"])


# ---------- selection ----------


def test_no_env_uses_memory():
    assert store_mod.select_store(f"Bearer {JWT}") is store_mod.MEMORY


def test_env_without_jwt_uses_memory(supabase_env, fake_client):
    assert store_mod.select_store(None) is store_mod.MEMORY
    assert store_mod.select_store("Bearer ") is store_mod.MEMORY
    assert fake_client.seen == []


def test_non_bearer_scheme_is_not_treated_as_a_jwt(supabase_env, fake_client):
    assert store_mod.select_store(f"Basic {JWT}") is store_mod.MEMORY
    assert fake_client.seen == []


def test_env_and_jwt_use_supabase_with_that_jwt(supabase_env, fake_client):
    store = store_mod.select_store(f"Bearer {JWT}")
    assert isinstance(store, store_mod.SupabaseRunStore)
    assert fake_client.seen == [(URL, KEY, JWT)]


def test_legacy_anon_key_name_still_works(monkeypatch, fake_client):
    monkeypatch.setenv("SUPABASE_URL", URL)
    monkeypatch.setenv("SUPABASE_ANON_KEY", "legacy-anon")
    assert isinstance(store_mod.select_store(f"Bearer {JWT}"), store_mod.SupabaseRunStore)
    assert fake_client.seen == [(URL, "legacy-anon", JWT)]


def test_real_client_sends_user_jwt_and_publishable_key():
    """The real supabase-py client (no network) puts the user's JWT on every PostgREST request."""
    client = store_mod._default_client_factory(URL, KEY, JWT)
    headers = client.postgrest.session.headers
    assert headers["Authorization"] == f"Bearer {JWT}"
    assert headers["apikey"] == KEY


# ---------- SupabaseRunStore with a mocked client ----------


def test_supabase_store_insert_update_select():
    client = MagicMock()
    _select_chain(client).execute.return_value.data = {"id": "r1", "status": "finished"}
    store = store_mod.SupabaseRunStore(URL, KEY, JWT, client_factory=lambda *_: client)

    store.create("r1", "hello")
    client.table.assert_called_with("runs")
    client.table.return_value.insert.assert_called_once_with(
        {"id": "r1", "input": "hello", "status": "pending"}
    )

    store.update("r1", status="finished", output={"result": "ok"})
    client.table.return_value.update.assert_called_once_with(
        {"status": "finished", "output": {"result": "ok"}}
    )
    client.table.return_value.update.return_value.eq.assert_called_once_with("id", "r1")

    assert store.get("r1") == {"id": "r1", "status": "finished"}
    client.table.return_value.select.return_value.eq.assert_called_with("id", "r1")


def test_supabase_store_get_missing_row_returns_none():
    client = MagicMock()
    _select_chain(client).execute.return_value = None
    store = store_mod.SupabaseRunStore(URL, KEY, JWT, client_factory=lambda *_: client)
    assert store.get("nope") is None


def test_memory_store_roundtrip():
    s = store_mod.MemoryRunStore()
    s.create("r1", "hi")
    s.update("r1", status="interrupted")
    s.update("r1", status="finished", output={"result": "done"})
    expected = {"id": "r1", "input": "hi", "status": "finished", "output": {"result": "done"}}
    assert s.get("r1") == expected
    assert s.get("missing") is None
