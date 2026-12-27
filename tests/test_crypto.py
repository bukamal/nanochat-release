import pytest

from nanochat.crypto import (
    CryptoError, Identity, decrypt_message, encrypt_message, generate_identity, is_encrypted,
    public_from_private,
)


def test_roundtrip_both_directions():
    a_priv, a_pub = generate_identity()
    b_priv, b_pub = generate_identity()
    assert public_from_private(a_priv) == a_pub
    sealed = encrypt_message(a_priv, b_pub, "مرحباً يا صديقي 🔐")
    assert is_encrypted(sealed) and "مرحباً" not in sealed
    assert decrypt_message(b_priv, a_pub, sealed) == "مرحباً يا صديقي 🔐"
    reply = encrypt_message(b_priv, a_pub, "أهلاً بك!")
    assert decrypt_message(a_priv, b_pub, reply) == "أهلاً بك!"


def test_tampering_and_wrong_keys_fail():
    a_priv, a_pub = generate_identity()
    b_priv, b_pub = generate_identity()
    c_priv, _ = generate_identity()
    sealed = encrypt_message(a_priv, b_pub, "secret")
    with pytest.raises(CryptoError):
        decrypt_message(c_priv, a_pub, sealed)
    tampered = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")
    with pytest.raises(CryptoError):
        decrypt_message(b_priv, a_pub, tampered)
    with pytest.raises(CryptoError):
        decrypt_message(b_priv, a_pub, "plain text")


def test_identity_persists_private_key(tmp_path):
    path = tmp_path / "identity.key"
    first = Identity(path)
    second = Identity(path)
    assert first.public_key == second.public_key
    assert path.stat().st_size > 0
    assert (path.stat().st_mode & 0o777) == 0o600
    assert first.fingerprint == first.public_key[:8]
