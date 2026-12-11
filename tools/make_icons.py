"""Tạo assets/app.ico và assets/pdf_document.ico từ biểu tượng SVG trong pdfstudio/icons_svg.py.

Chạy lại khi sửa biểu tượng:  python tools/make_icons.py
Mỗi cỡ được vẽ riêng (bản giản lược cho ≤ 32 px) rồi ghép thành một file .ico (ảnh PNG bên trong).
Dùng rsvg-convert nếu có, nếu không dùng PySide6 (QtSvg).
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pdfstudio import icons_svg as I  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def render_png(svg: str, px: int) -> bytes:
    if shutil.which("rsvg-convert"):
        return subprocess.run(["rsvg-convert", "-w", str(px), "-h", str(px)],
                              input=svg.encode(), capture_output=True, check=True).stdout
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    QGuiApplication.instance() or QGuiApplication([])
    img = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, px, px))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def write_ico(path: Path, large: str, small: str) -> None:
    images = [(s, render_png(small if s <= 32 else large, s)) for s in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, data in images:
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    path.write_bytes(header + entries + blobs)
    print(f"{path.relative_to(ROOT)}: {len(images)} cỡ, {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    assets = ROOT / "assets"
    write_ico(assets / "app.ico", I.APP_ICON, I.APP_ICON_SMALL)
    write_ico(assets / "pdf_document.ico", I.DOC_ICON, I.DOC_ICON_SMALL)
    (assets / "app_256.png").write_bytes(render_png(I.APP_ICON, 256))
