import pytest

from nanochat.lock import hash_pin, validate_pin, verify_pin


def test_pin_hash_and_verify():
    stored = hash_pin("1234", salt=b"0123456789abcdef", iterations=10_000)
    assert stored.startswith("pbkdf2_sha256$10000$")
    assert verify_pin("1234", stored) is True
    assert verify_pin("1235", stored) is False
    assert verify_pin("", stored) is False
    assert "1234" not in stored


def test_pin_validation_and_corrupt_hashes():
    for value in ("123", "123456789", "12ab", ""):
        with pytest.raises(ValueError):
            validate_pin(value)
    validate_pin("12345678")
    assert verify_pin("1234", "not-a-hash") is False
    assert verify_pin("1234", "pbkdf2_sha256$999$abc$def") is False
