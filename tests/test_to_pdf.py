"""Kiểm thử chuyển tệp khác sang PDF và danh sách tệp gần đây.

Phần thuần Python chạy mọi nơi; phần tạo PDF cần PyMuPDF (tự bỏ qua nếu chưa cài).
"""

import sys
from pathlib import Path

import pytest

from pdfstudio.core import to_pdf as tp
from pdfstudio.recent import RecentFiles, menu_label


# ------------------------------------------------------------- tệp gần đây
def test_recent_order_dedupe_limit(tmp_path):
    files = [tmp_path / f"f{i}.pdf" for i in range(5)]
    for f in files:
        f.write_bytes(b"%PDF")
    r = RecentFiles(limit=3)
    for f in files:
        r.add(str(f))
    assert [Path(p).name for p in r.items] == ["f4.pdf", "f3.pdf", "f2.pdf"]
    r.add(str(files[2]))
    assert Path(r.items[0]).name == "f2.pdf" and len(r) == 3
    assert r.remove(str(files[3])) and len(r) == 2
    # nạp lại từ danh sách đã lưu giữ đúng thứ tự
    r2 = RecentFiles(r.items, limit=3)
    assert r2.items == r.items


def test_recent_prune_missing(tmp_path):
    a = tmp_path / "a.pdf"
    a.write_bytes(b"%PDF")
    r = RecentFiles([str(tmp_path / "gone.pdf"), str(a)])
    gone = r.prune_missing()
    assert [Path(p).name for p in gone] == ["gone.pdf"]
    assert [Path(p).name for p in r.items] == ["a.pdf"]


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="chỉ Windows không phân biệt hoa/thường")
def test_recent_case_insensitive_windows(tmp_path):
    r = RecentFiles()
    r.add(str(tmp_path / "A.pdf"))
    r.add(str(tmp_path / "a.PDF"))
    assert len(r) == 1


def test_menu_label():
    lab = menu_label(1, "/rat/dai/" + "x" * 120 + "/Báo cáo & tổng hợp.pdf")
    assert lab.startswith("&1  Báo cáo && tổng hợp.pdf") and "…" in lab
    assert menu_label(10, "/a/b.pdf").startswith("1&0")


# ------------------------------------------------------------- phân loại, tiện ích
def test_classify():
    assert tp.classify("a.DOCX") == "word"
    assert tp.classify("b.xls") == "excel"
    assert tp.classify("c.pptx") == "powerpoint"
    assert tp.classify("d.JPG") == "image"
    assert tp.classify("e.txt") == "text"
    assert tp.classify("f.pdf") == "pdf"
    assert tp.classify("g.zip") is None
    assert "*.docx" in tp.file_filter()


def test_unique_path(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"x")
    taken = set()
    p1 = tp.unique_path(tmp_path / "a.pdf", taken)
    p2 = tp.unique_path(tmp_path / "a.pdf", taken)
    assert Path(p1).name == "a (1).pdf" and Path(p2).name == "a (2).pdf"


def test_page_size_and_box():
    o = tp.ImageOptions(page="A4", orientation="auto", margin_mm=10)
    w, h = tp.page_size_for(4000, 3000, o)
    assert w > h                                   # ảnh ngang → trang ngang
    x0, y0, x1, y1 = tp.image_box(w, h, 4000, 3000, o)
    assert x0 >= 10 * tp.MM - 0.01 and x1 <= w - 10 * tp.MM + 0.01
    assert abs((x1 - x0) / (y1 - y0) - 4 / 3) < 1e-6
    # ảnh nhỏ không bị phóng to quá kích thước 96 dpi
    x0, y0, x1, y1 = tp.image_box(595, 842, 96, 96, o)
    assert abs((x1 - x0) - 72) < 1e-6
    o2 = tp.ImageOptions(page="image", margin_mm=0)
    assert tp.page_size_for(300, 600, o2, (300, 300)) == pytest.approx((72, 144))
    assert tp.page_size_for(150, 150, o2, (72, 72)) == pytest.approx((72, 72))   # 72 dpi → 150 mặc định


def test_wrap_text():
    out = tp.wrap_text("một hai ba bốn năm\n\n\tthụt", 9, len)
    assert out[0] == "một hai" and "" in out
    assert all(len(x) <= 9 for x in out)
    assert tp.wrap_text("x" * 25, 10, len) == ["x" * 10, "x" * 10, "x" * 5]


def test_cell_text():
    from datetime import date, datetime
    assert tp.cell_text(1234567) == "1.234.567"
    assert tp.cell_text(3.0) == "3"
    assert tp.cell_text(1234.5) == "1.234,5"
    assert tp.cell_text(date(2026, 12, 12)) == "12/12/2026"
    assert tp.cell_text(datetime(2026, 1, 2, 8, 30)) == "02/01/2026 08:30"
    assert tp.cell_text(None) == ""


def test_read_text_encodings(tmp_path):
    s = "Tiếng Việt có dấu"
    for enc in ("utf-8", "utf-8-sig", "utf-16"):
        f = tmp_path / f"{enc}.txt"
        f.write_bytes(s.encode(enc))
        assert tp.read_text_file(str(f)) == s


def test_engine_order():
    assert tp.engine_order("word", "auto", ".docx") == ["msoffice", "libreoffice", "basic"]
    assert tp.engine_order("word", "auto", ".doc") == ["msoffice", "libreoffice"]
    assert tp.engine_order("excel", "libreoffice", ".xlsx") == ["libreoffice"]
    cmd = tp.libreoffice_command("soffice", "a.docx", "out", "/tmp/prof")
    assert cmd[0] == "soffice" and "--headless" in cmd and cmd[-1] == "a.docx"
    assert cmd[1].startswith("-env:UserInstallation=file:")


# ------------------------------------------------------------- đọc nội dung (engine basic)
def test_docx_blocks(tmp_path):
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_heading("Báo cáo kiểm kê", 1)
    d.add_paragraph("Đoạn mở đầu.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Xã", "Diện tích"
    t.cell(1, 0).text, t.cell(1, 1).text = "Tân Lập", "12,5"
    d.add_paragraph("Kết luận.")
    f = tmp_path / "a.docx"
    d.save(f)
    blocks = tp.docx_blocks(str(f))
    kinds = [type(b).__name__ for b in blocks]
    assert kinds == ["TextBlock", "TextBlock", "TableBlock", "TextBlock"]
    assert blocks[0].bold and blocks[0].size > 12
    assert blocks[2].rows == [["Xã", "Diện tích"], ["Tân Lập", "12,5"]]


def test_xlsx_and_csv_blocks(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tổng hợp"
    ws.append(["Tên", "Số lượng"])
    ws.append(["Keo", 1500])
    ws2 = wb.create_sheet("Phụ lục")
    ws2.append(["A"])
    f = tmp_path / "a.xlsx"
    wb.save(f)
    blocks = tp.xlsx_blocks(str(f))
    assert [b.title for b in blocks] == ["Tổng hợp", "Phụ lục"]
    assert blocks[0].rows[1] == ["Keo", "1.500"]
    assert len(tp.xlsx_blocks(str(f), active_only=True)) == 1
    c = tmp_path / "a.csv"
    c.write_text("Tên;Giá\nGạo;20000\n", encoding="utf-8")
    assert tp.csv_blocks(str(c))[0].rows == [["Tên", "Giá"], ["Gạo", "20000"]]


def test_image_frames_exif_and_tiff(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    # JPEG có EXIF xoay 90° → khung hình đã xoay (rộng ↔ cao)
    im = Image.new("RGB", (40, 20), "red")
    exif = Image.Exif()
    exif[0x0112] = 6
    j = tmp_path / "r.jpg"
    im.save(j, exif=exif)
    fr = tp.image_frames(str(j))
    assert len(fr) == 1 and (fr[0].width, fr[0].height) == (20, 40)
    # JPEG thường: giữ nguyên byte gốc
    j2 = tmp_path / "n.jpg"
    im.save(j2, dpi=(300, 300))
    fr = tp.image_frames(str(j2))
    assert fr[0].data == j2.read_bytes() and fr[0].dpi[0] == pytest.approx(300, abs=1)
    # TIFF 3 trang
    t = tmp_path / "m.tif"
    im.save(t, save_all=True, append_images=[im.copy(), im.copy()])
    assert len(tp.image_frames(str(t))) == 3
    # PNG bảng màu có trong suốt
    p = tmp_path / "p.png"
    Image.new("P", (10, 10)).save(p, transparency=0)
    assert tp.image_frames(str(p))[0].data[:4] == b"\x89PNG"


# ------------------------------------------------------------- tạo PDF (cần PyMuPDF)
def test_convert_images_text_office_basic(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    Image = pytest.importorskip("PIL.Image")
    docx = pytest.importorskip("docx")
    img = tmp_path / "anh.png"
    Image.new("RGB", (800, 400), "blue").save(img)
    txt = tmp_path / "ghi_chu.txt"
    txt.write_text("Dòng tiếng Việt có dấu.\n" * 200, encoding="utf-8")
    d = docx.Document()
    d.add_heading("Tiêu đề", 1)
    d.add_paragraph("Nội dung thử nghiệm.")
    dx = tmp_path / "van_ban.docx"
    d.save(dx)

    opts = tp.ConvertOptions(engine="basic", merge=True, out_path=str(tmp_path / "gop.pdf"))
    res = tp.convert_to_pdf([str(img), str(txt), str(dx)], opts)
    assert not res.errors, res.errors
    with fitz.open(res.outputs[0]) as doc:
        assert doc.page_count >= 3
        assert doc[0].rect.width > doc[0].rect.height          # ảnh ngang → trang ngang
        assert "tiếng Việt" in doc[1].get_text().replace(" ", " ")
        assert [t[1] for t in doc.get_toc()] == ["anh", "ghi_chu", "van_ban"]

    # Mỗi tệp một PDF, không ghi đè tệp đã có
    (tmp_path / "anh.pdf").write_bytes(b"cu")
    res = tp.convert_to_pdf([str(img), str(tmp_path / "khong_ho_tro.zip")],
                            tp.ConvertOptions(engine="basic"))
    assert [Path(p).name for p in res.outputs] == ["anh (1).pdf"]
    assert len(res.errors) == 1 and (tmp_path / "anh.pdf").read_bytes() == b"cu"


def test_old_office_format_needs_office(tmp_path):
    pytest.importorskip("pymupdf")
    f = tmp_path / "cu.doc"
    f.write_bytes(b"\xd0\xcf\x11\xe0")
    res = tp.convert_to_pdf([str(f)], tp.ConvertOptions(engine="basic"))
    assert not res.outputs and "LibreOffice" in res.errors[0][1]
