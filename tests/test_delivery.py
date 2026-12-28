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


def test_delivery_and_read_receipts_update_outgoing_only(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    message_id = store.queue("alice", "bob", "hello")
    store.mark_sent("alice", message_id)
    store.mark_delivery("alice", message_id, "2026-12-27T10:00:00+00:00", None)
    message = store.conversation("alice", "bob")[0]
    assert message["delivered_at"] == "2026-12-27T10:00:00+00:00"
    assert message["read_at"] is None
    store.mark_delivery("alice", message_id, None, "2026-12-27T10:01:00+00:00")
    message = store.conversation("alice", "bob")[0]
    assert message["delivered_at"] == "2026-12-27T10:00:00+00:00"
    assert message["read_at"] == "2026-12-27T10:01:00+00:00"
    store.mark_delivery("bob", message_id, "x", "y")
    assert store.conversation("alice", "bob")[0]["read_at"] == "2026-12-27T10:01:00+00:00"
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


def test_unread_and_last_message(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    incoming = {"id": "m1", "sender_id": "alice", "body": "hi", "created_at": "2026-12-23T10:00:00+00:00"}
    store.receive("bob", incoming)
    store.receive("bob", {**incoming, "id": "m2", "body": "second"})
    assert store.unread_count("bob", "alice") == 2
    assert store.total_unread("bob") == 2
    assert store.total_unread("other") == 0
    assert store.last_message("bob", "alice")["body"] == "second"
    store.mark_seen("bob", "alice")
    assert store.unread_count("bob", "alice") == 0
    assert store.total_unread("bob") == 0
    store.queue("bob", "alice", "reply")
    assert store.unread_count("bob", "alice") == 0
    assert store.conversation("bob", "alice")[-1]["outgoing"] == 1
    store.close()


def test_upgrades_old_messages_table(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE messages (
        account TEXT NOT NULL, id TEXT NOT NULL, peer TEXT NOT NULL, body TEXT NOT NULL,
        outgoing INTEGER NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(account,id));
        CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT NOT NULL, created_at TEXT NOT NULL);""")
    db.execute("INSERT INTO messages VALUES ('a','m1','b','old',0,'received','2026-01-01')")
    db.commit()
    db.close()
    store = LocalStore(path)
    assert store.unread_count("a", "b") == 1
    assert store.conversation("a", "b")[0]["seen"] == 0
    stored = store.db.execute("SELECT body FROM messages").fetchone()["body"]
    assert stored.startswith("enc:v1:")
    assert store.conversation("a", "b")[0]["body"] == "old"
    store.close()


def test_local_content_is_encrypted_at_rest(tmp_path):
    import sqlite3

    path = tmp_path / "local.db"
    store = LocalStore(path)
    store.queue("alice", "bob", "نص سري")
    store.save_note("ملاحظة سرية")
    store.save_bottle("alice", "b1", "رسالة سرية")
    raw = sqlite3.connect(path)
    for table, plaintext in [("messages", "نص سري"), ("notes", "ملاحظة سرية"), ("bottles", "رسالة سرية")]:
        stored = raw.execute(f"SELECT body FROM {table}").fetchone()[0]
        assert stored.startswith("enc:v1:")
        assert plaintext not in stored
    raw.close()
    key_path = tmp_path / "local.db.key"
    assert key_path.exists()
    assert (key_path.stat().st_mode & 0o777) == 0o600
    store.close()
    reopened = LocalStore(path)
    assert reopened.conversation("alice", "bob")[0]["body"] == "نص سري"
    assert reopened.notes()[0]["body"] == "ملاحظة سرية"
    assert reopened.bottles("alice")[0]["body"] == "رسالة سرية"
    reopened.close()


def test_local_notification_center(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    store.add_notification("alice", "message", "جديد", "نص")
    assert store.unread_notifications("alice") == 1
    assert store.notifications("alice")[0]["body"] == "نص"
    assert store.notifications("bob") == []
    store.mark_notifications_read("alice")
    assert store.unread_notifications("alice") == 0
    store.clear_notifications("alice")
    assert store.notifications("alice") == []
    store.close()


def test_story_views_are_local_and_scoped(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    store.mark_story_viewed("alice", "s1")
    store.mark_story_viewed("alice", "s1")
    assert store.viewed_story_ids("alice") == {"s1"}
    assert store.viewed_story_ids("bob") == set()
    store.forget_account("alice")
    assert store.viewed_story_ids("alice") == set()
    store.close()


def test_conversation_flags_are_local_and_validated(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    store.set_conversation_flag("alice", "bob", "pinned", True)
    store.set_conversation_flag("alice", "bob", "muted", True)
    flags = store.conversation_flags("alice")
    assert flags["bob"] == {"pinned": True, "muted": True, "archived": False}
    assert store.conversation_flags("bob") == {}
    store.set_conversation_flag("alice", "bob", "pinned", False)
    store.set_conversation_flag("alice", "bob", "archived", True)
    assert store.conversation_flags("alice")["bob"] == {
        "pinned": False, "muted": True, "archived": True,
    }
    with pytest.raises(ValueError):
        store.set_conversation_flag("alice", "bob", "unknown", True)
    store.forget_account("alice")
    assert store.conversation_flags("alice") == {}
    store.close()


def test_message_search_and_local_delete(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    first = store.queue("alice", "bob", "رسالة عن القهوة")
    second = store.queue("alice", "bob", "رسالة أخرى")
    assert [m["id"] for m in store.search_messages("alice", "القهوة")] == [first]
    assert store.search_messages("bob", "القهوة") == []
    store.delete_message("alice", first)
    assert store.conversation("alice", "bob")[0]["id"] == second
    store.delete_message("bob", second)
    assert len(store.conversation("alice", "bob")) == 1
    store.close()


def test_drafts_are_encrypted_and_account_scoped(tmp_path):
    import sqlite3

    path = tmp_path / "local.db"
    store = LocalStore(path)
    store.save_draft("alice", "bob", "مسودة خاصة")
    assert store.draft("alice", "bob") == "مسودة خاصة"
    assert store.draft("bob", "alice") == ""
    raw = sqlite3.connect(path)
    stored = raw.execute("SELECT body FROM drafts").fetchone()[0]
    raw.close()
    assert stored.startswith("enc:v1:")
    assert "مسودة خاصة" not in stored
    store.save_draft("alice", "bob", "   ")
    assert store.draft("alice", "bob") == ""
    store.save_draft("alice", "carol", "draft")
    store.forget_account("alice")
    assert store.draft("alice", "carol") == ""
    store.close()


def test_settings_and_local_bottles(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    assert store.get_setting("onboarding_done") == ""
    store.set_setting("onboarding_done", "1")
    assert store.get_setting("onboarding_done") == "1"
    store.save_bottle("alice", "b1", "hello")
    store.save_bottle("alice", "b1", "duplicate ignored")
    assert len(store.bottles("alice")) == 1
    assert store.bottles("alice")[0]["body"] == "hello"
    assert store.bottles("bob") == []
    store.remove_bottle("alice", "b1")
    assert store.bottles("alice") == []
    store.close()


def test_password_auth_and_update_password():
    import asyncio

    calls = []

    def transport(request):
        calls.append((request.method, request.url.path, str(request.url)))
        if request.url.path == "/auth/v1/token":
            assert "grant_type=password" in str(request.url)
            return httpx.Response(200, json={
                "user": {"id": "bob"}, "access_token": "access",
                "refresh_token": "refresh", "expires_in": 3600,
            })
        if request.url.path == "/auth/v1/user":
            assert request.method == "PUT"
            assert request.headers["Authorization"] == "Bearer access"
            return httpx.Response(204)
        if request.url.path == "/auth/v1/signup":
            return httpx.Response(200, json={"user": {"id": "new"}})
        raise AssertionError(request.url.path)

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        await api.sign_in_with_password("bob@example.com", "secret-pass")
        assert api.user_id == "bob"
        await api.update_password("new-secret-pass")
        await api.sign_up_password("new@example.com", "secret-pass")
        await api.close()

    asyncio.run(scenario())
    assert any(method == "PUT" and path == "/auth/v1/user" for method, path, _ in calls)


def test_sync_receipts_updates_local_outbox(tmp_path):
    import asyncio
    import time

    store = LocalStore(tmp_path / "local.db")
    message_id = store.queue("bob", "alice", "hello")
    store.mark_sent("bob", message_id)

    def transport(request):
        assert request.url.path == "/rest/v1/rpc/outbox_status"
        return httpx.Response(200, json=[{
            "id": message_id,
            "delivered_at": "2026-12-27T10:00:00+00:00",
            "read_at": "2026-12-27T10:01:00+00:00",
        }])

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.session = {"user": {"id": "bob"}, "access_token": "test"}
        api.expires_at = time.time() + 3600
        assert await api.sync_receipts(store) == 1
        await api.close()

    asyncio.run(scenario())
    message = store.conversation("bob", "alice")[0]
    assert message["delivered_at"] == "2026-12-27T10:00:00+00:00"
    assert message["read_at"] == "2026-12-27T10:01:00+00:00"
    store.close()


def test_friendly_errors():
    from nanochat.cloud import friendly_error

    assert "محاولات كثيرة" in friendly_error(429)
    assert "الجلسة" in friendly_error(401)
    assert "مؤقتة" in friendly_error(503)


def test_restore_session_persists_rotated_token():
    import asyncio

    seen = []

    def transport(request):
        assert request.url.path == "/auth/v1/token"
        assert "grant_type=refresh_token" in str(request.url)
        return httpx.Response(200, json={
            "user": {"id": "bob"}, "access_token": "new-access",
            "refresh_token": "rotated", "expires_in": 3600,
        })

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.on_session_changed = lambda session: seen.append(session.get("refresh_token"))
        await api.restore_session("old-refresh")
        assert api.user_id == "bob"
        assert seen == ["rotated"]
        await api.close()

    asyncio.run(scenario())


def test_forget_account_clears_messages_only(tmp_path):
    store = LocalStore(tmp_path / "local.db")
    store.queue("alice", "bob", "hello")
    store.queue("carol", "bob", "hi")
    store.save_note("keep me")
    store.forget_account("alice")
    assert store.conversation("alice", "bob") == []
    assert len(store.conversation("carol", "bob")) == 1
    assert len(store.notes()) == 1
    store.close()


def test_sync_encrypts_outgoing_and_decrypts_incoming(tmp_path):
    import asyncio
    import json
    import time

    from nanochat.crypto import Identity, encrypt_message, is_encrypted

    sender = Identity(tmp_path / "sender.key")
    receiver = Identity(tmp_path / "receiver.key")
    store = LocalStore(tmp_path / "local.db")
    outgoing = store.queue("bob", "alice", "reply")
    sent_body = {}
    incoming_cipher = encrypt_message(sender.private_key, receiver.public_key, "from alice")

    def transport(request):
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "get_public_key":
            return httpx.Response(200, json=sender.public_key)
        if name == "send_message":
            sent_body["value"] = json.loads(request.content)["message_body"]
            return httpx.Response(204)
        if name == "inbox":
            return httpx.Response(200, json=[{
                "id": "incoming", "sender_id": "alice", "body": incoming_cipher, "created_at": "2026-12-23",
            }])
        if name == "ack_message":
            return httpx.Response(204)
        raise AssertionError(name)

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.session = {"user": {"id": "bob"}, "access_token": "test"}
        api.expires_at = time.time() + 3600
        api.crypto = receiver
        await api.sync(store)
        await api.close()

    asyncio.run(scenario())
    assert is_encrypted(sent_body["value"])
    assert "reply" not in sent_body["value"]
    messages = {m["id"]: m["body"] for m in store.conversation("bob", "alice")}
    assert messages["incoming"] == "from alice"
    assert messages[outgoing] == "reply"
    store.close()


def test_local_store_detects_wrong_key(tmp_path):
    from nanochat.local import database_has_encrypted_data

    path = tmp_path / "wrong.db"
    store = LocalStore(path, key_bytes=b"a" * 32)
    store.save_bottle("alice", "b1", "رسالة مشفرة")
    assert store.key_valid is True
    store.close()
    assert database_has_encrypted_data(path) is True
    wrong = LocalStore(path, key_bytes=b"b" * 32)
    assert wrong.key_valid is False
    wrong.close()
