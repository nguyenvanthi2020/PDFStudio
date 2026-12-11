"""Kiểm thử bảo mật – cần PyMuPDF (tự bỏ qua nếu chưa cài)."""

import pytest

fitz = pytest.importorskip("pymupdf")

from pdfstudio.config import vietnamese_font  # noqa: E402
from pdfstudio.core import security as sec  # noqa: E402
from pdfstudio.core import text_edit  # noqa: E402
from pdfstudio.core.document import PasswordRequired, PdfDocument  # noqa: E402

FONT = vietnamese_font()
KW = {"fontname": "vn", "fontfile": FONT} if FONT else {}


@pytest.fixture
def pdf(tmp_path):
    doc = fitz.open()
    p = doc.new_page()
    lines = ["Họ tên: Nguyễn Văn A", "Email: nguyenvana@example.com",
             "Điện thoại: 0912 345 678", "CCCD: 001203004567", "Nội dung công khai"]
    for i, t in enumerate(lines):
        p.insert_text((72, 80 + 24 * i), t, fontsize=12, **KW)
    doc.new_page().insert_text((72, 80), "Trang hai", fontsize=12, **KW)
    doc.set_metadata({"author": "Nguyễn Văn A", "title": "Hồ sơ"})
    path = tmp_path / "goc.pdf"
    doc.save(path)
    return str(path)


def _txt(page):
    return page.get_text().replace(" ", " ")


def test_encrypt_open_password_and_owner(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    out = str(tmp_path / "baomat.pdf")
    sec.encrypt(d.doc, out, "mo123", "chu456", {"print"})

    e = PdfDocument()
    with pytest.raises(PasswordRequired):
        e.open(out)
    with pytest.raises(PasswordRequired):
        e.open(out, "sai")
    e.open(out, "mo123")                     # mật khẩu mở file → quyền hạn chế
    assert e.encrypted and not e.owner_access
    assert e.permitted(fitz.PDF_PERM_PRINT)
    assert not e.permitted(fitz.PDF_PERM_COPY)
    assert not e.permitted(fitz.PDF_PERM_MODIFY)
    info = sec.security_info(e.doc, e.owner_access)
    assert info.encrypted and "AES" in info.method.upper()
    with pytest.raises(sec.SecurityError):
        sec.decrypt(e.doc, str(tmp_path / "x.pdf"), e.owner_access)
    assert not e.unlock_owner("sai")
    assert e.unlock_owner("chu456") and e.permitted(fitz.PDF_PERM_COPY)

    plain = str(tmp_path / "go_bao_mat.pdf")
    sec.decrypt(e.doc, plain, e.owner_access)
    f = PdfDocument()
    f.open(plain)
    assert not f.encrypted and f.owner_access


def test_owner_only_restrictions(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    out = str(tmp_path / "han_che.pdf")
    sec.encrypt(d.doc, out, "", "chu456", {"print", "copy"})
    e = PdfDocument()
    e.open(out)                              # mở được không cần mật khẩu
    assert e.encrypted and not e.owner_access
    assert e.permitted(fitz.PDF_PERM_COPY) and not e.permitted(fitz.PDF_PERM_MODIFY)
    assert e.unlock_owner("chu456")


def test_save_and_undo_keep_encryption(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    out = str(tmp_path / "baomat.pdf")
    sec.encrypt(d.doc, out, "mo123", "chu456", set(sec.PERMISSIONS))
    e = PdfDocument()
    e.open(out, "chu456")
    e.rotate_pages([0], 90)
    e.undo()
    e.redo()
    saved = e.save(tmp_path / "sau_khi_sua.pdf")
    g = PdfDocument()
    with pytest.raises(PasswordRequired):     # lưu không làm mất mật khẩu
        g.open(saved)
    g.open(saved, "mo123")
    assert g.page(0).rotation == 90


def test_encrypt_validation(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    with pytest.raises(sec.SecurityError):
        sec.encrypt(d.doc, str(tmp_path / "a.pdf"), "abc", "", set())
    with pytest.raises(sec.SecurityError):
        sec.encrypt(d.doc, str(tmp_path / "a.pdf"), "abc", "abc", set())


def test_find_and_apply_redactions(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    hits = sec.find_matches(d.doc, pattern_keys=["email", "phone", "cccd"])
    found = {h[2] for h in hits}
    assert "nguyenvana@example.com" in found
    assert any("0912" in f for f in found)
    assert "001203004567" in found
    for pno, rect, _t in hits:
        sec.mark_redaction(d.page(pno), rect)
    assert sec.count_pending_redactions(d.doc) == len(hits)
    # sửa chữ ở trang có vùng chờ che không được áp dụng nhầm vùng che
    span = text_edit.span_at(d.page(0), fitz.Point(80, 172))
    text_edit.replace_span(d.page(0), span, "Nội dung đã sửa")
    assert "nguyenvana@example.com" in _txt(d.page(0))
    assert sec.count_pending_redactions(d.doc) == len(hits)

    assert sec.apply_redactions(d.doc) == 1
    t = _txt(d.page(0))
    assert "nguyenvana@example.com" not in t and "001203004567" not in t and "0912" not in t
    assert "Nguyễn Văn A" in t and "Nội dung đã sửa" in t
    assert sec.count_pending_redactions(d.doc) == 0


def test_find_by_text_and_clear(pdf):
    d = PdfDocument()
    d.open(pdf)
    hits = sec.find_matches(d.doc, text="Nguyễn Văn A")
    assert len(hits) == 1
    sec.mark_redaction(d.page(0), hits[0][1])
    assert sec.clear_redaction_marks(d.doc) == 1
    with pytest.raises(sec.SecurityError):
        sec.find_matches(d.doc, regex="([")


def test_scrub_metadata(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    assert d.doc.metadata.get("author")
    d.doc.embfile_add("ghi_chu.txt", b"bi mat")
    sec.scrub(d.doc, {"metadata", "xml_metadata", "embedded_files"})
    assert not d.doc.metadata.get("author") and not d.doc.metadata.get("title")
    assert d.doc.embfile_count() == 0
    assert "Nội dung công khai" in _txt(d.page(0))


def test_presets():
    assert "print" not in sec.PRESETS["no_print"][1]
    assert "copy" not in sec.PRESETS["no_copy"][1] and "print" in sec.PRESETS["no_copy"][1]
    no_edit = sec.PRESETS["no_edit"][1]
    assert not {"modify", "annotate", "assemble", "form"} & no_edit
    assert sec.PRESETS["view_only"][1] == {"accessibility"}


def test_watermark(pdf):
    d = PdfDocument()
    d.open(pdf)
    n = sec.add_watermark(d.doc, sec.Watermark("BẢN QUYỀN – XUÂN MAI GREEN", "Gửi Phòng KH"))
    assert n == 2
    assert "BẢN QUYỀN" in _txt(d.page(0)) and "Gửi Phòng KH" in _txt(d.page(1))
    assert "Nội dung công khai" in _txt(d.page(0))      # nội dung gốc còn nguyên
    d.rotate_pages([1], 90)                              # trang xoay vẫn đóng dấu được
    assert sec.add_watermark(d.doc, sec.Watermark("MẬT"), [1]) == 1
    with pytest.raises(sec.SecurityError):
        sec.add_watermark(d.doc, sec.Watermark("  "))


def test_protect_full(pdf, tmp_path):
    d = PdfDocument()
    d.open(pdf)
    out = str(tmp_path / "bao_ve.pdf")
    sec.protect(d.doc, out, "", "chu456", sec.PRESETS["view_only"][1],
                watermark=sec.Watermark("MẬT"), rasterize_dpi=100)
    assert "Nội dung công khai" in _txt(d.page(0))       # tài liệu đang mở không đổi
    e = PdfDocument()
    e.open(out)
    assert e.page_count == 2 and e.encrypted
    assert not e.permitted(fitz.PDF_PERM_PRINT) and not e.permitted(fitz.PDF_PERM_COPY)
    assert not e.permitted(fitz.PDF_PERM_MODIFY)
    assert _txt(e.page(0)).strip() == ""                 # chỉ còn ảnh, không còn chữ
    assert len(e.page(0).get_images()) == 1
    assert abs(e.page(0).rect.width - d.page(0).rect.width) < 1
