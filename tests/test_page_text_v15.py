"""v1.5: căn thẳng / xén / khổ giấy, font chữ, sửa chữ trực tiếp (phần lõi) – cần PyMuPDF."""

import pytest

fitz = pytest.importorskip("pymupdf")

from pdfstudio.config import vietnamese_font  # noqa: E402
from pdfstudio.core import fonts  # noqa: E402
from pdfstudio.core import page_geometry as pg  # noqa: E402
from pdfstudio.core import text_edit as te  # noqa: E402

FONT = vietnamese_font()
KW = {"fontname": "vn", "fontfile": FONT} if FONT else {}


def _txt(page):
    return page.get_text().replace(" ", " ")


def _doc(lines, size=12, width=595, height=842, x=72, y0=100, pitch=18):
    doc = fitz.open()
    page = doc.new_page(width=width, height=height)
    page.insert_text((x, y0), "\n".join(lines), fontsize=size, lineheight=pitch / size, **KW)
    return doc


def _text_page(n_lines=30):
    """Trang giống bản scan chữ: nhiều dòng chữ ngang."""
    return _doc([f"Dòng {i:02d} rừng ngập mặn ven biển Bắc Bộ – đước vẹt sú mắm bần"
                 for i in range(n_lines)], size=11, y0=90, pitch=22)


# ------------------------------------------------------------------ fonts
@pytest.fixture
def fake_fonts():
    if not FONT:
        pytest.skip("không có font tiếng Việt")
    bold = vietnamese_font(bold=True) or FONT
    fonts.set_faces([
        fonts.Face("Arial", "Regular", FONT, 0, False, False, True),
        fonts.Face("Arial", "Bold", bold, 0, True, False, True),
        fonts.Face("Times New Roman", "Regular", FONT, 0, False, False, True),
        fonts.Face("Symbolic", "Regular", FONT, 0, False, False, False),
    ])
    yield
    fonts.set_faces([])
    fonts._faces = None
    fonts.set_default_family(None)


def test_font_registry(fake_fonts):
    assert fonts.families() == ["Arial", "Times New Roman"]          # bỏ font thiếu dấu
    assert "Symbolic" in fonts.families(vietnamese_only=False)
    assert fonts.match_pdf_font("ABCDEF+TimesNewRomanPS-BoldMT") == "Times New Roman"
    assert fonts.match_pdf_font("Arial,Bold") == "Arial"
    assert fonts.match_pdf_font("KhongCoFont") is None
    assert fonts.resolve("arial", bold=True)[0] == (vietnamese_font(bold=True) or FONT)
    assert fonts.resolve("Không có") is None
    fonts.set_default_family("Times New Roman")
    assert fonts.default_family() == "Times New Roman"


def test_real_font_scan(tmp_path, monkeypatch):
    if not FONT:
        pytest.skip("không có font tiếng Việt")
    import shutil
    from pathlib import Path
    d = tmp_path / "fonts"
    d.mkdir()
    shutil.copy(FONT, d / Path(FONT).name)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "la"))
    faces = fonts.scan([d])
    assert len(faces) == 1 and faces[0].vietnamese
    assert (tmp_path / "la" / "PDFStudio" / "fonts.json").is_file()
    assert fonts.scan([d])[0].family == faces[0].family          # đọc lại từ đệm


# ------------------------------------------------------------------ sửa chữ trực tiếp
def test_block_rewrite_keeps_unchanged_lines():
    doc = _doc(["Dòng thứ nhất giữ nguyên", "Dòng thứ hai cần sửa", "Dòng thứ ba"])
    page = doc[0]
    blk = te.block_at(page, fitz.Point(90, 100 + 18 - 4))
    assert blk is not None and "Dòng thứ hai cần sửa" in blk.text.split("\n")
    if len(blk.lines) >= 2:
        assert abs(blk.pitch - 18) < 1
    assert te.block_at(page, fitz.Point(500, 700)) is None
    changed = te.rewrite_block(page, blk, blk.text.replace("Dòng thứ hai cần sửa", "Dòng hai ĐÃ SỬA")
                               + "\nDòng mới thêm")
    assert changed
    t = _txt(page)
    assert "Dòng hai ĐÃ SỬA" in t and "cần sửa" not in t
    assert "Dòng thứ nhất giữ nguyên" in t and "Dòng thứ ba" in t and "Dòng mới thêm" in t
    # dòng mới nằm dưới dòng cuối, cùng khoảng cách dòng
    r_new = page.search_for("Dòng mới thêm")[0]
    r_last = page.search_for(blk.lines[-1].text)[0]
    assert 12 < r_new.y0 - r_last.y0 < 24
    assert not te.rewrite_block(page, te.block_at(page, fitz.Point(90, 96)),
                                te.block_at(page, fitz.Point(90, 96)).text)


def test_rewrite_block_with_font_and_delete_line(fake_fonts):
    doc = _doc(["Một", "Hai", "Ba"])
    page = doc[0]
    blk = te.block_at(page, fitz.Point(80, 96))
    st = te.TextStyle("Arial", 14, (0.8, 0, 0), True, False)
    lines = blk.text.split("\n")
    te.rewrite_block(page, blk, "\n".join(lines[:-1] or ["Mới"]), st)
    t = _txt(page)
    assert lines[-1] not in t.split() or len(lines) == 1
    sizes = {round(s["size"]) for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])
             for s in ln["spans"]}
    assert 14 in sizes


def test_insert_lines_new_text(fake_fonts):
    doc = fitz.open()
    page = doc.new_page()
    te.insert_lines(page, fitz.Point(100, 200), "Chữ mới thêm\nDòng thứ hai",
                    te.TextStyle("Times New Roman", 12, (0, 0, 0), False, True))
    t = _txt(page)
    assert "Chữ mới thêm" in t and "Dòng thứ hai" in t
    r = page.search_for("Chữ mới thêm")[0]
    assert abs(r.x0 - 100) < 3.5 and 198 <= r.y0 <= 206      # nghiêng giả làm lệch nhẹ mép trái


def test_select_copy_delete_restyle(fake_fonts):
    doc = _doc(["Rừng ngập mặn ven biển", "Bắc Bộ Việt Nam"])
    page = doc[0]
    r1 = page.search_for("ngập")[0]
    r2 = page.search_for("Bắc")[0]
    words = te.words_between(page, r1.tl + (1, 3), r2.br - (1, 3))
    assert te.words_text(words) == "ngập mặn ven biển\nBắc"
    assert te.delete_words(page, words[:2]) == 2
    t = _txt(page)
    assert "ngập" not in t and "mặn" not in t and "Rừng" in t and "ven biển" in t
    rest = te.words_between(page, page.search_for("ven")[0].tl + (1, 3),
                            page.search_for("biển")[0].tl + (1, 3))
    te.restyle_words(page, rest, te.TextStyle("Arial", 16, (0, 0, 1), True, False))
    assert "ven biển" in _txt(page)
    st = te.style_at_words(page, te.words_between(page, page.search_for("ven")[0].tl + (1, 3),
                                                  page.search_for("ven")[0].tl + (1, 3)))
    assert abs(st.size - 16) < 0.6 and st.bold


# ------------------------------------------------------------------ căn thẳng
def test_rotate_sign_and_deskew_roundtrip():
    pytest.importorskip("cv2")
    assert pg.rotate_sign() in (1, -1)
    doc = _text_page()
    doc.set_toc([[1, "Trang đầu", 1]])
    assert abs(pg.detect_skew(doc[0])) < 0.3
    pg.deskew_page(doc, 0, 3.0)                    # làm nghiêng 3° (ngược kim đồng hồ)
    ang = pg.detect_skew(doc[0])
    assert abs(ang + 3.0) < 0.6                    # cần xoay −3° để thẳng lại
    assert doc[0].rect == fitz.Rect(0, 0, 595, 842)
    assert "rừng ngập mặn" in _txt(doc[0])         # vẫn là chữ, không thành ảnh
    done = pg.auto_deskew(doc, [0])
    assert 0 in done
    assert abs(pg.detect_skew(doc[0])) < 0.5
    assert doc.get_toc()[0][1] == "Trang đầu"       # mục lục giữ nguyên


def test_deskew_keeps_annotations_visible():
    doc = _text_page(5)
    doc[0].add_rect_annot(fitz.Rect(100, 300, 200, 350))
    pg.deskew_page(doc, 0, 2.0)
    assert not list(doc[0].annots())               # chú thích đã gộp vào nội dung trang
    assert doc[0].get_drawings()                   # …và vẫn được vẽ


# ------------------------------------------------------------------ xén, khổ giấy
def test_crop_uncrop_and_auto_crop():
    doc = _doc(["Nội dung ở giữa trang"], y0=400, x=200)
    doc.new_page()
    pg.crop_pages(doc, [0, 1], fitz.Rect(50, 50, 400, 600))
    assert doc[0].rect.width == pytest.approx(350) and doc[1].rect.height == pytest.approx(550)
    assert "Nội dung" in _txt(doc[0])
    pg.uncrop_pages(doc, [0, 1])
    assert doc[0].rect == fitz.Rect(0, 0, 595, 842)
    box = pg.content_box(doc[0], pad=0)
    assert box is not None and box.x0 > 150 and box.y0 > 350 and box.height < 40
    assert pg.auto_crop(doc, [0, 1]) == 1          # trang 2 trống → không xén
    assert doc[0].rect.width < 300 and "Nội dung" in _txt(doc[0])
    with pytest.raises(ValueError):
        pg.crop_page(doc[1], fitz.Rect(0, 0, 5, 5))


def test_resize_to_a4_landscape_and_fit():
    doc = _doc(["Khổ Letter"], width=612, height=792)
    pg.resize_pages(doc, [0], "A4", "landscape")
    w, h = fitz.paper_size("a4")
    assert doc[0].rect.width == pytest.approx(h) and doc[0].rect.height == pytest.approx(w)
    assert "Khổ Letter" in _txt(doc[0])
    assert pg.paper_dims("A3", "auto", 100, 50)[0] > pg.paper_dims("A3", "auto", 100, 50)[1]
    doc2 = _doc(["Giữ cỡ"], width=300, height=300)
    pg.resize_page(doc2, 0, 600, 600, fit=False)
    r = doc2[0].search_for("Giữ cỡ")[0]
    assert r.x0 > 150                               # đặt giữa, không phóng to


def test_underline_strike_and_remove(fake_fonts):
    doc = _doc(["Gạch chân và gạch ngang"])
    page = doc[0]
    n0 = len(page.get_drawings())
    words = te.words_between(page, page.search_for("Gạch")[0].tl + (1, 3),
                             page.search_for("ngang")[0].br - (1, 3))
    te.restyle_words(page, words, te.TextStyle("Arial", 12, (0, 0, 0), False, False, True, True))
    assert len(page.get_drawings()) >= n0 + 2          # một gạch chân + một gạch ngang
    words = te.words_between(page, page.search_for("Gạch")[0].tl + (1, 3),
                             page.search_for("ngang")[0].br - (1, 3))
    te.restyle_words(page, words, te.TextStyle("Arial", 12))
    if hasattr(fitz, "PDF_REDACT_TEXT_NONE"):
        assert len(page.get_drawings()) == n0          # bỏ gạch → đường kẻ cũ được xoá
    assert "Gạch chân và gạch ngang" in _txt(page)


def test_block_align_center_right():
    doc = _doc(["Dòng ngắn", "Một dòng dài hơn nhiều so với dòng trên"], x=100)
    page = doc[0]
    blk = te.block_at(page, fitz.Point(110, 96))
    assert blk.align == "left"
    x0, x1 = blk.bbox.x0, blk.bbox.x1
    te.rewrite_block(page, blk, blk.text, te.TextStyle(blk.style.family, blk.style.size,
                                                       align="right"))
    r = page.search_for("Dòng ngắn")[0]
    if len(blk.lines) >= 2:                              # hai dòng cùng một đoạn
        assert abs(r.x1 - x1) < 2.5 and r.x0 > x0 + 20  # canh phải theo mép phải của đoạn
    else:
        assert abs(r.x1 - x1) < 2.5
    doc2 = fitz.open()
    p2 = doc2.new_page()
    te.insert_lines(p2, fitz.Point(300, 200), "Giữa", te.TextStyle(None, 12, align="center"))
    rr = p2.search_for("Giữa")[0]
    assert abs((rr.x0 + rr.x1) / 2 - 300) < 2


def test_sub_superscript_runs(fake_fonts):
    doc = fitz.open()
    page = doc.new_page()
    st = te.TextStyle("Arial", 12)
    te.insert_lines(page, fitz.Point(100, 100), "H2O và m2", st,
                    runs=[[("H", None), ("2", "sub"), ("O và m", None), ("2", "sup")]])
    blk = te.block_at(page, fitz.Point(102, 108))
    assert blk is not None
    runs = blk.runs()[0]
    assert ("2", "sub") in runs and ("2", "sup") in runs       # nhận lại được chỉ số dưới/trên
    sizes = sorted({round(sp.size, 1) for sp in blk.lines[0].spans})
    assert sizes[0] < sizes[-1] * 0.8
    # sửa chữ ở dòng khác của đoạn không làm mất chỉ số; đổi thành chữ thường khi runs bỏ chỉ số
    assert not te.rewrite_block(page, blk, blk.text, None, blk.runs())
    te.rewrite_block(page, blk, "H2O và m2", None, [[("H2O và m2", None)]])
    blk2 = te.block_at(page, fitz.Point(102, 108))
    assert all(sc is None for _t, sc in blk2.runs()[0])
    # bôi đen rồi bấm chỉ số trên
    w = te.words_between(page, page.search_for("m2")[0].tl + (1, 3), page.search_for("m2")[0].tl + (1, 3))
    te.restyle_words(page, w, te.TextStyle("Arial", 12, script="sup"))
    spans = [sp for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])
             for sp in ln["spans"] if "m2" in sp["text"]]
    assert spans and spans[0]["size"] < 9


def test_justify_and_line_spacing(fake_fonts):
    lines = ["Rừng ngập mặn ven biển Bắc Bộ có nhiều loài cây",
             "Đước vẹt sú mắm bần trang",
             "Dòng cuối đoạn"]
    doc = _doc(lines, x=72, pitch=15)
    page = doc[0]
    blk = te.block_at(page, fitz.Point(80, 96))
    assert blk.line_spacing in te.LINE_SPACINGS
    x1 = blk.bbox.x1
    st = te.TextStyle(blk.style.family, blk.style.size, align="justify", line_spacing=2.0)
    te.rewrite_block(page, blk, blk.text, st)
    t = _txt(page)
    assert "Đước" in t and "Dòng cuối đoạn" in t
    if len(blk.lines) >= 3:
        r_last_word = page.search_for("trang")[0]
        assert abs(r_last_word.x1 - x1) < 3            # dòng giữa dàn đủ tới mép phải
        r_end = page.search_for("Dòng cuối đoạn")[0]
        assert r_end.x1 < x1 - 20                      # dòng cuối đoạn không dàn
        y1 = page.search_for("Rừng")[0].y0
        y2 = page.search_for("Đước")[0].y0
        assert abs((y2 - y1) - blk.style.size * te.SINGLE_PITCH * 2.0) < 1.5
    doc2 = fitz.open()
    p2 = doc2.new_page()
    te.insert_lines(p2, fitz.Point(100, 100), "Một\nHai", te.TextStyle(None, 10, line_spacing=1.5))
    d = p2.search_for("Hai")[0].y0 - p2.search_for("Một")[0].y0
    assert abs(d - 10 * te.SINGLE_PITCH * 1.5) < 1


def test_wrap_runs_fits_width(fake_fonts):
    st = te.TextStyle("Arial", 11)
    para = [("Rừng ngập mặn ven biển Bắc Bộ có nhiều loài cây ngập mặn quý như đước vẹt sú mắm "
             "bần trang, góp phần chắn sóng bảo vệ đê biển và lưu giữ các-bon", None)]
    lines = te.wrap_runs(para, 200, st)
    assert len(lines) >= 3
    assert all(te._runs_width(ln, st) <= 200 * 1.02 + 11 * 0.3 + 0.01 for ln in lines)
    one = [("Ghi khi lưu", None)]                      # vừa đúng bề rộng của chính nó → một dòng
    assert te.wrap_runs(one, te._runs_width(one, st), st) == [one]
    assert " ".join("".join(t for t, _s in ln) for ln in lines) == para[0][0]
    chem = te.wrap_runs([("Khí CO", None), ("2", "sub"), (" và H", None), ("2", "sub"), ("O", None)],
                        1000, st)
    assert chem == [[("Khí CO", None), ("2", "sub"), (" và H", None), ("2", "sub"), ("O", None)]]
