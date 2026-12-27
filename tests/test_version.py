import json
import tomllib
from pathlib import Path

from nanochat import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_versions_are_unified():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((ROOT / "cloudflare" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "cloudflare" / "package-lock.json").read_text(encoding="utf-8"))
    assert __version__ == pyproject["project"]["version"]
    assert __version__ == package["version"]
    assert __version__ == lock["version"]
    assert __version__ == lock["packages"][""]["version"]
    assert f"`{__version__}`" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert __version__ in (ROOT / "docs" / "VERIFICATION_AR.md").read_text(encoding="utf-8")
    assert __version__ in (ROOT / "docs" / "ARCHITECTURE_AR.md").read_text(encoding="utf-8")
