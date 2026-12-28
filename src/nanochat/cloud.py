"""Supabase Auth/PostgREST adapter. Sessions stay in memory, RLS stays authoritative."""

import asyncio
import time

import httpx

from nanochat.config import Settings
from nanochat.crypto import CryptoError, decrypt_message, encrypt_message, is_encrypted


class CloudError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status

    @property
    def auth_invalid(self) -> bool:
        return self.status in (400, 401, 403, 422)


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
        self.crypto = None
        self._public_keys: dict[str, str] = {}
        self.last_received: list[dict] = []
        self._refresh_lock = asyncio.Lock()
        self.http = httpx.AsyncClient(timeout=20, transport=transport)

    @property
    def user_id(self) -> str:
        return self.session.get("user", {}).get("id", "")

    async def _request(self, method: str, path: str, *, authenticated=True, raw=False, **kwargs):
        if not self.settings.configured:
            raise CloudError("اضبط إعدادات Supabase أولاً؛ راجع docs/DEPLOY_AR.md")
        if authenticated:
            if not self.user_id:
                raise CloudError("سجّل الدخول أولاً")
            if time.time() >= self.expires_at - 60:
                async with self._refresh_lock:
                    if time.time() >= self.expires_at - 60:
                        await self.refresh()
        headers = {"apikey": self.settings.supabase_key}
        if authenticated:
            headers["Authorization"] = "Bearer " + self.session["access_token"]
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)
        try:
            response = await self.http.request(
                method, self.settings.supabase_url + path, headers=headers, **kwargs
            )
        except httpx.RequestError as exc:
            raise CloudError("تعذّر الاتصال؛ الرسائل المعلقة محفوظة محلياً", 0) from exc
        if response.is_error:
            # Do not expose server response bodies (tokens/internal details) in UI/logs.
            raise CloudError(friendly_error(response.status_code), response.status_code)
        if raw:
            return response.content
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

    async def sign_in_with_password(self, email: str, password: str):
        result = await self._request(
            "POST", "/auth/v1/token?grant_type=password", authenticated=False,
            json={"email": email.strip(), "password": password},
        )
        self._set_session(result)

    async def sign_up_password(self, email: str, password: str):
        result = await self._request(
            "POST", "/auth/v1/signup", authenticated=False,
            json={"email": email.strip(), "password": password},
        )
        if isinstance(result, dict) and result.get("access_token"):
            self._set_session(result)
        return result

    async def update_password(self, password: str):
        await self._request(
            "PUT", "/auth/v1/user",
            json={"password": password},
        )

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

    async def upload_media(self, storage_path: str, data: bytes):
        return await self._request(
            "POST", f"/storage/v1/object/nanochat-media/{storage_path}",
            content=data, headers={"Content-Type": "application/octet-stream", "x-upsert": "false"},
        )

    async def download_media(self, storage_path: str) -> bytes:
        return await self._request(
            "GET", f"/storage/v1/object/nanochat-media/{storage_path}", raw=True
        )

    async def _peer_key(self, peer_id: str) -> str:
        key = self._public_keys.get(peer_id)
        if key:
            return key
        key = await self.rpc("get_public_key", peer_id=peer_id)
        if key:
            self._public_keys[peer_id] = key
        return key or ""

    async def sync(self, store) -> int:
        account = self.user_id
        if not account:
            return 0
        for message in store.pending(account):
            body = message["body"]
            if self.crypto is not None:
                peer_key = await self._peer_key(message["peer"])
                if not peer_key:
                    raise CloudError("الطرف الآخر لم يفعّل التشفير بعد")
                body = encrypt_message(self.crypto.private_key, peer_key, body)
            await self.rpc("send_message", message_id=message["id"],
                           peer_id=message["peer"], message_body=body)
            store.mark_sent(account, message["id"])
        messages = await self.rpc("inbox")
        self.last_received = []
        for message in messages:
            self.last_received.append(message)
            body = message["body"]
            if self.crypto is not None and is_encrypted(body):
                try:
                    peer_key = await self._peer_key(message["sender_id"])
                    if not peer_key:
                        raise CryptoError("missing peer key")
                    body = decrypt_message(self.crypto.private_key, peer_key, body)
                except CryptoError:
                    body = "[رسالة مشفرة تعذر فك تشفيرها على هذا الجهاز]"
            store.receive(account, {**message, "body": body})
            # Never ACK a row that was not durably stored first.
            await self.rpc("ack_message", message_id=message["id"])
        return len(messages)

    async def sync_receipts(self, store) -> int:
        account = self.user_id
        if not account:
            return 0
        statuses = await self.rpc("outbox_status")
        count = 0
        for row in statuses or []:
            if row.get("delivered_at") or row.get("read_at"):
                store.mark_delivery(account, row["id"], row.get("delivered_at"), row.get("read_at"))
                count += 1
        return count

    async def close(self):
        await self.http.aclose()
