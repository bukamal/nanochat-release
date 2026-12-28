"""Local media cache accounting and cleanup."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

CACHE_DIRS = ("media", "voice")
DEFAULT_MAX_AGE_DAYS = 7


def directory_size(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    for item in path.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def cache_usage(data_dir: Path | str) -> dict:
    data_dir = Path(data_dir)
    media = directory_size(data_dir / "media")
    voice = directory_size(data_dir / "voice")
    backups = directory_size(data_dir / "backups")
    return {"media": media, "voice": voice, "backups": backups, "total": media + voice}


def cleanup_cache(
    data_dir: Path | str,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    now: float | None = None,
) -> tuple[int, int]:
    data_dir = Path(data_dir)
    cutoff = (now if now is not None else datetime.now(timezone.utc).timestamp()) - max_age_days * 86400
    removed = 0
    freed = 0
    for name in CACHE_DIRS:
        folder = data_dir / name
        if not folder.exists():
            continue
        for item in folder.rglob("*"):
            if not item.is_file():
                continue
            try:
                stat = item.stat()
                if stat.st_mtime >= cutoff:
                    continue
                item.unlink()
                removed += 1
                freed += stat.st_size
            except OSError:
                continue
    return removed, freed


def format_size(size: int) -> str:
    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"
