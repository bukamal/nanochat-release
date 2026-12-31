"""Local PIN app-lock hashing helpers. No plaintext PIN is stored."""

import base64
import hashlib
import hmac
import re
import secrets

PIN_PATTERN = re.compile(r"^\d{4,8}$")
ITERATIONS = 120_000
ALGORITHM = "pbkdf2_sha256"


def validate_pin(pin: str) -> None:
    if not PIN_PATTERN.fullmatch(str(pin or "")):
        raise ValueError("رمز القفل يجب أن يكون من 4 إلى 8 أرقام")


def hash_pin(pin: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    validate_pin(pin)
    salt = salt if salt is not None else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return "{}${}${}${}".format(
        ALGORITHM,
        iterations,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_pin(pin: str, stored: str) -> bool:
    try:
        algorithm, iterations_raw, salt_raw, digest_raw = str(stored or "").split("$", 3)
        if algorithm != ALGORITHM:
            return False
        iterations = int(iterations_raw)
        if iterations < 10_000 or iterations > 1_000_000:
            return False
        salt = base64.b64decode(salt_raw, validate=True)
        expected = base64.b64decode(digest_raw, validate=True)
    except (ValueError, TypeError):
        return False
    if not PIN_PATTERN.fullmatch(str(pin or "")):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)
