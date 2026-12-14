"""Kiểm thử phần thuần Python (không cần PyMuPDF/Qt)."""

import pytest

from pdfstudio.core.diffing import diff_lines, lines_from_text, similarity
from pdfstudio.utils import (chunk_pages, normalize_text, parse_page_ranges,
                             parse_split_groups, safe_sheet_title, smart_number)


@pytest.mark.parametrize("text,expected", [
    ("", [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]),
    ("1-3, 5", [0, 1, 2, 4]),
    ("8-", [7, 8, 9]),
    ("-2", [0, 1]),
    ("3 1 3", [2, 0]),
    ("tất cả", list(range(10))),
])
def test_parse_page_ranges(text, expected):
    assert parse_page_ranges(text, 10) == expected


@pytest.mark.parametrize("bad", ["0", "11", "5-3", "abc", "2-20"])
def test_parse_page_ranges_errors(bad):
    with pytest.raises(ValueError):
        parse_page_ranges(bad, 10)


def test_split_groups_and_chunks():
    assert parse_split_groups("1-3; 4-6; 7-", 8) == [[0, 1, 2], [3, 4, 5], [6, 7]]
    assert chunk_pages(5, 2) == [[0, 1], [2, 3], [4]]


@pytest.mark.parametrize("raw,expected", [
    ("1234", 1234),
    ("12.5", 12.5),
    ("1.234.567", 1234567),
    ("1.234,56", 1234.56),
    ("1,234.56", 1234.56),
    ("12,5", 12.5),
    ("-3", -3),
    ("15%", 0.15),
    ("0912345678", "0912345678"),   # giữ số điện thoại
    ("1,234", "1,234"),              # mơ hồ → giữ nguyên
    ("Hà Nội", "Hà Nội"),
])
def test_smart_number(raw, expected):
    assert smart_number(raw) == expected


def test_normalize_vietnamese_nfd_nfc():
    nfd = "Rừng ngập mặn".encode("utf-8")
    import unicodedata
    decomposed = unicodedata.normalize("NFD", nfd.decode())
    assert normalize_text(decomposed) == normalize_text("Rừng  ngập\nmặn")


def test_safe_sheet_title():
    names: set[str] = set()
    assert safe_sheet_title("Trang1/Bang:1", names) == "Trang1_Bang_1"
    assert safe_sheet_title("Trang1/Bang:1", names) == "Trang1_Bang_1_2"
    assert len(safe_sheet_title("x" * 50, names)) == 31


def test_diff_word_level():
    a = lines_from_text("Diện tích rừng ngập mặn là 1200 ha\nDòng giữ nguyên\nDòng bị xoá")
    b = lines_from_text("Diện tích rừng ngập mặn là 1350 ha\nDòng giữ nguyên\nDòng thêm mới hoàn toàn")
    ch = diff_lines(a, b)
    kinds = [(c.kind, c.a_text, c.b_text) for c in ch]
    assert ("replace", "1200", "1350") in kinds
    assert any(c.a_text.startswith("xoá") or "xoá" in c.a_text for c in ch)
    assert 0 < similarity(a, b) < 1


def test_diff_identical():
    a = lines_from_text("một\nhai\nba")
    assert diff_lines(a, lines_from_text("một\nhai\nba")) == []
    assert similarity(a, a) == 1.0


def test_diff_insert_delete_pages():
    a = lines_from_text("A\nB", page=0) + lines_from_text("C", page=1)
    b = lines_from_text("A\nB", page=0) + lines_from_text("X\nC", page=1)
    ch = diff_lines(a, b)
    assert len(ch) == 1 and ch[0].kind == "insert" and ch[0].b_page == 1


# ------------------------------------------------------------- thư viện chữ ký
def _photo_of_signature():
    """Giả lập ảnh chụp chữ ký: nền giấy hơi xám, nét mực xanh đậm."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 200), (238, 236, 230))
    d = ImageDraw.Draw(im)
    d.line([(60, 140), (120, 60), (170, 150), (230, 70), (320, 120)], fill=(20, 30, 120), width=6)
    return im


def test_clean_signature_image_transparent_and_cropped():
    from pdfstudio.core.signature_store import clean_signature_image
    out = clean_signature_image(_photo_of_signature())
    assert out.mode == "RGBA"
    assert out.width < 300 and out.height < 120          # đã cắt sát nét
    assert out.getpixel((0, 0))[3] == 0                  # góc trong suốt
    a = out.getchannel("A")
    assert a.getextrema()[1] == 255                      # nét còn nguyên


def test_clean_signature_blank_image_raises():
    from PIL import Image
    from pdfstudio.core.signature_store import clean_signature_image
    with pytest.raises(ValueError):
        clean_signature_image(Image.new("RGB", (100, 50), "white"))


def test_signature_store_crud(tmp_path):
    from pdfstudio.core.signature_store import SignatureStore
    photo = tmp_path / "chuky.jpg"
    _photo_of_signature().save(photo)
    store = SignatureStore(tmp_path / "sigs")
    s1 = store.add_from_photo(photo, "Nguyễn Văn A", ink=(0, 0, 160))
    s2 = store.add_from_photo(photo, "Ký nháy")
    assert [s.name for s in store.list()] == ["Nguyễn Văn A", "Ký nháy"]
    assert 0.1 < s1.aspect < 1
    store.rename(s2.id, "Ký tắt")
    assert store.get(s2.id).name == "Ký tắt"
    store.delete(s1.id)
    assert [s.id for s in store.list()] == [s2.id]
    assert not (tmp_path / "sigs" / f"{s1.id}.png").exists()
    # mở lại từ đĩa vẫn còn
    assert SignatureStore(tmp_path / "sigs").get(s2.id) is not None


# ------------------------------------------------------------------ chữ ký số
def test_test_certificate_and_pfx(tmp_path):
    from datetime import datetime

    from pdfstudio.core.digital_sign import (SigningError, load_pfx_info,
                                             make_test_certificate)
    pfx = tmp_path / "thu.pfx"
    info = make_test_certificate(pfx, "123456", "Nguyễn Văn Thử", "Viện Thử nghiệm")
    assert info.subject_cn == "Nguyễn Văn Thử" and info.valid_now
    again = load_pfx_info(pfx, "123456")
    assert again.serial == info.serial
    assert "Nguyễn Văn Thử" in again.summary()
    with pytest.raises(SigningError):
        load_pfx_info(pfx, "sai-mat-khau")
    assert info.not_after > datetime.now(info.not_after.tzinfo)


def test_appearance_image(tmp_path):
    from datetime import datetime

    from PIL import Image, ImageDraw

    from pdfstudio.core.digital_sign import Appearance, build_appearance_image
    sig = Image.new("RGBA", (300, 100), (0, 0, 0, 0))
    ImageDraw.Draw(sig).line([(10, 80), (150, 10), (290, 70)], fill=(0, 0, 160, 255), width=6)
    p = tmp_path / "sig.png"
    sig.save(p)
    app = Appearance(image_path=str(p), show_location=True, extra_text="Trưởng phòng")
    img = build_appearance_image(app, 200, 75, "Nguyễn Văn Thi", datetime(2026, 12, 12, 9, 30),
                                 "Phê duyệt", "Hà Nội")
    assert img.size == (800, 300)
    a = img.getchannel("A")
    assert a.crop((0, 0, 360, 300)).getextrema()[1] == 255     # có ảnh chữ ký bên trái
    assert a.crop((400, 0, 800, 300)).getextrema()[1] == 255   # có chữ bên phải
    # chỉ chữ, không ảnh
    only_text = build_appearance_image(Appearance(), 200, 60, "A", datetime.now())
    assert only_text.getchannel("A").getextrema()[1] == 255


def test_find_pkcs11_libraries_runs():
    from pdfstudio.core.digital_sign import find_pkcs11_libraries
    assert isinstance(find_pkcs11_libraries(), list)


# ------------------------------------------------------------------- in ấn
def test_fit_rect_and_rotate():
    from pdfstudio.utils import fit_rect, should_rotate
    x, y, w, h = fit_rect(595, 842, 1000, 1000)          # A4 dọc vào ô vuông
    assert abs(h - 1000) < 1e-6 and abs(w - 595 / 842 * 1000) < 1e-6 and abs(y) < 1e-6
    assert fit_rect(100, 100, 400, 200, upscale=False) == (150.0, 50.0, 100.0, 100.0)
    assert should_rotate(842, 595, 595, 842)               # trang ngang, giấy dọc
    assert not should_rotate(595, 842, 595, 842)
    assert not should_rotate(500, 500, 595, 842)           # trang vuông: không xoay


def test_pages_for_print():
    from pdfstudio.utils import pages_for_print
    assert pages_for_print("all", 3) == [0, 1, 2]
    assert pages_for_print("current", 10, current=4) == [4]
    assert pages_for_print("range", 10, from_page=3, to_page=5) == [2, 3, 4]
    assert pages_for_print("range", 10, from_page=8, to_page=0) == [7, 8, 9]
    assert pages_for_print("custom", 10, ranges="1, 9-") == [0, 8, 9]
    with pytest.raises(ValueError):
        pages_for_print("range", 10, from_page=6, to_page=2)


# ------------------------------------------------- một cửa sổ, ứng dụng mặc định
def test_ipc_roundtrip(tmp_path):
    from pdfstudio import ipc
    f = tmp_path / "Báo cáo kiểm kê.pdf"
    f.write_bytes(b"%PDF-1.4")
    args = ipc.pdf_args(["--new-window", str(f), "ghi_chu.txt"])
    assert args == [str(f.resolve())]
    assert ipc.decode(ipc.encode(args)) == args
    assert ipc.decode(b"rac khong hop le") == []
    assert ipc.decode(b'{"p": "khac", "files": ["a.pdf"]}\n') == []
    assert ipc.decode(b'{"p": "pdfstudio/1", "files": ["a.exe", 3, "b.PDF"]}\n') == ["b.PDF"]
    assert ipc.server_name().startswith("PDFStudio-")


def test_winassoc_commands():
    from pdfstudio import winassoc as wa
    t = wa.launch_target(frozen=True, executable=r"C:\Program Files\PDF Studio\PDFStudio.exe")
    assert t.command == r'"C:\Program Files\PDF Studio\PDFStudio.exe" "%1"'
    assert t.icon.endswith("PDFStudio.exe,0")
    d = wa.launch_target(frozen=False, executable=r"C:\Py\python.exe", script=r"D:\PDFStudio\main.py")
    assert d.command == '"C:\\Py\\pythonw.exe" "D:\\PDFStudio\\main.py" "%1"' or \
        d.command.endswith('"D:\\PDFStudio\\main.py" "%1"')
    entries = wa.registry_entries(t)
    keys = {(k, n) for k, n, _v in entries}
    assert (r"Software\Classes\.pdf\OpenWithProgids", wa.PROG_ID) in keys
    assert (r"Software\RegisteredApplications", wa.APP_REG_NAME) in keys
    cmd = [v for k, n, v in entries if k.endswith(r"shell\open\command")]
    assert cmd and all(c == t.command for c in cmd)


def test_brand_icons():
    import struct
    import xml.dom.minidom
    from pathlib import Path

    from pdfstudio import icons_svg as I

    for s in (I.APP_ICON, I.APP_ICON_SMALL, I.DOC_ICON, I.DOC_ICON_SMALL):
        xml.dom.minidom.parseString(s)
    root = Path(__file__).resolve().parent.parent / "assets"
    for name in ("app.ico", "pdf_document.ico"):
        data = (root / name).read_bytes()
        _, kind, count = struct.unpack("<HHH", data[:6])
        assert kind == 1 and count >= 8


def test_license_bundled():
    from pdfstudio import SOURCE_URL
    from pdfstudio.resources import license_path

    p = license_path()
    assert p is not None and "GNU AFFERO GENERAL PUBLIC LICENSE" in p.read_text(encoding="utf-8")
    assert SOURCE_URL.startswith("https://github.com/")


def test_parse_zoom():
    from pdfstudio.utils import FIT_PAGE, FIT_WIDTH, parse_zoom, zoom_label

    assert parse_zoom("150") == 1.5
    assert parse_zoom(" 135 % ") == 1.35
    assert parse_zoom("87,5") == 0.875
    assert parse_zoom("5") == 0.2 and parse_zoom("9000%") == 6.0     # giới hạn 20–600%
    assert parse_zoom("Vừa trang") == FIT_PAGE
    assert parse_zoom("vừa chiều rộng") == FIT_WIDTH
    for bad in ("", "abc", "-50", "0", None):
        assert parse_zoom(bad) is None
    assert zoom_label(1.25) == "125%" and zoom_label(0.875) == "87,5%"


def test_print_layout_helpers():
    from pdfstudio.utils import expand_copies, place_on_paper, same_paper

    # trang ngang trên giấy dọc: xoay rồi vừa khung
    rot, x, y, w, h = place_on_paper(842, 595, 559, 806)
    assert rot and abs(w - 559) < 1e-6
    rot, *_ = place_on_paper(842, 595, 559, 806, auto_rotate=False)
    assert not rot
    # kích thước thật: 1 pt = unit
    rot, x, y, w, h = place_on_paper(100, 200, 600, 800, fit=False, unit=2)
    assert (w, h) == (200, 400) and (x, y) == (200, 200)
    assert expand_copies([0, 1], 2) == [0, 1, 0, 1]
    assert expand_copies([0, 1], 2, collate=False) == [0, 0, 1, 1]
    assert same_paper(842, 595, 595.28, 841.89) and not same_paper(612, 792, 595, 842)


def test_tiles_and_layer_tree():
    from pdfstudio.core.layers import Layer, tree_parents
    from pdfstudio.utils import tile_clip, tile_grid

    assert tile_grid(2500, 1500, 0, 0, 1100, 900) == [(0, 0), (1, 0)]
    assert tile_grid(2500, 1500, 3000, 0, 4000, 10) == []
    assert tile_clip(2, 1, 2.0, 2500, 1500) == (1024.0, 512.0, 1250.0, 750.0)
    L = [Layer(0, "Nhóm A", 0, "label", True, False), Layer(1, "a1", 1, "checkbox", True, False),
         Layer(2, "a2", 1, "checkbox", False, False), Layer(3, "B", 0, "checkbox", True, False),
         Layer(4, "b1", 1, "radiobox", True, False)]
    assert tree_parents(L) == [None, 0, 0, None, 3]
    assert not L[0].toggleable and L[1].toggleable


def test_bundled_tesseract_found_first(tmp_path, monkeypatch):
    import sys

    from pdfstudio import config
    exe = tmp_path / "tesseract" / ("tesseract.exe" if sys.platform.startswith("win") else "tesseract")
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    monkeypatch.setattr(config, "app_dir", lambda: tmp_path)
    assert config.bundled_tesseract() is None
    exe.parent.mkdir()
    exe.write_bytes(b"")
    assert config.bundled_tesseract() == exe
    assert config.tesseract_cmd() == str(exe)
    monkeypatch.setenv("TESSERACT_CMD", __file__)          # biến môi trường vẫn được ưu tiên
    assert config.tesseract_cmd() == __file__


def test_bundle_tesseract_script(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "bundle_tesseract", Path(__file__).parents[1] / "tools" / "bundle_tesseract.py")
    bt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bt)
    src = tmp_path / "Tesseract-OCR"
    (src / "tessdata" / "configs").mkdir(parents=True)
    (src / bt.EXE).write_bytes(b"exe")
    (src / "libtesseract-5.dll").write_bytes(b"dll")
    (src / "LICENSE").write_text("Apache")
    for f in ("vie", "eng", "fra"):
        (src / "tessdata" / f"{f}.traineddata").write_bytes(b"x" * 10)
    (src / "tessdata" / "configs" / "pdf").write_text("tessedit_create_pdf 1")
    (src / "tessdata" / "pdf.ttf").write_bytes(b"ttf")
    dest = tmp_path / "dist" / "tesseract"
    assert bt.main([str(dest), "--src", str(src)]) == 0          # osd thiếu: bỏ qua, không lỗi
    names = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()}
    assert {bt.EXE, "libtesseract-5.dll", "LICENSE", "tessdata/vie.traineddata",
            "tessdata/eng.traineddata", "tessdata/configs/pdf", "tessdata/pdf.ttf"} <= names
    assert "tessdata/fra.traineddata" not in names
    with pytest.raises(SystemExit, match="jpn"):
        bt.main([str(dest), "--src", str(src), "--langs", "vie,jpn"])
