"""Kiểm thử ký số – cần PyMuPDF và pyHanko (tự bỏ qua nếu chưa cài).

Dùng chứng thư tự ký tạo tạm, không cần USB token.
"""

import pytest

fitz = pytest.importorskip("pymupdf")
pytest.importorskip("pyhanko")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.serialization import pkcs12  # noqa: E402

from pdfstudio.core import digital_sign as ds  # noqa: E402
from pdfstudio.core.document import PdfDocument  # noqa: E402

PW = "123456"


@pytest.fixture
def cert(tmp_path):
    pfx = tmp_path / "thu.pfx"
    info = ds.make_test_certificate(pfx, PW, "Nguyễn Văn Thử", "Viện Thử nghiệm")
    # thư mục chứng thư gốc tin cậy chứa chính chứng thư tự ký
    roots = tmp_path / "roots"
    roots.mkdir()
    _k, c, _x = pkcs12.load_key_and_certificates(pfx.read_bytes(), PW.encode())
    (roots / "thu.pem").write_bytes(c.public_bytes(serialization.Encoding.PEM))
    return str(pfx), info, str(roots)


@pytest.fixture
def pdf(tmp_path):
    doc = fitz.open()
    for i in range(2):
        doc.new_page().insert_text((72, 72), f"Trang {i + 1} – báo cáo", fontsize=14)
    p = tmp_path / "goc.pdf"
    doc.save(p)
    return str(p)


def _spec(pfx, info):
    return ds.SignerSpec(kind="pfx", pfx_path=pfx, password=PW, signer_name=info.subject_cn)


def test_sign_visible_and_verify(pdf, cert, tmp_path):
    pfx, info, roots = cert
    out = str(tmp_path / "daky.pdf")
    opts = ds.SignOptions(page=1, rect=(300, 650, 500, 725), reason="Phê duyệt",
                          location="Hà Nội", appearance=ds.Appearance(show_location=True))
    ds.sign_pdf(pdf, out, _spec(pfx, info), opts)

    assert ds.is_signed(out)
    d = PdfDocument()
    d.open(out)
    assert d.signed
    widgets = [w for w in d.page(1).widgets() if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE]
    assert len(widgets) == 1
    assert abs(widgets[0].rect.x0 - 300) < 1 and abs(widgets[0].rect.y0 - 650) < 1

    res = ds.verify_pdf(out, trust_roots_dir=roots, allow_fetching=False)
    assert len(res) == 1
    r = res[0]
    assert r.intact and r.valid and r.covers_whole_file
    assert r.signer == "Nguyễn Văn Thử"
    assert r.page == 1
    assert r.trusted and r.level == "ok"

    # không có chứng thư gốc → hợp lệ nhưng chưa tin cậy
    r2 = ds.verify_pdf(out, trust_roots_dir=None, allow_fetching=False)[0]
    assert r2.intact and r2.valid and not r2.trusted and r2.level == "warn"


def test_sign_invisible_and_cosign(pdf, cert, tmp_path):
    pfx, info, roots = cert
    first = str(tmp_path / "ky1.pdf")
    second = str(tmp_path / "ky2.pdf")
    ds.sign_pdf(pdf, first, _spec(pfx, info), ds.SignOptions(appearance=ds.Appearance(visible=False)))
    ds.sign_pdf(first, second, _spec(pfx, info),
                ds.SignOptions(page=0, rect=(72, 700, 272, 775)))
    res = ds.verify_pdf(second, trust_roots_dir=roots, allow_fetching=False)
    assert len(res) == 2
    assert all(r.intact and r.valid for r in res)
    assert res[0].field_name != res[1].field_name
    assert res[0].page is None                      # chữ ký đầu là chữ ký ẩn
    assert not res[0].covers_whole_file             # chữ ký đầu: có thêm chữ ký sau
    assert res[1].covers_whole_file


def test_tampering_detected(pdf, cert, tmp_path):
    pfx, info, roots = cert
    out = str(tmp_path / "daky.pdf")
    ds.sign_pdf(pdf, out, _spec(pfx, info), ds.SignOptions(page=0, rect=(72, 700, 272, 775)))
    # sửa nội dung rồi lưu lại bằng PdfDocument (ghi lại toàn bộ file)
    d = PdfDocument()
    d.open(out)
    d.checkpoint()
    d.page(0).insert_text((72, 300), "Nội dung chèn thêm sau khi ký", fontsize=12)
    tampered = d.save(tmp_path / "bi_sua.pdf")
    res = ds.verify_pdf(str(tampered), trust_roots_dir=roots, allow_fetching=False)
    assert not res or res[0].level == "bad" or not res[0].covers_whole_file


def test_save_unmodified_signed_keeps_bytes(pdf, cert, tmp_path):
    pfx, info, roots = cert
    out = str(tmp_path / "daky.pdf")
    ds.sign_pdf(pdf, out, _spec(pfx, info), ds.SignOptions(appearance=ds.Appearance(visible=False)))
    d = PdfDocument()
    d.open(out)
    copy = d.save(tmp_path / "ban_sao.pdf")        # "Lưu thành" khi chưa sửa gì
    assert open(copy, "rb").read() == open(out, "rb").read()
    assert ds.verify_pdf(str(copy), trust_roots_dir=roots, allow_fetching=False)[0].level == "ok"


def test_signed_edit_warning_called_once(pdf, cert, tmp_path):
    pfx, info, _roots = cert
    out = str(tmp_path / "daky.pdf")
    ds.sign_pdf(pdf, out, _spec(pfx, info), ds.SignOptions(appearance=ds.Appearance(visible=False)))
    calls = []
    d = PdfDocument()
    d.on_first_signed_edit = lambda: calls.append(1)
    d.open(out)
    d.rotate_pages([0], 90)
    d.rotate_pages([0], 90)
    assert calls == [1]


def test_wrong_password(pdf, cert, tmp_path):
    pfx, info, _roots = cert
    bad = ds.SignerSpec(kind="pfx", pfx_path=pfx, password="sai")
    with pytest.raises(ds.SigningError):
        ds.sign_pdf(pdf, str(tmp_path / "x.pdf"), bad, ds.SignOptions())
