import asyncio
import json

from nanochat.config import Settings
from nanochat.realtime import (
    RealtimeClient, is_new_message_event, is_typing_event, join_message, realtime_url,
)


class FakeAPI:
    def __init__(self, user_id="alice", token="token-1"):
        self.session = {"access_token": token}
        self.user_id = user_id


class FakeWS:
    def __init__(self, incoming):
        self.incoming = list(incoming)
        self.sent = []

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        if not self.incoming:
            raise asyncio.CancelledError
        return self.incoming.pop(0)


def test_url_and_join_message_are_private():
    url = realtime_url("https://example.supabase.co", "public-key")
    assert url.startswith("wss://example.supabase.co/realtime/v1/websocket?")
    assert "apikey=public-key" in url
    assert "vsn=1.0.0" in url
    join = join_message("alice", "jwt")
    assert join["topic"] == "realtime:nanochat:alice"
    assert join["payload"]["config"]["private"] is True
    assert join["payload"]["access_token"] == "jwt"


def test_broadcast_event_matching():
    assert is_new_message_event({
        "event": "broadcast",
        "payload": {"event": "new_message", "payload": {"id": "m1"}},
    })
    assert not is_new_message_event({
        "event": "broadcast",
        "payload": {"event": "other", "payload": {}},
    })
    assert not is_new_message_event({"event": "phx_reply", "payload": {}})
    assert is_typing_event({
        "event": "broadcast",
        "payload": {"event": "typing", "payload": {"from": "alice"}},
    })
    assert not is_typing_event({
        "event": "broadcast",
        "payload": {"event": "new_message", "payload": {}},
    })


def test_realtime_session_joins_and_calls_callback():
    received = []
    client = RealtimeClient(
        Settings("https://example.supabase.co", "public"),
        FakeAPI(),
        received.append,
    )
    ws = FakeWS([
        json.dumps({"event": "phx_reply", "payload": {"status": "ok"}}),
        json.dumps({
            "event": "broadcast",
            "payload": {"event": "new_message", "payload": {"id": "m1", "sender_id": "bob"}},
        }),
    ])

    def stop_after_message(payload):
        received.append(payload)
        client._stop = True

    client.on_message = stop_after_message
    asyncio.run(client._session(ws, "token-1"))
    assert ws.sent[0]["event"] == "phx_join"
    assert ws.sent[0]["payload"]["config"]["private"] is True
    assert received == [{"id": "m1", "sender_id": "bob"}]
