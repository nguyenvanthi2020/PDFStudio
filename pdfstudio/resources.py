"""Đường dẫn tài nguyên đóng gói kèm ứng dụng (chạy từ mã nguồn hoặc bản .exe)."""

from __future__ import annotations

import sys
from pathlib import Path

MANUAL_NAME = "huong_dan_su_dung.pdf"


def asset_path(name: str) -> Path | None:
    candidates = [Path(__file__).resolve().parent / "assets" / name]
    base = getattr(sys, "_MEIPASS", None)          # PyInstaller
    if base:
        candidates.append(Path(base) / "pdfstudio" / "assets" / name)
    candidates.append(Path(sys.executable).resolve().parent / "assets" / name)
    for p in candidates:
        if p.is_file():
            return p
    return None


def license_path() -> Path | None:
    """Toàn văn giấy phép (file LICENSE ở gốc mã nguồn, hoặc đóng gói kèm .exe)."""
    candidates = [Path(__file__).resolve().parent.parent / "LICENSE"]
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / "LICENSE")
    candidates.append(Path(sys.executable).resolve().parent / "LICENSE")
    for p in candidates:
        if p.is_file():
            return p
    return None


def manual_path() -> Path | None:
    return asset_path(MANUAL_NAME)
