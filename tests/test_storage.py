import os

from nanochat.storage import cache_usage, cleanup_cache, format_size


def test_cache_cleanup_respects_age(tmp_path):
    media = tmp_path / "media"
    voice = tmp_path / "voice"
    media.mkdir()
    voice.mkdir()
    old = media / "old.bin"
    fresh = voice / "fresh.bin"
    old.write_bytes(b"x" * 100)
    fresh.write_bytes(b"y" * 50)
    old_time = 1_700_000_000
    os.utime(old, (old_time, old_time))
    os.utime(fresh, (old_time + 30 * 86400, old_time + 30 * 86400))
    usage = cache_usage(tmp_path)
    assert usage["total"] == 150
    removed, freed = cleanup_cache(tmp_path, 7, now=old_time + 8 * 86400)
    assert (removed, freed) == (1, 100)
    assert not old.exists() and fresh.exists()
    assert format_size(1536) == "1.5 KB"
