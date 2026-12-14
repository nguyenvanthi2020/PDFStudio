"""Kiểm tra và tải bản cập nhật PDF Studio từ GitHub Releases.

Không phụ thuộc Qt: phần giao diện nằm ở ui/update_dialog.py.

Quy ước phát hành (để tự cập nhật hoạt động):
  • Tag dạng v1.2.0 (hoặc 1.2.0), không đánh dấu Pre-release.
  • Đính kèm bộ cài PDFStudio_Setup_<phiên bản>.exe vào Release.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import __version__

REPO = "nguyenvanthi2020/PDFStudio"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ASSET_RE = re.compile(r"^PDFStudio_Setup_.*\.exe$", re.I)
CHECK_INTERVAL_H = 1          # kiểm tra mỗi lần mở, nhưng không quá 1 lần/giờ

# Tham số chạy bộ cài Inno Setup khi cập nhật: chạy im lặng, chỉ hiện thanh tiến trình,
# đóng hẳn mọi PDF Studio còn chạy; [Run] … Check: WizardSilent trong PDFStudio.iss mở lại ứng dụng.
INSTALLER_ARGS = ["/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                  "/FORCECLOSEAPPLICATIONS"]

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]


@dataclass
class Release:
    version: str
    tag: str
    name: str
    notes: str
    page_url: str
    asset_name: str = ""
    asset_url: str = ""
    size: int = 0
    sha256: str = ""
    published: str = ""

    @property
    def installable(self) -> bool:
        return bool(self.asset_url)


# ------------------------------------------------------------------ so sánh phiên bản
def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.0' → (1, 2, 0); '1.10' → (1, 10, 0); phần sau dấu '-' hoặc '+' bị bỏ."""
    text = (text or "").strip().lstrip("vV")
    text = re.split(r"[-+ ]", text, maxsplit=1)[0]
    nums = []
    for part in text.split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        nums.append(int(m.group()))
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


# ------------------------------------------------------------------ đọc thông tin Release
def release_from_json(data: dict) -> Release | None:
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = str(data.get("tag_name") or "")
    if not tag or parse_version(tag) == (0, 0, 0):
        return None
    rel = Release(
        version=".".join(map(str, parse_version(tag))),
        tag=tag,
        name=str(data.get("name") or tag),
        notes=str(data.get("body") or ""),
        page_url=str(data.get("html_url") or RELEASES_PAGE),
        published=str(data.get("published_at") or "")[:10],
    )
    assets = [a for a in data.get("assets") or [] if isinstance(a, dict)]
    pick = next((a for a in assets if ASSET_RE.match(str(a.get("name", "")))), None)
    if pick is None:
        pick = next((a for a in assets if str(a.get("name", "")).lower().endswith(".exe")), None)
    if pick:
        rel.asset_name = str(pick.get("name"))
        rel.asset_url = str(pick.get("browser_download_url") or "")
        rel.size = int(pick.get("size") or 0)
        digest = str(pick.get("digest") or "")          # GitHub: "sha256:<hex>"
        if digest.lower().startswith("sha256:"):
            rel.sha256 = digest.split(":", 1)[1].lower()
    return rel


def _open(url: str, timeout: float):
    req = urllib.request.Request(url, headers={
        "User-Agent": f"PDFStudio/{__version__}",
        "Accept": "application/vnd.github+json",
    })
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 – chỉ https/file nội bộ


def fetch_latest(url: str = API_LATEST, timeout: float = 10) -> Release | None:
    try:
        with _open(url, timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:          # chưa có Release nào
            return None
        if e.code == 403:
            raise RuntimeError("GitHub tạm giới hạn số lần kiểm tra. Vui lòng thử lại sau.") from e
        raise RuntimeError(f"GitHub trả lỗi {e.code}.") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError("Không kết nối được tới GitHub. Kiểm tra kết nối mạng.") from e
    return release_from_json(data)


def check(current: str = __version__, url: str = API_LATEST, timeout: float = 10) -> Release | None:
    """Release mới hơn bản đang chạy, hoặc None nếu đã là bản mới nhất."""
    rel = fetch_latest(url, timeout)
    return rel if rel and is_newer(rel.version, current) else None


# ------------------------------------------------------------------ tải bộ cài
def download(rel: Release, dest_dir: str | os.PathLike, progress: Progress | None = None,
             cancelled: Cancelled | None = None, timeout: float = 30) -> str:
    if not rel.asset_url:
        raise RuntimeError("Bản phát hành này không có bộ cài .exe đính kèm.")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / (rel.asset_name or f"PDFStudio_Setup_{rel.version}.exe")
    part = final.with_name(final.name + ".part")
    h = hashlib.sha256()
    got = 0
    try:
        with _open(rel.asset_url, timeout) as r, open(part, "wb") as f:
            total = rel.size or int(r.headers.get("Content-Length") or 0)
            while True:
                if cancelled and cancelled():
                    raise InterruptedError("Đã huỷ")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got // 1024, max(total // 1024, 1),
                             f"Đang tải {rel.asset_name}: {got / 1048576:.1f}"
                             + (f" / {total / 1048576:.1f} MB" if total else " MB"))
        if rel.size and got != rel.size:
            raise RuntimeError(f"Tải chưa đủ ({got} / {rel.size} byte). Vui lòng thử lại.")
        if rel.sha256 and h.hexdigest() != rel.sha256:
            raise RuntimeError("Bộ cài tải về không khớp mã kiểm tra SHA-256, đã huỷ để an toàn.")
        if final.exists():
            final.unlink()
        part.rename(final)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return str(final)


# ------------------------------------------------------------------ cài đặt
def can_self_install() -> bool:
    """Chỉ bản đã cài bằng bộ cài (PyInstaller, Windows) mới tự cài đè được."""
    return sys.platform.startswith("win") and bool(getattr(sys, "frozen", False))


def launch_installer(path: str) -> None:
    """Chạy bộ cài ở tiến trình tách rời; gọi ngay trước khi thoát ứng dụng."""
    import subprocess
    flags = 0
    if sys.platform.startswith("win"):
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([path, *INSTALLER_ARGS], creationflags=flags, close_fds=True)  # noqa: S603
