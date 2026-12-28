"""End-to-end encryption for text messages (X25519 + AES-256-GCM)."""

import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "v1:"
_INFO = b"nanochat-e2ee-v1"


class CryptoError(Exception):
    pass


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except Exception as exc:
        raise CryptoError("مفتاح أو رسالة مشفرة غير صالحة") from exc


def generate_identity() -> tuple[str, str]:
    private = X25519PrivateKey.generate()
    private_b64 = _b64(private.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()))
    public_b64 = _b64(private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    return private_b64, public_b64


def public_from_private(private_b64: str) -> str:
    try:
        private = X25519PrivateKey.from_private_bytes(_unb64(private_b64))
    except CryptoError:
        raise
    except Exception as exc:
        raise CryptoError("مفتاح خاص غير صالح") from exc
    return _b64(private.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def _shared_key(private_b64: str, peer_public_b64: str) -> bytes:
    try:
        private = X25519PrivateKey.from_private_bytes(_unb64(private_b64))
        peer = X25519PublicKey.from_public_bytes(_unb64(peer_public_b64))
        shared = private.exchange(peer)
    except CryptoError:
        raise
    except Exception as exc:
        raise CryptoError("تعذر إنشاء المفتاح المشترك") from exc
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(shared)


def is_encrypted(body: str) -> bool:
    return isinstance(body, str) and body.startswith(PREFIX)


def encrypt_message(private_b64: str, peer_public_b64: str, plaintext: str) -> str:
    key = _shared_key(private_b64, peer_public_b64)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return PREFIX + _b64(nonce + ciphertext)


def decrypt_message(private_b64: str, peer_public_b64: str, envelope: str) -> str:
    if not is_encrypted(envelope):
        raise CryptoError("الرسالة ليست مشفرة")
    raw = _unb64(envelope[len(PREFIX):])
    if len(raw) < 28:
        raise CryptoError("رسالة مشفرة ناقصة")
    key = _shared_key(private_b64, peer_public_b64)
    try:
        return AESGCM(key).decrypt(raw[:12], raw[12:], None).decode("utf-8")
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise CryptoError("تعذر فك تشفير الرسالة") from exc


class Identity:
    """Device-local identity; the private key never leaves the device."""

    def __init__(self, path: Path, private_key: str | None = None):
        self.path = path
        if private_key:
            try:
                self.private_key = private_key
                self.public_key = public_from_private(private_key)
                return
            except CryptoError:
                pass
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.private_key = data["private"]
            self.public_key = public_from_private(self.private_key)
        except (OSError, ValueError, KeyError, CryptoError):
            self.private_key, self.public_key = generate_identity()
            self._persist()

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.write_text(json.dumps({"private": self.private_key}), encoding="utf-8")
        self.path.chmod(0o600)

    @property
    def fingerprint(self) -> str:
        return self.public_key[:8]
