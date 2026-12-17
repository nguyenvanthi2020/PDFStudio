"""Kiểm thử lõi PDF – cần PyMuPDF (tự bỏ qua nếu chưa cài).

Chạy:  pytest -q
"""

import pytest

fitz = pytest.importorskip("pymupdf")

from pdfstudio.config import vietnamese_font  # noqa: E402
from pdfstudio.core import annotations as ann  # noqa: E402
from pdfstudio.core import compare, convert, text_edit  # noqa: E402
from pdfstudio.core.document import PdfDocument, merge_pdfs  # noqa: E402

FONT = vietnamese_font()


def _txt(page):
    """Chữ trên trang, đổi dấu cách không ngắt (U+00A0) về dấu cách thường."""
    return page.get_text().replace("\u00a0", " ")


def _make_pdf(path, pages):
    """Tạo PDF thử: mỗi phần tử của `pages` là danh sách dòng chữ."""
    doc = fitz.open()
    for lines in pages:
        page = doc.new_page()
        y = 72
        for line in lines:
            kw = {"fontname": "vn", "fontfile": FONT} if FONT else {}
            page.insert_text((72, y), line, fontsize=12, **kw)
            y += 20
    doc.save(path)
    doc.close()
    return str(path)


def _make_table_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    rows = [["STT", "Loài cây", "AGB (t/ha)"], ["1", "Trang", "85,4"], ["2", "Bần", "120,7"]]
    x0, y0, cw, rh = 72, 72, 150, 24
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            rect = fitz.Rect(x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh)
            page.draw_rect(rect, color=(0, 0, 0), width=0.8)
            kw = {"fontname": "vn", "fontfile": FONT} if FONT else {}
            page.insert_text((rect.x0 + 4, rect.y1 - 7), val, fontsize=11, **kw)
    doc.save(path)
    doc.close()
    return str(path)


@pytest.fixture
def sample(tmp_path):
    return _make_pdf(tmp_path / "a.pdf", [["Trang một", "Rừng ngập mặn"], ["Trang hai"], ["Trang ba"]])


def test_open_save_undo(sample, tmp_path):
    d = PdfDocument()
    d.open(sample)
    assert d.page_count == 3
    d.delete_pages([1])
    assert d.page_count == 2 and d.modified
    d.undo()
    assert d.page_count == 3
    d.redo()
    assert d.page_count == 2
    out = d.save(tmp_path / "b.pdf")
    assert fitz.open(out).page_count == 2
    # lưu đè lên chính file đang mở
    d.save()
    d.close()


def test_move_and_rotate(sample):
    d = PdfDocument()
    d.open(sample)
    d.move_page(0, 2)
    assert "Trang một" in _txt(d.page(2))
    d.move_page(2, 0)
    assert "Trang một" in _txt(d.page(0))
    d.rotate_pages([0], 90)
    assert d.page(0).rotation == 90


def test_merge_split(sample, tmp_path):
    out = tmp_path / "m.pdf"
    merge_pdfs([sample, sample], str(out))
    assert fitz.open(out).page_count == 6
    d = PdfDocument()
    d.open(out)
    files = d.split([[0, 1], [2, 3, 4, 5]], str(tmp_path / "parts"), "m")
    assert [fitz.open(f).page_count for f in files] == [2, 4]


def test_annotations(sample):
    d = PdfDocument()
    d.open(sample)
    p = d.page(0)
    ann.add_highlight(p, fitz.Rect(60, 50, 300, 80))
    ann.add_note(p, fitz.Point(400, 100), "Ghi chú tiếng Việt")
    ann.add_rect(p, fitz.Rect(50, 200, 200, 300))
    ann.add_ink(p, [[(100, 400), (150, 420), (200, 400)]])
    assert len(list(p.annots())) == 4
    assert ann.delete_annot_at(p, fitz.Point(120, 250))
    assert len(list(p.annots())) == 3


@pytest.mark.skipif(FONT is None, reason="Không có font tiếng Việt trên máy")
def test_insert_text_vietnamese(sample):
    d = PdfDocument()
    d.open(sample)
    ann.insert_text_box(d.page(1), fitz.Rect(72, 300, 400, 340), "Đước đôi – Sú – Vẹt dù")
    assert "Đước đôi" in _txt(d.page(1))


def test_edit_and_replace(sample):
    d = PdfDocument()
    d.open(sample)
    span = text_edit.span_at(d.page(0), fitz.Point(80, 68))
    assert span is not None and "Trang một" in span.text
    text_edit.replace_span(d.page(0), span, "Trang đầu")
    txt = _txt(d.page(0))
    assert "Trang đầu" in txt and "Trang một" not in txt
    assert "Rừng ngập mặn" in txt          # dòng dưới không bị ảnh hưởng
    n = text_edit.find_and_replace(d.doc, "Trang", "Page")
    assert n >= 3


def test_convert_word_excel(tmp_path):
    src = _make_table_pdf(tmp_path / "t.pdf")
    stats = convert.to_excel(src, str(tmp_path / "t.xlsx"))
    assert stats["tables"] == 1
    from openpyxl import load_workbook
    ws = load_workbook(tmp_path / "t.xlsx").worksheets[0]
    values = [[c.value for c in r] for r in ws.iter_rows()]
    assert values[0] == ["STT", "Loài cây", "AGB (t/ha)"]
    assert values[2][2] == pytest.approx(120.7)
    pytest.importorskip("pdf2docx")
    convert.to_word(src, str(tmp_path / "t.docx"))
    assert (tmp_path / "t.docx").stat().st_size > 0


def test_compare(tmp_path):
    a = _make_pdf(tmp_path / "a.pdf", [["Diện tích 1200 ha", "giữ nguyên"], ["trang hai"]])
    b = _make_pdf(tmp_path / "b.pdf", [["Diện tích 1350 ha", "giữ nguyên"], ["trang hai", "dòng mới"]])
    res = compare.compare_pdfs(a, b)
    kinds = {(c.kind, c.a_text, c.b_text) for c in res.changes}
    assert ("replace", "1200", "1350") in kinds
    assert any(c.kind == "insert" and "mới" in c.b_text for c in res.changes)
    assert len(list(res.doc_a[0].annots())) >= 1
    assert "<table>" in compare.html_report(res)


def test_signatures_insert_delete(sample, tmp_path):
    from PIL import Image, ImageDraw

    from pdfstudio.core import signatures as sg
    from pdfstudio.core.signature_store import to_png_bytes

    im = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    ImageDraw.Draw(im).line([(10, 80), (100, 20), (200, 80), (290, 30)], fill=(0, 0, 160, 255), width=5)
    png = to_png_bytes(im)

    d = PdfDocument()
    d.open(sample)
    # ảnh nền thường (không phải chữ ký) – không được xoá nhầm
    bg = d.page(0).insert_image(fitz.Rect(300, 400, 500, 500), stream=png)
    x1 = sg.insert_signature(d.page(0), fitz.Rect(72, 600, 222, 650), png)
    x2 = sg.insert_signature(d.page(1), fitz.Rect(72, 600, 222, 650), png)
    x3 = sg.insert_signature(d.page(1), fitz.Rect(300, 600, 450, 650), png)
    assert len({bg, x1, x2, x3}) == 4                 # mỗi lần chèn là ảnh riêng
    assert not sg.is_signature(d.doc, bg)
    assert len(sg.signatures_on_page(d.page(0))) == 1  # ảnh nền không bị tính
    hit = sg.signature_at(d.page(0), fitz.Point(140, 625))
    assert hit and hit[0] == x1
    assert sg.signature_at(d.page(0), fitz.Point(400, 450)) is None

    # lưu rồi mở lại vẫn nhận ra chữ ký
    out = d.save(tmp_path / "signed.pdf")
    d2 = PdfDocument()
    d2.open(out)
    assert sg.count_signatures(d2.doc) == 3
    xr, _ = sg.signature_at(d2.page(0), fitz.Point(140, 625))
    sg.delete_signature(d2.page(0), xr)
    assert sg.count_signatures(d2.doc) == 2
    assert len(sg.signatures_on_page(d2.page(1))) == 2  # trang 2 không bị ảnh hưởng
    # ảnh nền vẫn còn nguyên
    assert any(i["xref"] == bg and fitz.Rect(i["bbox"]).width > 100
               for i in d2.page(0).get_image_info(xrefs=True))


def test_signature_default_rect_inside_page(sample):
    from pdfstudio.core import signatures as sg
    d = PdfDocument()
    d.open(sample)
    page = d.page(0)
    r = sg.default_rect(page, fitz.Point(5, 5), aspect=0.4)
    assert page.rect.contains(r)
    assert abs(r.width - sg.DEFAULT_WIDTH) < 0.01


def test_manual_bundled():
    from pdfstudio.resources import manual_path
    p = manual_path()
    assert p is not None and p.stat().st_size > 100_000
    with fitz.open(p) as doc:
        toc = doc.get_toc()
        assert doc.page_count >= 20
        assert sum(1 for lvl, *_ in toc if lvl == 1) >= 15      # đủ 15 mục chính
        assert any("Bảo mật" in t for _l, t, _p in toc)


def test_move_pages_group(tmp_path):
    path = _make_pdf(tmp_path / "m.pdf", [[f"Trang {i}"] for i in range(1, 7)])
    d = PdfDocument()
    d.open(path)
    first = lambda: [_txt(d.page(i)).split()[1] for i in range(d.page_count)]  # noqa: E731
    assert d.move_pages([1, 2], 5) == [3, 4]          # chèn trước trang 6 (chỉ số 5)
    assert first() == ["1", "4", "5", "2", "3", "6"]
    d.undo()
    assert first() == ["1", "2", "3", "4", "5", "6"]
    assert d.move_pages([4, 5], 0) == [0, 1]
    assert first() == ["5", "6", "1", "2", "3", "4"]
    assert d.move_pages([0], 1) == [0]                # không đổi gì
    d.close()
