"""Danh sách tệp mở gần đây (không phụ thuộc Qt để kiểm thử được).

Đường dẫn được chuẩn hoá thành đường dẫn tuyệt đối; trên Windows so sánh không phân
biệt hoa/thường để "D:\\A.pdf" và "d:\\a.pdf" chỉ là một mục.
"""

from __future__ import annotations

import os
from pathlib import Path

MAX_RECENT = 15


def _norm(path: str) -> str:
    try:
        return str(Path(path).expanduser().resolve())
    except OSError:
        return str(Path(path).expanduser().absolute())


def _key(path: str) -> str:
    return os.path.normcase(_norm(path))


class RecentFiles:
    """Danh sách mới nhất ở đầu, không trùng, tối đa `limit` mục."""

    def __init__(self, items: list[str] | None = None, limit: int = MAX_RECENT) -> None:
        self.limit = max(1, limit)
        self._items: list[str] = []
        for p in reversed(list(items or [])):
            if isinstance(p, str) and p.strip():
                self.add(p)

    @property
    def items(self) -> list[str]:
        return list(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def add(self, path: str) -> None:
        self.remove(path)
        self._items.insert(0, _norm(path))
        del self._items[self.limit:]

    def remove(self, path: str) -> bool:
        k = _key(path)
        before = len(self._items)
        self._items = [p for p in self._items if _key(p) != k]
        return len(self._items) != before

    def clear(self) -> None:
        self._items.clear()

    def prune_missing(self) -> list[str]:
        """Bỏ các tệp không còn tồn tại; trả về danh sách đã bỏ."""
        gone = [p for p in self._items if not Path(p).is_file()]
        self._items = [p for p in self._items if p not in gone]
        return gone


def menu_label(index: int, path: str, max_len: int = 70) -> str:
    """Nhãn menu: '&1  ten_file.pdf  —  D:\\...\\thu_muc' (rút gọn phần thư mục)."""
    p = Path(path)
    folder = str(p.parent)
    room = max(10, max_len - len(p.name))
    if len(folder) > room:
        keep = room - 1
        folder = folder[: keep // 2] + "…" + folder[-(keep - keep // 2):]
    num = f"&{index}" if index < 10 else ("1&0" if index == 10 else str(index))
    return f"{num}  {p.name.replace('&', '&&')}   —   {folder.replace('&', '&&')}"
