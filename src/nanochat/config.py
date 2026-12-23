"""Client configuration. No server credentials belong here."""

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


@dataclass(frozen=True)
class Settings:
    supabase_url: str = ""
    supabase_key: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)

    def validate(self) -> None:
        if self.supabase_url:
            parsed = urlparse(self.supabase_url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Supabase URL must be HTTPS without embedded credentials")
        if self.supabase_key.startswith("sb_secret_"):
            raise ValueError("Use a publishable key, never a Supabase secret key")

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            os.getenv("NANOCHAT_SUPABASE_URL", "").rstrip("/"),
            os.getenv("NANOCHAT_SUPABASE_KEY", ""),
        )
        settings.validate()
        return settings


def data_directory() -> Path:
    # Flet supplies a private, writable application directory on packaged mobile apps.
    base = os.getenv("NANOCHAT_DATA_DIR") or os.getenv("FLET_APP_STORAGE_DATA")
    path = Path(base) if base else Path.home() / ".local" / "share" / "nanochat"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path
