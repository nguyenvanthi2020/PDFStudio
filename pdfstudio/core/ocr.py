"""OCR: biến PDF scan thành PDF có lớp chữ tìm kiếm/sao chép được (tiếng Việt).

Dùng Tesseract qua pytesseract. Bộ cài PDF Studio đã kèm sẵn Tesseract và gói 'vie';
khi chạy từ mã nguồn cần cài Tesseract riêng (xem README). Mỗi trang được render thành ảnh, Tesseract tạo một trang PDF
(ảnh + lớp chữ ẩn), rồi trang đó được đặt lại đúng kích thước trang gốc.
"""

from __future__ import annotations

import io
from typing import Callable

import pymupdf as fitz  # PyMuPDF
from PIL import Image

from ..config import OCR_DPI, OCR_LANG
from .tess import OcrUnavailable, tess

Progress = Callable[[int, int, str], None]


def _tess():
    return tess()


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


def _map_back(x: float, y: float, rot: int, w: float, h: float) -> tuple[float, float]:
    """Điểm (x, y) trên trang đã xoay rot độ (ngược chiều kim đồng hồ, như PIL) → điểm trên trang
    gốc kích thước w × h (cùng đơn vị)."""
    if rot == 90:
        return w - y, x
    if rot == 270:
        return y, h - x
    if rot == 180:
        return w - x, h - y
    return x, y


def _probe_word(doc: fitz.Document):
    words = [wd for wd in doc[0].get_text("words") if len(wd[4]) >= 4 and wd[4].isalnum()]
    return max(words, key=lambda wd: len(wd[4])) if words else None


def _overlay_text(target: fitz.Page, ocr_doc: fitz.Document, rot: int) -> None:
    """Đặt lớp chữ ẩn (trang PDF chỉ có chữ của Tesseract) lên trang gốc, xoay về đúng chiều.

    Chiều xoay của show_pdf_page được kiểm chứng bằng vị trí một từ mẫu: thử cả hai chiều,
    giữ chiều cho từ mẫu nằm đúng chỗ."""
    if rot == 0:
        target.show_pdf_page(target.rect, ocr_doc, 0, overlay=True)
        return
    probe = _probe_word(ocr_doc)
    w, h = target.rect.width, target.rect.height
    cands = [rot, (360 - rot) % 360] if rot in (90, 270) else [rot]
    best, best_d = cands[0], None
    if probe is not None:
        # trang OCR (pt) là trang gốc đã xoay rot độ → toạ độ mong đợi của từ mẫu trên trang gốc
        cx, cy = (probe[0] + probe[2]) / 2, (probe[1] + probe[3]) / 2
        ex, ey = _map_back(cx, cy, rot, w, h)
        for a in cands:
            tmp = fitz.open()
            pg = tmp.new_page(width=w, height=h)
            pg.show_pdf_page(pg.rect, ocr_doc, 0, rotate=a)
            hits = [wd for wd in pg.get_text("words") if wd[4] == probe[4]]
            tmp.close()
            if hits:
                d = min(abs((x0 + x1) / 2 - ex) + abs((y0 + y1) / 2 - ey)
                        for x0, y0, x1, y1, *_ in hits)
                if best_d is None or d < best_d:
                    best, best_d = a, d
    target.show_pdf_page(target.rect, ocr_doc, 0, rotate=best, overlay=True)


def ai_text_page(img: Image.Image, lines: list[dict], dpi: int) -> fitz.Document:
    """Một trang PDF chỉ có lớp chữ ẩn (cùng cỡ ảnh) từ các dòng do OCR-AI trả về."""
    from ..config import vietnamese_font
    k = 72.0 / dpi
    doc = fitz.open()
    page = doc.new_page(width=img.width * k, height=img.height * k)
    ff = vietnamese_font()
    kw = {"fontname": "vnocr", "fontfile": ff} if ff else {"fontname": "helv"}
    font = fitz.Font(fontfile=ff) if ff else fitz.Font("helv")
    for d in lines:
        text = str(d.get("text", "")).strip()
        if not text:
            continue
        x0, y0, x1, y1 = (float(v) * k for v in d["box"])
        size = max(2.0, (y1 - y0) * 0.8)
        width = font.text_length(text, fontsize=size) or 1.0
        org = fitz.Point(x0, y1 - (y1 - y0) * 0.2)
        sx = (x1 - x0) / width
        page.insert_text(org, text, fontsize=size, render_mode=3,
                         morph=(org, fitz.Matrix(sx, 1)), **kw)
    return doc


def ocr_document(src_path: str, dst_path: str, lang: str = OCR_LANG,
                 dpi: int = OCR_DPI, skip_text_pages: bool = True,
                 pages: list[int] | None = None,
                 progress: Progress | None = None,
                 cancelled: Callable[[], bool] | None = None,
                 engine=None) -> dict:
    """OCR toàn bộ (hoặc một số) trang và ghi ra dst_path.

    Trang gốc được GIỮ NGUYÊN (ảnh scan, dấu, chữ ký, chú thích); chỉ thêm lớp chữ ẩn của
    Tesseract lên trên để tìm kiếm, sao chép. Trang scan bị xoay ngang/ngược được tự nhận ra
    hướng trước khi nhận dạng. Trang đã có chữ được giữ nguyên nếu skip_text_pages.
    Trả về thống kê {'ocr': n, 'skipped': m}.
    """
    import os
    import tempfile

    from .ocr_layout import detect_rotation, primary_lang
    t = _tess()
    lang = primary_lang(lang)
    if engine is None:
        check_language(lang)
    with open(src_path, "rb") as fh:
        src = fitz.open(stream=fh.read(), filetype="pdf")
    out = fitz.open()
    stats = {"ocr": 0, "skipped": 0}
    targets = set(pages) if pages is not None else set(range(src.page_count))
    try:
        for i, page in enumerate(src):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(i, src.page_count, f"Trang {i + 1}/{src.page_count}")
            out.insert_pdf(src, from_page=i, to_page=i)
            if i not in targets or (skip_text_pages and page_has_text(page)):
                stats["skipped"] += 1
                continue
            img = _render(page, dpi)
            rot = detect_rotation(img)
            if rot:
                img = img.rotate(rot, expand=True)
            if engine is None:
                pdf_bytes = t.image_to_pdf_or_hocr(
                    img, lang=lang, extension="pdf", config=f"--dpi {dpi} -c textonly_pdf=1")
                ocr_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            else:
                fd, tmp = tempfile.mkstemp(suffix=".png", prefix="pdfstudio_ai_")
                os.close(fd)
                try:
                    img.convert("L").save(tmp)
                    res = engine.page(tmp, layout=False)
                finally:
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                ocr_doc = ai_text_page(img, res.get("lines", []), dpi)
            with ocr_doc:
                _overlay_text(out[-1], ocr_doc, rot)
            stats["ocr"] += 1
        if progress:
            progress(src.page_count, src.page_count, "Đang lưu…")
        out.save(dst_path, garbage=3, deflate=True)
    finally:
        out.close()
        src.close()
    return stats
