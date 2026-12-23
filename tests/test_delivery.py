import httpx
import pytest

from nanochat.cloud import SupabaseAPI
from nanochat.config import Settings
from nanochat.local import LocalStore


def test_account_isolation_and_durable_outbox(tmp_path):
    path = tmp_path / "local.db"
    store = LocalStore(path)
    message_id = store.queue("alice", "bob", "hello")
    assert store.pending("other") == []
    store.close()
    store = LocalStore(path)
    assert store.pending("alice")[0]["id"] == message_id
    store.mark_sent("other", message_id)
    assert len(store.pending("alice")) == 1
    store.mark_sent("alice", message_id)
    assert store.pending("alice") == []
    assert store.conversation("other", "bob") == []
    store.close()


def test_duplicate_inbox_delivery_is_idempotent(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    message = {"id": "one", "sender_id": "alice", "body": "hi", "created_at": "2026-12-23"}
    store.receive("bob", message)
    store.receive("bob", message)
    assert len(store.conversation("bob", "alice")) == 1
    store.close()


def test_sync_commits_before_ack_and_retries_safely(tmp_path):
    import asyncio
    import time

    store = LocalStore(tmp_path / "local.db")
    outgoing = store.queue("bob", "alice", "reply")
    ack_calls = []

    def transport(request):
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "send_message":
            return httpx.Response(200, json=None)
        if name == "inbox":
            return httpx.Response(200, json=[{
                "id": "incoming", "sender_id": "alice", "body": "hello", "created_at": "2026-12-23",
            }])
        if name == "ack_message":
            assert any(m["id"] == "incoming" for m in store.conversation("bob", "alice"))
            ack_calls.append(True)
            return httpx.Response(204)
        raise AssertionError(name)

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.session = {"user": {"id": "bob"}, "access_token": "test"}
        api.expires_at = time.time() + 3600
        await api.sync(store)
        await api.sync(store)
        assert store.pending("bob") == []
        assert {r["id"] for r in store.conversation("bob", "alice")} == {outgoing, "incoming"}
        await api.close()

    asyncio.run(scenario())
    assert len(ack_calls) == 2
    store.close()


def test_failed_local_commit_never_acknowledges(tmp_path):
    import asyncio
    import time

    calls = []

    def transport(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=[{
            "id": "bad", "sender_id": "alice", "body": None, "created_at": "today",
        }])

    async def scenario():
        import sqlite3

        store = LocalStore(tmp_path / "local.db")
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.session = {"user": {"id": "bob"}, "access_token": "test"}
        api.expires_at = time.time() + 3600
        # Force a real storage failure, rather than replacing the implementation.
        store.db.execute("PRAGMA query_only=ON")
        with pytest.raises(sqlite3.OperationalError):
            await api.sync(store)
        await api.close()
        store.close()

    asyncio.run(scenario())
    assert calls == ["/rest/v1/rpc/inbox"]


def test_message_validation_and_configuration(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    for body in ["   ", "x" * 4001]:
        with pytest.raises(ValueError):
            store.queue("a", "b", body)
    with pytest.raises(ValueError):
        Settings("http://example.com", "public").validate()
    with pytest.raises(ValueError):
        Settings("https://example.com", "sb_secret_example").validate()
    store.close()
