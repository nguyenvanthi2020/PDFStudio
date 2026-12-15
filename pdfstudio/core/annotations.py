"""Chú thích: tô sáng, ghi chú, khung, vẽ tay, chèn chữ tiếng Việt, xoá chú thích.

Mọi toạ độ truyền vào là toạ độ trang CHƯA xoay (unrotated) theo điểm PDF.
Lớp giao diện chịu trách nhiệm chuyển đổi từ toạ độ hiển thị.
"""

from __future__ import annotations

import pymupdf as fitz  # PyMuPDF

from ..config import vietnamese_font

YELLOW = (1, 0.92, 0.23)
RED = (0.86, 0.1, 0.1)
GREEN = (0.1, 0.65, 0.25)
BLUE = (0.1, 0.35, 0.85)

_FONT_ALIAS = "vnfont"


def _word_rects_in(page: fitz.Page, rect: fitz.Rect) -> list[fitz.Rect]:
    """Gộp các từ nằm trong vùng chọn theo từng dòng → danh sách hình chữ nhật."""
    lines: dict[tuple[int, int], fitz.Rect] = {}
    for x0, y0, x1, y1, _w, block, line, _n in page.get_text("words"):
        wr = fitz.Rect(x0, y0, x1, y1)
        if not wr.intersects(rect):
            continue
        # chỉ lấy từ có ≥ 50% diện tích nằm trong vùng chọn
        if (wr & rect).get_area() < 0.5 * wr.get_area():
            continue
        key = (block, line)
        lines[key] = lines[key] | wr if key in lines else wr
    return list(lines.values())


def add_highlight(page: fitz.Page, rect: fitz.Rect, color=YELLOW) -> fitz.Annot:
    rects = _word_rects_in(page, rect) or [rect]
    annot = page.add_highlight_annot(rects)
    annot.set_colors(stroke=color)
    annot.update()
    return annot


def add_underline(page: fitz.Page, rect: fitz.Rect, color=RED) -> fitz.Annot:
    rects = _word_rects_in(page, rect) or [rect]
    annot = page.add_underline_annot(rects)
    annot.set_colors(stroke=color)
    annot.update()
    return annot


def add_strikeout(page: fitz.Page, rect: fitz.Rect, color=RED) -> fitz.Annot:
    rects = _word_rects_in(page, rect) or [rect]
    annot = page.add_strikeout_annot(rects)
    annot.set_colors(stroke=color)
    annot.update()
    return annot


def add_note(page: fitz.Page, point: fitz.Point, text: str, author: str = "") -> fitz.Annot:
    annot = page.add_text_annot(point, text, icon="Note")
    if author:
        annot.set_info(title=author)
    annot.update()
    return annot


def add_rect(page: fitz.Page, rect: fitz.Rect, color=RED, width: float = 1.5) -> fitz.Annot:
    annot = page.add_rect_annot(rect)
    annot.set_colors(stroke=color)
    annot.set_border(width=width)
    annot.update()
    return annot


def add_ink(page: fitz.Page, strokes: list[list[tuple[float, float]]],
            color=BLUE, width: float = 2.0) -> fitz.Annot:
    annot = page.add_ink_annot(strokes)
    annot.set_colors(stroke=color)
    annot.set_border(width=width)
    annot.update()
    return annot


def insert_text_box(page: fitz.Page, rect: fitz.Rect, text: str,
                    fontsize: float = 11, color=(0, 0, 0), family: str | None = None,
                    bold: bool = False, italic: bool = False) -> None:
    """Chèn chữ (có dấu tiếng Việt) trực tiếp vào nội dung trang.

    Annotation FreeText của PDF chỉ dùng font chuẩn không có dấu tiếng Việt,
    nên ở đây chữ được ghi thẳng vào trang bằng font TrueType nhúng.
    Tự thu nhỏ cỡ chữ nếu không vừa khung.
    """
    if family:
        from .text_edit import _font_kwargs
        kwargs = _font_kwargs(bold, italic, family)
    else:
        fontfile = vietnamese_font(bold=bold)
        kwargs = ({"fontname": _FONT_ALIAS + ("b" if bold else ""), "fontfile": fontfile}
                  if fontfile else {"fontname": "helv"})
    size = fontsize
    while size >= 4:
        # insert_textbox trả về số âm nếu chữ tràn khung (và khi đó không ghi gì)
        rc = page.insert_textbox(rect, text, fontsize=size, color=color,
                                 rotate=0, **kwargs)
        if rc >= 0:
            return
        size -= 0.5
    raise ValueError("Khung quá nhỏ để chứa đoạn chữ này")


def annot_at(page: fitz.Page, point: fitz.Point) -> fitz.Annot | None:
    """Chú thích trên cùng chứa điểm `point` (ưu tiên chú thích vẽ sau)."""
    hit = None
    for annot in page.annots():
        if annot.rect.contains(point):
            hit = annot
    return hit


def delete_annot_at(page: fitz.Page, point: fitz.Point) -> bool:
    annot = annot_at(page, point)
    if annot is None:
        return False
    page.delete_annot(annot)
    return True


def list_annotations(doc: fitz.Document) -> list[dict]:
    """Liệt kê chú thích trong tài liệu (để hiển thị ở bảng bên)."""
    items = []
    for page in doc:
        for a in page.annots():
            items.append({
                "page": page.number,
                "type": a.type[1],
                "content": a.info.get("content", ""),
                "rect": tuple(a.rect),
            })
    return items
