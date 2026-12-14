"""Sửa chữ có sẵn trong PDF.

PDF không lưu "đoạn văn" như Word mà lưu từng mảnh chữ đặt ở toạ độ cố định.
Cách sửa: xoá mảnh chữ cũ bằng redaction (không tô nền, giữ ảnh và đường kẻ),
sau đó ghi chữ mới tại đúng gốc toạ độ, cùng cỡ chữ và màu.

Giới hạn: font gốc thường chỉ nhúng một phần ký tự nên chữ mới dùng font
Unicode của hệ thống (Arial/Times…) – hình dáng có thể hơi khác bản gốc.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf as fitz  # PyMuPDF

from ..config import vietnamese_font
from ..utils import normalize_text, space_variants

_FONT_ALIAS = "vnedit"


@dataclass
class TextSpan:
    page: int
    text: str
    bbox: fitz.Rect
    origin: fitz.Point
    size: float
    color: tuple[float, float, float]
    font: str
    bold: bool
    italic: bool


def _int_to_rgb(c: int) -> tuple[float, float, float]:
    return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


def _span_from_dict(page_no: int, s: dict) -> TextSpan:
    flags = s.get("flags", 0)
    return TextSpan(
        page=page_no,
        text=s["text"].replace("\u00a0", " "),
        bbox=fitz.Rect(s["bbox"]),
        origin=fitz.Point(s["origin"]),
        size=s["size"],
        color=_int_to_rgb(s.get("color", 0)),
        font=s.get("font", ""),
        bold=bool(flags & 16) or "bold" in s.get("font", "").lower(),
        italic=bool(flags & 2) or "italic" in s.get("font", "").lower(),
    )


def span_at(page: fitz.Page, point: fitz.Point) -> TextSpan | None:
    """Tìm mảnh chữ (span) tại điểm click; nếu không trúng, lấy span gần nhất ≤ 6pt."""
    best, best_d = None, 6.0
    data = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    for block in data["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                if not s["text"].strip():
                    continue
                r = fitz.Rect(s["bbox"])
                if r.contains(point):
                    return _span_from_dict(page.number, s)
                d = _distance(r, point)
                if d < best_d:
                    best, best_d = s, d
    return _span_from_dict(page.number, best) if best else None


def _distance(r: fitz.Rect, p: fitz.Point) -> float:
    dx = max(r.x0 - p.x, 0, p.x - r.x1)
    dy = max(r.y0 - p.y, 0, p.y - r.y1)
    return (dx * dx + dy * dy) ** 0.5


def _shrink(r: fitz.Rect, dx: float = 0.3, dy_ratio: float = 0.15) -> fitz.Rect:
    """Thu nhỏ vùng xoá một chút để không ăn vào chữ của dòng trên/dưới."""
    dy = r.height * dy_ratio
    return fitz.Rect(r.x0 + dx, r.y0 + dy, r.x1 - dx, r.y1 - dy)


def _font_kwargs(bold: bool) -> dict:
    ff = vietnamese_font(bold=bold)
    if ff:
        return {"fontname": _FONT_ALIAS + ("b" if bold else ""), "fontfile": ff}
    return {"fontname": "hebo" if bold else "helv"}


def _text_width(text: str, size: float, bold: bool) -> float:
    ff = vietnamese_font(bold=bold)
    font = fitz.Font(fontfile=ff) if ff else fitz.Font("helv")
    return font.text_length(text, fontsize=size)


def _erase(page: fitz.Page, rects: list[fitz.Rect]) -> None:
    # Tạm gỡ các vùng "sẽ che" người dùng đã đánh dấu (menu Bảo mật) để không bị
    # áp dụng nhầm khi sửa chữ; đánh dấu lại sau khi sửa xong.
    pending = [fitz.Rect(a.rect) for a in page.annots(types=[fitz.PDF_ANNOT_REDACT])]
    for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
        page.delete_annot(a)
    _erase_now(page, rects)
    if pending:
        from .security import mark_redaction
        for r in pending:
            mark_redaction(page, r)


def _erase_now(page: fitz.Page, rects: list[fitz.Rect]) -> None:
    for r in rects:
        page.add_redact_annot(_shrink(r), fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,          # giữ nguyên ảnh
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,     # giữ nguyên đường kẻ, bảng
    )


def _write(page: fitz.Page, origin: fitz.Point, text: str, size: float,
           color, bold: bool, max_width: float | None = None) -> None:
    if max_width:
        w = _text_width(text, size, bold)
        # Nếu chữ mới dài hơn đáng kể, thu nhỏ để không đè lên chữ bên cạnh
        if w > max_width * 1.15:
            size = max(4.0, size * max_width * 1.15 / w)
    page.insert_text(origin, text, fontsize=size, color=color, **_font_kwargs(bold))


def replace_span(page: fitz.Page, span: TextSpan, new_text: str,
                 fit_width: bool = True) -> None:
    """Thay toàn bộ nội dung một span bằng new_text."""
    _erase(page, [span.bbox])
    if new_text:
        _write(page, span.origin, new_text, span.size, span.color, span.bold,
               span.bbox.width if fit_width else None)


def _span_for_rect(page: fitz.Page, rect: fitz.Rect) -> TextSpan | None:
    """Span chứa phần lớn hình chữ nhật (dùng để lấy cỡ chữ, màu, gốc toạ độ)."""
    best, best_area = None, 0.0
    for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                r = fitz.Rect(s["bbox"])
                a = (r & rect).get_area()
                if a > best_area:
                    best, best_area = s, a
    return _span_from_dict(page.number, best) if best else None


def _search_page(page: fitz.Page, q: str) -> list[fitz.Rect]:
    """search_for cho cả dấu cách thường và dấu cách không ngắt, bỏ kết quả trùng."""
    hits: list[fitz.Rect] = []
    for variant in space_variants(q):
        for r in page.search_for(variant):
            if not any(abs(r.x0 - h.x0) < 1 and abs(r.y0 - h.y0) < 1 for h in hits):
                hits.append(r)
    return hits


def find_and_replace(doc: fitz.Document, old: str, new: str,
                     pages: list[int] | None = None,
                     match_case: bool = True) -> int:
    """Tìm và thay thế trên toàn tài liệu. Trả về số chỗ đã thay.

    Chỉ thay được khi cụm từ nằm trên một dòng. PyMuPDF search_for không phân
    biệt hoa thường, nên khi match_case=True sẽ kiểm tra lại chữ thực tế.
    """
    if not old:
        return 0
    old_n = normalize_text(old)
    count = 0
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        hits = _search_page(page, old_n)
        if not hits:
            continue
        jobs = []
        for r in hits:
            actual = normalize_text(page.get_textbox(r))
            if match_case and old_n not in actual and actual != old_n:
                continue
            span = _span_for_rect(page, r)
            if span is None:
                continue
            # Gốc toạ độ: x của vùng tìm thấy, y theo đường chân chữ của span
            jobs.append((r, fitz.Point(r.x0, span.origin.y), span))
        if not jobs:
            continue
        _erase(page, [j[0] for j in jobs])
        for r, origin, span in jobs:
            if new:
                _write(page, origin, new, span.size, span.color, span.bold, r.width)
            count += 1
    return count


def search(doc: fitz.Document, text: str, progress=None) -> list[tuple[int, fitz.Rect]] | None:
    """Tìm kiếm thông thường – trả về (trang, vùng) để giao diện tô sáng.

    progress(i, tổng) → False để huỷ (khi đó trả về None)."""
    q = normalize_text(text)
    out = []
    if not q:
        return out
    n = doc.page_count
    for i in range(n):
        if progress is not None and not progress(i, n):
            return None
        page = doc[i]
        for r in _search_page(page, q):
            out.append((page.number, r))
    return out
