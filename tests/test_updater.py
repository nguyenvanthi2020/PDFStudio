"""Kiểm tra cập nhật từ GitHub (không cần mạng: dùng file:// thay cho máy chủ)."""
import hashlib
import json
from pathlib import Path

import pytest

from pdfstudio.core import updater as up


def _release(tmp_path: Path, tag="v9.0.0", payload=b"MZ fake installer" * 1000, digest=True, **kw):
    exe = tmp_path / f"PDFStudio_Setup_{tag.lstrip('v')}.exe"
    exe.write_bytes(payload)
    asset = {"name": exe.name, "browser_download_url": exe.as_uri(), "size": len(payload)}
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(payload).hexdigest()
    data = {"tag_name": tag, "name": f"PDF Studio {tag}", "body": "## Mới\n- PowerPoint",
            "html_url": "https://github.com/x/y/releases/tag/" + tag, "draft": False,
            "prerelease": False, "published_at": "2026-12-20T01:02:03Z",
            "assets": [{"name": "Source.zip", "browser_download_url": "x", "size": 1}, asset]}
    data.update(kw)
    api = tmp_path / "latest.json"
    api.write_text(json.dumps(data), encoding="utf-8")
    return api.as_uri(), payload


def test_versions():
    assert up.parse_version("v1.2") == (1, 2, 0)
    assert up.parse_version("1.10.0-beta") == (1, 10, 0)
    assert up.is_newer("v1.10.0", "1.9.9")
    assert not up.is_newer("1.1.0", "1.1.0")
    assert not up.is_newer("v1.0.1", "1.1.0")


def test_parse_release(tmp_path):
    url, payload = _release(tmp_path)
    rel = up.fetch_latest(url)
    assert rel.version == "9.0.0" and rel.asset_name == "PDFStudio_Setup_9.0.0.exe"
    assert rel.size == len(payload) and len(rel.sha256) == 64 and rel.published == "2026-12-20"
    assert up.check("1.1.0", url) is not None
    assert up.check("9.0.0", url) is None


def test_prerelease_and_no_asset(tmp_path):
    url, _ = _release(tmp_path, prerelease=True)
    assert up.fetch_latest(url) is None
    rel = up.release_from_json({"tag_name": "v2.0.0", "assets": []})
    assert rel and not rel.installable


def test_download_ok_and_tampered(tmp_path):
    url, payload = _release(tmp_path / "srv" if (tmp_path / "srv").mkdir() is None else tmp_path)
    rel = up.fetch_latest(url)
    seen = []
    path = up.download(rel, tmp_path / "dl", progress=lambda *a: seen.append(a))
    assert Path(path).read_bytes() == payload and seen
    rel.sha256 = "0" * 64
    with pytest.raises(RuntimeError, match="SHA-256"):
        up.download(rel, tmp_path / "dl2")
    assert not any((tmp_path / "dl2").iterdir())       # không để lại file .part
    with pytest.raises(InterruptedError):
        up.download(up.fetch_latest(url), tmp_path / "dl3", cancelled=lambda: True)


def test_network_error_message(tmp_path):
    with pytest.raises(RuntimeError, match="Không kết nối"):
        up.fetch_latest((tmp_path / "khong_co.json").as_uri())
