"""Lưu ảnh xem trước của trang nặng ra đĩa để lần mở sau hiện ngay tức thì.

Ví dụ bản đồ một trang 86 MB gồm hàng chục nghìn đối tượng: lần đầu phải chờ tiến trình vẽ
đọc xong trang (vài giây); từ lần mở thứ hai, ảnh xem trước hiện ngay trong khi ảnh nét được
vẽ lại phía sau. Khoá của ảnh gồm đường dẫn, kích thước, thời điểm sửa file, số trang và trạng
thái lớp – file đổi là ảnh cũ tự mất hiệu lực. Chỉ dùng cho tài liệu chưa sửa.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QImage

MAX_CACHE_MB = 300


def cache_dir() -> Path:
    base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) or \
        os.path.join(os.path.expanduser("~"), ".pdfstudio_cache")
    d = Path(base) / "previews"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_key(path, page: int, layer_states) -> str | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    raw = f"{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}|{page}|{list(layer_states)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def load(key: str | None) -> QImage | None:
    if not key:
        return None
    f = cache_dir() / f"{key}.jpg"
    if not f.is_file():
        return None
    img = QImage(str(f))
    if img.isNull():
        return None
    try:
        os.utime(f, None)            # đánh dấu vừa dùng (để dọn ảnh cũ nhất trước)
    except OSError:
        pass
    return img.convertToFormat(QImage.Format_RGB888)


def save(key: str | None, img: QImage) -> None:
    if not key or img.isNull():
        return
    try:
        d = cache_dir()
        img.save(str(d / f"{key}.jpg"), "JPG", 88)
        _prune(d)
    except Exception:  # noqa: BLE001 – bộ nhớ đệm chỉ để tăng tốc, lỗi thì bỏ qua
        pass


def _prune(d: Path) -> None:
    files = sorted(d.glob("*.jpg"), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    limit = MAX_CACHE_MB * 1024 * 1024
    while files and total > limit:
        f = files.pop(0)
        total -= f.stat().st_size
        f.unlink(missing_ok=True)
