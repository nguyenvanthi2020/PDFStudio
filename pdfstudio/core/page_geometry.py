"""Hình học trang: căn thẳng trang scan bị nghiêng, xén trang, tự xén lề, đổi khổ giấy.

Toạ độ "hiển thị" là toạ độ trang như người dùng nhìn thấy (đã tính /Rotate), gốc ở góc
trên trái, đơn vị pt. Toạ độ "gốc" (unrotated) là toạ độ PyMuPDF dùng cho chú thích, chữ…

Căn thẳng và đổi khổ giấy dựng lại trang: nội dung trang cũ (đã gộp chú thích vào nội dung)
được đặt vào trang mới bằng show_pdf_page – vẫn là nội dung gốc (chữ chọn được, nét vector
sắc nét), không chuyển thành ảnh. Mục lục và liên kết trỏ tới trang vẫn giữ.
"""

from __future__ import annotations

import math
from typing import Callable

import pymupdf as fitz  # PyMuPDF

PAPER = {
    "A3": fitz.paper_size("a3"), "A4": fitz.paper_size("a4"), "A5": fitz.paper_size("a5"),
    "B5": fitz.paper_size("b5"), "Letter": fitz.paper_size("letter"),
    "Legal": fitz.paper_size("legal"),
}
Progress = Callable[[int, int, str], None]

_ROT_SIGN: int | None = None


# ------------------------------------------------------------------ tiện ích chung
def _render_gray(page: fitz.Page, dpi: int):
    import numpy as np
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY, alpha=False, annots=True)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]


def rotate_sign() -> int:
    """Chiều của tham số rotate trong show_pdf_page so với chiều xoay NGƯỢC kim đồng hồ khi
    nhìn trang. Đo một lần bằng chính PyMuPDF (đặt chữ rồi xem hướng dòng chữ) để không phụ
    thuộc phiên bản."""
    global _ROT_SIGN
    if _ROT_SIGN is None:
        src = fitz.open()
        p = src.new_page(width=300, height=300)
        p.insert_text((50, 150), "HHHHHHHHHH", fontsize=20)
        dst = fitz.open()
        q = dst.new_page(width=300, height=300)
        q.show_pdf_page(q.rect, src, 0, rotate=20)
        dy = 0.0
        for b in q.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                dy = ln["dir"][1]
        # y hướng xuống: xoay ngược kim đồng hồ làm đầu phải dòng chữ đi LÊN (dir.y < 0)
        _ROT_SIGN = 1 if dy < 0 else -1
        src.close()
        dst.close()
    return _ROT_SIGN


def _source_copy(doc: fitz.Document, pno: int) -> fitz.Document:
    """Bản sao một trang: đã bỏ /Rotate (gộp vào nội dung) và gộp chú thích vào nội dung."""
    src = fitz.open()
    src.insert_pdf(doc, from_page=pno, to_page=pno)
    sp = src[0]
    if sp.rotation and hasattr(sp, "remove_rotation"):
        sp.remove_rotation()
    if hasattr(src, "bake"):
        try:
            src.bake(annots=True, widgets=False)
        except Exception:  # noqa: BLE001
            pass
    return src


def _rebuild(doc: fitz.Document, pno: int, width: float, height: float,
             place: fitz.Rect, rotate: float = 0.0, clip: fitz.Rect | None = None) -> None:
    """Dựng lại nội dung trang `pno` TẠI CHỖ (giữ nguyên đối tượng trang → mục lục, liên kết
    tới trang này vẫn đúng): nội dung cũ (đã gộp chú thích) được đặt vào khung `place`."""
    src = _source_copy(doc, pno)
    try:
        page = doc[pno]
        for annot in list(page.annots() or []):      # đã gộp vào nội dung ở bản sao
            page.delete_annot(annot)
        xref = doc.get_new_xref()
        doc.update_object(xref, "<<>>")
        doc.update_stream(xref, b" ", new=True)
        page.set_contents(xref)                        # bỏ nội dung cũ
        doc.xref_set_key(page.xref, "Resources", "<<>>")
        page.set_rotation(0)
        page.set_mediabox(fitz.Rect(0, 0, width, height))   # đặt lại cả CropBox
        page.show_pdf_page(place, src, 0, keep_proportion=True, rotate=rotate, clip=clip)
    finally:
        src.close()


# ------------------------------------------------------------------ căn thẳng (deskew)
def detect_skew(page: fitz.Page, dpi: int = 100, max_deg: float = 10.0) -> float:
    """Góc (độ) cần xoay NGƯỢC kim đồng hồ để các dòng chữ nằm ngang (0 nếu trang trống)."""
    from .ocr_layout import detect_skew as _detect
    return float(_detect(_render_gray(page, dpi), max_deg=max_deg))


def deskew_page(doc: fitz.Document, pno: int, angle: float) -> None:
    """Xoay nội dung trang `angle` độ (ngược kim đồng hồ khi nhìn), giữ nguyên khổ trang.
    Nội dung giữ đúng tỉ lệ 1:1; các góc bị xoay ra ngoài trang (thường là lề trắng) bị cắt."""
    if abs(angle) < 0.01:
        return
    page = doc[pno]
    w, h = page.rect.width, page.rect.height
    a = math.radians(abs(angle))
    bw = w * math.cos(a) + h * math.sin(a)          # khung bao nội dung sau khi xoay
    bh = w * math.sin(a) + h * math.cos(a)
    place = fitz.Rect((w - bw) / 2, (h - bh) / 2, (w + bw) / 2, (h + bh) / 2)
    _rebuild(doc, pno, w, h, place, rotate=angle * rotate_sign())


def auto_deskew(doc: fitz.Document, pages: list[int], min_deg: float = 0.15,
                progress: Progress | None = None, cancelled=None) -> dict[int, float]:
    """Tự nhận góc nghiêng từng trang và căn thẳng. Trả {trang: góc đã xoay}."""
    done: dict[int, float] = {}
    for n, pno in enumerate(pages):
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")
        if progress:
            progress(n, len(pages), f"Trang {pno + 1} ({n + 1}/{len(pages)})")
        ang = detect_skew(doc[pno])
        if abs(ang) >= min_deg:
            deskew_page(doc, pno, ang)
            done[pno] = ang
    return done


# ------------------------------------------------------------------ xén trang
def display_to_unrotated(page: fitz.Page, rect: fitz.Rect) -> fitz.Rect:
    r = fitz.Rect(rect) * page.derotation_matrix
    r.normalize()
    return r


def crop_page(page: fitz.Page, rect: fitz.Rect) -> None:
    """Xén trang theo `rect` (toạ độ gốc chưa xoay, tính từ góc trên trái trang đang hiện).
    Chỉ đặt CropBox – phần bị xén vẫn còn trong tệp, có thể bỏ xén."""
    r = fitz.Rect(rect)
    r.normalize()
    tl = page.cropbox_position                 # góc trên trái CropBox trong toạ độ MediaBox
    r = fitz.Rect(r.x0 + tl.x, r.y0 + tl.y, r.x1 + tl.x, r.y1 + tl.y) & page.mediabox
    if r.is_empty or r.width < 10 or r.height < 10:
        raise ValueError("Vùng xén quá nhỏ")
    page.set_cropbox(r)


def crop_pages(doc: fitz.Document, pages: list[int], rect: fitz.Rect) -> int:
    """Cùng một vùng xén cho nhiều trang (vùng được cắt bớt nếu trang nhỏ hơn). Trả số trang."""
    n = 0
    for pno in pages:
        page = doc[pno]
        r = fitz.Rect(rect) & fitz.Rect(0, 0, page.cropbox.width, page.cropbox.height)
        if r.width >= 10 and r.height >= 10:
            crop_page(page, r)
            n += 1
    return n


def uncrop_pages(doc: fitz.Document, pages: list[int]) -> None:
    for pno in pages:
        page = doc[pno]
        page.set_cropbox(page.mediabox)


def content_box(page: fitz.Page, dpi: int = 72, pad: float = 10.0, thr: int = 200
                ) -> fitz.Rect | None:
    """Vùng có nội dung (toạ độ gốc chưa xoay), bỏ lề trắng và viền đen của máy scan."""
    import numpy as np
    g = _render_gray(page, dpi)
    h, w = g.shape
    ink = g < thr
    # viền đen dọc theo mép (bóng nắp máy scan): hàng/cột gần như toàn đen sát mép
    rows_dark = ink.mean(axis=1) > 0.7
    cols_dark = ink.mean(axis=0) > 0.7

    def edge(mask) -> tuple[int, int]:
        a = 0
        while a < len(mask) and mask[a]:
            a += 1
        b = len(mask)
        while b > a and mask[b - 1]:
            b -= 1
        return a, b
    r0, r1 = edge(rows_dark)
    c0, c1 = edge(cols_dark)
    inner = ink[r0:r1, c0:c1]
    if inner.size == 0:
        return None
    # bỏ chấm bẩn lẻ: chỉ tính hàng/cột có ít nhất 2 điểm mực
    ys = np.where(inner.sum(axis=1) >= 2)[0]
    xs = np.where(inner.sum(axis=0) >= 2)[0]
    if len(ys) == 0 or len(xs) == 0:
        return None
    k = 72.0 / dpi
    disp = fitz.Rect((c0 + xs[0]) * k - pad, (r0 + ys[0]) * k - pad,
                     (c0 + xs[-1] + 1) * k + pad, (r0 + ys[-1] + 1) * k + pad)
    disp &= page.rect
    return display_to_unrotated(page, disp)


def auto_crop(doc: fitz.Document, pages: list[int], pad: float = 10.0,
              progress: Progress | None = None, cancelled=None) -> int:
    n = 0
    for i, pno in enumerate(pages):
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")
        if progress:
            progress(i, len(pages), f"Trang {pno + 1}")
        page = doc[pno]
        box = content_box(page, pad=pad)
        if box is not None and box.get_area() < 0.98 * fitz.Rect(
                0, 0, page.cropbox.width, page.cropbox.height).get_area():
            crop_page(page, box)
            n += 1
    return n


# ------------------------------------------------------------------ đổi khổ giấy
def paper_dims(name: str, orientation: str, src_w: float, src_h: float) -> tuple[float, float]:
    """orientation: 'auto' (theo hướng trang gốc) | 'portrait' | 'landscape'."""
    w, h = PAPER[name]
    landscape = src_w > src_h if orientation == "auto" else orientation == "landscape"
    return (max(w, h), min(w, h)) if landscape else (min(w, h), max(w, h))


def resize_page(doc: fitz.Document, pno: int, width: float, height: float,
                margin: float = 0.0, fit: bool = True) -> None:
    """Đưa trang về khổ width × height (pt). fit=True: co/giãn nội dung vừa khổ mới (giữ tỉ
    lệ, căn giữa); fit=False: giữ nguyên cỡ nội dung, đặt giữa trang mới (phần thừa bị cắt)."""
    page = doc[pno]
    sw, sh = page.rect.width, page.rect.height     # khổ đang hiện (đã tính xoay)
    if fit:
        place = fitz.Rect(margin, margin, width - margin, height - margin)
    else:
        place = fitz.Rect((width - sw) / 2, (height - sh) / 2, (width + sw) / 2, (height + sh) / 2)
    _rebuild(doc, pno, width, height, place)


def resize_pages(doc: fitz.Document, pages: list[int], paper: str, orientation: str = "auto",
                 margin: float = 0.0, fit: bool = True) -> None:
    for pno in pages:
        r = doc[pno].rect
        w, h = paper_dims(paper, orientation, r.width, r.height)
        resize_page(doc, pno, w, h, margin, fit)
