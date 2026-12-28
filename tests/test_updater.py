import io
import json

from nanochat import updater


def _release(tag, assets):
    return {"tag_name": tag, "draft": False, "prerelease": False, "assets": assets,
            "body": "notes", "published_at": "2026-12-28T00:00:00Z", "html_url": "https://example"}


def test_version_comparison():
    assert updater.is_newer("v0.4.0", "0.3.22")
    assert updater.is_newer("0.3.23", "0.3.22")
    assert not updater.is_newer("0.3.22", "0.3.22")
    assert not updater.is_newer("0.3.9", "0.3.22")


def test_android_release_finds_newer_asset():
    releases = [
        _release("apk-run50", [{"name": "app-release.apk", "state": "uploaded",
                                "digest": "sha256:" + "a" * 64, "size": 10,
                                "browser_download_url": "https://example/app.apk"}]),
        _release("v0.3.23", [{"name": "NanoChat.apk", "state": "uploaded",
                              "digest": "sha256:" + "b" * 64, "size": 123,
                              "browser_download_url": "https://example/nano.apk"}]),
        _release("v0.3.22", [{"name": "NanoChat.apk", "state": "uploaded",
                              "digest": "sha256:" + "c" * 64, "size": 100,
                              "browser_download_url": "https://example/old.apk"}]),
    ]
    info = updater.android_release("0.3.22", opener=lambda *_a, **_k: io.BytesIO(
        json.dumps(releases).encode()
    ))
    assert info is not None
    assert info.version == "0.3.23"
    assert info.sha256 == "b" * 64
    assert info.filename == "NanoChat.apk"


def test_android_release_uses_manifest_when_digest_missing():
    releases = [_release("v0.3.24", [
        {"name": "NanoChat.apk", "state": "uploaded", "digest": None, "size": 10,
         "browser_download_url": "https://example/nano.apk"},
        {"name": "update.json", "state": "uploaded",
         "browser_download_url": "https://example/update.json"},
    ])]
    manifest = json.dumps({"version": "0.3.24", "sha256": "d" * 64, "size": 10}).encode()
    def opener(request, timeout=20):
        if "update.json" in request.full_url:
            return io.BytesIO(manifest)
        return io.BytesIO(json.dumps(releases).encode())
    info = updater.android_release("0.3.23", opener=opener)
    assert info is not None and info.version == "0.3.24"
    assert info.sha256 == "d" * 64


def test_download_and_verify(tmp_path):
    data = b"apk-bytes" * 100
    info = updater.UpdateInfo(
        version="0.3.23", download_url="https://example/nano.apk",
        sha256=updater.hashlib.sha256(data).hexdigest(), size=len(data),
        filename="NanoChat.apk",
    )
    progress = []
    path = updater.download_update(info, tmp_path, opener=lambda *_a, **_k: io.BytesIO(data),
                                   on_progress=lambda done, total: progress.append((done, total)))
    assert path.read_bytes() == data
    assert progress[-1] == (len(data), len(data))
    assert updater.verify_android_update(path, info)
    bad = updater.UpdateInfo(**{**info.__dict__, "sha256": "0" * 64})
    assert not updater.verify_android_update(path, bad)
