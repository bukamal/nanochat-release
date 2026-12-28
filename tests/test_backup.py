import pytest

from nanochat.backup import BackupError, create_backup, restore_backup


def test_encrypted_backup_roundtrip(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "nanochat.db").write_bytes(b"db-secret")
    (source / "identity.key").write_text('{"private":"secret"}')
    (source / "nanochat.db.key").write_text("local-key")
    blob = create_backup(source, "password-123")
    assert b"db-secret" not in blob and b"secret" not in blob
    target = tmp_path / "restore"
    restored = restore_backup(blob, "password-123", target)
    assert set(restored) == {"nanochat.db", "identity.key", "nanochat.db.key"}
    assert (target / "nanochat.db").read_bytes() == b"db-secret"
    with pytest.raises(BackupError):
        restore_backup(blob, "wrong-password", target)
    with pytest.raises(BackupError):
        restore_backup(b"bad", "password-123", target)


def test_injected_identity_and_local_key(tmp_path):
    from nanochat.crypto import Identity, generate_identity
    from nanochat.local import LocalStore

    private, public = generate_identity()
    identity = Identity(tmp_path / "identity.key", private_key=private)
    assert identity.public_key == public
    key = b"k" * 32
    store = LocalStore(tmp_path / "db.sqlite", key_bytes=key)
    assert store.raw_key == key
    store.set_setting("x", "y")
    reopened = LocalStore(tmp_path / "db.sqlite", key_bytes=key)
    assert reopened.get_setting("x") == "y"
    reopened.close()
    store.close()
