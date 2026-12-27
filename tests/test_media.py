import asyncio
import json
import time

import httpx
import pytest

from nanochat.cloud import SupabaseAPI
from nanochat.config import Settings
from nanochat.crypto import CryptoError
from nanochat.media import decrypt_media, encrypt_media


def test_media_roundtrip_and_tamper_failure():
    original = b"image-bytes" * 100
    blob, key = encrypt_media(original)
    assert blob != original
    assert "image-bytes" not in blob.decode("latin1")
    assert decrypt_media(blob, key) == original
    with pytest.raises(CryptoError):
        decrypt_media(blob[:-1] + bytes([blob[-1] ^ 1]), key)
    with pytest.raises(CryptoError):
        decrypt_media(blob, "not-a-key")
    with pytest.raises(CryptoError):
        encrypt_media(b"")


def test_storage_upload_download_and_media_rpc():
    calls = []

    def transport(request):
        calls.append((request.method, request.url.path, dict(request.headers)))
        if request.url.path.startswith("/storage/v1/object/nanochat-media/"):
            if request.method == "POST":
                assert request.headers["Content-Type"] == "application/octet-stream"
                assert request.headers["x-upsert"] == "false"
                assert request.content == b"ciphertext"
                return httpx.Response(200, json={"Key": "nanochat-media/alice/m1.bin"})
            if request.method == "GET":
                assert request.headers["Authorization"] == "Bearer access"
                return httpx.Response(200, content=b"ciphertext")
        if request.url.path == "/rest/v1/rpc/create_media":
            body = json.loads(request.content)
            assert body["media_id"] == "m1"
            assert body["recipient_id"] == "bob"
            assert body["storage_path"] == "alice/m1.bin"
            return httpx.Response(204)
        raise AssertionError(request.url.path)

    async def scenario():
        api = SupabaseAPI(Settings("https://example.supabase.co", "public"), httpx.MockTransport(transport))
        api.session = {"user": {"id": "alice"}, "access_token": "access"}
        api.expires_at = time.time() + 3600
        await api.upload_media("alice/m1.bin", b"ciphertext")
        assert await api.download_media("alice/m1.bin") == b"ciphertext"
        await api.rpc(
            "create_media", media_id="m1", recipient_id="bob",
            storage_path="alice/m1.bin", size_bytes=10, content_type="image/png", duration_ms=None,
        )
        await api.close()

    asyncio.run(scenario())
    assert any(method == "POST" and "/storage/v1/object/" in path for method, path, _ in calls)
    assert any(method == "GET" and "/storage/v1/object/" in path for method, path, _ in calls)
