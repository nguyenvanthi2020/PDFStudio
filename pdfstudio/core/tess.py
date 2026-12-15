"""Gọi Tesseract (qua pytesseract) – dùng chung cho OCR; không phụ thuộc PyMuPDF/Qt."""

from __future__ import annotations

import os
from pathlib import Path

from ..config import bundled_tesseract, tesseract_cmd


class OcrUnavailable(RuntimeError):
    pass


def tess():
    try:
        import pytesseract
    except ImportError as e:  # pragma: no cover
        raise OcrUnavailable("Chưa cài pytesseract: pip install pytesseract") from e
    cmd = tesseract_cmd()
    if not cmd:
        raise OcrUnavailable(
            "Không tìm thấy Tesseract. Cài từ https://github.com/UB-Mannheim/tesseract/wiki "
            "(chọn thêm ngôn ngữ Vietnamese) hoặc đặt biến môi trường TESSERACT_CMD."
        )
    pytesseract.pytesseract.tesseract_cmd = cmd
    bundled = bundled_tesseract()
    if bundled and Path(cmd) == bundled:
        # Bản đóng gói: dùng đúng tessdata của nó, không lẫn với TESSDATA_PREFIX của bản cài khác
        os.environ["TESSDATA_PREFIX"] = str(bundled.parent / "tessdata")
    return pytesseract
