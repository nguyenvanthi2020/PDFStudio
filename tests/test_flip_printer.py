"""Lật trang (phần tính toán) và máy in ảo (phần theo dõi thư mục) – không cần PyMuPDF/Qt."""
from datetime import datetime

import pytest

from pdfstudio import printer
from pdfstudio.utils import book_spreads, spread_geometry, spread_index


# ------------------------------------------------------------------ lật trang
def test_book_spreads():
    assert book_spreads(5, True) == [(None, 0), (1, 2), (3, 4)]
    assert book_spreads(4, True) == [(None, 0), (1, 2), (3, None)]
    assert book_spreads(3, False) == [(None, 0), (None, 1), (None, 2)]
    assert book_spreads(4, True, cover_alone=False) == [(0, 1), (2, 3)]
    assert book_spreads(0, True) == []
    assert spread_index(book_spreads(5, True), 4) == 2


def test_spread_geometry_spine_centered():
    s, lb, rb, spine = spread_geometry((100, 200), (100, 200), 1000, 600, True)
    assert spine == 500 and lb[0] + lb[2] == pytest.approx(500) and rb[0] == 500
    assert lb[3] <= 600 and s > 0
    _s, lb, rb, spine = spread_geometry(None, (100, 200), 1000, 600, True)   # bìa: bên phải gáy
    assert lb is None and rb[0] == 500
    _s, lb, rb, _sp = spread_geometry(None, (300, 100), 1000, 600, False)    # trang ngang
    assert rb[2] <= 1000 and rb[0] == pytest.approx((1000 - rb[2]) / 2)


# ------------------------------------------------------------------ máy in ảo
def test_unique_output(tmp_path):
    t = datetime(2026, 12, 15, 8, 30, 5)
    f1 = printer.unique_output(t, tmp_path)
    assert f1.name == "Bản in 2026-12-15 08-30-05.pdf"
    f1.write_bytes(b"x")
    assert printer.unique_output(t, tmp_path).name == "Bản in 2026-12-15 08-30-05 (2).pdf"


def test_spool_watcher(tmp_path):
    spool, out = tmp_path / "spool", tmp_path / "out"
    spool.mkdir()
    opened = []
    w = printer.SpoolWatcher(spool, out, opener=opened.append, settle_s=1.0)
    assert w.poll(0) is None
    w.target.write_bytes(b"%PDF-1.7\n...")
    assert w.poll(10) is None                 # vừa thấy: chờ tệp ghi xong
    assert w.poll(10.5) is None
    dest = w.poll(11.5)
    assert dest is not None and dest.parent == out and not w.target.exists()
    assert opened == [dest] and dest.read_bytes().startswith(b"%PDF")
    w.target.write_bytes(b"not a pdf")         # không phải PDF → bỏ qua, không mở
    w.poll(20)
    assert w.poll(30) is None and len(opened) == 1


def test_printer_scripts():
    s = printer.install_script("C:\\Temp\\log.txt")
    assert printer.PRINTER_NAME in s and printer.DRIVER in s and "Add-PrinterPort" in s
    assert printer._q("a'b") == "'a''b'"
    assert "Remove-Printer" in printer.uninstall_script("x")
