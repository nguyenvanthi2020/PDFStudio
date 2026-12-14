"""OCR rồi xuất thẳng ra Word / Excel / PowerPoint / văn bản.

Bước 1: OCR thành PDF tạm có lớp chữ (core/ocr.py).
Bước 2: chuyển PDF tạm sang định dạng đích:
  • docx – văn bản sửa được: mỗi khối chữ Tesseract nhận ra thành một đoạn văn,
           dòng chữ lớn hơn hẳn thành tiêu đề, mỗi trang PDF sang trang Word mới.
  • xlsx – mỗi dòng chữ một hàng, cột tách theo khoảng trống lớn (convert.to_excel).
  • pptx – nền là ảnh trang đã phủ trắng vùng chữ, chữ thành hộp chữ sửa được (to_pptx).
  • txt  – toàn bộ chữ theo thứ tự đọc.
"""

from __future__ import annotations

import os
import re
import statistics
import tempfile
from typing import Callable

import pymupdf as fitz  # PyMuPDF

from ..config import OCR_DPI, OCR_LANG
from . import convert, ocr

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

FORMATS = {
    "pdf": ("PDF có lớp chữ (tìm kiếm, sao chép được)", ".pdf", "PDF (*.pdf)"),
    "docx": ("Word (.docx) – văn bản sửa được", ".docx", "Word (*.docx)"),
    "xlsx": ("Excel (.xlsx) – mỗi dòng một hàng, tách cột", ".xlsx", "Excel (*.xlsx)"),
    "pptx": ("PowerPoint (.pptx) – mỗi trang một trang chiếu", ".pptx", "PowerPoint (*.pptx)"),
    "txt": ("Văn bản (.txt)", ".txt", "Text (*.txt)"),
}
OCR_SHARE = 90          # phần trăm thanh tiến trình dành cho bước OCR


# ------------------------------------------------------------------ đoạn văn từ trang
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
            out = out[:-1] + ln                       # từ tiếng Anh bị ngắt dòng
        else:
            out += " " + ln
    return re.sub(r"\s{2,}", " ", out)


def page_paragraphs(page: fitz.Page) -> list[tuple[str, float]]:
    """[(đoạn văn, cỡ chữ trung bình)] theo thứ tự đọc."""
    paras = []
    d = page.get_text("dict", sort=True)
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        lines, sizes = [], []
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(s.get("text", "") for s in spans)
            if text.strip():
                lines.append(text)
                sizes += [s.get("size", 0) for s in spans if s.get("text", "").strip()]
        para = join_lines(lines)
        if para:
            paras.append((para.replace(" ", " "), statistics.median(sizes) if sizes else 0))
    return paras


def to_docx_text(src: str, dst: str, pages: list[int] | None = None,
                 progress: Progress | None = None, cancelled: Cancelled | None = None) -> dict:
    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(13)
    rpr = normal.element.get_or_add_rPr()
    rpr.get_or_add_rFonts().set(qn("w:eastAsia"), "Times New Roman")
    normal.paragraph_format.space_after = Pt(6)
    count = 0
    with fitz.open(src) as pdf:
        idx = pages if pages is not None else list(range(pdf.page_count))
        for n, pno in enumerate(idx):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(n, len(idx), f"Ghi Word: trang {pno + 1}")
            paras = page_paragraphs(pdf[pno])
            body = statistics.median([s for _, s in paras if s] or [0])
            first = True
            for text, size in paras:
                p = doc.add_paragraph()
                if first and n > 0:                       # sang trang mới theo trang PDF
                    p.paragraph_format.page_break_before = True
                first = False
                run = p.add_run(text)
                if body and size >= body * 1.35 and len(text) < 200:
                    run.bold = True
                    run.font.size = Pt(min(20, round(13 * size / body)))
                count += 1
            if not paras and n > 0:
                doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.save(dst)
    return {"paragraphs": count}


# ------------------------------------------------------------------ OCR + xuất
def ocr_export(src_path: str, dst_path: str, fmt: str = "pdf", lang: str = OCR_LANG,
               dpi: int = OCR_DPI, skip_text_pages: bool = True,
               pages: list[int] | None = None,
               progress: Progress | None = None, cancelled: Cancelled | None = None) -> dict:
    if fmt not in FORMATS:
        raise ValueError(f"Định dạng không hỗ trợ: {fmt}")
    if fmt == "pdf":
        return ocr.ocr_document(src_path, dst_path, lang, dpi, skip_text_pages, pages,
                                progress, cancelled)

    def p_ocr(i: int, n: int, msg: str) -> None:
        if progress:
            progress(int(OCR_SHARE * i / max(n, 1)), 100, "Nhận dạng chữ – " + msg)

    def p_out(i: int, n: int, msg: str) -> None:
        if progress:
            progress(OCR_SHARE + int((100 - OCR_SHARE) * i / max(n, 1)), 100, msg)

    fd, tmp = tempfile.mkstemp(suffix="_ocr.pdf")
    os.close(fd)
    try:
        stats = ocr.ocr_document(src_path, tmp, lang, dpi, skip_text_pages, pages, p_ocr, cancelled)
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")
        if fmt == "docx":
            stats.update(to_docx_text(tmp, dst_path, pages, p_out, cancelled))
        elif fmt == "xlsx":
            r = convert.to_excel(tmp, dst_path, pages, mode="auto", progress=p_out,
                                 cancelled=cancelled)
            if isinstance(r, dict):
                stats.update(r)
        elif fmt == "pptx":
            from .to_pptx import to_pptx
            stats.update(to_pptx(tmp, dst_path, pages, mode="editable", cover_text=True,
                                 progress=p_out, cancelled=cancelled))
        else:
            convert.to_text(tmp, dst_path, pages, progress=p_out)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return stats
