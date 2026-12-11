"""In tài liệu: hộp thoại in của Windows, xem trước khi in, tôn trọng quyền in của file."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPageLayout, QPainter, QTransform
from PySide6.QtPrintSupport import (QAbstractPrintDialog, QPrintDialog, QPrinter,
                                    QPrintPreviewDialog)
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QWidget

import pymupdf as fitz  # PyMuPDF

from ..core.document import PdfDocument
from ..utils import fit_rect, pages_for_print, should_rotate

MAX_DPI = 300          # đủ nét cho bản in văn phòng, không quá nặng bộ nhớ
LOW_DPI = 150          # khi file chỉ cho phép in chất lượng thấp
PREVIEW_DPI = 150


def _page_image(page: fitz.Page, dpi: int, annots: bool) -> QImage:
    pix = page.get_pixmap(dpi=dpi, alpha=False, annots=annots)
    fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_Grayscale8
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def render_to_printer(printer: QPrinter, pdf: PdfDocument, pages: list[int], dpi: int,
                      annots: bool = True, auto_rotate: bool = True, fit: bool = True,
                      parent: QWidget | None = None, show_progress: bool = True) -> bool:
    """Vẽ lần lượt các trang lên máy in. Trả về False nếu người dùng huỷ."""
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("Không mở được máy in")
    prog = None
    if show_progress and len(pages) > 1:
        prog = QProgressDialog("Đang gửi trang tới máy in…", "Huỷ", 0, len(pages), parent)
        prog.setWindowTitle("In")
        prog.setMinimumDuration(400)
    try:
        paper = printer.pageLayout().paintRectPixels(printer.resolution())
        for n, pno in enumerate(pages):
            if prog is not None:
                prog.setValue(n)
                prog.setLabelText(f"Đang in trang {pno + 1} ({n + 1}/{len(pages)})")
                QApplication.processEvents()
                if prog.wasCanceled():
                    printer.abort()
                    return False
            if n > 0:
                printer.newPage()
            page = pdf.page(pno)
            img = _page_image(page, dpi, annots)
            pw, ph = page.rect.width, page.rect.height
            box_w, box_h = paper.width(), paper.height()
            if auto_rotate and should_rotate(pw, ph, box_w, box_h):
                img = img.transformed(QTransform().rotate(90), Qt.SmoothTransformation)
                pw, ph = ph, pw
            if fit:
                x, y, w, h = fit_rect(pw, ph, box_w, box_h)
            else:   # kích thước thật: 1 pt = 1/72 inch
                scale = printer.resolution() / 72.0
                w, h = pw * scale, ph * scale
                x, y = max(0.0, (box_w - w) / 2), max(0.0, (box_h - h) / 2)
            painter.drawImage(QRectF(x, y, w, h), img)
    finally:
        painter.end()
        if prog is not None:
            prog.close()
    return True


def _allowed(pdf: PdfDocument, parent: QWidget) -> int | None:
    """DPI tối đa được phép in, hoặc None nếu file cấm in."""
    if not pdf.permitted(fitz.PDF_PERM_PRINT):
        QMessageBox.warning(parent, "Không được phép in",
                            "Tác giả tài liệu không cho phép in. Nhập mật khẩu chủ "
                            "(Bảo mật ▸ Gỡ bảo mật) nếu bạn có quyền.")
        return None
    return MAX_DPI if pdf.permitted(fitz.PDF_PERM_PRINT_HQ) else LOW_DPI


def _make_printer(pdf: PdfDocument) -> QPrinter:
    printer = QPrinter(QPrinter.HighResolution)
    printer.setDocName(pdf.path.stem if pdf.path else "PDF Studio")
    printer.setFullPage(False)
    if pdf.page_count:
        r = pdf.page(0).rect
        printer.setPageOrientation(QPageLayout.Landscape if r.width > r.height
                                   else QPageLayout.Portrait)
    return printer


def print_document(parent: QWidget, pdf: PdfDocument, current_page: int) -> None:
    max_dpi = _allowed(pdf, parent)
    if max_dpi is None:
        return
    printer = _make_printer(pdf)
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle("In tài liệu")
    dlg.setOption(QAbstractPrintDialog.PrintCurrentPage, True)
    dlg.setOption(QAbstractPrintDialog.PrintPageRange, True)
    dlg.setOption(QAbstractPrintDialog.PrintToFile, True)
    dlg.setMinMax(1, pdf.page_count)
    if dlg.exec() != QPrintDialog.Accepted:
        return
    rng = printer.printRange()
    mode = {QPrinter.CurrentPage: "current", QPrinter.PageRange: "range"}.get(rng, "all")
    try:
        pages = pages_for_print(mode, pdf.page_count, current_page,
                                printer.fromPage(), printer.toPage())
    except ValueError as e:
        QMessageBox.warning(parent, "In", str(e))
        return
    dpi = min(max_dpi, max(150, printer.resolution()))
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        ok = render_to_printer(printer, pdf, pages, dpi, parent=parent)
    except Exception as e:  # noqa: BLE001
        QApplication.restoreOverrideCursor()
        QMessageBox.critical(parent, "Lỗi in", str(e))
        return
    QApplication.restoreOverrideCursor()
    if ok and hasattr(parent, "statusBar"):
        parent.statusBar().showMessage(f"Đã gửi {len(pages)} trang tới máy in", 5000)


def print_preview(parent: QWidget, pdf: PdfDocument) -> None:
    max_dpi = _allowed(pdf, parent)
    if max_dpi is None:
        return
    printer = _make_printer(pdf)
    dlg = QPrintPreviewDialog(printer, parent)
    dlg.setWindowTitle("Xem trước khi in")
    dlg.resize(1000, 800)

    def paint(p: QPrinter) -> None:
        # Cùng một hàm vẽ cho cả xem trước lẫn nút In trong cửa sổ này:
        # 150 DPI vừa nhanh vừa đủ nét cho văn bản.
        dpi = min(max_dpi, PREVIEW_DPI)
        pages = pages_for_print("range" if p.printRange() == QPrinter.PageRange else "all",
                                pdf.page_count, 0, p.fromPage(), p.toPage())
        render_to_printer(p, pdf, pages, dpi, parent=dlg, show_progress=False)

    dlg.paintRequested.connect(paint)
    dlg.exec()
