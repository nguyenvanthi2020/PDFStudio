"""In tài liệu: hộp thoại in riêng của PDF Studio có xem trước trực tiếp.

Hộp thoại in mới của Windows 11 ("Printing from Win32 application") không xem trước được
nội dung của ứng dụng, nên PDF Studio dùng hộp thoại riêng: chọn máy in, trang, số bản,
khổ giấy, hướng, co giãn, màu, in hai mặt – và thấy ngay từng trang sẽ nằm trên giấy ra sao.
Vẫn có nút mở hộp thoại in của Windows cho các tuỳ chọn riêng của máy in.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPen, QTransform
from PySide6.QtPrintSupport import (QAbstractPrintDialog, QPrintDialog, QPrinter,
                                    QPrinterInfo)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressDialog, QPushButton,
                               QRadioButton, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget)

import pymupdf as fitz  # PyMuPDF

from ..core.document import PdfDocument
from ..utils import (expand_copies, pages_for_print, parse_page_ranges, place_on_paper,
                     same_paper)
from .icons import icon
from .app_settings import app_settings

MAX_DPI = 300          # đủ nét cho bản in văn phòng, không quá nặng bộ nhớ
LOW_DPI = 150          # khi file chỉ cho phép in chất lượng thấp


# =================================================================== vẽ trang
def _page_image(page: fitz.Page, dpi: float, annots: bool, gray: bool = False) -> QImage:
    pix = page.get_pixmap(dpi=max(18, int(dpi)), alpha=False, annots=annots,
                          colorspace=fitz.csGRAY if gray else fitz.csRGB)
    fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_Grayscale8
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def render_to_printer(printer: QPrinter, pdf: PdfDocument, pages: list[int], dpi: int,
                      annots: bool = True, auto_rotate: bool = True, fit: bool = True,
                      parent: QWidget | None = None, show_progress: bool = True,
                      gray: bool = False) -> bool:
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
        unit = printer.resolution() / 72.0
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
            rot, x, y, w, h = place_on_paper(page.rect.width, page.rect.height,
                                             paper.width(), paper.height(),
                                             auto_rotate, fit, unit)
            img = _page_image(page, _print_dpi(page.rect.width, page.rect.height, w, h,
                                               printer.resolution(), dpi), annots, gray)
            if rot:
                img = img.transformed(QTransform().rotate(90), Qt.SmoothTransformation)
            painter.drawImage(QRectF(x, y, w, h), img)
    finally:
        painter.end()
        if prog is not None:
            prog.close()
    return True


MAX_PRINT_PX = 60_000_000      # trần điểm ảnh mỗi trang in (bản đồ A0 in ra A4 không cạn RAM)


def _print_dpi(page_w: float, page_h: float, w_dev: float, h_dev: float,
               resolution: float, dpi: float) -> float:
    """DPI vẽ trang sao cho trên GIẤY đạt `dpi` – trang A0 in thu nhỏ ra A4 chỉ cần ảnh cỡ A4.

    w_dev, h_dev: kích thước trang khi đặt lên giấy (điểm ảnh máy in)."""
    long_paper_px = max(w_dev, h_dev) * dpi / max(resolution, 1)
    eff = 72.0 * long_paper_px / max(page_w, page_h, 1)
    if page_w * page_h * (eff / 72.0) ** 2 > MAX_PRINT_PX:
        eff = 72.0 * (MAX_PRINT_PX / (page_w * page_h)) ** 0.5
    return max(36.0, eff)


def _allowed(pdf: PdfDocument, parent: QWidget) -> int | None:
    """DPI tối đa được phép in, hoặc None nếu file cấm in."""
    if not pdf.permitted(fitz.PDF_PERM_PRINT):
        QMessageBox.warning(parent, "Không được phép in",
                            "Tác giả tài liệu không cho phép in. Nhập mật khẩu chủ "
                            "(Bảo mật ▸ Gỡ bảo mật) nếu bạn có quyền.")
        return None
    return MAX_DPI if pdf.permitted(fitz.PDF_PERM_PRINT_HQ) else LOW_DPI


# =================================================================== xem trước
class PaperPreview(QWidget):
    """Một tờ giấy thu nhỏ: vùng in (viền chấm) và trang PDF đặt đúng như khi in."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.paper = (595.0, 842.0)                  # pt
        self.area = (18.0, 18.0, 559.0, 806.0)       # vùng in (x, y, w, h) pt
        self.image: QImage | None = None
        self.place = (False, 0.0, 0.0, 0.0, 0.0)     # place_on_paper trong vùng in (pt)
        self.message = ""

    def scale(self) -> float:
        pw, ph = self.paper
        return min((self.width() - 30) / pw, (self.height() - 30) / ph)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#e5e7eb"))
        k = self.scale()
        pw, ph = self.paper[0] * k, self.paper[1] * k
        ox, oy = (self.width() - pw) / 2, (self.height() - ph) / 2
        p.fillRect(QRectF(ox + 4, oy + 4, pw, ph), QColor(0, 0, 0, 50))     # bóng
        p.fillRect(QRectF(ox, oy, pw, ph), Qt.white)
        ax, ay, aw, ah = (v * k for v in self.area)
        p.setPen(QPen(QColor("#93c5fd"), 1, Qt.DashLine))
        p.drawRect(QRectF(ox + ax, oy + ay, aw, ah))
        if self.image is not None:
            rot, x, y, w, h = self.place
            img = self.image.transformed(QTransform().rotate(90)) if rot else self.image
            p.setClipRect(QRectF(ox + ax, oy + ay, aw, ah))
            p.drawImage(QRectF(ox + ax + x * k, oy + ay + y * k, w * k, h * k), img)
            p.setClipping(False)
        if self.message:
            p.setPen(QColor("#64748b"))
            p.drawText(QRectF(ox, oy, pw, ph), Qt.AlignCenter | Qt.TextWordWrap, self.message)
        p.end()


# =================================================================== hộp thoại in
_ORIENT = [("Tự động theo trang", "auto"), ("Dọc", "portrait"), ("Ngang", "landscape")]
_SCALE = [("Vừa khổ giấy", "fit"), ("Kích thước thật (100%)", "actual")]
_DUPLEX = [("Một mặt", QPrinter.DuplexNone), ("Hai mặt – lật theo cạnh dài", QPrinter.DuplexLongSide),
           ("Hai mặt – lật theo cạnh ngắn", QPrinter.DuplexShortSide)]


class PrintDialog(QDialog):
    def __init__(self, pdf: PdfDocument, current_page: int, max_dpi: int,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pdf, self.current, self.max_dpi = pdf, current_page, max_dpi
        self.settings = app_settings()
        self.printer = QPrinter(QPrinter.HighResolution)
        self.printer.setDocName(pdf.path.stem if pdf.path else "PDF Studio")
        self.printer.setFullPage(False)
        self.use_native = False
        self._cache: dict = {}            # ảnh xem trước đã vẽ: (trang, chú thích, xám) -> (dpi, ảnh)
        self._pages: list[int] = []
        self._pos = 0
        self.setWindowTitle("In – " + (pdf.path.name if pdf.path else "tài liệu"))
        self.setWindowIcon(icon("print"))
        self.resize(1000, 700)

        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left, 0)

        # ---- máy in
        g = QGroupBox("Máy in")
        fl = QFormLayout(g)
        self.cb_printer = QComboBox()
        names = QPrinterInfo.availablePrinterNames()
        self.cb_printer.addItems(names)
        last = self.settings.value("print/printer", "")
        default = last if last in names else QPrinterInfo.defaultPrinterName()
        if default in names:
            self.cb_printer.setCurrentText(default)
        fl.addRow("Tên:", self.cb_printer)
        self.lb_status = QLabel()
        self.lb_status.setStyleSheet("color:#64748b")
        fl.addRow("", self.lb_status)
        left.addWidget(g)

        # ---- trang
        g = QGroupBox("Trang in")
        v = QVBoxLayout(g)
        self.rb_all = QRadioButton(f"Tất cả ({pdf.page_count} trang)")
        self.rb_cur = QRadioButton(f"Trang hiện tại ({current_page + 1})")
        self.rb_custom = QRadioButton("Các trang:")
        self.ed_pages = QLineEdit()
        self.ed_pages.setPlaceholderText("vd 1-3, 5, 8-10")
        grp = QButtonGroup(self)
        for b in (self.rb_all, self.rb_cur, self.rb_custom):
            grp.addButton(b)
        self.rb_all.setChecked(True)
        v.addWidget(self.rb_all)
        v.addWidget(self.rb_cur)
        h = QHBoxLayout()
        h.addWidget(self.rb_custom)
        h.addWidget(self.ed_pages, 1)
        v.addLayout(h)
        self.cb_annots = QCheckBox("In kèm chú thích, chữ ký, con dấu đã chèn")
        self.cb_annots.setChecked(True)
        v.addWidget(self.cb_annots)
        left.addWidget(g)

        # ---- bản in
        g = QGroupBox("Bản in")
        fl = QFormLayout(g)
        h = QHBoxLayout()
        self.sp_copies = QSpinBox()
        self.sp_copies.setRange(1, 999)
        self.cb_collate = QCheckBox("Sắp bộ")
        self.cb_collate.setChecked(True)
        self.cb_collate.setToolTip("Sắp bộ: in trọn bản 1 rồi mới tới bản 2 (1,2,3 · 1,2,3)")
        h.addWidget(self.sp_copies)
        h.addWidget(self.cb_collate)
        h.addStretch(1)
        fl.addRow("Số bản:", h)
        self.cb_size = QComboBox()
        fl.addRow("Khổ giấy:", self.cb_size)
        self.cb_orient = QComboBox()
        for t, d in _ORIENT:
            self.cb_orient.addItem(t, d)
        fl.addRow("Hướng giấy:", self.cb_orient)
        self.cb_scale = QComboBox()
        for t, d in _SCALE:
            self.cb_scale.addItem(t, d)
        fl.addRow("Co giãn:", self.cb_scale)
        self.cb_color = QComboBox()
        self.cb_color.addItem("Màu", QPrinter.Color)
        self.cb_color.addItem("Đen trắng (thang xám)", QPrinter.GrayScale)
        fl.addRow("Màu:", self.cb_color)
        self.cb_duplex = QComboBox()
        fl.addRow("In hai mặt:", self.cb_duplex)
        left.addWidget(g)
        left.addStretch(1)

        native = QPushButton(icon("settings_app"), "Hộp thoại in của Windows…")
        native.setToolTip("Dùng khi cần tuỳ chọn riêng của máy in (khay giấy, chất lượng…). "
                          "Hộp thoại này không có xem trước.")
        native.clicked.connect(self._native)
        left.addWidget(native)

        # ---- xem trước
        right = QVBoxLayout()
        root.addLayout(right, 1)
        self.preview = PaperPreview()
        right.addWidget(self.preview, 1)
        nav = QHBoxLayout()
        self.bt_prev = QToolButton()
        self.bt_prev.setText("◀")
        self.bt_next = QToolButton()
        self.bt_next.setText("▶")
        self.lb_pos = QLabel()
        self.lb_pos.setAlignment(Qt.AlignCenter)
        self.bt_prev.clicked.connect(lambda: self._go(-1))
        self.bt_next.clicked.connect(lambda: self._go(1))
        nav.addStretch(1)
        nav.addWidget(self.bt_prev)
        nav.addWidget(self.lb_pos)
        nav.addWidget(self.bt_next)
        nav.addStretch(1)
        right.addLayout(nav)
        self.lb_summary = QLabel()
        self.lb_summary.setAlignment(Qt.AlignCenter)
        self.lb_summary.setStyleSheet("color:#475569")
        right.addWidget(self.lb_summary)
        bb = QDialogButtonBox()
        self.bt_print = bb.addButton("In", QDialogButtonBox.AcceptRole)
        self.bt_print.setIcon(icon("print"))
        self.bt_print.setDefault(True)
        bb.addButton("Huỷ", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        right.addWidget(bb)

        # ---- cập nhật xem trước (gom các thay đổi liên tiếp)
        self._timer = QTimer(self, singleShot=True, interval=120)
        self._timer.timeout.connect(self._refresh)
        for sig in (self.cb_size.currentIndexChanged, self.cb_orient.currentIndexChanged,
                    self.cb_scale.currentIndexChanged, self.cb_color.currentIndexChanged,
                    self.cb_duplex.currentIndexChanged, self.sp_copies.valueChanged,
                    self.cb_collate.toggled, self.cb_annots.toggled, self.rb_all.toggled,
                    self.rb_cur.toggled, self.rb_custom.toggled, self.ed_pages.textChanged):
            sig.connect(self._schedule)
        self.ed_pages.textEdited.connect(lambda _t: self.rb_custom.setChecked(True))
        self.cb_printer.currentIndexChanged.connect(self._printer_changed)

        self._printer_changed()
        if not names:
            self.preview.message = "Máy tính chưa có máy in nào.\nHãy thêm máy in trong Settings của Windows."
            self.bt_print.setEnabled(False)

    # ------------------------------------------------------------ máy in
    def _printer_changed(self) -> None:
        name = self.cb_printer.currentText()
        info = QPrinterInfo.printerInfo(name) if name else QPrinterInfo()
        if name:
            self.printer.setPrinterName(name)
        state = {QPrinter.Idle: "Sẵn sàng", QPrinter.Active: "Đang in",
                 QPrinter.Error: "Báo lỗi"}.get(info.state(), "") if name else ""
        self.lb_status.setText(" · ".join(x for x in (state, info.location() or "",
                                                      "mặc định" if info.isDefault() else "")
                                          if x))
        # khổ giấy máy in hỗ trợ; ưu tiên khổ trùng trang đầu của tài liệu
        self.cb_size.blockSignals(True)
        self.cb_size.clear()
        sizes = info.supportedPageSizes() or [QPageSize(QPageSize.A4), QPageSize(QPageSize.A3),
                                              QPageSize(QPageSize.Letter)]
        for ps in sizes:
            self.cb_size.addItem(ps.name(), ps)
        pick = -1
        if self.pdf.page_count:
            r = self.pdf.page(0).rect
            for i, ps in enumerate(sizes):
                s = ps.size(QPageSize.Point)
                if same_paper(r.width, r.height, s.width(), s.height()):
                    pick = i
                    break
        if pick < 0:
            d = info.defaultPageSize()
            pick = next((i for i, ps in enumerate(sizes) if ps.id() == d.id()), 0)
        self.cb_size.setCurrentIndex(pick)
        self.cb_size.blockSignals(False)
        # in hai mặt
        modes = set(info.supportedDuplexModes()) if name else set()
        self.cb_duplex.blockSignals(True)
        self.cb_duplex.clear()
        for t, d in _DUPLEX:
            if d == QPrinter.DuplexNone or d in modes or QPrinter.DuplexAuto in modes:
                self.cb_duplex.addItem(t, d)
        self.cb_duplex.setEnabled(self.cb_duplex.count() > 1)
        self.cb_duplex.blockSignals(False)
        self._schedule()

    # ------------------------------------------------------------ cấu hình
    def selected_pages(self) -> list[int]:
        if self.rb_cur.isChecked():
            return pages_for_print("current", self.pdf.page_count, self.current)
        if self.rb_custom.isChecked():
            return parse_page_ranges(self.ed_pages.text(), self.pdf.page_count)
        return pages_for_print("all", self.pdf.page_count)

    def _orientation(self, pages: list[int]) -> QPageLayout.Orientation:
        o = self.cb_orient.currentData()
        if o == "portrait":
            return QPageLayout.Portrait
        if o == "landscape":
            return QPageLayout.Landscape
        if pages:
            r = self.pdf.page(pages[0]).rect
            return QPageLayout.Landscape if r.width > r.height else QPageLayout.Portrait
        return QPageLayout.Portrait

    def configure(self, pages: list[int]) -> None:
        p = self.printer
        ps = self.cb_size.currentData()
        if ps is not None:
            p.setPageSize(ps)
        p.setPageOrientation(self._orientation(pages))
        p.setCopyCount(self.sp_copies.value())
        p.setCollateCopies(self.cb_collate.isChecked())
        p.setColorMode(self.cb_color.currentData())
        if self.cb_duplex.count():
            p.setDuplex(self.cb_duplex.currentData())

    @property
    def auto_rotate(self) -> bool:
        return self.cb_orient.currentData() == "auto"

    @property
    def fit(self) -> bool:
        return self.cb_scale.currentData() == "fit"

    # ------------------------------------------------------------ xem trước
    def _schedule(self, *_a) -> None:
        self._timer.start()

    def _refresh(self) -> None:
        try:
            pages = self.selected_pages()
            err = "" if pages else "Chưa chọn trang nào."
        except ValueError as e:
            pages, err = [], str(e)
        self._pages = pages
        self._pos = min(self._pos, max(0, len(pages) - 1))
        self.configure(pages)
        lay = self.printer.pageLayout()
        full, area = lay.fullRect(QPageLayout.Point), lay.paintRect(QPageLayout.Point)
        self.preview.paper = (full.width(), full.height())
        self.preview.area = (area.x(), area.y(), area.width(), area.height())
        self.preview.message = err
        self.bt_print.setEnabled(bool(pages) and self.cb_printer.count() > 0)
        n, c = len(pages), self.sp_copies.value()
        sheets = n * c
        if self.cb_duplex.currentData() not in (None, QPrinter.DuplexNone):
            sheets = c * ((n + 1) // 2)
        self.lb_summary.setText(
            f"{n} trang × {c} bản = {n * c} trang in · khoảng {sheets} tờ giấy" if n else err)
        self._draw_current()

    def _draw_current(self) -> None:
        pv = self.preview
        if not self._pages:
            pv.image = None
            self.lb_pos.setText("–")
            self.bt_prev.setEnabled(False)
            self.bt_next.setEnabled(False)
            pv.update()
            return
        pno = self._pages[self._pos]
        page = self.pdf.page(pno)
        _x, _y, aw, ah = pv.area
        rot, x, y, w, h = place_on_paper(page.rect.width, page.rect.height, aw, ah,
                                         self.auto_rotate, self.fit, 1.0)
        # độ phân giải vừa đủ cho khung xem trước (nét cả trên màn hình phóng to)
        target = max(w, h) * pv.scale() * self.devicePixelRatioF()
        dpi = min(200, max(36, 72 * target / max(page.rect.width, page.rect.height)))
        gray = self.cb_color.currentData() == QPrinter.GrayScale
        key = (pno, self.cb_annots.isChecked(), gray)
        cached = self._cache.get(key)
        if cached is None or cached[0] < dpi * 0.8:
            # Trang nặng (bản đồ) mất vài giây mới vẽ xong: chỉ vẽ một lần cho mỗi trang
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                cached = (dpi, _page_image(page, dpi, key[1], gray))
            finally:
                QApplication.restoreOverrideCursor()
            self._cache[key] = cached
        pv.image = cached[1]
        pv.place = (rot, x, y, w, h)
        self.lb_pos.setText(f"  Trang {pno + 1}  ({self._pos + 1}/{len(self._pages)})  ")
        self.bt_prev.setEnabled(self._pos > 0)
        self.bt_next.setEnabled(self._pos < len(self._pages) - 1)
        pv.update()

    def _go(self, step: int) -> None:
        self._pos = max(0, min(len(self._pages) - 1, self._pos + step))
        self._draw_current()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._schedule()

    # ------------------------------------------------------------ xác nhận
    def _native(self) -> None:
        self.use_native = True
        self.accept()

    def accept(self) -> None:
        self.settings.setValue("print/printer", self.cb_printer.currentText())
        super().accept()


# =================================================================== lệnh In
def _send(parent: QWidget, printer: QPrinter, pdf: PdfDocument, pages: list[int], dpi: int,
          annots: bool = True, auto_rotate: bool = True, fit: bool = True,
          gray: bool = False) -> None:
    copies, collate = printer.copyCount(), printer.collateCopies()
    if copies > 1 and not printer.supportsMultipleCopies():
        # Trình điều khiển không tự in nhiều bản: PDF Studio tự lặp trang
        printer.setCopyCount(1)
        pages = expand_copies(pages, copies, collate)
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        ok = render_to_printer(printer, pdf, pages, dpi, annots=annots, auto_rotate=auto_rotate,
                               fit=fit, parent=parent, gray=gray)
    except Exception as e:  # noqa: BLE001
        QApplication.restoreOverrideCursor()
        QMessageBox.critical(parent, "Lỗi in", str(e))
        return
    QApplication.restoreOverrideCursor()
    if ok and hasattr(parent, "statusBar"):
        parent.statusBar().showMessage(
            f"Đã gửi {len(pages)} trang tới máy in {printer.printerName()}", 6000)


def _native_dialog(parent: QWidget, printer: QPrinter, pdf: PdfDocument, current_page: int,
                   max_dpi: int) -> None:
    """Hộp thoại in của Windows (không có xem trước), giữ nguyên lựa chọn đã có."""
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
    _send(parent, printer, pdf, pages, min(max_dpi, max(150, printer.resolution())),
          gray=printer.colorMode() == QPrinter.GrayScale)


def print_document(parent: QWidget, pdf: PdfDocument, current_page: int) -> None:
    max_dpi = _allowed(pdf, parent)
    if max_dpi is None:
        return
    dlg = PrintDialog(pdf, current_page, max_dpi, parent)
    if not dlg.exec():
        return
    if dlg.use_native:
        _native_dialog(parent, dlg.printer, pdf, current_page, max_dpi)
        return
    try:
        pages = dlg.selected_pages()
    except ValueError as e:
        QMessageBox.warning(parent, "In", str(e))
        return
    dlg.configure(pages)
    dpi = min(max_dpi, max(150, dlg.printer.resolution()))
    _send(parent, dlg.printer, pdf, pages, dpi, annots=dlg.cb_annots.isChecked(),
          auto_rotate=dlg.auto_rotate, fit=dlg.fit,
          gray=dlg.cb_color.currentData() == QPrinter.GrayScale)


def print_preview(parent: QWidget, pdf: PdfDocument, current_page: int = 0) -> None:
    """Xem trước khi in = hộp thoại In (đã có khung xem trước trực tiếp)."""
    print_document(parent, pdf, current_page)
