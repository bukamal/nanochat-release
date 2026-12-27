"""Supabase Realtime Broadcast client for private per-user events."""

import asyncio
import json
from urllib.parse import urlencode, urlparse

try:
    from websockets.asyncio.client import connect as ws_connect
except ImportError:
    from websockets import connect as ws_connect
from websockets.exceptions import WebSocketException


def realtime_url(base_url: str, api_key: str) -> str:
    parsed = urlparse(base_url)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    query = urlencode({"apikey": api_key, "vsn": "1.0.0"})
    return f"{scheme}://{parsed.netloc}/realtime/v1/websocket?{query}"


def join_message(user_id: str, access_token: str) -> dict:
    return {
        "topic": f"realtime:nanochat:{user_id}",
        "event": "phx_join",
        "payload": {
            "config": {
                "broadcast": {"ack": False, "self": False},
                "presence": {"enabled": False},
                "postgres_changes": [],
                "private": True,
            },
            "access_token": access_token,
        },
        "ref": "1",
        "join_ref": "1",
    }


def is_broadcast_event(message: dict, event_name: str) -> bool:
    payload = message.get("payload")
    return (
        message.get("event") == "broadcast"
        and isinstance(payload, dict)
        and payload.get("event") == event_name
    )


def is_new_message_event(message: dict) -> bool:
    return is_broadcast_event(message, "new_message")


def is_typing_event(message: dict) -> bool:
    return is_broadcast_event(message, "typing")


class RealtimeClient:
    def __init__(self, settings, api, on_message, on_typing=None):
        self.settings = settings
        self.api = api
        self.on_message = on_message
        self.on_typing = on_typing
        self.connected = False
        self._ref = 1
        self._stop = False

    async def run(self):
        backoff = 2
        while not self._stop:
            token = self.api.session.get("access_token") or ""
            if not self.settings.configured or not self.api.user_id or not token:
                await asyncio.sleep(2)
                continue
            try:
                url = realtime_url(self.settings.supabase_url, self.settings.supabase_key)
                async with ws_connect(url, open_timeout=15, ping_interval=None, max_size=2**20) as ws:
                    await self._session(ws, token)
                backoff = 2
            except (OSError, asyncio.TimeoutError, WebSocketException):
                pass
            except Exception:
                pass
            if not self._stop:
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)

    async def _session(self, ws, token: str):
        user_id = self.api.user_id
        if not user_id:
            return
        topic = f"realtime:nanochat:{user_id}"
        self._ref = 1
        await ws.send(json.dumps(join_message(user_id, token)))
        self.connected = True
        joined = False
        try:
            while not self._stop:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=20)
                except asyncio.TimeoutError:
                    current = self.api.session.get("access_token") or ""
                    if self.api.user_id != user_id:
                        return
                    if current and current != token:
                        token = current
                        self._ref += 1
                        await ws.send(json.dumps({
                            "topic": topic,
                            "event": "access_token",
                            "payload": {"access_token": token},
                            "ref": str(self._ref),
                            "join_ref": "1",
                        }))
                    self._ref += 1
                    await ws.send(json.dumps({
                        "topic": "phoenix",
                        "event": "heartbeat",
                        "payload": {},
                        "ref": str(self._ref),
                    }))
                    continue
                try:
                    message = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                event = message.get("event")
                if event == "phx_reply":
                    if not joined:
                        status = message.get("payload", {}).get("status")
                        if status == "ok":
                            joined = True
                        else:
                            return
                elif event in ("phx_close", "phx_error"):
                    return
                elif is_new_message_event(message):
                    payload = message.get("payload") or {}
                    self.on_message(payload.get("payload") or {})
                elif is_typing_event(message) and self.on_typing is not None:
                    payload = message.get("payload") or {}
                    self.on_typing(payload.get("payload") or {})
        finally:
            self.connected = False
