"""Non-visual Flet control bridging Android FCM events to Python."""

import json

import flet as ft


class NanoPush(ft.Control):
    def __init__(self, on_token=None, on_opened=None, on_message=None):
        super().__init__()
        self._on_token = on_token
        self._on_opened = on_opened
        self._on_message = on_message
        self._add_event_handler("token", self._handle_token)
        self._add_event_handler("opened", self._handle_opened)
        self._add_event_handler("message", self._handle_message)

    def _get_control_name(self):
        return "nano_push"

    async def secure_get(self, name: str):
        return await self.invoke_method_async(
            "secure_get", {"name": name}, wait_for_result=True, wait_timeout=15
        )

    async def secure_get_checked(self, name: str):
        try:
            raw = await self.invoke_method_async(
                "secure_get_checked", {"name": name}, wait_for_result=True, wait_timeout=15
            )
        except Exception as exc:
            return "error", str(exc)
        if isinstance(raw, str) and raw.startswith("ok:"):
            return "ok", raw[3:]
        if raw == "missing":
            return "missing", ""
        if isinstance(raw, str) and raw.startswith("error:"):
            return "error", raw[6:]
        return "error", "unexpected response"

    async def secure_put(self, name: str, value: str):
        return await self.invoke_method_async(
            "secure_put", {"name": name, "value": value},
            wait_for_result=True, wait_timeout=15,
        )

    async def biometric_available(self):
        value = await self.invoke_method_async(
            "biometric_available", wait_for_result=True, wait_timeout=15
        )
        return value is True or value == "true"

    async def biometric_authenticate(self):
        return await self.invoke_method_async(
            "biometric_authenticate", wait_for_result=True, wait_timeout=120
        )

    async def install_apk(self, path: str):
        return await self.invoke_method_async(
            "install_apk", {"path": str(path)}, wait_for_result=True, wait_timeout=120
        )

    async def start_recording(self, path: str):
        return await self.invoke_method_async(
            "start_recording", {"path": str(path)},
            wait_for_result=True, wait_timeout=90,
        )

    async def stop_recording(self):
        return await self.invoke_method_async(
            "stop_recording", wait_for_result=True, wait_timeout=30
        )

    async def cancel_recording(self):
        await self.invoke_method_async("cancel_recording", wait_for_result=False)

    async def play_audio(self, path: str):
        return await self.invoke_method_async(
            "play_audio", {"path": str(path)}, wait_for_result=True, wait_timeout=30
        )

    async def stop_audio(self):
        return await self.invoke_method_async(
            "stop_audio", wait_for_result=True, wait_timeout=10
        )

    def _handle_token(self, event):
        token = event.data.strip() if isinstance(event.data, str) else ""
        if token and self._on_token is not None:
            self._on_token(token)

    def _handle_opened(self, event):
        try:
            data = json.loads(event.data or "{}")
        except (TypeError, ValueError):
            return
        if isinstance(data, dict) and self._on_opened is not None:
            self._on_opened(data)

    def _handle_message(self, event):
        try:
            data = json.loads(event.data or "{}")
        except (TypeError, ValueError):
            return
        if isinstance(data, dict) and self._on_message is not None:
            self._on_message(data)
