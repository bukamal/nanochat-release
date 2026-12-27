"""Client-side AES-256-GCM encryption for temporary media blobs."""

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nanochat.crypto import CryptoError

MAX_MEDIA_BYTES = 10 * 1024 * 1024


def encrypt_media(data: bytes) -> tuple[bytes, str]:
    if not data:
        raise CryptoError("الملف فارغ")
    if len(data) > MAX_MEDIA_BYTES:
        raise CryptoError("حجم الملف أكبر من 10 ميغابايت")
    key = os.urandom(32)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, data, None)
    return nonce + ciphertext, base64.b64encode(key).decode("ascii")


def decrypt_media(blob: bytes, key_b64: str) -> bytes:
    try:
        key = base64.b64decode(key_b64, validate=True)
        if len(key) != 32:
            raise ValueError("bad key length")
    except (ValueError, binascii.Error) as exc:
        raise CryptoError("مفتاح الملف غير صالح") from exc
    if len(blob) < 28:
        raise CryptoError("الملف المشفر ناقص")
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], None)
    except (InvalidTag, ValueError) as exc:
        raise CryptoError("تعذر فك تشفير الملف") from exc
