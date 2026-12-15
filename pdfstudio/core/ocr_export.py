"""OCR rồi xuất ra Word / Excel / PowerPoint / văn bản, GIỮ CẤU TRÚC tài liệu gốc.

Mỗi trang được vẽ thành ảnh rồi phân tích bố cục (core/ocr_layout.py): xoay đúng chiều, chỉnh
nghiêng, nhận bảng kẻ ô (có ô gộp), hình, dấu và chữ ký, đoạn văn với cỡ chữ, chữ đậm, căn lề.
Sau đó dựng tệp đích (core/ocr_build.py):
  • docx        – Word, văn bản sửa được (đoạn văn, bảng, hình theo dòng chảy)
  • docx_layout – Word, giữ bố cục trang (mỗi phần tử đúng vị trí như bản scan)
  • xlsx        – mỗi bảng một sheet (giữ ô gộp, số kiểu 1.234.567 thành số); chữ ngoài bảng ở sheet "Văn bản"
  • pptx        – mỗi trang một trang chiếu: chữ, bảng sửa được trên nền ảnh scan
  • txt         – chữ theo thứ tự đọc, bảng thành các cột cách nhau bằng tab
PDF có lớp chữ vẫn dùng core/ocr.py (giữ nguyên trang gốc, thêm lớp chữ ẩn).

Bộ máy nhận dạng: "tesseract" (có sẵn) hoặc "ai" – PaddleOCR + VietOCR trong gói OCR-AI cài riêng
(core/ai_pack.py), đọc tốt hơn với bản scan mờ, chữ nhỏ, bảng không kẻ ô.
"""

from __future__ import annotations

import re
from typing import Callable

from ..config import OCR_DPI, OCR_LANG

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

FORMATS = {
    "pdf": ("PDF có lớp chữ (tìm kiếm, sao chép được)", ".pdf", "PDF (*.pdf)"),
    "docx": ("Word – văn bản sửa được (giữ bảng, hình, định dạng)", ".docx", "Word (*.docx)"),
    "docx_layout": ("Word – giữ bố cục trang như bản scan", ".docx", "Word (*.docx)"),
    "xlsx": ("Excel – mỗi bảng một sheet (giữ ô gộp)", ".xlsx", "Excel (*.xlsx)"),
    "pptx": ("PowerPoint – mỗi trang một trang chiếu", ".pptx", "PowerPoint (*.pptx)"),
    "txt": ("Văn bản (.txt)", ".txt", "Text (*.txt)"),
}
ENGINES = {
    "tesseract": "Tesseract (có sẵn, nhanh)",
    "ai": "OCR-AI – PaddleOCR + VietOCR (chính xác hơn, cần cài gói)",
}
OCR_SHARE = 92          # phần trăm thanh tiến trình dành cho bước nhận dạng
PPTX_BG_MAX = 2000      # ảnh nền trang chiếu: cạnh dài tối đa (px) để tệp không quá nặng


def join_lines(lines: list[str]) -> str:
    """Nối các dòng của một khối thành một đoạn, cách nhau dấu cách.

    Riêng từ tiếng Anh bị ngắt bằng gạch nối cuối dòng (vd 'infor-' + 'mation') thì nối liền;
    tiếng Việt không ngắt từ kiểu này nên giữ nguyên gạch nối."""
    out = ""
    for ln in (x.strip() for x in lines):
        if not ln:
            continue
        if not out:
            out = ln
        elif re.search(r"[A-Za-z]{2,}-$", out) and ln[:1].islower() and ln.isascii():
            out = out[:-1] + ln
        else:
            out += " " + ln
    return re.sub(r"\s{2,}", " ", out)


def analyze_pages(src_path: str, pages: list[int] | None, lang: str, dpi: int,
                  keep_image: bool = False, progress: Progress | None = None,
                  cancelled: Cancelled | None = None, engine=None) -> list:
    """Vẽ và phân tích bố cục từng trang (chạy ở luồng nền, tự mở tài liệu riêng)."""
    import pymupdf as fitz
    from PIL import Image

    from .ocr import check_language
    from .ocr_layout import analyze_image, primary_lang
    if engine is None:
        check_language(primary_lang(lang))
    with open(src_path, "rb") as fh:
        doc = fitz.open(stream=fh.read(), filetype="pdf")
    try:
        idx = pages if pages is not None else list(range(doc.page_count))
        out = []
        for n, pno in enumerate(idx):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(n, len(idx), f"Trang {pno + 1} ({n + 1}/{len(idx)})")
            pix = doc[pno].get_pixmap(dpi=dpi, alpha=False, annots=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            lay = analyze_image(img, dpi, lang, engine=engine)
            if keep_image and lay.image is not None:
                bg = lay.image
                if max(bg.size) > PPTX_BG_MAX:
                    bg = bg.copy()
                    bg.thumbnail((PPTX_BG_MAX, PPTX_BG_MAX))
                lay.image = bg            # ảnh nhỏ hơn; toạ độ bố cục vẫn theo ảnh gốc
            else:
                lay.image = None          # không giữ ảnh cả trang trong bộ nhớ
            out.append(lay)
        return out
    finally:
        doc.close()


def ocr_export(src_path: str, dst_path: str, fmt: str = "pdf", lang: str = OCR_LANG,
               dpi: int = OCR_DPI, skip_text_pages: bool = True,
               pages: list[int] | None = None,
               progress: Progress | None = None, cancelled: Cancelled | None = None,
               engine: str = "tesseract", device: str = "auto", font: str | None = None) -> dict:
    """font: font chữ của tệp Word/Excel/PowerPoint kết quả (mặc định Times New Roman)."""
    from . import ocr_build
    old_font = ocr_build.FONT
    if font:
        ocr_build.FONT = font
    try:
        return _ocr_export(src_path, dst_path, fmt, lang, dpi, skip_text_pages, pages,
                           progress, cancelled, engine, device)
    finally:
        ocr_build.FONT = old_font


def _ocr_export(src_path, dst_path, fmt, lang, dpi, skip_text_pages, pages, progress,
                cancelled, engine, device) -> dict:
    if fmt not in FORMATS:
        raise ValueError(f"Định dạng không hỗ trợ: {fmt}")
    if engine not in ENGINES:
        raise ValueError(f"Bộ máy nhận dạng không hỗ trợ: {engine}")
    if engine == "ai":
        from . import ai_pack
        if progress:
            progress(0, 100, "Đang khởi động bộ máy OCR-AI (lần đầu có thể mất 1–2 phút)…")
        client = ai_pack.AiClient.start(device, cancelled=cancelled)
        try:
            stats = _run(src_path, dst_path, fmt, lang, dpi, skip_text_pages, pages,
                         progress, cancelled, client)
        finally:
            client.close()
        stats["engine"] = "ai"
        stats["device"] = client.device
        return stats
    stats = _run(src_path, dst_path, fmt, lang, dpi, skip_text_pages, pages,
                 progress, cancelled, None)
    stats["engine"] = "tesseract"
    return stats


def _run(src_path, dst_path, fmt, lang, dpi, skip_text_pages, pages, progress, cancelled,
         client) -> dict:
    from . import ocr
    if fmt == "pdf":
        return ocr.ocr_document(src_path, dst_path, lang, dpi, skip_text_pages, pages,
                                progress, cancelled, engine=client)
    from . import ocr_build

    def p_ocr(i: int, n: int, msg: str) -> None:
        if progress:
            progress(int(OCR_SHARE * i / max(n, 1)), 100, "Nhận dạng chữ – " + msg)

    def p_out(i: int, n: int, msg: str) -> None:
        if progress:
            progress(OCR_SHARE + int((100 - OCR_SHARE) * i / max(n, 1)), 100, msg)

    layouts = analyze_pages(src_path, pages, lang, dpi, keep_image=fmt == "pptx",
                            progress=p_ocr, cancelled=cancelled, engine=client)
    if cancelled and cancelled():
        raise InterruptedError("Đã huỷ")
    stats = {"ocr": len(layouts), "skipped": 0,
             "blank": sum(1 for lay in layouts if lay.blank),
             "tables": sum(len(lay.tables) for lay in layouts),
             "figures": sum(len(lay.figures) for lay in layouts),
             "rotated": sum(1 for lay in layouts if lay.rotation)}
    if fmt in ("docx", "docx_layout"):
        ocr_build.build_docx(layouts, dst_path, "layout" if fmt == "docx_layout" else "flow",
                             progress=p_out)
    elif fmt == "xlsx":
        ocr_build.build_xlsx(layouts, dst_path, progress=p_out)
    elif fmt == "pptx":
        ocr_build.build_pptx(layouts, dst_path, progress=p_out)
    else:
        ocr_build.build_txt(layouts, dst_path)
    return stats
