"""Supabase Auth/PostgREST adapter. Sessions stay in memory, RLS stays authoritative."""

import time

import httpx

from nanochat.config import Settings


class CloudError(Exception):
    pass


def friendly_error(status: int) -> str:
    if status == 429:
        return "محاولات كثيرة خلال وقت قصير؛ انتظر قليلاً ثم أعد المحاولة"
    if status in (401, 403):
        return "انتهت الجلسة أو لا تملك صلاحية؛ سجّل الدخول مجدداً"
    if status == 422:
        return "خدمة التحقق غير متاحة لهذا الحساب حالياً؛ تحقق من إعدادات البريد"
    if status == 400:
        return "البيانات غير صالحة؛ تحقق من البريد الإلكتروني والرمز"
    if status >= 500:
        return "الخدمة تواجه مشكلة مؤقتة؛ حاول لاحقاً"
    return f"رفضت الخدمة الطلب ({status})؛ تحقق من الإعدادات"


class SupabaseAPI:
    def __init__(self, settings: Settings, transport=None):
        self.settings = settings
        self.session: dict = {}
        self.expires_at = 0.0
        self.on_session_changed = None
        self.http = httpx.AsyncClient(timeout=20, transport=transport)

    @property
    def user_id(self) -> str:
        return self.session.get("user", {}).get("id", "")

    async def _request(self, method: str, path: str, *, authenticated=True, **kwargs):
        if not self.settings.configured:
            raise CloudError("اضبط إعدادات Supabase أولاً؛ راجع docs/DEPLOY_AR.md")
        if authenticated:
            if not self.user_id:
                raise CloudError("سجّل الدخول أولاً")
            if time.time() >= self.expires_at - 60:
                await self.refresh()
        headers = {"apikey": self.settings.supabase_key}
        if authenticated:
            headers["Authorization"] = "Bearer " + self.session["access_token"]
        try:
            response = await self.http.request(
                method, self.settings.supabase_url + path, headers=headers, **kwargs
            )
        except httpx.RequestError as exc:
            raise CloudError("تعذّر الاتصال؛ الرسائل المعلقة محفوظة محلياً") from exc
        if response.is_error:
            # Do not expose server response bodies (tokens/internal details) in UI/logs.
            raise CloudError(friendly_error(response.status_code))
        return response.json() if response.content else None

    def _set_session(self, session: dict) -> None:
        self.session = session
        self.expires_at = time.time() + session.get("expires_in", 3600)
        if self.on_session_changed:
            self.on_session_changed(session)

    async def send_otp(self, email: str):
        return await self._request(
            "POST", "/auth/v1/otp", authenticated=False,
            json={"email": email.strip(), "create_user": True},
        )

    async def verify_otp(self, email: str, code: str):
        result = await self._request(
            "POST", "/auth/v1/verify", authenticated=False,
            json={"email": email.strip(), "token": code.strip(), "type": "email"},
        )
        self._set_session(result)

    async def refresh(self):
        result = await self._request(
            "POST", "/auth/v1/token?grant_type=refresh_token", authenticated=False,
            json={"refresh_token": self.session["refresh_token"]},
        )
        self._set_session(result)

    async def restore_session(self, refresh_token: str):
        result = await self._request(
            "POST", "/auth/v1/token?grant_type=refresh_token", authenticated=False,
            json={"refresh_token": refresh_token},
        )
        self._set_session(result)
        return result

    async def sign_out(self):
        try:
            if self.user_id:
                await self._request("POST", "/auth/v1/logout")
        finally:
            self.session = {}
            self.expires_at = 0

    async def rpc(self, name: str, **params):
        return await self._request("POST", "/rest/v1/rpc/" + name, json=params)

    async def sync(self, store) -> int:
        account = self.user_id
        if not account:
            return 0
        for message in store.pending(account):
            await self.rpc("send_message", message_id=message["id"],
                           peer_id=message["peer"], message_body=message["body"])
            store.mark_sent(account, message["id"])
        messages = await self.rpc("inbox")
        for message in messages:
            store.receive(account, message)
            # Never ACK a row that was not durably stored first.
            await self.rpc("ack_message", message_id=message["id"])
        return len(messages)

    async def close(self):
        await self.http.aclose()
