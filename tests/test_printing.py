"""Kiểm thử in – in ra máy in PDF ảo của Qt (không cần máy in thật)."""

import os

import pytest

fitz = pytest.importorskip("pymupdf")
pytest.importorskip("PySide6.QtPrintSupport")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtPrintSupport import QPrinter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pdfstudio.core.document import PdfDocument  # noqa: E402
from pdfstudio.ui.printing import render_to_printer  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_print_to_pdf(app, tmp_path):
    src = fitz.open()
    src.new_page().insert_text((72, 72), "Trang 1", fontsize=14)
    src.new_page(width=842, height=595).insert_text((72, 72), "Trang 2 ngang", fontsize=14)
    src.new_page().insert_text((72, 72), "Trang 3", fontsize=14)
    p = tmp_path / "in.pdf"
    src.save(p)
    d = PdfDocument()
    d.open(p)

    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    out = tmp_path / "ban_in.pdf"
    printer.setOutputFileName(str(out))
    assert render_to_printer(printer, d, [0, 1], dpi=100, show_progress=False)
    with fitz.open(out) as r:
        assert r.page_count == 2
        assert len(r[1].get_images()) == 1       # trang ngang được in thành ảnh
