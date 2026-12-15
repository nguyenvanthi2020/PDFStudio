"""OCR giữ cấu trúc: phân tích bố cục trang scan (cần Tesseract + gói 'vie') và dựng tệp đích."""
import shutil

import pytest

np = pytest.importorskip("numpy")
cv2 = pytest.importorskip("cv2")
pytest.importorskip("pytesseract")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from pdfstudio import config  # noqa: E402
from pdfstudio.core import ocr_build as B  # noqa: E402
from pdfstudio.core import ocr_layout as L  # noqa: E402

DPI = 300


def _have_tesseract() -> bool:
    try:
        from pdfstudio.core.tess import tess
        return "vie" in tess().get_languages(config="")
    except Exception:  # noqa: BLE001
        return False


needs_tess = pytest.mark.skipif(not _have_tesseract(),
                                reason="cần Tesseract có gói tiếng Việt")


def _font(size: int, bold: bool = False):
    path = config.vietnamese_font(bold)
    if not path:
        pytest.skip("không có phông Unicode")
    return ImageFont.truetype(path, size)


def make_page() -> Image.Image:
    """Trang A4 300 dpi: tiêu đề đậm, đoạn văn, bảng 4×3 có ô gộp, con dấu đỏ."""
    W, H = 2480, 3508
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    d.text((W // 2, 300), "BẢNG BÁO GIÁ", font=_font(80, True), fill="black", anchor="mm")
    body = _font(50)
    d.text((250, 480), "Kính gửi: Sở Nông nghiệp và Môi trường", font=_font(50, True), fill="black")
    d.text((250, 580), "Chúng tôi xin gửi bảng báo giá chi tiết như sau:", font=body, fill="black")
    xs, ys = [250, 450, 1500, 2230], [750, 870, 990, 1110, 1230]
    for x in xs:
        d.line((x, ys[0], x, ys[-1]), fill="black", width=4)
    for y in ys:
        d.line((xs[0], y, xs[-1], y), fill="black", width=4)
    d.rectangle((xs[0] + 3, ys[3] + 3, xs[2] - 3, ys[4] - 3), fill="white")   # gộp 2 cột hàng cuối
    d.line((xs[0], ys[4], xs[-1], ys[4]), fill="black", width=4)
    rows = [("STT", "Nội dung", "Giá trị"), ("1", "Hạ tầng kỹ thuật", "5.040.957.732"),
            ("2", "Phần mềm nội bộ", "2.475.915.634")]
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            d.text((xs[c] + 30, ys[r] + 30), text, font=_font(50, r == 0), fill="black")
    d.text(((xs[0] + xs[2]) // 2, ys[3] + 60), "TỔNG CỘNG", font=_font(50, True), fill="black",
           anchor="mm")
    d.text((xs[2] + 30, ys[3] + 30), "7.516.873.366", font=_font(50, True), fill="black")
    d.ellipse((1700, 1500, 2150, 1950), outline=(220, 30, 40), width=12)       # con dấu
    d.text((1925, 1725), "CÔNG TY", font=_font(50), fill=(220, 30, 40), anchor="mm")
    return im


# ------------------------------------------------------------------ hàm thuần
def test_segments_and_split():
    w = lambda t, x0, x1, y=100: L.Word(t, (x0, y, x1, y + 40), 90)   # noqa: E731
    line = L.Line([w("CÔNG", 0, 150), w("TY", 170, 230), w("MST:", 1500, 1640)])
    assert [[x.text for x in s] for s in L.segments(line)] == [["CÔNG", "TY"], ["MST:"]]
    full = L.Line([w("a", 100, 2000)])
    short = L.Line([w("b", 100, 900, 160)])
    nxt = L.Line([w("c", 100, 2000, 220)])
    parts = L.split_paragraphs([full, short, nxt], (100, 0, 2000, 3000))
    assert [len(p) for p in parts] == [2, 1]                      # xuống đoạn sau dòng ngắn


def test_primary_lang():
    assert L.primary_lang("vie+eng") == "vie" and L.primary_lang("eng") == "eng"
    assert L.primary_lang("vie+fra") == "vie+fra"


def test_tables_from_lines_only():
    page = np.array(make_page().convert("L"))
    bw = cv2.threshold(page, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    tables, _mask = L.find_tables(bw)
    assert len(tables) == 1
    t = tables[0]
    assert (t.n_rows, t.n_cols) == (4, 3)
    merged = [c for c in t.cells if c.colspan == 2]
    assert len(merged) == 1 and merged[0].row == 3 and merged[0].col == 0


def test_color_marks_find_stamp_not_text():
    rgb = np.array(make_page())
    mask, boxes = L.color_marks(rgb)
    assert len(boxes) == 1
    x0, y0, x1, y1 = boxes[0]
    assert 1650 < x0 < 1750 and 1450 < y0 < 1550 and x1 > 2100


# ------------------------------------------------------------------ toàn trang (cần Tesseract)
@needs_tess
@pytest.mark.parametrize("turn", [0, 90])
def test_analyze_page(turn):
    img = make_page()
    if turn:
        img = img.rotate(-turn, expand=True, fillcolor="white")    # scan bị xoay ngang
    lay = L.analyze_image(img, DPI, "vie+eng")
    assert lay.rotation == (turn % 360) and not lay.blank
    assert len(lay.tables) == 1
    t = lay.tables[0]
    grid = t.grid()
    assert "Hạ tầng" in grid[1][1] and grid[1][2].replace(" ", "") == "5.040.957.732"
    total = next(c for c in t.cells if c.colspan == 2)
    # chỉ kiểm tra bố cục; chữ có dấu chồng (Ổ/Ỏ) tuỳ phông và phiên bản Tesseract có thể đọc lệch
    assert "CỘNG" in total.text.upper() and total.bold
    assert t.cells[0].bold and not next(c for c in t.cells if c.row == 1 and c.col == 1).bold
    assert next(c for c in t.cells if c.row == 1 and c.col == 2).align == "right"
    texts = [p.text for p in lay.paragraphs]
    title = next(p for p in lay.paragraphs if "BÁO GIÁ" in p.text.upper())
    assert title.align == "center" and title.bold
    assert any(p.text.startswith("Kính gửi") and p.bold for p in lay.paragraphs), texts
    assert any(p.text.startswith("Chúng tôi") and not p.bold for p in lay.paragraphs), texts
    assert [f.kind for f in lay.figures] == ["stamp"]
    assert 10 < lay.body_size < 15                                  # chữ 50 px ở 300 dpi = 12 pt


@needs_tess
def test_blank_page():
    lay = L.analyze_image(Image.new("RGB", (1240, 1754), "white"), 150)
    assert lay.blank and lay.items == []


# ------------------------------------------------------------------ dựng tệp
def _fake_layout():
    w = lambda t, x0, y0, x1, y1, b=False: L.Word(t, (x0, y0, x1, y1), 95, b)   # noqa: E731
    title = L.Para([L.Line([w("BẢNG", 1000, 250, 1250, 330, True), w("GIÁ", 1270, 250, 1450, 330, True)])],
                   18, True, "center")
    head = L.Para([L.Line([w("CÔNG", 250, 100, 400, 140), w("TY", 410, 100, 470, 140),
                           w("MST:", 1600, 100, 1720, 140)])], 11)
    cells = [L.Cell(0, 0, 1, 1, (250, 750, 450, 870), [L.Line([w("STT", 280, 780, 400, 830, True)])], True, "center"),
             L.Cell(0, 1, 1, 1, (450, 750, 1500, 870), [L.Line([w("Nội", 480, 780, 560, 830), w("dung", 570, 780, 680, 830)])]),
             L.Cell(1, 0, 1, 2, (250, 870, 1500, 990), [L.Line([w("TỔNG", 700, 900, 900, 950, True)])], True, "center"),
             L.Cell(0, 2, 2, 1, (1500, 750, 2230, 990), [L.Line([w("7.516.873.366", 1800, 850, 2200, 900, True)])], True, "right")]
    table = L.Table((250, 750, 2230, 990), [250, 450, 1500, 2230], [750, 870, 990], cells)
    stamp = L.Figure((1700, 1500, 2150, 1950), Image.new("RGB", (450, 450), (230, 40, 40)), "stamp")
    lay = L.PageLayout(2480, 3508, DPI, 0, 0.0, items=[head, title, table, stamp], body_size=12,
                       image=Image.new("RGB", (2480, 3508), "white"), margins=(250, 100, 250, 300))
    return lay


@pytest.mark.parametrize("mode", ["flow", "layout"])
def test_build_docx(tmp_path, mode):
    import docx
    f = tmp_path / f"{mode}.docx"
    st = B.build_docx([_fake_layout()], str(f), mode)
    assert st == {"paragraphs": 2, "tables": 1, "figures": 1, "pages": 1}
    d = docx.Document(str(f))
    t = d.tables[0]
    assert len(t.rows) == 2 and len(t.columns) == 3
    assert t.cell(1, 0).text == t.cell(1, 1).text == "TỔNG"           # ô gộp ngang
    assert t.cell(0, 2).text == t.cell(1, 2).text == "7.516.873.366"   # ô gộp dọc
    assert t.cell(0, 0).paragraphs[0].runs[0].bold
    xml = d.element.xml
    assert ("framePr" in xml) == (mode == "layout") and "wp:anchor" in xml
    text = "\n".join(p.text for p in d.paragraphs)
    assert ("CÔNG TY\tMST:" if mode == "flow" else "CÔNG TY\nMST:") in text   # bố cục: mỗi cụm một khung


def test_build_xlsx_txt_pptx(tmp_path):
    import openpyxl
    import pptx
    lay = _fake_layout()
    B.build_xlsx([lay], str(tmp_path / "a.xlsx"))
    wb = openpyxl.load_workbook(tmp_path / "a.xlsx")
    ws = wb["Trang 1 - Bảng 1"]
    assert ws["C1"].value == 7516873366 and "A2:B2" in [str(r) for r in ws.merged_cells.ranges]
    assert "Văn bản" in wb.sheetnames
    B.build_txt([lay], str(tmp_path / "a.txt"))
    txt = (tmp_path / "a.txt").read_text(encoding="utf-8")
    assert "STT\tNội dung\t7.516.873.366" in txt and "CÔNG TY\tMST:" in txt
    B.build_pptx([lay], str(tmp_path / "a.pptx"))
    prs = pptx.Presentation(str(tmp_path / "a.pptx"))
    shapes = prs.slides[0].shapes
    assert any(s.has_table for s in shapes)
    assert any(s.has_text_frame and "BẢNG GIÁ" in s.text_frame.text for s in shapes)


@pytest.mark.skipif(shutil.which("soffice") is None, reason="chỉ để xem thử khi có LibreOffice")
def test_docx_opens_in_libreoffice(tmp_path):
    import subprocess
    f = tmp_path / "x.docx"
    B.build_docx([_fake_layout()], str(f), "layout")
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(f)],
                   capture_output=True, timeout=120, check=False)
    assert (tmp_path / "x.pdf").exists()
