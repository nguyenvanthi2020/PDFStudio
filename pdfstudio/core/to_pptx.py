"""Chuyển PDF sang PowerPoint (.pptx): mỗi trang PDF thành một trang chiếu.

Hai cách:
  • "image"    – Giữ nguyên hình thức: trang chiếu là ảnh của trang PDF (giống hệt, không sửa chữ).
  • "editable" – Sửa được chữ: nền là ảnh trang PDF đã bỏ phần chữ, chữ được đặt lại thành các hộp
                 chữ PowerPoint đúng vị trí, cỡ, màu, đậm/nghiêng → bấm vào sửa trực tiếp.
                 Chữ xoay nghiêng giữ nguyên trong ảnh nền. Trang scan (không có lớp chữ) thì chỉ có ảnh.
"""

from __future__ import annotations

import io
import re
from typing import Callable

import pymupdf as fitz  # PyMuPDF

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

EMU_PER_PT = 12700
MAX_SLIDE_EMU = 51_206_400        # 56 inch – giới hạn của PowerPoint
MIN_SLIDE_EMU = 914_400           # 1 inch
WIDE_16_9 = (12_192_000, 6_858_000)


# ------------------------------------------------------------------ tính toán thuần
def slide_size_for(page_w: float, page_h: float, mode: str = "page") -> tuple[int, int, float]:
    """(rộng, cao, tỉ lệ pt→EMU) của trang chiếu cho trang PDF page_w×page_h (pt).

    mode "page": cùng khổ trang PDF (thu nhỏ nếu vượt 56 inch);  "16:9": trang chiếu màn ảnh rộng.
    """
    if mode == "16:9":
        w, h = WIDE_16_9
        return w, h, min(w / page_w, h / page_h)
    k = float(EMU_PER_PT)
    big = max(page_w, page_h) * k
    if big > MAX_SLIDE_EMU:
        k *= MAX_SLIDE_EMU / big
    w = max(MIN_SLIDE_EMU, int(round(page_w * k)))
    h = max(MIN_SLIDE_EMU, int(round(page_h * k)))
    return w, h, k


def clean_font_name(name: str) -> str:
    """'ABCDEF+Arial-BoldMT' → 'Arial'; phông ẩn của OCR (GlyphLessFont) → 'Arial'."""
    name = re.sub(r"^[A-Z]{6}\+", "", name or "")
    if name.lower().startswith("glyphless") or name.lower() in ("unknown", ""):
        return "Arial"
    name = re.split(r"[-,]", name)[0]
    name = re.sub(r"(PSMT|MT|PS)$", "", name)
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).strip()
    return spaced or "Arial"


def rgb_of(color: int) -> tuple[int, int, int]:
    return (color >> 16) & 255, (color >> 8) & 255, color & 255


# ------------------------------------------------------------------ chữ của trang
def _horizontal_lines(page: fitz.Page) -> list[dict]:
    """Các dòng chữ nằm ngang (chữ xoay giữ lại trong ảnh nền)."""
    out = []
    d = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            dx, dy = line.get("dir", (1, 0))
            if abs(dy) > 0.01 or dx <= 0:
                continue
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if spans:
                out.append({"bbox": line["bbox"], "spans": spans})
    return out


def _background_without_text(doc: fitz.Document, pno: int, lines: list[dict], dpi: int,
                             cover: bool = False) -> bytes:
    """Ảnh PNG của trang sau khi xoá các dòng chữ sẽ được đặt lại thành hộp chữ.

    cover=True (trang scan đã OCR): chữ nằm trong ảnh scan, không xoá được như chữ thật,
    nên phủ trắng vùng của từng dòng để hộp chữ không chồng lên chữ trong ảnh."""
    tmp = fitz.open()
    tmp.insert_pdf(doc, from_page=pno, to_page=pno)
    page = tmp[0]
    for ln in lines:
        page.add_redact_annot(fitz.Rect(ln["bbox"]), fill=False)  # không tô trắng
    try:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
    except (TypeError, AttributeError):     # PyMuPDF cũ chưa có tham số text/graphics
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    if cover:
        for ln in lines:
            r = fitz.Rect(ln["bbox"]) + (-1, -1, 1, 1)
            page.draw_rect(r, color=None, fill=(1, 1, 1), overlay=True)
    data = page.get_pixmap(dpi=dpi, alpha=False).tobytes("png")
    tmp.close()
    return data


# ------------------------------------------------------------------ chuyển đổi
def to_pptx(src: str, dst: str, pages: list[int] | None = None, mode: str = "image",
            dpi: int = 150, slide: str = "page", notes: bool = True, cover_text: bool = False,
            progress: Progress | None = None, cancelled: Cancelled | None = None) -> dict:
    try:
        from pptx import Presentation
    except ImportError as e:
        raise RuntimeError("Thiếu thư viện python-pptx. Mở cửa sổ lệnh và chạy:\n"
                           "pip install python-pptx\nrồi khởi động lại PDF Studio.") from e
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Emu, Pt

    prs = Presentation()
    blank = prs.slide_layouts[6]
    text_boxes = 0
    with fitz.open(src) as doc:
        idx = pages if pages is not None else list(range(doc.page_count))
        if not idx:
            raise ValueError("Chưa chọn trang nào.")
        r0 = doc[idx[0]].rect
        sw, sh, _k = slide_size_for(r0.width, r0.height, slide)
        prs.slide_width, prs.slide_height = Emu(sw), Emu(sh)
        for n, pno in enumerate(idx):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(n, len(idx), f"Trang {pno + 1} ({n + 1}/{len(idx)})")
            page = doc[pno]
            pw, ph = page.rect.width, page.rect.height
            k = min(sw / pw, sh / ph)                  # pt → EMU, giữ tỉ lệ, căn giữa
            ox, oy = (sw - pw * k) / 2, (sh - ph * k) / 2
            s = prs.slides.add_slide(blank)
            lines = _horizontal_lines(page) if mode == "editable" else []
            if lines:
                png = _background_without_text(doc, pno, lines, dpi, cover_text)
            else:
                png = page.get_pixmap(dpi=dpi, alpha=False).tobytes("png")
            s.shapes.add_picture(io.BytesIO(png), Emu(int(ox)), Emu(int(oy)),
                                 Emu(int(pw * k)), Emu(int(ph * k)))
            for ln in lines:
                x0, y0, x1, y1 = ln["bbox"]
                tb = s.shapes.add_textbox(Emu(int(ox + x0 * k)), Emu(int(oy + y0 * k)),
                                          Emu(int(max(x1 - x0, 1) * k * 1.04)),
                                          Emu(int(max(y1 - y0, 1) * k)))
                tf = tb.text_frame
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.word_wrap = False
                tf.auto_size = MSO_AUTO_SIZE.NONE
                p = tf.paragraphs[0]
                for sp in ln["spans"]:
                    run = p.add_run()
                    run.text = sp["text"].replace(" ", " ")
                    f = run.font
                    f.size = Pt(max(1.0, sp.get("size", 10) * k / EMU_PER_PT))
                    f.name = clean_font_name(sp.get("font", ""))
                    flags = sp.get("flags", 0)
                    f.bold = bool(flags & 16) or "bold" in sp.get("font", "").lower()
                    f.italic = bool(flags & 2)
                    f.color.rgb = RGBColor(*rgb_of(sp.get("color", 0)))
                text_boxes += 1
            if notes:
                txt = page.get_text("text", sort=True).replace(" ", " ").strip()
                if txt:
                    s.notes_slide.notes_text_frame.text = txt[:20000]
        if progress:
            progress(len(idx), len(idx), "Đang ghi file…")
        prs.save(dst)
    return {"slides": len(idx), "text_boxes": text_boxes}
