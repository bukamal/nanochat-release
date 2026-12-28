"""In-app Android updates from the public nanochat-release repository."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

GITHUB_REPO = "bukamal/nanochat-release"
RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases?per_page=30"
USER_AGENT = "NanoChatUpdater/1.0 (+https://github.com/bukamal/nanochat)"
APK_NAMES = ("NanoChat.apk", "app-release.apk")
CHUNK = 256 * 1024


class UpdaterError(Exception):
    pass


class UpdaterHTTPError(UpdaterError):
    def __init__(self, status: int, message: str | None = None):
        self.status = int(status)
        super().__init__(message or f"HTTP {status}")


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    sha256: str
    size: int = 0
    filename: str = "NanoChat.apk"
    notes: str = ""
    published_at: str = ""
    page_url: str = ""


def version_tuple(value: str) -> tuple[int, ...]:
    text = str(value or "").strip().lstrip("vV")
    parts = []
    for chunk in text.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) or (0,)


def is_newer(latest: str, current: str) -> bool:
    a, b = version_tuple(latest), version_tuple(current)
    length = max(len(a), len(b))
    a += (0,) * (length - len(a))
    b += (0,) * (length - len(b))
    return a > b


def _fetch(url: str, *, timeout: float = 20.0, accept: str = "application/vnd.github+json", opener=None) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    open_fn = opener or urlopen
    try:
        with open_fn(request, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        raise UpdaterHTTPError(exc.code, f"HTTP {exc.code}") from exc
    except Exception as exc:
        raise UpdaterError(f"تعذّر الاتصال بخادم التحديثات: {exc}") from exc


def android_release(current: str, *, timeout: float = 20.0, opener=None) -> UpdateInfo | None:
    raw = _fetch(RELEASES_API, timeout=timeout, opener=opener)
    try:
        releases = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise UpdaterError("استجابة GitHub غير صالحة") from exc
    if not isinstance(releases, list):
        raise UpdaterError("استجابة GitHub غير صالحة")
    candidates = []
    for release in releases:
        tag = str(release.get("tag_name") or "")
        if release.get("draft") or release.get("prerelease"):
            continue
        if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
            continue
        candidates.append(release)
    if not candidates:
        return None
    candidates.sort(key=lambda item: version_tuple(str(item.get("tag_name") or "")), reverse=True)
    release = candidates[0]
    version = str(release.get("tag_name")).lstrip("v")
    if not is_newer(version, current):
        return None
    assets = release.get("assets") or []
    for name in APK_NAMES:
        for asset in assets:
            if str(asset.get("name") or "") != name or asset.get("state") != "uploaded":
                continue
            download_url = str(asset.get("browser_download_url") or "")
            digest = str(asset.get("digest") or "")
            if digest.startswith("sha256:") and len(digest) == 71:
                return UpdateInfo(
                    version=version,
                    download_url=download_url,
                    sha256=digest.removeprefix("sha256:").lower(),
                    size=int(asset.get("size") or 0),
                    filename="NanoChat.apk",
                    notes=str(release.get("body") or ""),
                    published_at=str(release.get("published_at") or ""),
                    page_url=str(release.get("html_url") or ""),
                )
            manifest_asset = next(
                (item for item in assets if str(item.get("name") or "") == "update.json"),
                None,
            )
            if manifest_asset is None:
                raise UpdaterError("ملف APK لا يحتوي بصمة SHA-256")
            raw_manifest = _fetch(
                str(manifest_asset.get("browser_download_url") or ""),
                timeout=timeout,
                accept="application/json",
                opener=opener,
            )
            try:
                manifest = json.loads(raw_manifest.decode("utf-8"))
                sha = str(manifest.get("sha256") or "").strip().lower()
                if len(sha) != 64:
                    raise ValueError("bad sha")
                return UpdateInfo(
                    version=version,
                    download_url=download_url,
                    sha256=sha,
                    size=int(manifest.get("size") or asset.get("size") or 0),
                    filename="NanoChat.apk",
                    notes=str(manifest.get("notes") or release.get("body") or ""),
                    published_at=str(release.get("published_at") or ""),
                    page_url=str(release.get("html_url") or ""),
                )
            except Exception as exc:
                raise UpdaterError("ملف التحقق update.json غير صالح") from exc
    raise UpdaterError("لم يُنشر ملف APK لهذا الإصدار بعد")


def sha256_file(path: Path, *, chunk_size: int = CHUNK) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_android_update(path: Path, info: UpdateInfo) -> bool:
    path = Path(path)
    if not path.is_file() or not re.fullmatch(r"[0-9a-fA-F]{64}", info.sha256 or ""):
        return False
    if info.size and path.stat().st_size != info.size:
        return False
    return sha256_file(path) == info.sha256.lower()


def download_update(
    info: UpdateInfo,
    dest_dir: Path | str,
    *,
    on_progress=None,
    cancel=None,
    timeout: float = 60.0,
    opener=None,
) -> Path:
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / (info.filename or "NanoChat.apk")
    partial = target.with_suffix(target.suffix + ".part")
    request = Request(info.download_url, headers={"User-Agent": USER_AGENT})
    open_fn = opener or urlopen
    total = info.size or 0
    done = 0
    try:
        with open_fn(request, timeout=timeout) as response, open(partial, "wb") as handle:
            while True:
                if cancel is not None and cancel():
                    raise UpdaterError("أُلغي التنزيل")
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
        if done == 0:
            raise UpdaterError("الملف المُنزَّل فارغ")
        partial.replace(target)
        return target
    except UpdaterError:
        partial.unlink(missing_ok=True)
        raise
    except Exception as exc:
        partial.unlink(missing_ok=True)
        raise UpdaterError(f"فشل التنزيل: {exc}") from exc
