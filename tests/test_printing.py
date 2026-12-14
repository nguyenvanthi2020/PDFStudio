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


def test_print_dialog_preview(app, tmp_path):
    from pdfstudio.ui.printing import PrintDialog

    src = fitz.open()
    src.new_page()
    src.new_page(width=842, height=595)
    src.new_page()
    p = tmp_path / "xt.pdf"
    src.save(p)
    d = PdfDocument()
    d.open(p)
    dlg = PrintDialog(d, current_page=1, max_dpi=300)
    dlg._refresh()
    assert dlg.selected_pages() == [0, 1, 2]
    dlg.rb_custom.setChecked(True)
    dlg.ed_pages.setText("2-3")
    dlg._refresh()
    assert dlg._pages == [1, 2]
    assert dlg.preview.image is not None               # có ảnh xem trước
    dlg.sp_copies.setValue(2)
    dlg._refresh()
    assert "2 trang × 2 bản" in dlg.lb_summary.text()
    dlg.ed_pages.setText("9")                         # ngoài phạm vi → báo lỗi, không cho in
    dlg._refresh()
    assert not dlg.bt_print.isEnabled()
    dlg.close()
    d.close()
