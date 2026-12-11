"""Bảo mật PDF: mật khẩu và quyền (AES-256), gỡ bảo mật, che thông tin (redaction),
xoá thông tin ẩn, xem trạng thái bảo mật.

Nguyên tắc: tôn trọng quyền tác giả – chỉ gỡ bảo mật hoặc giới hạn quyền khi
người dùng nhập đúng mật khẩu chủ (owner password).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf as fitz  # PyMuPDF

from ..utils import normalize_text

# Quyền có thể cấp khi đặt bảo mật: khoá → (cờ PyMuPDF, nhãn)
PERMISSIONS: dict[str, tuple[int, str]] = {
    "print": (fitz.PDF_PERM_PRINT, "In tài liệu"),
    "print_hq": (fitz.PDF_PERM_PRINT_HQ, "In chất lượng cao"),
    "copy": (fitz.PDF_PERM_COPY, "Sao chép chữ và hình"),
    "modify": (fitz.PDF_PERM_MODIFY, "Sửa nội dung"),
    "annotate": (fitz.PDF_PERM_ANNOTATE, "Thêm chú thích"),
    "form": (fitz.PDF_PERM_FORM, "Điền biểu mẫu, ký"),
    "assemble": (fitz.PDF_PERM_ASSEMBLE, "Thêm/xoá/xoay trang"),
    "accessibility": (fitz.PDF_PERM_ACCESSIBILITY, "Trích chữ cho người khiếm thị"),
}


ALL_PERMS = set(PERMISSIONS)

# Mức bảo vệ chọn nhanh → các quyền CÒN được phép
PRESETS: dict[str, tuple[str, set[str]]] = {
    "no_print": ("Chống in", ALL_PERMS - {"print", "print_hq"}),
    "no_copy": ("Chống sao chép", ALL_PERMS - {"copy"}),
    "no_edit": ("Chống chỉnh sửa", {"print", "print_hq", "copy", "accessibility"}),
    "view_only": ("Chỉ xem (chống in, sao chép, chỉnh sửa)", {"accessibility"}),
}


class SecurityError(RuntimeError):
    pass


# ====================================================== mật khẩu và quyền
def permissions_value(allowed: set[str]) -> int:
    value = 0
    for key in allowed:
        value |= PERMISSIONS[key][0]
    return value


def encrypt(doc: fitz.Document, dst: str, user_password: str, owner_password: str,
            allowed: set[str]) -> None:
    """Lưu bản mã hoá AES-256 của `doc` ra `dst`.

    - user_password: mật khẩu để MỞ file (để trống = ai cũng mở được, nhưng bị giới hạn quyền).
    - owner_password: mật khẩu CHỦ, có toàn quyền và để gỡ bảo mật. Bắt buộc.
    """
    if not owner_password:
        raise SecurityError("Cần đặt mật khẩu chủ (owner password).")
    if user_password and user_password == owner_password:
        raise SecurityError("Mật khẩu mở file và mật khẩu chủ phải khác nhau.")
    doc.save(dst, garbage=3, deflate=True,
             encryption=fitz.PDF_ENCRYPT_AES_256,
             user_pw=user_password or "",
             owner_pw=owner_password,
             permissions=permissions_value(allowed))


def decrypt(doc: fitz.Document, dst: str, owner_access: bool) -> None:
    """Lưu bản KHÔNG mã hoá. Chỉ khi đã có quyền chủ (nhập mật khẩu chủ)."""
    if not owner_access:
        raise SecurityError("Cần mật khẩu chủ để gỡ bảo mật.")
    doc.save(dst, garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)


# ============================================ bảo vệ tăng cường (không phụ thuộc trình đọc)
@dataclass
class Watermark:
    text: str
    line2: str = ""                 # dòng phụ, vd tên người nhận, ngày gửi
    opacity: float = 0.15
    color: tuple[float, float, float] = (0.6, 0.6, 0.6)
    angle: float = 45.0
    size_ratio: float = 0.09        # cỡ chữ so với cạnh ngắn của trang


def add_watermark(doc: fitz.Document, wm: Watermark, pages: list[int] | None = None) -> int:
    """Đóng dấu chữ mờ, chéo giữa trang (có dấu tiếng Việt). Trả về số trang đã đóng."""
    from ..config import vietnamese_font
    if not wm.text.strip():
        raise SecurityError("Nhập nội dung dấu bản quyền.")
    ff = vietnamese_font(bold=True)
    font = fitz.Font(fontfile=ff) if ff else fitz.Font("hebo")
    kw = {"fontname": "wmfont", "fontfile": ff} if ff else {"fontname": "hebo"}
    n = 0
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        r = page.rect                       # kích thước hiển thị (đã tính xoay)
        size = min(r.width, r.height) * wm.size_ratio
        lines = [t for t in (wm.text.strip(), wm.line2.strip()) if t]
        center = fitz.Point(r.width / 2, r.height / 2) * page.derotation_matrix
        total_h = size * 1.3 * len(lines)
        for i, t in enumerate(lines):
            sz = size if i == 0 else size * 0.55
            w = font.text_length(t, fontsize=sz)
            # thu nhỏ nếu dòng dài hơn đường chéo trang
            diag = (r.width ** 2 + r.height ** 2) ** 0.5 * 0.8
            if w > diag:
                sz *= diag / w
                w = diag
            y = center.y - total_h / 2 + size * 1.3 * i + sz
            page.insert_text(fitz.Point(center.x - w / 2, y), t, fontsize=sz, color=wm.color,
                             fill_opacity=wm.opacity, overlay=True,
                             morph=(center, fitz.Matrix(-wm.angle - page.rotation)), **kw)
        n += 1
    return n


def rasterize(doc: fitz.Document, dpi: int = 150) -> fitz.Document:
    """Tạo bản mà mỗi trang chỉ là ẢNH: không còn chữ để chọn, sao chép, tìm hay sửa.

    Bảo vệ triệt để nhất trước việc chép chữ (kể cả khi ai đó gỡ giới hạn quyền),
    đổi lại file nặng hơn và mất khả năng tìm kiếm.
    """
    out = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=dpi, alpha=False, annots=True)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, pixmap=pix)
    return out


def protect(doc: fitz.Document, dst: str, user_password: str, owner_password: str,
            allowed: set[str], watermark: Watermark | None = None,
            rasterize_dpi: int | None = None) -> None:
    """Đặt bảo mật đầy đủ: (dấu bản quyền) → (chuyển thành ảnh) → mã hoá + quyền.

    Không thay đổi tài liệu đang mở: mọi bước làm trên bản sao.
    """
    work = fitz.open(stream=doc.tobytes(garbage=0), filetype="pdf")
    try:
        if watermark is not None:
            add_watermark(work, watermark)
        if rasterize_dpi:
            flat = rasterize(work, rasterize_dpi)
            work.close()
            work = flat
        encrypt(work, dst, user_password, owner_password, allowed)
    finally:
        work.close()


@dataclass
class SecurityInfo:
    encrypted: bool
    method: str
    needs_password: bool
    owner_access: bool
    permissions: dict[str, bool]
    metadata: dict
    has_javascript: bool
    embedded_files: int
    annotations: int
    pending_redactions: int


def is_encrypted(doc: fitz.Document) -> bool:
    return bool((doc.metadata or {}).get("encryption")) or bool(doc.is_encrypted)


def security_info(doc: fitz.Document, owner_access: bool) -> SecurityInfo:
    perms = doc.permissions
    method = (doc.metadata or {}).get("encryption") or ""
    js = False
    try:
        for xref in range(1, doc.xref_length()):
            if "/JavaScript" in (doc.xref_object(xref, compressed=True) or ""):
                js = True
                break
    except Exception:  # noqa: BLE001
        pass
    annots = sum(len(list(p.annots())) for p in doc)
    return SecurityInfo(
        encrypted=is_encrypted(doc),
        method=method or ("Có mã hoá" if doc.is_encrypted else "Không mã hoá"),
        needs_password=bool(doc.needs_pass),
        owner_access=owner_access,
        permissions={k: owner_access or bool(perms & flag) for k, (flag, _l) in PERMISSIONS.items()},
        metadata={k: v for k, v in (doc.metadata or {}).items() if v and k != "encryption"},
        has_javascript=js,
        embedded_files=doc.embfile_count(),
        annotations=annots,
        pending_redactions=count_pending_redactions(doc),
    )


# ============================================================ che thông tin
REDACT_FILL = (0, 0, 0)

PATTERNS: dict[str, tuple[str, str]] = {
    "email": ("Địa chỉ email", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "phone": ("Số điện thoại Việt Nam", r"(?<!\d)(?:\+84|0)(?:[\s.]?\d){9}(?!\d)"),
    "cccd": ("Số CCCD (12 chữ số)", r"(?<!\d)\d{12}(?!\d)"),
    "cmnd": ("Số CMND (9 chữ số)", r"(?<!\d)\d{9}(?!\d)"),
    "tax": ("Mã số thuế (10 hoặc 13 số)", r"(?<!\d)\d{10}(?:-\d{3})?(?!\d)"),
}


def find_matches(doc: fitz.Document, text: str = "", pattern_keys: list[str] | None = None,
                 regex: str = "", pages: list[int] | None = None) -> list[tuple[int, fitz.Rect, str]]:
    """Tìm vị trí cần che: theo cụm từ, theo mẫu có sẵn, hoặc biểu thức chính quy."""
    regs = [re.compile(PATTERNS[k][1]) for k in (pattern_keys or [])]
    if regex:
        try:
            regs.append(re.compile(regex))
        except re.error as e:
            raise SecurityError(f"Biểu thức không hợp lệ: {e}") from e
    out: list[tuple[int, fitz.Rect, str]] = []
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        needles: set[str] = set()
        if text.strip():
            needles.add(normalize_text(text))
        if regs:
            page_text = page.get_text("text").replace(" ", " ")
            for r in regs:
                for m in r.finditer(page_text):
                    if m.group(0).strip():
                        needles.add(m.group(0).strip())
        seen: list[fitz.Rect] = []
        for n in needles:
            variants = {n, n.replace(" ", " ")}
            for v in variants:
                for rect in page.search_for(v):
                    if not any(abs(rect.x0 - s.x0) < 1 and abs(rect.y0 - s.y0) < 1 for s in seen):
                        seen.append(rect)
                        out.append((pno, rect, n))
    return out


def mark_redaction(page: fitz.Page, rect: fitz.Rect) -> fitz.Annot:
    """Đánh dấu vùng sẽ che (chưa xoá – còn xem lại / huỷ được)."""
    annot = page.add_redact_annot(rect, fill=REDACT_FILL)
    annot.set_info(title="PDF Studio", content="Vùng sẽ che")
    annot.update()
    return annot


def count_pending_redactions(doc: fitz.Document) -> int:
    return sum(1 for p in doc for a in p.annots(types=[fitz.PDF_ANNOT_REDACT]))


def clear_redaction_marks(doc: fitz.Document) -> int:
    n = 0
    for page in doc:
        for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
            page.delete_annot(a)
            n += 1
    return n


def apply_redactions(doc: fitz.Document, remove_images: bool = True) -> int:
    """Che VĨNH VIỄN: xoá chữ, phần ảnh và hình vẽ dưới mọi vùng đã đánh dấu."""
    pages = 0
    for page in doc:
        if any(True for _ in page.annots(types=[fitz.PDF_ANNOT_REDACT])):
            page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_PIXELS if remove_images else fitz.PDF_REDACT_IMAGE_NONE)
            pages += 1
    return pages


# ======================================================== xoá thông tin ẩn
SCRUB_OPTIONS: dict[str, str] = {
    "metadata": "Thông tin tài liệu (tác giả, tiêu đề, phần mềm tạo…)",
    "xml_metadata": "Siêu dữ liệu XMP",
    "embedded_files": "Tệp đính kèm trong PDF",
    "attached_files": "Chú thích dạng tệp đính kèm",
    "javascript": "Mã JavaScript",
    "remove_links": "Liên kết (link)",
    "thumbnails": "Ảnh thu nhỏ nhúng sẵn",
    "hidden_text": "Chữ ẩn/vô hình – XOÁ CẢ lớp chữ OCR",
    "reset_responses": "Phản hồi trong chú thích",
}


def scrub(doc: fitz.Document, options: set[str]) -> None:
    """Xoá thông tin ẩn có thể làm lộ dữ liệu khi chia sẻ file."""
    import inspect
    kwargs = {k: (k in options) for k in SCRUB_OPTIONS}
    # redactions chỉ cần khi xoá chữ ẩn (PyMuPDF dùng redaction để xoá chữ ẩn)
    kwargs.update(clean_pages=True, redactions="hidden_text" in options, reset_fields=False)
    accepted = set(inspect.signature(doc.scrub).parameters)
    doc.scrub(**{k: v for k, v in kwargs.items() if k in accepted})
    if "metadata" in options:
        doc.set_metadata({})
