"""Encrypted portable backup for the local database and device identity."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"NANOBACKUP1"
SALT_BYTES = 16
NONCE_BYTES = 12
ITERATIONS = 200_000
BACKUP_FILES = ("nanochat.db", "nanochat.db.key", "identity.key")


class BackupError(Exception):
    pass


def _derive_key(password: str, salt: bytes) -> bytes:
    if not password or len(password) < 8:
        raise BackupError("كلمة مرور النسخة الاحتياطية يجب أن تكون 8 أحرف على الأقل")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def create_backup(data_dir: Path | str, password: str, extra_files: dict[str, bytes] | None = None) -> bytes:
    data_dir = Path(data_dir)
    payload = {"version": 1, "files": {}}
    for name in BACKUP_FILES:
        path = data_dir / name
        if path.is_file():
            payload["files"][name] = base64.b64encode(path.read_bytes()).decode("ascii")
    for name, raw in (extra_files or {}).items():
        if name in BACKUP_FILES and raw:
            payload["files"][name] = base64.b64encode(raw).decode("ascii")
    if "nanochat.db" not in payload["files"]:
        raise BackupError("لا توجد قاعدة بيانات محلية لنسخها")
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    key = _derive_key(password, salt)
    ciphertext = AESGCM(key).encrypt(
        nonce, json.dumps(payload, ensure_ascii=False).encode("utf-8"), None
    )
    return MAGIC + salt + nonce + ciphertext


def restore_backup(blob: bytes, password: str, data_dir: Path | str) -> list[str]:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + SALT_BYTES + NONCE_BYTES + 16:
        raise BackupError("ملف النسخة الاحتياطية غير صالح")
    offset = len(MAGIC)
    salt = blob[offset:offset + SALT_BYTES]
    offset += SALT_BYTES
    nonce = blob[offset:offset + NONCE_BYTES]
    offset += NONCE_BYTES
    ciphertext = blob[offset:]
    key = _derive_key(password, salt)
    try:
        raw = AESGCM(key).decrypt(nonce, ciphertext, None)
    except InvalidTag as exc:
        raise BackupError("كلمة المرور غير صحيحة أو النسخة تالفة") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
        files = payload["files"]
        if not isinstance(files, dict) or "nanochat.db" not in files:
            raise ValueError("bad payload")
    except Exception as exc:
        raise BackupError("محتوى النسخة الاحتياطية غير صالح") from exc
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    restored = []
    for name in BACKUP_FILES:
        if name not in files:
            continue
        target = data_dir / name
        temp = target.with_suffix(target.suffix + ".restore")
        temp.write_bytes(base64.b64decode(files[name]))
        temp.chmod(0o600)
        temp.replace(target)
        restored.append(name)
    return restored
