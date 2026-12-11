"""Chèn / tìm / xoá chữ ký (ảnh) trên trang PDF.

Mỗi lần chèn tạo một đối tượng ảnh RIÊNG (không dùng chung với lần chèn khác)
và gắn khoá đánh dấu /PDFStudioSig vào ảnh. Nhờ đó:
  - xoá một chữ ký không ảnh hưởng chữ ký giống hệt ở trang khác;
  - không bao giờ xoá nhầm ảnh nền/ảnh scan của tài liệu;
  - vẫn nhận ra chữ ký sau khi lưu file và mở lại.
"""

from __future__ import annotations

import io
import secrets

import pymupdf as fitz  # PyMuPDF
from PIL import Image
from PIL.PngImagePlugin import PngInfo

MARK_KEY = "PDFStudioSig"
DEFAULT_WIDTH = 150.0   # pt (~5,3 cm) khi chỉ bấm, không kéo khung


_ID_BITS = 48


def _unique_png(png: bytes) -> bytes:
    """Làm ảnh khác biệt để PyMuPDF không gộp với ảnh giống hệt đã chèn trước.

    PyMuPDF nhận diện ảnh trùng theo DỮ LIỆU ĐIỂM ẢNH sau giải mã (đã nhân
    alpha), nên đổi metadata hay màu ở điểm trong suốt hoàn toàn là không đủ.
    Ở đây thêm 1 hàng điểm ảnh phía trên, mã hoá 48 bit ngẫu nhiên vào độ mờ
    1–2/255 (không thể nhìn thấy) – khác nhau cả ở kênh alpha lẫn kênh màu.
    """
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    w, h = im.size
    out = Image.new("RGBA", (max(w, _ID_BITS), h + 1), (0, 0, 0, 0))
    out.paste(im, (0, 1))
    bits = int.from_bytes(secrets.token_bytes(_ID_BITS // 8), "big")
    for i in range(_ID_BITS):
        on = (bits >> i) & 1
        out.putpixel((i, 0), (255, 255, 255, 2) if on else (0, 0, 0, 1))
    meta = PngInfo()
    meta.add_text("pdfstudio-sig", f"{bits:012x}")
    buf = io.BytesIO()
    out.save(buf, format="PNG", pnginfo=meta)
    return buf.getvalue()


def default_rect(page: fitz.Page, point: fitz.Point, aspect: float,
                 width: float = DEFAULT_WIDTH) -> fitz.Rect:
    """Khung mặc định căn giữa tại điểm bấm, giữ trong mép trang."""
    pr = page.rect * page.derotation_matrix
    pr.normalize()
    width = min(width, pr.width * 0.8)
    h = width * aspect
    r = fitz.Rect(point.x - width / 2, point.y - h / 2, point.x + width / 2, point.y + h / 2)
    dx = max(pr.x0 - r.x0, 0) - max(r.x1 - pr.x1, 0)
    dy = max(pr.y0 - r.y0, 0) - max(r.y1 - pr.y1, 0)
    return r + (dx, dy, dx, dy)


def insert_signature(page: fitz.Page, rect: fitz.Rect, png: bytes) -> int:
    """Chèn ảnh chữ ký vào khung `rect` (giữ tỉ lệ). Trả về xref của ảnh."""
    doc = page.parent
    existing = {img[0] for p in doc for img in p.get_images(full=True)}
    xref = page.insert_image(rect, stream=_unique_png(png), keep_proportion=True,
                             overlay=True, rotate=0)
    if xref in existing:
        # An toàn: không bao giờ đánh dấu một ảnh có sẵn của tài liệu là chữ ký
        raise RuntimeError("Ảnh chữ ký bị gộp với một ảnh có sẵn trong tài liệu")
    doc.xref_set_key(xref, MARK_KEY, "true")
    return xref


def is_signature(doc: fitz.Document, xref: int) -> bool:
    if xref <= 0:
        return False
    kind, value = doc.xref_get_key(xref, MARK_KEY)
    return kind != "null" and value == "true"


def signatures_on_page(page: fitz.Page) -> list[tuple[int, fitz.Rect]]:
    """Danh sách (xref, vùng) các chữ ký do PDF Studio chèn trên trang."""
    out = []
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref", 0)
        if is_signature(page.parent, xref):
            out.append((xref, fitz.Rect(info["bbox"])))
    return out


def signature_at(page: fitz.Page, point: fitz.Point) -> tuple[int, fitz.Rect] | None:
    hit = None
    for xref, r in signatures_on_page(page):
        if r.contains(point):
            hit = (xref, r)    # lấy chữ ký vẽ sau cùng (nằm trên)
    return hit


def delete_signature(page: fitz.Page, xref: int) -> None:
    """Xoá một chữ ký. Chỉ xoá ảnh có dấu PDF Studio."""
    if not is_signature(page.parent, xref):
        raise ValueError("Đối tượng này không phải chữ ký do PDF Studio chèn")
    page.delete_image(xref)
    page.parent.xref_set_key(xref, MARK_KEY, "null")


def count_signatures(doc: fitz.Document) -> int:
    return sum(len(signatures_on_page(p)) for p in doc)
