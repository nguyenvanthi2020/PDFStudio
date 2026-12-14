"""Cấu hình chung: font tiếng Việt, đường dẫn Tesseract, giới hạn hoàn tác."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# Số bước hoàn tác tối đa (mỗi bước lưu một bản chụp của tài liệu trong RAM)
MAX_UNDO = 20
# Tổng bộ nhớ tối đa cho các bước hoàn tác/làm lại (MB). File 200 MB → chỉ giữ ~3 bước.
UNDO_BUDGET_MB = int(os.environ.get("PDFSTUDIO_UNDO_MB", "700"))

# Độ phân giải mặc định khi OCR
OCR_DPI = 300
OCR_LANG = "vie+eng"

# Font Unicode có đủ dấu tiếng Việt, tìm theo thứ tự ưu tiên
_FONT_CANDIDATES = {
    "win32": [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\times.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ],
    "darwin": [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ],
    "linux": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ],
}

_BOLD_CANDIDATES = {
    "win32": [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\timesbd.ttf"],
    "darwin": ["/System/Library/Fonts/Supplemental/Arial Bold.ttf"],
    "linux": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def _platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def _first_existing(paths: list[str]) -> str | None:
    for p in paths:
        if Path(p).is_file():
            return p
    return None


def vietnamese_font(bold: bool = False) -> str | None:
    """Trả về đường dẫn file font hỗ trợ tiếng Việt, hoặc None nếu không tìm thấy.

    Có thể ép dùng font riêng bằng biến môi trường PDFSTUDIO_FONT / PDFSTUDIO_FONT_BOLD.
    """
    env = os.environ.get("PDFSTUDIO_FONT_BOLD" if bold else "PDFSTUDIO_FONT")
    if env and Path(env).is_file():
        return env
    table = _BOLD_CANDIDATES if bold else _FONT_CANDIDATES
    found = _first_existing(table.get(_platform_key(), []))
    if found is None and bold:
        return vietnamese_font(bold=False)
    return found


def app_dir() -> Path:
    """Thư mục chứa PDFStudio.exe (bản cài) hoặc gốc mã nguồn (khi chạy main.py)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_tesseract() -> Path | None:
    """Tesseract đóng gói sẵn trong thư mục cài đặt (<app>\\tesseract\\tesseract.exe)."""
    exe = app_dir() / "tesseract" / ("tesseract.exe" if sys.platform.startswith("win") else "tesseract")
    return exe if exe.is_file() else None


def tesseract_cmd() -> str | None:
    """Tìm tesseract: biến môi trường TESSERACT_CMD → bản đóng gói sẵn → bản cài trên máy."""
    env = os.environ.get("TESSERACT_CMD")
    if env and Path(env).is_file():
        return env
    bundled = bundled_tesseract()
    if bundled:
        return str(bundled)
    found = shutil.which("tesseract")
    if found:
        return found
    for p in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        "/opt/homebrew/bin/tesseract",
        "/usr/local/bin/tesseract",
    ):
        if Path(p).is_file():
            return p
    return None
