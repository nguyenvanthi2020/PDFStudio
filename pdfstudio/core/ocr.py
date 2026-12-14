"""OCR: biến PDF scan thành PDF có lớp chữ tìm kiếm/sao chép được (tiếng Việt).

Dùng Tesseract qua pytesseract. Bộ cài PDF Studio đã kèm sẵn Tesseract và gói 'vie';
khi chạy từ mã nguồn cần cài Tesseract riêng (xem README). Mỗi trang được render thành ảnh, Tesseract tạo một trang PDF
(ảnh + lớp chữ ẩn), rồi trang đó được đặt lại đúng kích thước trang gốc.
"""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Callable

import pymupdf as fitz  # PyMuPDF
from PIL import Image

from ..config import OCR_DPI, OCR_LANG, bundled_tesseract, tesseract_cmd

Progress = Callable[[int, int, str], None]


class OcrUnavailable(RuntimeError):
    pass


def _tess():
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
    return pytesseract


def available_languages() -> list[str]:
    try:
        return sorted(_tess().get_languages(config=""))
    except Exception:
        return []


def check_language(lang: str) -> None:
    langs = set(available_languages())
    missing = [l for l in lang.split("+") if l and l not in langs]
    if missing:
        raise OcrUnavailable(
            f"Tesseract thiếu gói ngôn ngữ: {', '.join(missing)}. "
            "Tải file .traineddata (vd vie.traineddata) vào thư mục tessdata."
        )


def page_has_text(page: fitz.Page, min_chars: int = 20) -> bool:
    return len(page.get_text("text").strip()) >= min_chars


def _render(page: fitz.Page, dpi: int) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, alpha=False, annots=False)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    img.info["dpi"] = (dpi, dpi)
    return img


def ocr_page_text(page: fitz.Page, lang: str = OCR_LANG, dpi: int = OCR_DPI) -> str:
    """Chỉ lấy văn bản (không tạo PDF) – dùng khi cần trích nhanh."""
    t = _tess()
    return t.image_to_string(_render(page, dpi), lang=lang, config=f"--dpi {dpi}")


def ocr_document(src_path: str, dst_path: str, lang: str = OCR_LANG,
                 dpi: int = OCR_DPI, skip_text_pages: bool = True,
                 pages: list[int] | None = None,
                 progress: Progress | None = None,
                 cancelled: Callable[[], bool] | None = None) -> dict:
    """OCR toàn bộ (hoặc một số) trang và ghi ra dst_path.

    Trang đã có chữ (PDF gốc từ Word…) được giữ nguyên nếu skip_text_pages.
    Trả về thống kê {'ocr': n, 'skipped': m}.
    """
    t = _tess()
    check_language(lang)
    src = fitz.open(src_path)
    out = fitz.open()
    stats = {"ocr": 0, "skipped": 0}
    targets = set(pages) if pages is not None else set(range(src.page_count))
    try:
        for i, page in enumerate(src):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(i, src.page_count, f"Trang {i + 1}/{src.page_count}")
            if i not in targets or (skip_text_pages and page_has_text(page)):
                out.insert_pdf(src, from_page=i, to_page=i)
                stats["skipped"] += 1
                continue
            pdf_bytes = t.image_to_pdf_or_hocr(
                _render(page, dpi), lang=lang, extension="pdf",
                config=f"--dpi {dpi}",
            )
            with fitz.open(stream=pdf_bytes, filetype="pdf") as ocr_doc:
                new = out.new_page(width=page.rect.width, height=page.rect.height)
                new.show_pdf_page(new.rect, ocr_doc, 0)
            stats["ocr"] += 1
        if progress:
            progress(src.page_count, src.page_count, "Đang lưu…")
        out.save(dst_path, garbage=3, deflate=True)
    finally:
        out.close()
        src.close()
    return stats
