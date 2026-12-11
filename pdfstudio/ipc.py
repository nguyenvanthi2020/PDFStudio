"""Giao tiếp giữa các lần chạy: lần chạy sau (nhấp đúp file PDF) gửi đường dẫn file
cho cửa sổ PDF Studio đang mở rồi thoát – thuần Python, dễ kiểm thử."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
from pathlib import Path

PROTOCOL = "pdfstudio/1"


def server_name() -> str:
    """Tên kênh riêng cho từng người dùng Windows (không lẫn giữa các tài khoản)."""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    digest = hashlib.sha1(user.encode("utf-8")).hexdigest()[:10]
    return f"PDFStudio-{digest}"


def pdf_args(argv: list[str]) -> list[str]:
    """Lọc các đối số dòng lệnh là file PDF, đổi thành đường dẫn tuyệt đối."""
    out = []
    for a in argv:
        if a.startswith("-"):
            continue
        p = Path(a)
        if p.suffix.lower() == ".pdf":
            out.append(str(p.resolve()))
    return out


def encode(paths: list[str]) -> bytes:
    return (json.dumps({"p": PROTOCOL, "files": paths, "pid": os.getpid()},
                       ensure_ascii=False) + "\n").encode("utf-8")


def decode(data: bytes) -> list[str]:
    """Giải mã tin nhắn; tin không hợp lệ → danh sách rỗng (không bao giờ ném lỗi)."""
    try:
        obj = json.loads(data.decode("utf-8").strip())
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    if not isinstance(obj, dict) or obj.get("p") != PROTOCOL:
        return []
    files = obj.get("files")
    if not isinstance(files, list):
        return []
    return [f for f in files if isinstance(f, str) and f.lower().endswith(".pdf")]
