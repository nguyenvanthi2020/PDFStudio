"""Cửa sổ chính của PDF Studio."""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QSize, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDockWidget, QTabWidget,
                               QWidget, QFileDialog, QInputDialog, QLabel,
                               QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressDialog,
                               QSpinBox, QStackedLayout, QToolBar, QToolButton)

from .. import APP_NAME, __version__
from ..core import annotations as ann
from ..core import convert, ocr, ocr_export, text_edit
from ..core import layers as layer_ops
from ..core import outline as outline_ops
from ..core import to_pdf as tp
from ..core import updater
from ..core import digital_sign as ds
from ..core import security as sec
from ..core import signatures as sig
from ..core.signature_store import SignatureStore
from ..core.compare import compare_pdfs
from ..core.document import PasswordRequired, PdfDocument, merge_pdfs
from ..recent import RecentFiles, menu_label
from ..utils import FIT_PAGE, chunk_pages, parse_page_ranges, parse_split_groups
from .compare_window import CompareWindow
from .dialogs import (CompareSetupDialog, ExportDialog, FindReplaceDialog,
                      MergeDialog, NoteDialog, OcrDialog, SplitDialog,
                      TextEditDialog)
from .icons import app_icon, icon
from .pdf_view import PdfView, Tool
from .digital_sign_dialogs import DigitalSignDialog, VerifyResultDialog
from .printing import print_document, print_preview
from .security_dialogs import (AboutDialog, DefaultAppDialog, EncryptDialog,
                               RedactSearchDialog,
                               ScrubDialog, SecurityInfoDialog, WatermarkDialog)
from .signature_dialogs import SignatureCreateDialog, SignatureManagerDialog
from .start_page import StartPage
from .layers_panel import LayersPanel
from .flip_view import FlipView
from .outline_panel import OutlinePanel
from .render_service import RenderClient, RenderService
from .thumbnails import ThumbnailPanel
from .zoom_box import ZoomBox
from .to_pdf_dialog import ConvertToPdfDialog
from .update_dialog import UpdateChecker, UpdateDialog
from .workers import run_task
from .app_settings import app_settings

PDF_FILTER = "PDF (*.pdf)"


def _heavy_object_count(doc) -> int:
    """Ước lượng độ nặng của trang đầu: số luồng nội dung + số ảnh (không cần vẽ trang)."""
    try:
        page = doc[0]
        return len(page.get_contents()) + len(page.get_images(full=False))
    except Exception:  # noqa: BLE001
        return 0


class _InlineHost:
    """Cầu nối giữa bộ sửa chữ tại chỗ (InlineText) của một thẻ và cửa sổ chính."""

    def __init__(self, win, tab) -> None:
        self.win, self.tab = win, tab

    def doc(self):
        return self.tab.pdf.doc

    def apply(self, page_no: int, fn, msg: str) -> None:
        pdf = self.tab.pdf
        pdf.checkpoint()
        try:
            changed = fn(pdf.page(page_no))
        except Exception as e:  # noqa: BLE001
            pdf.discard_checkpoint()
            self.win._error(f"Không ghi được chữ:\n{e}")
            return
        if changed is False:
            pdf.discard_checkpoint()
            return
        if self.tab is self.win.tab:
            self.win._after_page_change(page_no)
            self.win.statusBar().showMessage(msg, 4000)
        else:
            self.tab.view.refresh_page(page_no)

    def status(self, msg: str) -> None:
        self.win.statusBar().showMessage(msg, 8000)

    def default_family(self) -> str:
        from ..core import fonts
        return fonts.default_family()

    def edit_with_dialog(self, page_no: int, pt) -> None:
        self.win._edit_text_dialog(page_no, pt)

    def changed(self) -> None:
        if self.tab is self.win.tab:
            self.win._update_save_state()

    def can_modify(self) -> bool:
        return self.tab.pdf.permitted(fitz.PDF_PERM_MODIFY)


class DocumentTab(QWidget):
    """Một thẻ = một tài liệu: dữ liệu PDF, khung xem và trạng thái tìm kiếm riêng."""

    def __init__(self, on_signed_edit) -> None:
        super().__init__()
        self.pdf = PdfDocument()
        self.pdf.on_first_signed_edit = on_signed_edit
        self.client = RenderClient(self.pdf)
        self.view = PdfView(lambda: self.pdf.doc, client=self.client)
        self.view.preview_key = self._preview_key
        self.start = StartPage()
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self.start)
        self._stack.addWidget(self.view)
        self.search_hits: list[tuple[int, fitz.Rect]] = []
        self.search_pos = -1
        self.last_query: str | None = None
        self.detected_outline: list | None = None      # mục lục dò tự động (chưa lưu vào file)
        self.outline_source = "headings"                # 'links' (trang MỤC LỤC) | 'headings'
        self.outline_job = None                         # luồng nền đang lấy mục lục

    def _preview_key(self, page: int) -> str | None:
        """Khoá ảnh xem trước lưu trên đĩa (chỉ cho tài liệu đã lưu, chưa sửa)."""
        from . import preview_cache

        pdf = self.pdf
        if not pdf.is_open or pdf.path is None or pdf.has_changes() or pdf.encrypted:
            return None
        return preview_cache.make_key(pdf.path, page, layer_ops.states(pdf.doc))

    @property
    def is_blank(self) -> bool:
        return not self.pdf.is_open

    def update_mode(self) -> None:
        """Thẻ trống hiện trang bắt đầu; thẻ có tài liệu hiện khung xem."""
        self._stack.setCurrentWidget(self.start if self.is_blank else self.view)

    def title(self) -> str:
        if not self.pdf.is_open:
            return "Chưa mở tài liệu"
        name = self.pdf.path.name if self.pdf.path else "Chưa đặt tên"
        return name + (" •" if self.pdf.modified else "")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = app_settings()
        self._outline_timer = QTimer(self, singleShot=True, interval=120)
        self._outline_timer.timeout.connect(lambda: self._sync_outline())
        self._children: list[CompareWindow] = []
        data_dir = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
        self.sig_store = SignatureStore(Path(data_dir) / "signatures")
        self._active_sig: str | None = None
        self._pending_dsign: tuple[ds.SignerSpec, ds.SignOptions] | None = None
        self.trust_dir = str(Path(data_dir) / "trusted_roots")
        self.setWindowIcon(app_icon())
        self.recent = RecentFiles(self._load_recent())
        self._closed: list[str] = []          # tệp của các thẻ vừa đóng (Ctrl+Shift+T)
        self._init_fonts()

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setElideMode(Qt.ElideMiddle)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        self.thumbs = ThumbnailPanel(
            lambda: self.pdf.doc,
            client_provider=lambda: self.tab.client if self.tabs.count() else None)
        dock = QDockWidget("Trang", self)
        dock.setObjectName("thumbs")
        dock.setWidget(self.thumbs)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.thumb_dock = dock
        self.layers = LayersPanel()
        self.layers.toggled.connect(self._on_layer_toggled)
        self.layers.allToggled.connect(self._on_all_layers)
        dock = QDockWidget("Lớp", self)
        dock.setObjectName("layers")
        dock.setWidget(self.layers)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.tabifyDockWidget(self.thumb_dock, dock)
        self.layers_dock = dock
        self.outline = OutlinePanel()
        self.outline.entryActivated.connect(self._on_outline_entry)
        self.outline.detectRequested.connect(self.detect_outline)
        self.outline.saveRequested.connect(self.save_outline)
        dock = QDockWidget("Mục lục", self)
        dock.setObjectName("outline")
        dock.setWidget(self.outline)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self.tabifyDockWidget(self.thumb_dock, dock)
        self.outline_dock = dock
        self.thumb_dock.raise_()
        # Khung Trang/Lớp chỉ hiện khi có tài liệu; nhớ lựa chọn bật/tắt của người dùng
        self._dock_want = {
            d: str(self.settings.value(f"dock/{d.objectName()}", True)).lower() not in ("false", "0")
            for d in self._side_docks}
        self._docks_sized = False
        for d in self._side_docks:
            d.hide()
            d.installEventFilter(self)          # bấm × trên khung = người dùng tắt khung đó

        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._wire()
        self._new_tab()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        QShortcut(QKeySequence("Ctrl+Tab"), self, activated=lambda: self._cycle_tab(1))
        QShortcut(QKeySequence("Ctrl+Shift+Tab"), self, activated=lambda: self._cycle_tab(-1))

        self.status_lock = QLabel()
        self.statusBar().addPermanentWidget(self.status_lock)
        self.status_page = QLabel()
        self.status_busy = QLabel(" Đang vẽ trang… ")
        self.status_busy.setStyleSheet("color:#b45309")
        self.status_busy.setToolTip("Trang nặng đang được vẽ ở tiến trình riêng – "
                                    "cửa sổ vẫn dùng bình thường.")
        self.status_busy.hide()
        self.statusBar().addPermanentWidget(self.status_busy)
        self.status_zoom = self._zoom_box(compact=True)
        self.statusBar().addPermanentWidget(self.status_page)
        self.statusBar().addPermanentWidget(self.status_zoom)
        self.setAcceptDrops(True)
        self.resize(1280, 860)
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self._update_ui()
        self._checker: UpdateChecker | None = None
        self._pending_update = None
        if not os.environ.get("PDFSTUDIO_NO_UPDATE_CHECK"):      # cũng tắt trong kiểm thử
            QTimer.singleShot(3000, self._ensure_printer_watcher)
        if self._auto_update_enabled() and not os.environ.get("PDFSTUDIO_NO_UPDATE_CHECK"):
            QTimer.singleShot(5000, lambda: self.check_updates(manual=False))

    # ================================================================ hành động
    def _act(self, text: str, slot, shortcut=None, tip: str | None = None,
             checkable: bool = False, ico: str | None = None) -> QAction:
        a = QAction(icon(ico), text, self) if ico else QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        tip = tip or text.rstrip("…")
        if shortcut:
            tip += f"  ({QKeySequence(shortcut).toString(QKeySequence.NativeText)})"
        a.setStatusTip(tip)
        a.setToolTip(tip)
        a.setCheckable(checkable)
        if slot is not None:
            a.triggered.connect(slot)
        return a

    def _build_actions(self) -> None:
        A = self._act
        # Tệp
        self.a_open = A("Mở…", self.open_dialog, QKeySequence.Open, ico="open")
        self.a_save = A("Lưu", self.save, QKeySequence.Save, ico="save")
        self.a_save_as = A("Lưu thành…", self.save_as, QKeySequence.SaveAs, ico="save_as")
        self.a_close = A("Đóng thẻ tài liệu", self.close_document, "Ctrl+W", ico="close")
        self.a_merge = A("Gộp nhiều PDF…", self.merge, ico="merge")
        self.a_split = A("Tách PDF…", self.split, ico="split")
        self.a_insert_pdf = A("Chèn PDF khác vào sau trang hiện tại…", self.insert_pdf, ico="insert_pdf")
        self.a_print = A("In…", lambda: print_document(self, self.pdf, self.view.current_page()),
                         QKeySequence.Print, ico="print")
        self.a_preview = A("Xem trước khi in…",
                           lambda: print_preview(self, self.pdf, self.view.current_page()),
                           ico="print_preview")
        self.a_printer = A("Máy in PDF Studio Printer…", self.printer_setup, ico="printer_pdf",
                           tip="Cài máy in ảo: in từ Word, Excel, trình duyệt… ra PDF mở ngay "
                               "trong PDF Studio")
        self.a_default_app = A("Đặt làm ứng dụng mặc định cho PDF…",
                               lambda: DefaultAppDialog(self).exec(), ico="settings_app")
        self.a_quit = A("Thoát", self.quit_all, QKeySequence.Quit)
        self.a_to_pdf = A("Tạo PDF từ tệp khác (Word, Excel, PowerPoint, ảnh…)…",
                          lambda: self.create_pdf_from_files(), "Ctrl+Shift+N", ico="to_pdf")
        self.a_reopen = A("Mở lại thẻ vừa đóng", self.reopen_closed, "Ctrl+Shift+T", ico="reopen")
        self.a_recent_prune = A("Bỏ các tệp không còn tồn tại", self.recent_prune)
        self.a_recent_clear = A("Xoá danh sách", self.recent_clear)
        # Sửa
        self.a_undo = A("Hoàn tác", self.undo, QKeySequence.Undo, ico="undo")
        self.a_redo = A("Làm lại", self.redo, QKeySequence.Redo, ico="redo")
        self.a_find = A("Tìm…", self.focus_search, QKeySequence.Find, ico="search")
        self.a_replace = A("Tìm và thay thế…", self.find_replace, "Ctrl+H", ico="edit_text")
        # Trang
        self.a_rot_l = A("Xoay trái", lambda: self.rotate(-90), "Ctrl+L", ico="rotate_left")
        self.a_rot_r = A("Xoay phải", lambda: self.rotate(90), "Ctrl+R", ico="rotate_right")
        self.a_del_page = A("Xoá trang đã chọn", self.delete_pages, "Ctrl+Delete", ico="delete")
        self.a_blank = A("Chèn trang trắng", self.insert_blank, ico="page_add")
        self.a_dup = A("Nhân đôi trang", self.duplicate_page, ico="duplicate")
        self.a_extract = A("Trích trang ra file mới…", self.extract_pages, ico="extract")
        # Xem
        self.a_zoom_in = A("Phóng to", lambda: self.view.set_zoom(self.view.zoom * 1.2),
                           QKeySequence.ZoomIn, ico="zoom_in")
        self.a_zoom_out = A("Thu nhỏ", lambda: self.view.set_zoom(self.view.zoom / 1.2),
                            QKeySequence.ZoomOut, ico="zoom_out")
        self.a_fit_w = A("Vừa chiều rộng", lambda: self.view.fit_width(), "Ctrl+2", ico="fit_width")
        self.a_fit_p = A("Vừa trang", lambda: self.view.fit_page(), "Ctrl+1", ico="fit_page")
        self.a_actual = A("Kích thước thật", lambda: self.view.set_zoom(1.0), "Ctrl+0")
        self.a_zoom_custom = A("Tỉ lệ tuỳ chỉnh…", self._focus_zoom_box, "Ctrl+Alt+Z",
                               tip="Gõ tỉ lệ thu phóng bất kỳ (vd 135%)")
        # Công cụ
        self.a_ocr = A("Nhận dạng chữ (OCR)…", self.run_ocr, ico="ocr")
        self.a_compare = A("So sánh hai PDF…", self.compare, ico="compare")
        self.a_ai_pack = A("Gói OCR-AI…", self.ai_pack_manager, ico="ocr",
                           tip="Tải, cài, gỡ bộ máy nhận dạng AI (PaddleOCR + VietOCR)")
        # Chuyển đổi
        self.a_word = A("Sang Word (.docx)…", lambda: self.export("word"), "Ctrl+Shift+W", ico="word")
        self.a_excel = A("Sang Excel (.xlsx)…", lambda: self.export("excel"), "Ctrl+Shift+E", ico="excel")
        self.a_images = A("Sang ảnh (PNG/JPG)…", lambda: self.export("images"), ico="image")
        self.a_text = A("Sang văn bản (.txt)…", lambda: self.export("text"), ico="text_file")
        self.a_pptx = A("Sang PowerPoint (.pptx)…", lambda: self.export("pptx"), "Ctrl+Shift+K",
                        ico="powerpoint")
        self.a_help = A("Hướng dẫn sử dụng", self.show_help, QKeySequence.HelpContents, ico="help",
                        tip="Mở tài liệu hướng dẫn sử dụng")
        self.a_about = A("Giới thiệu", self.about, ico="info")
        self.a_flip = A("Đọc kiểu lật trang", self.flip_view, "F5", ico="flip",
                        tip="Xem tài liệu như quyển sách: một hoặc hai trang, lật từng trang (F5)")
        self.a_update = A("Kiểm tra cập nhật…", lambda: self.check_updates(manual=True), ico="update",
                          tip="Kiểm tra phiên bản mới trên GitHub")
        self.a_auto_update = QAction("Tự động kiểm tra cập nhật khi khởi động", self)
        self.a_auto_update.setCheckable(True)
        self.a_auto_update.setChecked(self._auto_update_enabled())
        self.a_auto_update.toggled.connect(lambda on: self.settings.setValue("update/auto", on))
        # Chữ ký
        self.a_sig_new = A("Thêm chữ ký mới…", self.signature_new, ico="signature_add")
        self.a_sig_manage = A("Quản lý chữ ký…", self.signature_manage, ico="signature_manage")
        self.a_dsign = A("Ký số…", self.digital_sign, "Ctrl+Shift+S", ico="digital_sign",
                         tip="Ký số bằng chứng thư (.pfx) hoặc USB token")
        self.a_dverify = A("Kiểm tra chữ ký số…", self.verify_signatures, ico="verify")
        # Bảo mật
        self.a_encrypt = A("Đặt mật khẩu và quyền…", self.encrypt, "Ctrl+Shift+P", ico="lock")
        self.a_decrypt = A("Gỡ bảo mật…", self.decrypt, ico="unlock")
        self.a_watermark = A("Đóng dấu bản quyền (watermark)…", self.watermark, ico="watermark")
        self.a_redact_find = A("Tìm và đánh dấu thông tin cần che…", self.redact_find, ico="redact_find")
        self.a_redact_apply = A("Áp dụng che vĩnh viễn…", self.redact_apply, ico="redact_apply")
        self.a_redact_clear = A("Bỏ mọi đánh dấu che", self.redact_clear, ico="redact_clear")
        self.a_scrub = A("Xoá thông tin ẩn…", self.scrub, ico="scrub")
        self.a_secinfo = A("Thông tin bảo mật…", self.security_info, ico="shield_info")

        # Hình học trang, font
        self.a_deskew = A("Căn thẳng trang scan…", self.deskew, "Ctrl+Shift+D", ico="deskew",
                          tip="Xoay lại trang scan bị nghiêng cho thẳng (tự nhận góc hoặc chỉnh tay)")
        self.a_autocrop = A("Tự xén lề trắng…", self.auto_crop, ico="auto_crop",
                            tip="Cắt lề trắng và viền đen thừa của bản scan")
        self.a_uncrop = A("Bỏ xén trang", self.uncrop, tip="Hiện lại toàn bộ trang đã xén")
        self.a_page_size = A("Đổi khổ giấy…", self.page_size, ico="paper_size",
                             tip="Đưa trang về khổ A4, A3, Letter…")
        self.a_default_font = A("Font chữ mặc định…", self.default_font, ico="font",
                                tip="Font dùng khi thêm/sửa chữ và cho tệp Word do OCR tạo")

        # Công cụ thao tác trên trang – chỉ chọn một
        self.tool_group = QActionGroup(self)
        self.tool_actions: dict[Tool, QAction] = {}
        for tool, text, key, ico, tip in (
            (Tool.PAGE, "Chọn trang", "P", "select_page",
             "Chọn trang: bấm để chọn (Ctrl/Shift để chọn nhiều, Ctrl+A tất cả), kéo thả để đổi "
             "thứ tự trang"),
            (Tool.HAND, "Cuộn / di chuyển", "H", "hand", None),
            (Tool.SELECT, "Chọn chữ", "V", "select_text",
             "Chọn chữ: kéo chuột bôi đen rồi Ctrl+C để sao chép (Ctrl+A: cả trang)"),
            (Tool.HIGHLIGHT, "Tô sáng", "Ctrl+Shift+H", "highlight", "Tô sáng: kéo chọn vùng chữ"),
            (Tool.UNDERLINE, "Gạch chân", None, "underline", "Gạch chân: kéo chọn vùng chữ"),
            (Tool.STRIKE, "Gạch ngang", None, "strike", "Gạch ngang: kéo chọn vùng chữ"),
            (Tool.NOTE, "Ghi chú", None, "note", "Ghi chú: bấm vào vị trí cần ghi chú"),
            (Tool.TEXT, "Thêm chữ", None, "text",
             "Thêm chữ: bấm vào trang rồi gõ ngay (Enter xuống dòng, Ctrl+Enter ghi, Esc huỷ)"),
            (Tool.RECT, "Khung", None, "rect", "Vẽ khung chữ nhật"),
            (Tool.INK, "Vẽ tay", None, "ink", "Vẽ tay: vẽ nhiều nét, Enter (hoặc đổi công cụ) để ghi"),
            (Tool.EDIT_TEXT, "Sửa chữ", "Ctrl+E", "edit_text",
             "Sửa chữ: bấm vào chữ để sửa tại chỗ (thanh định dạng: font, cỡ, kiểu, màu, canh lề), "
             "bấm chỗ trống để thêm chữ, kéo để bôi đen rồi xoá / đổi định dạng"),
            (Tool.ERASE, "Xoá chú thích / chữ ký", None, "erase",
             "Xoá: bấm vào chú thích hoặc chữ ký cần xoá"),
            (Tool.SIGNATURE, "Đặt chữ ký", None, "signature",
             "Bấm để đặt chữ ký, hoặc kéo khung để chọn kích thước (Esc: thôi)"),
            (Tool.SIG_DELETE, "Xoá chữ ký trên trang", None, "signature_delete",
             "Bấm vào chữ ký đã chèn để xoá"),
            (Tool.DIGITAL_SIGN, "Đặt chữ ký số", None, "digital_sign",
             "Bấm hoặc kéo khung để đặt chữ ký số (Esc: thôi)"),
            (Tool.REDACT, "Đánh dấu vùng cần che", "Ctrl+Shift+R", "redact",
             "Che thông tin: kéo khung quanh vùng cần che (chưa xoá ngay)"),
            (Tool.CROP, "Xén trang (kéo khung)", None, "crop",
             "Xén trang: kéo khung quanh phần cần giữ lại"),
        ):
            a = A(text, None, key, tip=tip, checkable=True, ico=ico)
            a.setData(tool)
            self.tool_group.addAction(a)
            self.tool_actions[tool] = a
        self.tool_actions[Tool.HAND].setChecked(True)

    def _build_signature_menu(self) -> QMenu:
        """Menu chữ ký – danh sách được dựng lại mỗi lần mở để luôn cập nhật."""
        m = QMenu("Chữ &ký", self)
        m.aboutToShow.connect(lambda: self._fill_signature_menu(m))
        return m

    def _fill_signature_menu(self, m: QMenu) -> None:
        m.clear()
        sigs = self.sig_store.list()
        head = m.addAction("Chèn chữ ký:")
        head.setEnabled(False)
        if not sigs:
            a = m.addAction("   (chưa có – hãy thêm chữ ký mới)")
            a.setEnabled(False)
        for s in sigs:
            thumb = QPixmap(str(s.path)).scaled(QSize(96, 32), Qt.KeepAspectRatio,
                                                Qt.SmoothTransformation)
            a = m.addAction(QIcon(thumb), s.name)
            a.setEnabled(self.pdf.is_open)
            a.triggered.connect(lambda _=False, sid=s.id: self.start_signature(sid))
        m.addSeparator()
        m.addAction(self.a_sig_new)
        m.addAction(self.a_sig_manage)
        m.addSeparator()
        m.addAction(self.tool_actions[Tool.SIG_DELETE])
        m.addSeparator()
        m.addAction(self.a_dsign)
        m.addAction(self.a_dverify)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&Tệp")
        m.addAction(self.a_open)
        self.recent_menu = QMenu("Tệp mở &gần đây", self)
        self.recent_menu.setIcon(icon("recent"))
        self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        m.addMenu(self.recent_menu)
        m.addAction(self.a_reopen)
        m.addAction(self.a_to_pdf)
        m.addSeparator()
        for a in (self.a_save, self.a_save_as, None, self.a_print, self.a_preview,
                  None, self.a_merge, self.a_split, self.a_insert_pdf, None,
                  self.a_printer, self.a_default_app, None, self.a_close, self.a_quit):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("&Sửa")
        for a in (self.a_undo, self.a_redo, None, self.tool_actions[Tool.SELECT],
                  self.tool_actions[Tool.EDIT_TEXT], self.tool_actions[Tool.TEXT], None,
                  self.a_find, self.a_replace, None, self.a_default_font):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("T&rang")
        for a in (self.a_rot_l, self.a_rot_r, self.a_deskew, None,
                  self.tool_actions[Tool.CROP], self.a_autocrop, self.a_uncrop, self.a_page_size,
                  None, self.a_blank, self.a_dup, self.a_del_page, None, self.a_extract):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("&Chú thích")
        for t, a in self.tool_actions.items():
            if t not in (Tool.SIGNATURE, Tool.SIG_DELETE, Tool.DIGITAL_SIGN, Tool.REDACT,
                         Tool.CROP, Tool.SELECT, Tool.PAGE):
                m.addAction(a)
        self.sig_menu = self._build_signature_menu()
        mb.addMenu(self.sig_menu)
        m = mb.addMenu("&Bảo mật")
        for a in (self.a_encrypt, self.a_decrypt, self.a_watermark, None,
                  self.tool_actions[Tool.REDACT],
                  self.a_redact_find, self.a_redact_apply, self.a_redact_clear, None,
                  self.a_scrub, self.a_secinfo):
            m.addSeparator() if a is None else m.addAction(a)
        m = mb.addMenu("&Xem")
        for a in (self.a_zoom_in, self.a_zoom_out, self.a_actual, self.a_fit_w, self.a_fit_p,
                  self.a_zoom_custom):
            m.addAction(a)
        for d in self._side_docks:
            d.toggleViewAction().triggered.connect(
                lambda on, d=d: self._set_dock_wanted(d, on))
        m.addSeparator()
        m.addAction(self.a_flip)
        m.addSeparator()
        m.addAction(self.thumb_dock.toggleViewAction())
        a = self.outline_dock.toggleViewAction()
        a.setText("Mục lục (điều hướng)")
        a.setIcon(icon("outline"))
        a.setShortcut("Ctrl+Shift+O")
        m.addAction(a)
        a = self.layers_dock.toggleViewAction()
        a.setText("Lớp (hiện/ẩn lớp nội dung)")
        a.setIcon(icon("layers"))
        m.addAction(a)
        m = mb.addMenu("C&huyển đổi")
        m.addAction(self.a_to_pdf)
        m.addSeparator()
        for a in (self.a_word, self.a_excel, self.a_pptx, self.a_images, self.a_text):
            m.addAction(a)
        m = mb.addMenu("Côn&g cụ")
        m.addAction(self.a_ocr)
        m.addAction(self.a_ai_pack)
        m.addAction(self.a_compare)
        m = mb.addMenu("Trợ &giúp")
        m.addAction(self.a_help)
        m.addSeparator()
        m.addAction(self.a_update)
        m.addAction(self.a_auto_update)
        m.addSeparator()
        m.addAction(self.a_about)

    def _build_toolbars(self) -> None:
        tb = QToolBar("Chính", self)
        tb.setObjectName("main")
        tb.setIconSize(QSize(22, 22))
        self.addToolBar(tb)
        for a in (self.a_open, self.a_save, self.a_print, None, self.a_undo, self.a_redo, None,
                  self.a_zoom_out, "zoom", self.a_zoom_in, self.a_fit_w, self.a_fit_p, self.a_flip, None):
            if a is None:
                tb.addSeparator()
            elif a == "zoom":
                self.zoom_box = self._zoom_box()
                tb.addWidget(self.zoom_box)
            else:
                tb.addAction(a)
        self.page_box = QSpinBox()
        self.page_box.setMinimum(1)
        self.page_box.setKeyboardTracking(False)
        self.page_box.valueChanged.connect(lambda v: self.view.go_to_page(v - 1))
        tb.addWidget(QLabel(" Trang "))
        tb.addWidget(self.page_box)
        self.page_total = QLabel(" / 0 ")
        tb.addWidget(self.page_total)
        tb.addSeparator()

        # Nhóm chức năng chính hiển thị cả chữ cho dễ tìm
        for a, label in ((self.a_to_pdf, "Tạo PDF"), (self.a_word, "Word"), (self.a_excel, "Excel"),
                         (self.a_pptx, "PowerPoint"),
                         (self.a_ocr, "OCR"), (self.a_compare, "So sánh")):
            btn = QToolButton()
            btn.setDefaultAction(a)
            btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            btn.setText(label)
            a.changed.connect(lambda b=btn, t=label: b.setText(t))  # giữ nhãn ngắn
            tb.addWidget(btn)
        sig_btn = QToolButton()
        sig_btn.setIcon(icon("signature"))
        sig_btn.setText("Chữ ký")
        sig_btn.setToolTip("Chèn / thêm / quản lý chữ ký")
        sig_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        sig_btn.setPopupMode(QToolButton.InstantPopup)
        sig_btn.setMenu(self.sig_menu)
        tb.addWidget(sig_btn)
        ds_btn = QToolButton()
        ds_btn.setDefaultAction(self.a_dsign)
        ds_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        ds_btn.setText("Ký số")
        self.a_dsign.changed.connect(lambda b=ds_btn: b.setText("Ký số"))
        tb.addWidget(ds_btn)
        tb.addSeparator()
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Tìm trong tài liệu… (Enter: kết quả tiếp)")
        self.search_box.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMaximumWidth(280)
        self.search_box.returnPressed.connect(self.search_next)
        tb.addWidget(self.search_box)

        self.addToolBarBreak()
        tools = QToolBar("Công cụ", self)
        tools.setObjectName("tools")
        tools.setIconSize(QSize(22, 22))
        self.addToolBar(tools)
        T = self.tool_actions
        groups = (
            # Chọn trang / cuộn / chọn chữ
            (T[Tool.PAGE], T[Tool.HAND], T[Tool.SELECT]),
            # Sửa: sửa chữ, thêm chữ, font
            (T[Tool.EDIT_TEXT], T[Tool.TEXT], self.a_default_font),
            # Chú thích
            (T[Tool.HIGHLIGHT], T[Tool.UNDERLINE], T[Tool.STRIKE], T[Tool.NOTE], T[Tool.RECT],
             T[Tool.INK], T[Tool.ERASE]),
            # Trang
            (self.a_rot_l, self.a_rot_r, self.a_deskew, T[Tool.CROP], self.a_blank,
             self.a_del_page),
            # Tệp: gộp, tách, chèn
            (self.a_merge, self.a_split, self.a_insert_pdf),
            # Chữ ký
            (T[Tool.SIG_DELETE],),
            # Bảo mật
            (self.a_encrypt, self.a_decrypt, self.a_watermark, T[Tool.REDACT],
             self.a_redact_find, self.a_redact_apply, self.a_redact_clear, self.a_scrub,
             self.a_secinfo),
        )
        for i, grp in enumerate(groups):
            if i:
                tools.addSeparator()
            for a in grp:
                tools.addAction(a)

    def _wire(self) -> None:
        self.tool_group.triggered.connect(self._on_tool_chosen)
        self.thumbs.pageActivated.connect(lambda p: self.view.go_to_page(p))
        self.thumbs.pageMoved.connect(self._on_page_moved)
        self.thumbs.pagesMoved.connect(self._on_pages_moved)
        self.thumbs.filesDropped.connect(self._open_dropped_in_tabs)
        self.thumbs.itemSelectionChanged.connect(self._thumbs_selection_changed)

    # ================================================================== thẻ
    @property
    def tab(self) -> DocumentTab:
        return self.tabs.currentWidget()

    @property
    def pdf(self) -> PdfDocument:
        return self.tab.pdf

    @property
    def view(self) -> PdfView:
        return self.tab.view

    def _new_tab(self) -> DocumentTab:
        tab = DocumentTab(self._warn_signed_edit)
        v = tab.view
        v.rectDrawn.connect(self._on_rect)
        v.pointClicked.connect(self._on_click)
        v.pageSelectionChanged.connect(
            lambda pages, t=tab: self.thumbs.select_pages(pages) if t is self.tab else None)
        v.pagesMoveRequested.connect(self._on_pages_moved)
        v.pdfsDropped.connect(self._on_pdfs_dropped)
        from .inline_text import InlineText
        v.inline = InlineText(v, _InlineHost(self, tab))
        v.inkDrawn.connect(self._on_ink)
        v.toolCancelled.connect(lambda: self.set_tool(Tool.HAND))
        v.currentPageChanged.connect(self._on_page_changed)
        v.verticalScrollBar().valueChanged.connect(
            lambda _v, t=tab: self._outline_timer.start() if t is self.tab else None)
        v.renderBusy.connect(lambda b, t=tab: self.status_busy.setVisible(b) if t is self.tab else None)
        v.zoomChanged.connect(lambda z, t=tab: self._show_zoom(z) if t is self.tab else None)
        st = tab.start
        st.openRequested.connect(self.open_dialog)
        st.createRequested.connect(lambda: self.create_pdf_from_files())
        st.fileChosen.connect(self.open_recent)
        st.removeRequested.connect(lambda p: (self.recent.remove(p), self._recent_changed()))
        st.clearRequested.connect(self.recent_clear)
        st.set_recent(self.recent.items)
        tab.update_mode()
        self.tabs.addTab(tab, icon("open"), tab.title())
        return tab

    def _tab_for_path(self, path: str) -> int:
        target = Path(path).resolve()
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            if t.pdf.path is not None and t.pdf.path.resolve() == target:
                return i
        return -1

    def _on_tab_changed(self, _i: int) -> None:
        if self.tabs.count() == 0:
            return
        for i in range(self.tabs.count()):          # thẻ vừa rời đi: ghi chữ đang sửa dở
            t = self.tabs.widget(i)
            if t is not self.tab and t.view.inline is not None and t.view.inline.editing:
                t.view.inline.commit()
        checked = self.tool_group.checkedAction()
        tool = checked.data() if checked else Tool.HAND
        if tool in (Tool.SIGNATURE, Tool.DIGITAL_SIGN):
            tool = Tool.HAND
            self.tool_actions[Tool.HAND].setChecked(True)
        self.view.set_tool(tool)
        self.status_busy.setVisible(self.view._busy)
        self.thumbs.rebuild()
        self._refresh_layers()
        self._refresh_outline()
        self._update_ui()
        self._on_page_changed(self.view.current_page())

    def _cycle_tab(self, step: int) -> None:
        n = self.tabs.count()
        if n > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % n)

    def close_tab(self, index: int) -> bool:
        """Đóng một thẻ (hỏi lưu nếu cần). Luôn giữ lại ít nhất một thẻ trống."""
        self.tabs.setCurrentIndex(index)
        if not self._maybe_save():
            return False
        tab = self.tabs.widget(index)
        if tab.pdf.path is not None and Path(tab.pdf.path).is_file():
            self._closed.append(str(tab.pdf.path))
            del self._closed[:-20]
        if tab.outline_job is not None:
            tab.outline_job.cancel()
        tab.pdf.close()
        tab.client.close()
        if self.tabs.count() > 1:
            self.tabs.removeTab(index)
            tab.deleteLater()
        else:
            tab.view.reload(keep_position=False)
            self.thumbs.rebuild()
        self._update_ui()
        return True

    # ======================================================= tệp gần đây
    def _load_recent(self) -> list[str]:
        v = self.settings.value("recent_files", [])
        if isinstance(v, str):          # QSettings trả về chuỗi khi danh sách chỉ có 1 mục
            v = [v] if v else []
        return [str(x) for x in (v or [])]

    def _recent_changed(self) -> None:
        self.settings.setValue("recent_files", self.recent.items)
        for i in range(self.tabs.count()):
            self.tabs.widget(i).start.set_recent(self.recent.items)

    def _remember(self, path: str) -> None:
        self.recent.add(str(path))
        self._recent_changed()

    def _fill_recent_menu(self) -> None:
        m = self.recent_menu
        m.clear()
        items = self.recent.items
        if not items:
            a = m.addAction("(chưa có)")
            a.setEnabled(False)
        for i, p in enumerate(items, 1):
            a = m.addAction(menu_label(i, p))
            a.setToolTip(p)
            a.setStatusTip(p)
            if not Path(p).is_file():
                a.setText(a.text() + "   (không còn tồn tại)")
            a.triggered.connect(lambda _=False, path=p: self.open_recent(path))
        m.addSeparator()
        m.addAction(self.a_recent_prune)
        m.addAction(self.a_recent_clear)
        self.a_recent_prune.setEnabled(bool(items))
        self.a_recent_clear.setEnabled(bool(items))

    def open_recent(self, path: str) -> None:
        if not Path(path).is_file():
            r = QMessageBox.question(
                self, "Không tìm thấy tệp",
                f"Không tìm thấy tệp:\n{path}\n\nCó thể tệp đã bị xoá, đổi tên hoặc nằm trên "
                "ổ đĩa/USB đang không kết nối.\n\nXoá tệp này khỏi danh sách?")
            if r == QMessageBox.Yes:
                self.recent.remove(path)
                self._recent_changed()
            return
        self.open_file(path)

    def recent_prune(self) -> None:
        gone = self.recent.prune_missing()
        self._recent_changed()
        self.statusBar().showMessage(f"Đã bỏ {len(gone)} tệp không còn tồn tại.", 4000)

    def recent_clear(self) -> None:
        if not len(self.recent):
            return
        if QMessageBox.question(self, "Tệp mở gần đây",
                                "Xoá toàn bộ danh sách tệp mở gần đây?\n(Không xoá tệp trên máy.)"
                                ) == QMessageBox.Yes:
            self.recent.clear()
            self._recent_changed()

    def reopen_closed(self) -> None:
        while self._closed:
            p = self._closed.pop()
            if Path(p).is_file():
                self.open_file(p)
                break
        self._update_ui()

    # ======================================================= tạo PDF từ tệp khác
    def create_pdf_from_files(self, files: list[str] | None = None) -> None:
        dlg = ConvertToPdfDialog(files, self)
        if not dlg.exec() or dlg.options is None:
            return
        open_after = dlg.open_after
        sources = dlg.files()

        def done(res: tp.ConvertResult) -> None:
            if res.errors:
                lines = "\n".join(f"• {Path(f).name}: {msg}" for f, msg in res.errors[:12])
                more = f"\n… và {len(res.errors) - 12} tệp khác" if len(res.errors) > 12 else ""
                (QMessageBox.warning if res.outputs else QMessageBox.critical)(
                    self, "Tạo PDF",
                    (f"Đã tạo {len(res.outputs)} tệp PDF. " if res.outputs else "") +
                    f"Không chuyển được {len(res.errors)} tệp:\n\n{lines}{more}")
            if not res.outputs:
                return
            if open_after:
                for out in res.outputs[:20]:
                    self.open_file(out)
                if len(res.outputs) > 20:
                    self.statusBar().showMessage(
                        f"Đã tạo {len(res.outputs)} tệp; mở 20 tệp đầu.", 8000)
            else:
                for out in res.outputs:
                    self._remember(out)
                folder = str(Path(res.outputs[0]).parent)
                self.statusBar().showMessage(
                    f"Đã tạo {len(res.outputs)} tệp PDF trong {folder}", 8000)
            if not res.errors and not open_after:
                QMessageBox.information(self, "Tạo PDF",
                                        f"Đã tạo {len(res.outputs)} tệp PDF:\n" +
                                        "\n".join(res.outputs[:10]))

        run_task(self, "Tạo PDF", tp.convert_to_pdf, done,
                 lambda m: self._error(f"Không tạo được PDF:\n{m}"),
                 files=sources, options=dlg.options)

    def open_files(self, paths: list[str]) -> None:
        """Mở nhiều file, mỗi file một thẻ (dùng khi nhấp đúp file PDF, kéo thả…)."""
        for p in paths:
            if p and Path(p).is_file():
                self.open_file(p)
        self.bring_to_front()

    def bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_tool_chosen(self, a: QAction) -> None:
        tool = a.data()
        if tool == Tool.DIGITAL_SIGN and self._pending_dsign is None:
            self.set_tool(Tool.HAND)
            self.digital_sign()
            return
        if tool == Tool.SIGNATURE and not self._active_sig:
            # bấm nút "Đặt chữ ký" mà chưa chọn chữ ký → mở thư viện
            self.set_tool(Tool.HAND)
            self.signature_manage()
            return
        self.view.set_tool(tool)
        self.view.setFocus()

    def set_tool(self, tool: Tool) -> None:
        self.tool_actions[tool].setChecked(True)
        self.view.set_tool(tool)
        if tool not in (Tool.SIGNATURE, Tool.DIGITAL_SIGN):
            self.view.set_stamp_preview(None)
        if tool != Tool.DIGITAL_SIGN and self._pending_dsign is not None:
            self._pending_dsign[0].password = ""     # xoá mật khẩu/PIN khỏi bộ nhớ
            self._pending_dsign = None

    # ============================================================ trạng thái
    # ------------------------------------------------ khung Trang / Lớp
    def eventFilter(self, obj, ev) -> bool:
        from PySide6.QtCore import QEvent
        if ev.type() == QEvent.Close and obj in getattr(self, "_dock_want", {}):
            self._set_dock_wanted(obj, False)
        return super().eventFilter(obj, ev)

    def _set_dock_wanted(self, dock, on: bool) -> None:
        self._dock_want[dock] = on
        self.settings.setValue(f"dock/{dock.objectName()}", on)

    def _sync_docks(self, has_doc: bool) -> None:
        """Ẩn khung Trang/Lớp khi chưa mở tài liệu; hiện lại (đúng độ rộng đã lưu) khi mở."""
        shown = False
        for d in self._side_docks:
            d.toggleViewAction().setEnabled(has_doc)
            want = has_doc and self._dock_want.get(d, True)
            if d.isHidden() == want:          # cần đổi trạng thái
                d.setVisible(want)
                shown = shown or want
        if shown:
            if self._dock_want.get(self.thumb_dock, True):
                self.thumb_dock.raise_()
            if not self._docks_sized:
                self._docks_sized = True
                w = int(self.settings.value("dock/width", 0) or 0) or self.thumbs.sizeHint().width()
                w = max(self.thumbs.minimumWidth(), min(w, 480))
                QTimer.singleShot(0, lambda: self.resizeDocks(
                    [self.thumb_dock], [w], Qt.Horizontal))

    def _update_ui(self) -> None:
        has = self.pdf.is_open
        for a in (self.a_save, self.a_save_as, self.a_close, self.a_split, self.a_insert_pdf,
                  self.a_find, self.a_replace, self.a_rot_l, self.a_rot_r, self.a_del_page,
                  self.a_blank, self.a_dup, self.a_extract, self.a_word, self.a_excel,
                  self.a_images, self.a_text, self.a_pptx, self.a_ocr, self.a_zoom_in, self.a_zoom_out,
                  self.a_fit_w, self.a_fit_p, self.a_actual, self.a_zoom_custom, self.a_flip,
                  self.a_dsign, self.a_dverify, self.a_deskew, self.a_autocrop, self.a_uncrop,
                  self.a_page_size,
                  *self.tool_actions.values()):
            a.setEnabled(has)
        for a in (self.a_encrypt, self.a_decrypt, self.a_redact_find, self.a_redact_apply,
                  self.a_redact_clear, self.a_scrub, self.a_secinfo, self.a_watermark,
                  self.a_print, self.a_preview):
            a.setEnabled(has)
        self.a_reopen.setEnabled(bool(self._closed))
        self._update_save_state()
        self._sync_docks(has)
        self.a_undo.setEnabled(has and self.pdf.can_undo())
        self.a_redo.setEnabled(has and self.pdf.can_redo())
        if has:
            self._apply_permissions()
        self.status_lock.setText(
            "" if not (has and self.pdf.encrypted) else
            (" 🔒 Đã mã hoá " if self.pdf.owner_access else " 🔒 Đã mã hoá · quyền bị giới hạn "))
        n = self.pdf.page_count
        self.page_box.blockSignals(True)
        self.page_box.setMaximum(max(1, n))
        self.page_box.blockSignals(False)
        self.page_total.setText(f" / {n} ")
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            t.update_mode()
            self.tabs.setTabText(i, t.title())
            self.tabs.setTabToolTip(i, str(t.pdf.path) if t.pdf.path else "")
        self.setWindowTitle(f"{self.tab.title()} – {APP_NAME}" if has else APP_NAME)
        self._show_zoom(self.view.zoom)
        for name in ("zoom_box", "status_zoom"):
            box = getattr(self, name, None)
            if box is not None:
                box.setEnabled(has)

    # ============================================================ thu phóng
    def _zoom_box(self, compact: bool = False) -> ZoomBox:
        box = ZoomBox(self, compact=compact)
        box.zoomRequested.connect(self._zoom_to)
        box.fitRequested.connect(self._fit)
        box.invalidInput.connect(lambda t: self.statusBar().showMessage(
            f"Không hiểu tỉ lệ \"{t}\". Gõ số % từ 20 đến 600, vd 135.", 5000))
        return box

    def _focus_zoom_box(self) -> None:
        box = self.zoom_box if self.zoom_box.isVisible() else self.status_zoom
        box.setFocus()
        box.lineEdit().selectAll()

    def _zoom_to(self, z: float) -> None:
        self.view.set_zoom(z)
        self.view.setFocus()

    def _fit(self, mode: str) -> None:
        (self.view.fit_page if mode == FIT_PAGE else self.view.fit_width)()
        self.view.setFocus()

    def _show_zoom(self, z: float) -> None:
        for name in ("zoom_box", "status_zoom"):
            box = getattr(self, name, None)
            if box is not None:
                box.set_value(z)

    def _apply_permissions(self) -> None:
        """Tôn trọng quyền tác giả đặt cho file (khi chưa nhập mật khẩu chủ)."""
        P = self.pdf.permitted
        modify = P(fitz.PDF_PERM_MODIFY)
        annotate = P(fitz.PDF_PERM_ANNOTATE) or modify
        assemble = P(fitz.PDF_PERM_ASSEMBLE) or modify
        copy = P(fitz.PDF_PERM_COPY)
        form = P(fitz.PDF_PERM_FORM) or modify
        tip = " (bị tác giả giới hạn – Bảo mật ▸ Gỡ bảo mật để nhập mật khẩu chủ)"
        rules = [
            (annotate, [self.tool_actions[t] for t in (Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE,
                                                      Tool.NOTE, Tool.RECT, Tool.INK, Tool.ERASE)]),
            (modify, [self.tool_actions[t] for t in (Tool.TEXT, Tool.EDIT_TEXT, Tool.SIGNATURE,
                                                    Tool.SIG_DELETE, Tool.REDACT)]
                    + [self.a_replace, self.a_redact_find, self.a_redact_apply, self.a_scrub,
                       self.a_watermark]),
            (P(fitz.PDF_PERM_PRINT), [self.a_print, self.a_preview]),
            (assemble, [self.a_rot_l, self.a_rot_r, self.a_del_page, self.a_blank, self.a_dup,
                        self.a_insert_pdf]),
            (assemble, [self.tool_actions[Tool.PAGE]]),
            (modify and assemble, [self.a_deskew, self.a_autocrop, self.a_uncrop, self.a_page_size,
                                   self.tool_actions[Tool.CROP]]),
            (copy, [self.a_word, self.a_excel, self.a_images, self.a_text, self.a_pptx, self.a_extract,
                    self.a_split, self.a_ocr, self.tool_actions[Tool.SELECT]]),
            (form, [self.a_dsign, self.tool_actions[Tool.DIGITAL_SIGN]]),
        ]
        for ok, acts in rules:
            for a in acts:
                if not ok:
                    a.setEnabled(False)
                base = a.toolTip().split(" (bị tác giả")[0]
                a.setToolTip(base if ok else base + tip)
        self.thumbs.setDragDropMode(
            QAbstractItemView.InternalMove if assemble else QAbstractItemView.NoDragDrop)
        if not annotate and self.view.tool != Tool.HAND:
            self.set_tool(Tool.HAND)

    def _on_page_changed(self, p: int) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(p + 1)
        self.page_box.blockSignals(False)
        self.status_page.setText(f" Trang {p + 1}/{self.pdf.page_count} ")
        self._sync_outline()
        self.thumbs.set_current(p)

    def _after_structure_change(self) -> None:
        self.view.reload()
        self.thumbs.rebuild()
        self._refresh_layers()
        self._refresh_outline()
        self._update_ui()

    # ============================================================ mục lục
    @property
    def _side_docks(self) -> tuple:
        return (self.thumb_dock, self.outline_dock, self.layers_dock)

    def _refresh_outline(self) -> None:
        if not self.pdf.is_open:
            self.outline.set_entries([], has_doc=False)
            return
        tab = self.tab
        flat = outline_ops.read_toc(self.pdf.doc)
        if flat:
            tab.detected_outline = None
            self.outline.set_entries(flat)
        elif tab.detected_outline:
            self.outline.set_entries(tab.detected_outline, detected=True, source=tab.outline_source)
        elif tab.detected_outline is None:          # chưa thử → tự lấy ở luồng nền
            self.outline.set_loading()
            self._auto_outline(tab)
            return
        else:                                       # đã thử, không có gì
            self.outline.set_entries([])
        self._sync_outline()

    def _auto_outline(self, tab) -> None:
        """Tài liệu chưa có dấu trang: lấy mục lục từ trang MỤC LỤC (liên kết) hoặc dò tiêu đề."""
        if tab.outline_job is not None or not tab.pdf.is_open \
                or os.environ.get("PDFSTUDIO_NO_AUTO_OUTLINE"):
            if not tab.outline_job:
                tab.detected_outline = []
                self.outline.set_entries([])
            return
        src, is_tmp = tab.pdf.source_path_for_processing()
        job = _OutlineJob(src, self)
        tab.outline_job = job

        def done(flat, source) -> None:
            _cleanup(src, is_tmp)
            tab.outline_job = None
            if not tab.pdf.is_open or tab.detected_outline:   # đóng thẻ / đã bấm Dò tiêu đề
                return
            tab.detected_outline = flat or []
            tab.outline_source = source
            if tab is self.tab:
                self._refresh_outline()
        job.finishedWith.connect(done)
        job.finished.connect(job.deleteLater)
        job.start()

    def _sync_outline(self) -> None:
        """Tô mục đang đọc theo vị trí mép trên của khung xem."""
        if self.pdf.is_open and self.outline.entries:
            page, y = self.view.top_position()
            self.outline.highlight(page, y)

    # ============================================================ máy in ảo
    def printer_setup(self) -> None:
        from .printer_dialog import PrinterDialog
        PrinterDialog(self).exec()

    def _ensure_printer_watcher(self) -> None:
        """Máy in đã cài → bảo đảm tiến trình theo dõi đang chạy (tự thoát nếu đã có)."""
        from .. import printer
        try:
            if printer.is_installed():
                printer.start_watcher()
        except Exception:  # noqa: BLE001
            pass

    def flip_view(self) -> None:
        if not self.pdf.is_open or self.pdf.page_count == 0:
            return
        tab = self.tab
        double = str(self.settings.value("flip/double", True)).lower() not in ("false", "0")
        w = FlipView(self.pdf, tab.client, self.view.current_page(), self, double=double)
        w.setWindowIcon(self.windowIcon())
        w.setWindowModality(Qt.ApplicationModal)     # không sửa tài liệu khi đang đọc lật trang

        def closed(page: int) -> None:
            self.settings.setValue("flip/double", w.double)
            if tab is self.tab:
                self.view.go_to_page(page)
        w.closed.connect(closed)
        w.showMaximized()
        w.request_images()

    def _on_outline_entry(self, page: int, y: float) -> None:
        if self.pdf.is_open and 0 <= page < self.pdf.page_count:
            # y theo pt → đơn vị cảnh của khung xem (pt × zoom); chừa một chút phía trên tiêu đề
            self.view.go_to_page(page, max(0.0, y - 6) * self.view.zoom)

    def detect_outline(self) -> None:
        if not self.pdf.is_open:
            return
        src, is_tmp = self.pdf.source_path_for_processing()
        tab = self.tab

        def done(flat) -> None:
            _cleanup(src, is_tmp)
            tab.detected_outline = flat or []
            tab.outline_source = "headings"
            if tab is self.tab:
                self._refresh_outline()
                self.outline_dock.show()
                self.outline_dock.raise_()
            if not flat:
                QMessageBox.information(
                    self, "Dò tiêu đề",
                    "Không tìm thấy dòng nào giống tiêu đề (chữ đậm/cỡ lớn, có đánh số hoặc "
                    "PHẦN, CHƯƠNG…). Tài liệu scan cần chạy OCR trước.")
            else:
                self.statusBar().showMessage(f"Đã dò được {len(flat)} mục", 5000)

        def fail(m: str) -> None:
            _cleanup(src, is_tmp)
            self._error(m, "Dò tiêu đề thất bại")

        run_task(self, "Đang dò tiêu đề…", outline_ops.detect_headings_file, done, fail, path=src)

    def save_outline(self) -> None:
        flat = self.tab.detected_outline
        if not (self.pdf.is_open and flat):
            return
        self.pdf.checkpoint()
        try:
            n = outline_ops.save_as_bookmarks(self.pdf.doc, flat)
        except Exception as e:  # noqa: BLE001
            self.pdf.undo()
            self._error(f"Không ghi được mục lục:\n{e}")
            return
        self._refresh_outline()            # dấu trang đã ghi được ưu tiên; danh sách dò giữ cho Hoàn tác
        self._update_ui()
        self.statusBar().showMessage(f"Đã ghi {n} dấu trang – lưu file để giữ lại", 6000)

    # ============================================================ lớp nội dung
    def _refresh_layers(self) -> None:
        self.layers.set_layers(layer_ops.list_layers(self.pdf.doc) if self.pdf.is_open else [])

    def _apply_layer_change(self) -> None:
        self.tab.client.send_layers()
        self.view.invalidate_render()
        self.thumbs.invalidate_all()
        self._refresh_layers()
        self._update_ui()

    def _on_layer_toggled(self, number: int, on: bool) -> None:
        if not self.pdf.is_open:
            return
        try:
            self.pdf.set_layer_visible(number, on)
        except Exception as e:  # noqa: BLE001
            self._error(f"Không đổi được lớp:\n{e}")
        self._apply_layer_change()

    def _on_all_layers(self, show: bool) -> None:
        if not self.pdf.is_open:
            return
        for lay in layer_ops.list_layers(self.pdf.doc):
            if lay.toggleable and lay.kind == "checkbox" and lay.on != show:
                try:
                    self.pdf.set_layer_visible(lay.number, show)
                except Exception:  # noqa: BLE001
                    pass
        self._apply_layer_change()

    def _after_page_change(self, index: int) -> None:
        self.view.refresh_page(index)
        self.thumbs.refresh_page(index)
        self._update_ui()

    def _error(self, msg: str, title: str = "Lỗi") -> None:
        QMessageBox.critical(self, title, msg)

    def _require_doc(self) -> bool:
        return self.pdf.is_open

    # ================================================================ tệp
    def open_dialog(self) -> None:
        start = self.settings.value("last_dir", "")
        files, _ = QFileDialog.getOpenFileNames(
            self, "Mở PDF", start,
            PDF_FILTER + ";;Tệp khác để tạo PDF (Word, Excel, ảnh…) (" +
            " ".join(f"*{e}" for e in sorted(tp.SUPPORTED_EXT - tp.PDF_EXT)) + ")")
        others = [f for f in files if not f.lower().endswith(".pdf")]
        for f in files:
            if f.lower().endswith(".pdf"):
                self.open_file(f)
        if others:
            self.create_pdf_from_files(others)

    def open_file(self, path: str, reload: bool = False) -> None:
        """Mở file trong thẻ mới (hoặc thẻ trống hiện tại). File đã mở → chuyển tới thẻ đó.

        reload=True: nạp lại file vào thẻ đang mở nó (vd sau khi ký số ghi đè).
        """
        existing = self._tab_for_path(path)
        if existing >= 0 and not reload:
            self.tabs.setCurrentIndex(existing)
            return
        created = None
        if existing >= 0:
            self.tabs.setCurrentIndex(existing)
        elif not self.tab.is_blank:
            created = self._new_tab()
            self.tabs.setCurrentWidget(created)
        password = None
        size_mb = Path(path).stat().st_size / 1e6 if Path(path).is_file() else 0
        if size_mb > 30:
            self.statusBar().showMessage(f"Đang mở {Path(path).name} ({size_mb:.0f} MB)…")
            QApplication.processEvents()
        while True:
            try:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                try:
                    self.pdf.open(path, password)
                finally:
                    QApplication.restoreOverrideCursor()
                break
            except PasswordRequired:
                password, ok = QInputDialog.getText(
                    self, "Mật khẩu", f"{Path(path).name} được bảo vệ. Nhập mật khẩu:",
                    QLineEdit.Password)
                if not ok:
                    self._discard_tab(created)
                    return
            except Exception as e:  # noqa: BLE001
                self._discard_tab(created)
                self._error(f"Không mở được file:\n{e}")
                return
        self.settings.setValue("last_dir", str(Path(path).parent))
        self._remember(path)
        self.tab.search_hits, self.tab.last_query = [], None
        self.view.zoom = 1.25
        self.view.reload(keep_position=False)
        self.thumbs.rebuild()
        self._refresh_layers()
        self.tab.detected_outline = None
        self._refresh_outline()
        self._update_ui()
        self._on_page_changed(0)
        n_layers = sum(1 for lay in layer_ops.list_layers(self.pdf.doc) if lay.kind != "label")
        heavy = _heavy_object_count(self.pdf.doc)
        if heavy >= 20000:
            self.statusBar().showMessage(
                f"Bản đồ có khoảng {heavy:,} đối tượng nên lần đầu mở mất vài giây (cửa sổ vẫn dùng "
                "được). Mẹo: khi xuất PDF từ MapInfo/GIS, dùng màu tô đặc thay cho mẫu tô (gạch "
                "chéo, chấm…) để file nhẹ hơn nhiều.".replace(",", "."), 15000)
        elif n_layers:
            self.statusBar().showMessage(
                f"Tài liệu có {n_layers} lớp nội dung – bật/tắt ở bảng Lớp (Xem ▸ Lớp).", 10000)
        elif self.pdf.signed:
            self.statusBar().showMessage(
                "Tài liệu có chữ ký số – xem tại Chữ ký ▸ Kiểm tra chữ ký số. "
                "Chỉnh sửa sẽ làm chữ ký mất hiệu lực.", 10000)
        else:
            self.statusBar().showMessage(f"Đã mở {path}", 4000)

    def _init_fonts(self) -> None:
        """Quét font của máy ở luồng nền (lần đầu vài giây, sau đó đọc đệm) và đặt font mặc định."""
        import threading

        from ..core import fonts
        fam = str(self.settings.value("font/default", "") or "")

        def work() -> None:
            try:
                fonts.faces()
                if fam:
                    fonts.set_default_family(fam)
            except Exception:  # noqa: BLE001 – thiếu font không được làm hỏng việc mở ứng dụng
                pass
        if os.environ.get("PDFSTUDIO_NO_FONT_SCAN") != "1":
            threading.Thread(target=work, daemon=True).start()

    def _update_save_state(self) -> None:
        """Nút Lưu sáng (màu xanh, có chấm) khi tài liệu có thay đổi chưa lưu, kể cả đoạn chữ
        đang gõ dở; lưu xong thì tối lại."""
        if self.tabs.count() == 0:
            return
        inline = getattr(self.view, "inline", None)
        dirty = self.pdf.is_open and (self.pdf.modified or bool(inline and inline.pending))
        self.a_save.setEnabled(dirty or (self.pdf.is_open and self.pdf.path is None))
        want = "save_dirty" if dirty else "save"
        if getattr(self, "_save_icon", None) != want:
            self._save_icon = want
            self.a_save.setIcon(icon(want))
        self.a_save.setToolTip("Lưu (Ctrl+S) – tài liệu có thay đổi chưa lưu" if dirty else
                               "Lưu (Ctrl+S) – không có thay đổi")
        self.tabs.setTabText(self.tabs.currentIndex(), self.tab.title() +
                             (" •" if inline is not None and inline.pending
                              and not self.pdf.modified else ""))

    def _commit_text(self) -> None:
        """Ghi đoạn chữ đang sửa tại chỗ (nếu có) trước khi lưu, in, đóng…"""
        inline = getattr(self.view, "inline", None) if self.tabs.count() else None
        if inline is not None and inline.editing:
            inline.commit()

    def save(self) -> bool:
        self._commit_text()
        if not self.pdf.is_open:
            return False
        if self.pdf.path is None:
            return self.save_as()
        try:
            self.pdf.save()
        except Exception as e:  # noqa: BLE001
            self._error(f"Không lưu được:\n{e}")
            return False
        self._update_ui()
        self.statusBar().showMessage("Đã lưu", 3000)
        return True

    def save_as(self) -> bool:
        self._commit_text()
        if not self.pdf.is_open:
            return False
        default = str(self.pdf.path) if self.pdf.path else "tai_lieu.pdf"
        f, _ = QFileDialog.getSaveFileName(self, "Lưu thành", default, PDF_FILTER)
        if not f:
            return False
        try:
            self.pdf.save(f)
        except Exception as e:  # noqa: BLE001
            self._error(f"Không lưu được:\n{e}")
            return False
        self._remember(f)
        self._update_ui()
        return True

    def _maybe_save(self) -> bool:
        self._commit_text()
        if not (self.pdf.is_open and self.pdf.modified):
            return True
        r = QMessageBox.question(
            self, "Chưa lưu", "Tài liệu có thay đổi chưa lưu. Lưu lại?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def _discard_tab(self, tab: DocumentTab | None) -> None:
        if tab is not None and self.tabs.count() > 1:
            self.tabs.removeTab(self.tabs.indexOf(tab))
            tab.deleteLater()

    def close_document(self) -> None:
        self.close_tab(self.tabs.currentIndex())

    def quit_all(self) -> None:
        """Tệp ▸ Thoát: đóng mọi tài liệu (không hỏi chọn đóng một tệp)."""
        self._close_all = True
        try:
            self.close()
        finally:
            self._close_all = False

    def _open_docs(self) -> int:
        return sum(1 for i in range(self.tabs.count()) if self.tabs.widget(i).pdf.is_open)

    def _ask_close_which(self) -> str:
        """Nút X của cửa sổ khi đang mở nhiều tệp: 'all' | 'current' | 'cancel'."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Đóng PDF Studio")
        name = self.tab.title().rstrip(" •")
        box.setText(f"Đang mở {self._open_docs()} tài liệu. Bạn muốn đóng:")
        b_all = box.addButton("Đóng toàn bộ các tệp", QMessageBox.AcceptRole)
        short = name if len(name) <= 30 else name[:28].rstrip(" _-.") + "…"
        b_cur = box.addButton(f"Chỉ đóng tệp hiện thời ({short})", QMessageBox.ActionRole)
        b_cur.setToolTip(name)                 # tên đầy đủ khi rê chuột
        box.addButton("Huỷ", QMessageBox.RejectRole)
        box.setDefaultButton(b_cur)
        box.exec()
        clicked = box.clickedButton()
        return "all" if clicked is b_all else "current" if clicked is b_cur else "cancel"

    def closeEvent(self, e) -> None:
        if (self._pending_update is None and not getattr(self, "_close_all", False)
                and self._open_docs() > 1):
            choice = self._ask_close_which()
            if choice == "cancel":
                e.ignore()
                return
            if choice == "current":
                e.ignore()
                self.close_tab(self.tabs.currentIndex())
                return
        for i in range(self.tabs.count()):
            self.tabs.setCurrentIndex(i)
            if not self._maybe_save():
                e.ignore()
                return
        self.settings.setValue("geometry", self.saveGeometry())
        if self.thumb_dock.isVisible():
            self.settings.setValue("dock/width", self.thumb_dock.width())
        for i in range(self.tabs.count()):
            t = self.tabs.widget(i)
            if t.outline_job is not None:
                t.outline_job.cancel()
                t.outline_job.wait(3000)
            t.client.close()
            t.pdf.close()
        RenderService.instance().shutdown()
        if self._checker is not None:
            self._checker.wait(2000)
        e.accept()
        if self._pending_update is not None:
            from .update_runner import spawn_updater
            for w in QApplication.topLevelWidgets():       # cửa sổ So sánh, Hướng dẫn…
                if w is not self and w.isVisible():
                    w.close()
            dest = Path(QStandardPaths.writableLocation(QStandardPaths.TempLocation))
            try:
                spawn_updater(self._pending_update, str(dest / "PDFStudio_update"))
            except OSError as err:
                QMessageBox.critical(None, "Cập nhật", f"Không chạy được trình cập nhật:\n{err}")
            QTimer.singleShot(0, QApplication.quit)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        pdfs = [p for p in paths if p.lower().endswith(".pdf")]
        others = [p for p in paths if not p.lower().endswith(".pdf") and tp.classify(p)]
        if pdfs:
            self.open_files(pdfs)
        if others:      # Word, Excel, ảnh… → hộp thoại tạo PDF
            self.create_pdf_from_files(others)

    # ============================================================ hoàn tác
    def undo(self) -> None:
        inline = self.view.inline
        if inline is not None and inline.editing:
            inline.cancel()                 # đang gõ dở → Ctrl+Z bỏ đoạn đang sửa
            return
        if self.pdf.undo():
            self._after_structure_change()

    def redo(self) -> None:
        self._commit_text()
        if self.pdf.redo():
            self._after_structure_change()

    # =============================================================== trang
    def _selected(self) -> list[int]:
        sel = self.thumbs.selected_pages()
        return sel or [self.view.current_page()]

    def rotate(self, deg: int) -> None:
        pages = self._selected()
        self.pdf.rotate_pages(pages, deg)
        self._after_structure_change()

    # ------------------------------------------------ căn thẳng, xén, khổ giấy
    def _page_image(self, pno: int, max_px: int = 900):
        from .pdf_view import pixmap_to_qimage
        page = self.pdf.page(pno)
        z = max_px / max(page.rect.width, page.rect.height, 1)
        return pixmap_to_qimage(page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False))

    def _scope_pages(self, scope) -> list[int] | None:
        try:
            pages = scope.pages()
        except ValueError as e:
            self._error(str(e))
            return None
        if not pages:
            self._error("Chưa chọn trang nào.")
            return None
        return pages

    def deskew(self) -> None:
        from ..core import page_geometry as pg
        from .page_dialogs import DeskewDialog
        self._commit_text()
        if not self.pdf.is_open:
            return
        doc = self.pdf.doc
        dlg = DeskewDialog(self.pdf.page_count, self.view.current_page(),
                           self.thumbs.selected_pages(), self._page_image,
                           lambda p: pg.detect_skew(doc[p]), self)
        if not dlg.exec():
            return
        pages = self._scope_pages(dlg.scope)
        if pages is None:
            return
        if not dlg.per_page.isChecked() or len(pages) == 1:
            angle = dlg.angle
            if abs(angle) < 0.05:
                return
            angles = {p: angle for p in pages}
            self._apply_deskew(angles)
            return
        data = doc.tobytes()          # nhận góc ở luồng nền trên bản sao (không đụng tài liệu đang mở)

        def job(progress, cancelled):
            out = {}
            with fitz.open(stream=data, filetype="pdf") as d:
                for n, p in enumerate(pages):
                    if cancelled():
                        raise InterruptedError("Đã huỷ")
                    progress(n, len(pages), f"Đang đo độ nghiêng trang {p + 1} ({n + 1}/{len(pages)})")
                    out[p] = pg.detect_skew(d[p])
            return out

        run_task(self, "Căn thẳng trang scan…", job,
                 lambda angles: self._apply_deskew({p: a for p, a in angles.items() if abs(a) >= 0.15}),
                 lambda m: self._error(m, "Căn thẳng"))

    def _apply_deskew(self, angles: dict[int, float]) -> None:
        from ..core import page_geometry as pg
        if not angles:
            QMessageBox.information(self, "Căn thẳng", "Các trang đã thẳng, không cần xoay.")
            return
        self.pdf.checkpoint()
        try:
            for p, a in angles.items():
                pg.deskew_page(self.pdf.doc, p, a)
        except Exception as e:  # noqa: BLE001
            self.pdf.discard_checkpoint()
            self._error(f"Không căn thẳng được:\n{e}")
            return
        self._after_structure_change()
        self.statusBar().showMessage(
            f"Đã căn thẳng {len(angles)} trang (Ctrl+Z để hoàn tác)", 5000)

    def _crop_from_rect(self, page_no: int, rect: fitz.Rect) -> None:
        from ..core import page_geometry as pg
        from .page_dialogs import CropApplyDialog
        if rect.width < 10 or rect.height < 10:
            return
        self.view.show_marks([(page_no, rect)], QColor(37, 99, 235, 50))
        mm = 25.4 / 72
        dlg = CropApplyDialog(self.pdf.page_count, page_no, self.thumbs.selected_pages(),
                              f"{rect.width * mm:.0f} × {rect.height * mm:.0f} mm", self)
        ok = dlg.exec()
        self.view.clear_marks()
        if not ok:
            return
        pages = self._scope_pages(dlg.scope)
        if pages is None:
            return
        self.pdf.checkpoint()
        try:
            n = pg.crop_pages(self.pdf.doc, pages, rect)
        except Exception as e:  # noqa: BLE001
            self.pdf.discard_checkpoint()
            self._error(f"Không xén được:\n{e}")
            return
        self.set_tool(Tool.HAND)
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã xén {n} trang (Trang ▸ Bỏ xén trang để lấy lại)", 5000)

    def auto_crop(self) -> None:
        from ..core import page_geometry as pg
        from .page_dialogs import AutoCropDialog
        self._commit_text()
        dlg = AutoCropDialog(self.pdf.page_count, self.view.current_page(),
                             self.thumbs.selected_pages(), self)
        if not dlg.exec():
            return
        pages = self._scope_pages(dlg.scope)
        if pages is None:
            return
        self.pdf.checkpoint()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = pg.auto_crop(self.pdf.doc, pages, pad=dlg.pad_pt)
        except Exception as e:  # noqa: BLE001
            self.pdf.discard_checkpoint()
            self._error(f"Không xén được:\n{e}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        if n == 0:
            self.pdf.discard_checkpoint()
            QMessageBox.information(self, "Tự xén lề", "Không có lề thừa để xén.")
            return
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã xén lề {n} trang (Ctrl+Z để hoàn tác)", 5000)

    def uncrop(self) -> None:
        from ..core import page_geometry as pg
        pages = self._selected()
        self.pdf.checkpoint()
        pg.uncrop_pages(self.pdf.doc, pages)
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã bỏ xén {len(pages)} trang", 4000)

    def page_size(self) -> None:
        from ..core import page_geometry as pg
        from .page_dialogs import PageSizeDialog
        self._commit_text()
        cur = self.view.current_page()
        r = self.pdf.page(cur).rect
        mm = 25.4 / 72
        dlg = PageSizeDialog(self.pdf.page_count, cur, self.thumbs.selected_pages(),
                             f"{r.width * mm:.0f} × {r.height * mm:.0f} mm", self)
        if not dlg.exec():
            return
        pages = self._scope_pages(dlg.scope)
        if pages is None:
            return
        self.pdf.checkpoint()
        try:
            pg.resize_pages(self.pdf.doc, pages, dlg.paper.currentData(), dlg.orient.currentData(),
                            margin=dlg.margin.value() * 72 / 25.4, fit=dlg.fit.currentData())
        except Exception as e:  # noqa: BLE001
            self.pdf.discard_checkpoint()
            self._error(f"Không đổi được khổ giấy:\n{e}")
            return
        self._after_structure_change()
        self.statusBar().showMessage(
            f"Đã đổi {len(pages)} trang sang khổ {dlg.paper.currentData()} (Ctrl+Z để hoàn tác)", 5000)

    def default_font(self) -> None:
        from ..core import fonts
        from .page_dialogs import DefaultFontDialog
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            fonts.faces()                 # lần đầu: quét font của máy (vài giây)
        finally:
            QApplication.restoreOverrideCursor()
        dlg = DefaultFontDialog(fonts.default_family(),
                                str(self.settings.value("ocr/font", "Times New Roman")), self)
        if not dlg.exec():
            return
        fam = dlg.font_box.family()
        if fam and fonts.find_family(fam):
            fonts.set_default_family(fam)
            self.settings.setValue("font/default", fam)
        ocr_fam = dlg.ocr.family()
        if ocr_fam:
            self.settings.setValue("ocr/font", ocr_fam)
        self.statusBar().showMessage(f"Font mặc định: {fonts.default_family()}", 4000)

    def delete_pages(self) -> None:
        pages = self._selected()
        if QMessageBox.question(self, "Xoá trang",
                                f"Xoá {len(pages)} trang: {', '.join(str(p + 1) for p in pages)}?"
                                ) != QMessageBox.Yes:
            return
        try:
            self.pdf.delete_pages(pages)
        except ValueError as e:
            self._error(str(e))
            return
        self._after_structure_change()

    def insert_blank(self) -> None:
        self.pdf.insert_blank_page(self.view.current_page())
        self._after_structure_change()

    def duplicate_page(self) -> None:
        self.pdf.duplicate_page(self.view.current_page())
        self._after_structure_change()

    def _open_dropped_in_tabs(self, paths: list) -> None:
        """Thả tệp vào khung Trang: PDF mở ở thẻ mới; Word, Excel, ảnh… → hộp thoại tạo PDF."""
        pdfs = [p for p in paths if p.lower().endswith(".pdf")]
        others = [p for p in paths if not p.lower().endswith(".pdf") and tp.classify(p)]
        if pdfs:
            self.open_files(pdfs)
        if others:
            self.create_pdf_from_files(others)

    def _on_pdfs_dropped(self, paths: list, index: int) -> None:
        """Thả tệp PDF vào khung xem: ghép vào tài liệu đang mở tại chỗ thả (giữa hai trang,
        hoặc sau trang dưới con trỏ)."""
        if not (self.pdf.permitted(fitz.PDF_PERM_ASSEMBLE) or self.pdf.permitted(fitz.PDF_PERM_MODIFY)):
            self.open_files(paths)               # tài liệu bị giới hạn quyền → mở thẻ mới
            return
        self._commit_text()
        at, added, failed = index, 0, []
        for p in paths:
            try:
                n = self.pdf.insert_pdf(p, at=at - 1)
            except Exception as e:  # noqa: BLE001 – tệp hỏng, có mật khẩu…
                self.pdf.discard_checkpoint()
                failed.append(f"{Path(p).name}: {e}")
                continue
            at += n
            added += n
        if added:
            self._after_structure_change()
            self.view.go_to_page(index)
            self.statusBar().showMessage(
                f"Đã ghép {added} trang vào tài liệu: trang {index + 1}–{index + added} "
                "(Ctrl+Z để hoàn tác)", 6000)
        if failed:
            self._error("Không ghép được:\n" + "\n".join(failed))

    def _thumbs_selection_changed(self) -> None:
        """Chọn trang ở khung Trang → tô chọn cùng các trang đó ở khung xem (công cụ Chọn trang)."""
        if self.view.tool == Tool.PAGE:
            self.view.set_page_selection(self.thumbs.selected_pages())

    def _on_pages_moved(self, pages: list, target: int) -> None:
        """Kéo thả một hoặc nhiều trang (ở khung xem hoặc khung Trang) tới chỗ chèn `target`."""
        if not self.pdf.permitted(fitz.PDF_PERM_ASSEMBLE) and not self.pdf.permitted(
                fitz.PDF_PERM_MODIFY):
            self._after_structure_change()
            return
        new = self.pdf.move_pages(list(pages), int(target))
        self._after_structure_change()
        if new:
            if self.view.tool == Tool.PAGE:
                self.view.set_page_selection(new)
            self.thumbs.select_pages(new)
            self.statusBar().showMessage(
                f"Đã chuyển {len(new)} trang tới vị trí {new[0] + 1} (Ctrl+Z để hoàn tác)", 4000)

    def _on_page_moved(self, src: int, dst: int) -> None:
        self.pdf.move_page(src, dst)
        self._after_structure_change()
        self.view.go_to_page(dst)

    def extract_pages(self) -> None:
        text, ok = QInputDialog.getText(self, "Trích trang", "Các trang cần trích (vd 1-3, 7):",
                                        text=",".join(str(p + 1) for p in self._selected()))
        if not ok:
            return
        try:
            pages = parse_page_ranges(text, self.pdf.page_count)
        except ValueError as e:
            self._error(str(e))
            return
        f, _ = QFileDialog.getSaveFileName(self, "Lưu trang trích", self._suggest("_trich.pdf"), PDF_FILTER)
        if f:
            self.pdf.extract_pages(pages, f)
            self.statusBar().showMessage(f"Đã trích {len(pages)} trang → {f}", 5000)

    def insert_pdf(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Chọn PDF để chèn", "", PDF_FILTER)
        if f:
            try:
                n = self.pdf.insert_pdf(f, at=self.view.current_page())
            except Exception as e:  # noqa: BLE001
                self._error(str(e))
                return
            self._after_structure_change()
            self.statusBar().showMessage(f"Đã chèn {n} trang", 4000)

    def _suggest(self, suffix: str) -> str:
        if self.pdf.path:
            return str(self.pdf.path.with_name(self.pdf.path.stem + suffix))
        return "tai_lieu" + suffix

    # =========================================================== chú thích
    def _on_rect(self, page_no: int, rect: fitz.Rect) -> None:
        tool = self.view.tool
        if tool == Tool.SIGNATURE:
            self._place_signature(page_no, rect)
            return
        if tool == Tool.DIGITAL_SIGN:
            self._place_digital_signature(page_no, rect)
            return
        if tool == Tool.CROP:
            self._crop_from_rect(page_no, rect)
            return
        if tool == Tool.REDACT:
            self.pdf.checkpoint()
            sec.mark_redaction(self.pdf.page(page_no), rect)
            self._after_page_change(page_no)
            n = sec.count_pending_redactions(self.pdf.doc)
            self.statusBar().showMessage(
                f"Đã đánh dấu {n} vùng cần che – Bảo mật ▸ Áp dụng che vĩnh viễn để xoá hẳn", 6000)
            return
        if tool == Tool.TEXT and not self.pdf.page(page_no).rotation:
            self.view.inline.start_new(page_no, rect.tl)      # gõ thẳng trên trang
            return
        if tool == Tool.TEXT:
            dlg = NoteDialog("Thêm chữ", parent=self)
            if not dlg.exec() or not dlg.text.strip():
                return
            self.pdf.checkpoint()
            try:
                ann.insert_text_box(self.pdf.page(page_no), rect, dlg.text,
                                    fontsize=dlg.font_size.value())
            except ValueError as e:
                self.pdf.discard_checkpoint()   # chữ tràn khung → không có gì được ghi
                self._error(str(e))
                return
        else:
            self.pdf.checkpoint()
            page = self.pdf.page(page_no)
            {Tool.HIGHLIGHT: ann.add_highlight, Tool.UNDERLINE: ann.add_underline,
             Tool.STRIKE: ann.add_strikeout, Tool.RECT: ann.add_rect}[tool](page, rect)
        self._after_page_change(page_no)

    def _on_click(self, page_no: int, pt: fitz.Point) -> None:
        tool = self.view.tool
        page = self.pdf.page(page_no)
        if tool == Tool.NOTE:
            dlg = NoteDialog("Ghi chú", parent=self)
            dlg.show_size(False)
            if dlg.exec() and dlg.text.strip():
                self.pdf.checkpoint()
                ann.add_note(self.pdf.page(page_no), pt, dlg.text,
                             author=os.environ.get("USERNAME") or os.environ.get("USER", ""))
                self._after_page_change(page_no)
        elif tool in (Tool.ERASE, Tool.SIG_DELETE):
            # Công cụ Xoá: ưu tiên chú thích, sau đó tới chữ ký
            if tool == Tool.ERASE and ann.annot_at(page, pt) is not None:
                self.pdf.checkpoint()
                ann.delete_annot_at(self.pdf.page(page_no), pt)
                self._after_page_change(page_no)
                return
            hit = sig.signature_at(page, pt)
            if hit is None:
                self.statusBar().showMessage(
                    "Không có chữ ký" + (" hoặc chú thích" if tool == Tool.ERASE else "")
                    + " tại vị trí này", 3000)
                return
            self.view.show_marks([(page_no, hit[1])], QColor(220, 38, 38, 70))
            ok = QMessageBox.question(self, "Xoá chữ ký",
                                      "Xoá chữ ký đã đánh dấu trên trang này?") == QMessageBox.Yes
            self.view.clear_marks()
            if ok:
                self.pdf.checkpoint()
                sig.delete_signature(self.pdf.page(page_no), hit[0])
                self._after_page_change(page_no)
                self.statusBar().showMessage("Đã xoá chữ ký (Ctrl+Z để hoàn tác)", 4000)
        elif tool == Tool.EDIT_TEXT:
            self.view.inline.click(page_no, pt)

    def _edit_text_dialog(self, page_no: int, pt: fitz.Point) -> None:
        """Sửa chữ bằng hộp thoại (trang bị xoay – không sửa tại chỗ được)."""
        page = self.pdf.page(page_no)
        span = text_edit.span_at(page, pt)
        if span is None:
            self.statusBar().showMessage(
                "Không có chữ tại đây (trang scan? hãy OCR trước)", 4000)
            return
        self.view.show_marks([(page_no, span.bbox)])
        dlg = TextEditDialog(span.text, span.size, span.font, self)
        if dlg.exec() and dlg.new_text != span.text:
            self.pdf.checkpoint()
            text_edit.replace_span(self.pdf.page(page_no), span, dlg.new_text,
                                   fit_width=dlg.fit.isChecked())
            self._after_page_change(page_no)
        self.view.clear_marks()

    # ============================================================ chữ ký
    def signature_new(self) -> None:
        dlg = SignatureCreateDialog(self.sig_store, self)
        if dlg.exec() and dlg.created and self.pdf.is_open:
            if QMessageBox.question(self, "Đã lưu chữ ký",
                                    f"Đã lưu \"{dlg.created.name}\".\nChèn chữ ký này vào trang ngay?"
                                    ) == QMessageBox.Yes:
                self.start_signature(dlg.created.id)

    def signature_manage(self) -> None:
        dlg = SignatureManagerDialog(self.sig_store, can_insert=self.pdf.is_open, parent=self)
        if dlg.exec() and dlg.chosen_id:
            self.start_signature(dlg.chosen_id)

    def start_signature(self, sid: str) -> None:
        """Chọn chữ ký rồi chuyển sang công cụ đặt chữ ký."""
        s = self.sig_store.get(sid)
        if s is None or not self.pdf.is_open:
            return
        self._active_sig = sid
        self.view.set_stamp_preview(QPixmap(str(s.path)), sig.DEFAULT_WIDTH)
        self.set_tool(Tool.SIGNATURE)
        self.view.setFocus()
        self.statusBar().showMessage(
            f"Đặt chữ ký \"{s.name}\": bấm vào trang, hoặc kéo khung để chọn kích thước. Esc để thôi.")

    def _place_signature(self, page_no: int, rect: fitz.Rect) -> None:
        s = self.sig_store.get(self._active_sig) if self._active_sig else None
        if s is None:
            self.set_tool(Tool.HAND)
            return
        page = self.pdf.page(page_no)
        if rect.width < 3 or rect.height < 3:
            rect = sig.default_rect(page, fitz.Point(rect.x0, rect.y0), s.aspect)
        self.pdf.checkpoint()
        sig.insert_signature(self.pdf.page(page_no), rect, s.png_bytes())
        self._after_page_change(page_no)
        self.set_tool(Tool.HAND)
        self.statusBar().showMessage(
            f"Đã chèn chữ ký \"{s.name}\" vào trang {page_no + 1} (Ctrl+Z để hoàn tác)", 5000)

    # ============================================================== bảo mật
    def _ask_owner_password(self) -> bool:
        """Hỏi mật khẩu chủ nếu chưa có toàn quyền. Trả về True nếu đã có quyền chủ."""
        if self.pdf.owner_access:
            return True
        while True:
            pw, ok = QInputDialog.getText(self, "Mật khẩu chủ",
                                          "Tài liệu bị giới hạn quyền. Nhập mật khẩu chủ (owner password):",
                                          QLineEdit.Password)
            if not ok:
                return False
            if self.pdf.unlock_owner(pw):
                self._update_ui()
                self.statusBar().showMessage("Đã có toàn quyền với tài liệu", 4000)
                return True
            QMessageBox.warning(self, "Sai mật khẩu", "Mật khẩu chủ không đúng.")

    def encrypt(self) -> None:
        if not self.pdf.is_open or not self._ask_owner_password():
            return
        dlg = EncryptDialog(self)
        if not dlg.exec():
            return
        out, _ = QFileDialog.getSaveFileName(self, "Lưu bản bảo mật", self._suggest("_baomat.pdf"),
                                             PDF_FILTER)
        if not out:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            sec.protect(self.pdf.doc, out, dlg.user_password, dlg.owner_password, dlg.allowed,
                        watermark=dlg.watermark, rasterize_dpi=dlg.rasterize_dpi)
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            self._error(str(e), "Không đặt được bảo mật")
            return
        QApplication.restoreOverrideCursor()
        msg = (f"Đã lưu bản bảo mật AES-256:\n{out}\n\n"
               + ("Cần mật khẩu khi mở file.\n" if dlg.user_password else "Mở không cần mật khẩu, nhưng bị giới hạn quyền.\n")
               + "Hãy ghi nhớ mật khẩu chủ – không khôi phục được nếu quên.")
        if QMessageBox.question(self, "Đã đặt bảo mật", msg + "\n\nMở bản bảo mật?") == QMessageBox.Yes:
            self.open_file(out)

    def watermark(self) -> None:
        dlg = WatermarkDialog(self.pdf.page_count, self)
        if not dlg.exec():
            return
        try:
            pages = self._pages_from(dlg.pages.text())
            wm = dlg.editor.value()
            if not wm.text.strip():
                raise sec.SecurityError("Nhập nội dung dấu bản quyền.")
            self.pdf.checkpoint()
            n = sec.add_watermark(self.pdf.doc, wm, pages)
        except (ValueError, sec.SecurityError) as e:
            self._error(str(e))
            return
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã đóng dấu bản quyền {n} trang (Ctrl+Z để hoàn tác)", 5000)

    def decrypt(self) -> None:
        if not self.pdf.is_open:
            return
        if not self.pdf.encrypted:
            QMessageBox.information(self, "Gỡ bảo mật", "Tài liệu này không được mã hoá.")
            return
        if not self._ask_owner_password():
            return
        out, _ = QFileDialog.getSaveFileName(self, "Lưu bản không mã hoá",
                                             self._suggest("_gobaomat.pdf"), PDF_FILTER)
        if not out:
            return
        try:
            sec.decrypt(self.pdf.doc, out, self.pdf.owner_access)
        except Exception as e:  # noqa: BLE001
            self._error(str(e))
            return
        if QMessageBox.question(self, "Đã gỡ bảo mật",
                                f"Đã lưu bản không mã hoá:\n{out}\n\nMở file này?") == QMessageBox.Yes:
            self.open_file(out)

    def redact_find(self) -> None:
        dlg = RedactSearchDialog(self.pdf.page_count, self)
        if not dlg.exec():
            return
        try:
            pages = self._pages_from(dlg.pages.text())
            hits = sec.find_matches(self.pdf.doc, dlg.text.text(), dlg.patterns,
                                    dlg.regex.text().strip(), pages)
        except (ValueError, sec.SecurityError) as e:
            self._error(str(e))
            return
        if not hits:
            QMessageBox.information(self, "Che thông tin", "Không tìm thấy nội dung phù hợp.")
            return
        sample = ", ".join(sorted({h[2] for h in hits})[:8])
        if QMessageBox.question(
                self, "Che thông tin",
                f"Tìm thấy {len(hits)} vị trí trên {len({h[0] for h in hits})} trang, ví dụ:\n{sample}\n\n"
                "Đánh dấu tất cả để che?") != QMessageBox.Yes:
            return
        self.pdf.checkpoint()
        for pno, rect, _t in hits:
            sec.mark_redaction(self.pdf.page(pno), rect)
        self._after_structure_change()
        self.view.go_to_page(hits[0][0])
        self.statusBar().showMessage(
            f"Đã đánh dấu {len(hits)} vùng. Xem lại rồi chọn Bảo mật ▸ Áp dụng che vĩnh viễn.", 8000)

    def redact_apply(self) -> None:
        n = sec.count_pending_redactions(self.pdf.doc)
        if n == 0:
            QMessageBox.information(self, "Che thông tin",
                                    "Chưa có vùng nào được đánh dấu. Dùng công cụ Đánh dấu vùng cần che "
                                    "hoặc Tìm và đánh dấu thông tin cần che.")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Áp dụng che vĩnh viễn")
        box.setText(f"Xoá vĩnh viễn chữ, hình ảnh và nét vẽ dưới {n} vùng đã đánh dấu, thay bằng ô đen?")
        box.setInformativeText("Sau khi LƯU, nội dung bị che không thể khôi phục từ file. "
                               "Nên dùng Lưu thành… để giữ bản gốc.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.button(QMessageBox.Yes).setText("Che vĩnh viễn")
        box.button(QMessageBox.Cancel).setText("Huỷ")
        if box.exec() != QMessageBox.Yes:
            return
        self.pdf.checkpoint()
        pages = sec.apply_redactions(self.pdf.doc)
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã che {n} vùng trên {pages} trang. Hãy Lưu thành… file mới.", 8000)

    def redact_clear(self) -> None:
        if sec.count_pending_redactions(self.pdf.doc) == 0:
            return
        self.pdf.checkpoint()
        n = sec.clear_redaction_marks(self.pdf.doc)
        self._after_structure_change()
        self.statusBar().showMessage(f"Đã bỏ {n} vùng đánh dấu che", 4000)

    def scrub(self) -> None:
        info = sec.security_info(self.pdf.doc, self.pdf.owner_access)
        dlg = ScrubDialog(info, self)
        if not dlg.exec() or not dlg.options:
            return
        self.pdf.checkpoint()
        try:
            sec.scrub(self.pdf.doc, dlg.options)
        except Exception as e:  # noqa: BLE001
            self.pdf.undo()
            self._error(f"Không xoá được thông tin ẩn: {e}")
            return
        self._after_structure_change()
        self.statusBar().showMessage("Đã xoá thông tin ẩn – lưu file để hoàn tất", 6000)

    def security_info(self) -> None:
        info = sec.security_info(self.pdf.doc, self.pdf.owner_access)
        name = self.pdf.path.name if self.pdf.path else "Chưa đặt tên"
        SecurityInfoDialog(info, name, self).exec()

    # ============================================================ chữ ký số
    def _warn_signed_edit(self) -> None:
        QMessageBox.warning(
            self, "Tài liệu đã ký số",
            "Tài liệu này có chữ ký số. Mọi chỉnh sửa (kể cả chú thích, xoay trang) "
            "sẽ làm các chữ ký số hiện có KHÔNG CÒN HIỆU LỰC sau khi lưu.\n\n"
            "Bấm Hoàn tác (Ctrl+Z) nếu không muốn thay đổi.")

    def digital_sign(self) -> None:
        if not self.pdf.is_open:
            return
        if self.pdf.modified and self.pdf.signed:
            if QMessageBox.question(
                    self, "Ký số",
                    "Tài liệu đã ký số trước đó và vừa bị chỉnh sửa – các chữ ký cũ sẽ mất "
                    "hiệu lực. Vẫn ký trên nội dung hiện tại?") != QMessageBox.Yes:
                return
        dlg = DigitalSignDialog(self.settings, self.sig_store, self)
        if not dlg.exec() or dlg.spec is None:
            return
        self._pending_dsign = (dlg.spec, dlg.opts)
        if dlg.opts.appearance.visible:
            self.view.set_stamp_preview(dlg.preview_pixmap(), ds.DEFAULT_BOX[0])
            self.set_tool(Tool.DIGITAL_SIGN)
            self.view.setFocus()
            self.statusBar().showMessage(
                "Bấm vào trang để đặt chữ ký số, hoặc kéo khung để chọn kích thước. Esc để huỷ.")
        else:
            self._run_digital_sign()

    def _place_digital_signature(self, page_no: int, rect: fitz.Rect) -> None:
        if self._pending_dsign is None:
            self.set_tool(Tool.HAND)
            return
        page = self.pdf.page(page_no)
        if rect.width < 10 or rect.height < 10:
            w, h = ds.DEFAULT_BOX
            rect = sig.default_rect(page, fitz.Point(rect.x0, rect.y0), h / w, width=w)
        _spec, opts = self._pending_dsign
        opts.page, opts.rect = page_no, tuple(rect)
        self._run_digital_sign()

    def _run_digital_sign(self) -> None:
        spec, opts = self._pending_dsign
        # giữ lại cho tới khi ký xong, rồi mới về công cụ cuộn (xoá PIN)
        self._pending_dsign = None
        self.tool_actions[Tool.HAND].setChecked(True)
        self.view.set_tool(Tool.HAND)
        self.view.set_stamp_preview(None)
        out, _ = QFileDialog.getSaveFileName(self, "Lưu tài liệu đã ký số",
                                             self._suggest("_daky.pdf"), PDF_FILTER)
        if not out:
            spec.password = ""
            return
        src, is_tmp = self.pdf.source_path_for_processing()

        def done(path) -> None:
            spec.password = ""
            _cleanup(src, is_tmp)
            self.pdf.modified = False   # nội dung đã nằm trong file đã ký
            self.open_file(path, reload=True)
            QMessageBox.information(
                self, "Đã ký số",
                f"Đã ký số và lưu:\n{path}\n\nLưu ý: sau khi ký, không chỉnh sửa file này nữa "
                "(mọi thay đổi sẽ làm chữ ký mất hiệu lực).")

        def fail(m: str) -> None:
            spec.password = ""
            _cleanup(src, is_tmp)
            self._error(m, "Ký số thất bại")

        run_task(self, "Đang ký số…", ds.sign_pdf, done, fail,
                 src=src, dst=out, spec=spec, opts=opts)

    def verify_signatures(self) -> None:
        if not self.pdf.is_open:
            return
        if self.pdf.path is None or not self.pdf.path.exists():
            self._error("Hãy lưu tài liệu trước khi kiểm tra chữ ký số.")
            return
        if self.pdf.modified:
            QMessageBox.information(self, "Kiểm tra chữ ký số",
                                    "Tài liệu có thay đổi chưa lưu – sẽ kiểm tra bản đã lưu trên đĩa.")
        path = str(self.pdf.path)

        def done(results) -> None:
            dlg = VerifyResultDialog(path, results, self.trust_dir, self)
            dlg.goToSignature.connect(self._go_to_signature)
            dlg.rootsChanged.connect(self.verify_signatures)
            dlg.exec()

        run_task(self, "Đang kiểm tra chữ ký số…", ds.verify_pdf, done,
                 lambda m: self._error(m, "Kiểm tra thất bại"),
                 path=path, trust_roots_dir=self.trust_dir)

    def _go_to_signature(self, page: int, rect) -> None:
        self.view.go_to_page(page)
        if rect:
            self.view.show_marks([(page, fitz.Rect(rect))], QColor(37, 99, 235, 60))

    def _on_ink(self, page_no: int, strokes: list) -> None:
        self.pdf.checkpoint()
        ann.add_ink(self.pdf.page(page_no), strokes)
        self._after_page_change(page_no)

    # ============================================================== tìm kiếm
    def focus_search(self) -> None:
        self.search_box.setFocus()
        self.search_box.selectAll()

    def search_next(self) -> None:
        q = self.search_box.text().strip()
        if not q or not self.pdf.is_open:
            self.view.clear_marks()
            return
        if self.tab.last_query != q:
            self.tab.last_query = q
            self.tab.search_hits = self._search_with_progress(q)
            if self.tab.search_hits is None:          # người dùng huỷ
                self.tab.last_query = None
                self.tab.search_hits = []
                return
            self.tab.search_pos = -1
            self.view.show_marks(self.tab.search_hits)
        if not self.tab.search_hits:
            self.statusBar().showMessage("Không tìm thấy", 3000)
            return
        self.tab.search_pos = (self.tab.search_pos + 1) % len(self.tab.search_hits)
        page, _r = self.tab.search_hits[self.tab.search_pos]
        self.view.go_to_page(page)
        self.statusBar().showMessage(
            f"Kết quả {self.tab.search_pos + 1}/{len(self.tab.search_hits)} – trang {page + 1}", 4000)

    def _search_with_progress(self, q: str):
        """Tìm trên toàn tài liệu; tài liệu dài có thanh tiến độ và nút Huỷ (không treo)."""
        n = self.pdf.page_count
        if n <= 30:
            return text_edit.search(self.pdf.doc, q)
        prog = QProgressDialog("Đang tìm…", "Huỷ", 0, n, self)
        prog.setWindowTitle("Tìm kiếm")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(500)

        def step(i: int, total: int) -> bool:
            prog.setValue(i)
            prog.setLabelText(f"Đang tìm \"{q}\" – trang {i + 1}/{total}")
            QApplication.processEvents()
            return not prog.wasCanceled()

        try:
            return text_edit.search(self.pdf.doc, q, progress=step)
        finally:
            prog.close()

    def find_replace(self) -> None:
        dlg = FindReplaceDialog(self)
        dlg.find.setText(self.search_box.text())
        if not dlg.exec() or not dlg.find.text():
            return
        try:
            pages = (parse_page_ranges(dlg.pages.text(), self.pdf.page_count)
                     if dlg.pages.text().strip() else None)
        except ValueError as e:
            self._error(str(e))
            return
        self.pdf.checkpoint()
        n = text_edit.find_and_replace(self.pdf.doc, dlg.find.text(), dlg.replace.text(),
                                       pages=pages, match_case=dlg.case.isChecked())
        if n == 0:
            self.pdf.discard_checkpoint()
        else:
            self.tab.last_query = None
            self._after_structure_change()
        QMessageBox.information(self, "Tìm và thay thế", f"Đã thay {n} chỗ.")

    # ============================================================ chuyển đổi
    def _pages_from(self, text: str) -> list[int] | None:
        return parse_page_ranges(text, self.pdf.page_count) if text.strip() else None

    def export(self, kind: str) -> None:
        src, is_tmp = self.pdf.source_path_for_processing()
        try:
            dlg = ExportDialog(kind, self.pdf.page_count, convert.scanned_ratio(src), self)
            if not dlg.exec():
                raise _Abort
            pages = self._pages_from(dlg.pages.text())
            if kind == "images":
                out = QFileDialog.getExistingDirectory(self, "Thư mục lưu ảnh")
                if not out:
                    raise _Abort
                fn, kw = convert.to_images, dict(src=src, out_dir=out, dpi=dlg.dpi.value(),
                                                 fmt=dlg.fmt.currentText(), pages=pages)
            else:
                ext = {"word": ".docx", "excel": ".xlsx", "text": ".txt", "pptx": ".pptx"}[kind]
                filt = {"word": "Word (*.docx)", "excel": "Excel (*.xlsx)", "text": "Text (*.txt)",
                        "pptx": "PowerPoint (*.pptx)"}[kind]
                out, _ = QFileDialog.getSaveFileName(self, "Lưu", self._suggest(ext), filt)
                if not out:
                    raise _Abort
                if kind == "word":
                    fn, kw = convert.to_word, dict(src=src, dst=out, pages=pages)
                elif kind == "pptx":
                    from ..core import to_pptx
                    fn, kw = to_pptx.to_pptx, dict(
                        src=src, dst=out, pages=pages, mode=dlg.mode.currentData(),
                        dpi=dlg.dpi.value(), slide=dlg.slide.currentData(),
                        notes=dlg.notes.isChecked())
                elif kind == "excel":
                    fn, kw = convert.to_excel, dict(
                        src=src, dst=out, pages=pages, mode=dlg.mode.currentData(),
                        one_sheet=dlg.one_sheet.isChecked(),
                        convert_numbers=dlg.numbers.isChecked())
                else:
                    fn, kw = convert.to_text, dict(src=src, dst=out, pages=pages)
        except _Abort:
            _cleanup(src, is_tmp)
            return
        except ValueError as e:
            _cleanup(src, is_tmp)
            self._error(str(e))
            return

        def done(result) -> None:
            _cleanup(src, is_tmp)
            msg = f"Đã xuất xong:\n{out}"
            if kind == "pptx" and isinstance(result, dict):
                msg += f"\n\n{result['slides']} trang chiếu · {result['text_boxes']} hộp chữ sửa được"
            if kind == "excel" and isinstance(result, dict):
                msg += f"\n\nBảng: {result['tables']} · Trang lấy theo chữ: {result['text_pages']}"
            if QMessageBox.question(self, "Hoàn tất", msg + "\n\nMở kết quả?") == QMessageBox.Yes:
                _open_external(out)

        def fail(m: str) -> None:
            _cleanup(src, is_tmp)
            self._error(m, "Chuyển đổi thất bại")

        run_task(self, "Đang chuyển đổi…", fn, done, fail, **kw)

    # ================================================================== OCR
    def run_ocr(self) -> None:
        from ..core import ai_pack
        from .ai_pack_dialog import AiPackDialog, device_setting
        engine = str(self.settings.value("ocr/engine", "tesseract"))
        dlg = OcrDialog(ocr.available_languages(), self.pdf.page_count, self,
                        engine=engine, ai_installed=ai_pack.installed() is not None,
                        ocr_font=str(self.settings.value("ocr/font", "Times New Roman")))
        if not dlg.exec():
            return
        engine = dlg.engine.currentData()
        self.settings.setValue("ocr/engine", engine)
        if dlg.ocr_font.family():
            self.settings.setValue("ocr/font", dlg.ocr_font.family())
        if engine == "ai" and ai_pack.installed() is None:
            AiPackDialog(self.settings, self,
                         intro="Bộ máy OCR-AI chưa được cài. Hãy tải gói OCR-AI rồi chạy OCR lại."
                         ).exec()
            if ai_pack.installed() is None:
                return
        try:
            pages = self._pages_from(dlg.pages.text())
        except ValueError as e:
            self._error(str(e))
            return
        fmt = dlg.fmt.currentData()
        _label, ext, filt = ocr_export.FORMATS[fmt]
        out, _ = QFileDialog.getSaveFileName(self, "Lưu kết quả OCR", self._suggest("_ocr" + ext), filt)
        if not out:
            return
        src, is_tmp = self.pdf.source_path_for_processing()

        def done(stats) -> None:
            _cleanup(src, is_tmp)
            info = f"Đã nhận dạng {stats['ocr']} trang"
            if stats.get("engine") == "ai":
                info += f" bằng OCR-AI ({str(stats.get('device', 'cpu')).upper()})"
            if stats.get("skipped"):
                info += f", giữ nguyên {stats['skipped']} trang đã có chữ"
            extra = [f"{stats[k]} {name}" for k, name in
                     (("tables", "bảng"), ("figures", "hình/dấu/chữ ký"),
                      ("rotated", "trang được tự xoay"), ("blank", "trang trắng bỏ qua"))
                     if stats.get(k)]
            if extra:
                info += " · " + ", ".join(extra)
            if QMessageBox.question(
                    self, "OCR xong",
                    f"{info}.\nKết quả: {out}\n\nMở file kết quả?") == QMessageBox.Yes:
                if fmt == "pdf":
                    self.open_file(out)
                else:
                    _open_external(out)

        def fail(m: str) -> None:
            _cleanup(src, is_tmp)
            self._error(m, "OCR thất bại")

        run_task(self, "Đang nhận dạng chữ…", ocr_export.ocr_export, done, fail,
                 src_path=src, dst_path=out, fmt=fmt, lang=dlg.lang.currentText().strip(),
                 dpi=dlg.dpi.value(), skip_text_pages=dlg.skip.isChecked(), pages=pages,
                 engine=engine, device=device_setting(self.settings),
                 font=str(self.settings.value("ocr/font", "") or "") or None)

    def ai_pack_manager(self) -> None:
        from .ai_pack_dialog import AiPackDialog
        AiPackDialog(self.settings, self).exec()

    # ============================================================= so sánh
    def compare(self) -> None:
        dlg = CompareSetupDialog(str(self.pdf.path) if self.pdf.path else "", self)
        if not dlg.exec():
            return

        def done(res) -> None:
            w = CompareWindow(res)
            self._children = [c for c in self._children if c.isVisible()] + [w]
            w.show()

        run_task(self, "Đang so sánh…", compare_pdfs, done,
                 lambda m: self._error(m, "So sánh thất bại"),
                 path_a=dlg.a.path, path_b=dlg.b.path,
                 ignore_case=dlg.ignore_case.isChecked(),
                 ignore_headers=dlg.ignore_hf.isChecked())

    # ========================================================== gộp / tách
    def merge(self, initial: list[str] | None = None) -> None:
        dlg = MergeDialog(initial if isinstance(initial, list) else None, self)
        if not dlg.exec():
            return
        files = dlg.files()
        if len(files) < 2:
            self._error("Cần ít nhất 2 file để gộp.")
            return
        out, _ = QFileDialog.getSaveFileName(self, "Lưu file gộp", "gop.pdf", PDF_FILTER)
        if not out:
            return

        def job(progress, cancelled, **kw):
            merge_pdfs(files, out, progress)
            return out

        def done(path) -> None:
            if QMessageBox.question(self, "Đã gộp", f"Đã gộp {len(files)} file.\nMở file kết quả?"
                                    ) == QMessageBox.Yes:
                self.open_file(path)

        run_task(self, "Đang gộp…", job, done, lambda m: self._error(m))

    def split(self) -> None:
        dlg = SplitDialog(self.pdf.page_count, self)
        if not dlg.exec():
            return
        try:
            groups = (chunk_pages(self.pdf.page_count, dlg.every.value())
                      if dlg.by_every.isChecked()
                      else parse_split_groups(dlg.groups.text(), self.pdf.page_count))
        except ValueError as e:
            self._error(str(e))
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Thư mục lưu các phần")
        if not out_dir:
            return
        stem = self.pdf.path.stem if self.pdf.path else "tai_lieu"
        files = self.pdf.split(groups, out_dir, stem)
        QMessageBox.information(self, "Đã tách", f"Đã tạo {len(files)} file trong:\n{out_dir}")

    def show_help(self) -> None:
        from .help_window import HelpWindow
        HelpWindow.show_manual(self)

    # ============================================================ cập nhật
    def _auto_update_enabled(self) -> bool:
        return str(self.settings.value("update/auto", True)).lower() not in ("false", "0")

    def check_updates(self, manual: bool = True) -> None:
        """manual=False: kiểm tra nền lúc khởi động (không quá 1 lần/giờ), im lặng khi không có gì mới."""
        import time
        if self._checker is not None and self._checker.isRunning():
            return
        if not manual:
            last = float(self.settings.value("update/last_check", 0) or 0)
            if time.time() - last < updater.CHECK_INTERVAL_H * 3600:
                return
        checker = UpdateChecker(self)
        self._checker = checker
        if manual:
            self.statusBar().showMessage("Đang kiểm tra cập nhật…")
            QApplication.setOverrideCursor(Qt.WaitCursor)

        def finish() -> None:
            if manual:
                QApplication.restoreOverrideCursor()
                self.statusBar().clearMessage()
            self.settings.setValue("update/last_check", time.time())

        def found(rel) -> None:
            finish()
            if not manual and str(self.settings.value("update/skip", "")) == rel.version:
                return
            self._offer_update(rel)

        def latest() -> None:
            finish()
            if manual:
                QMessageBox.information(self, "Kiểm tra cập nhật",
                                        f"Bạn đang dùng phiên bản mới nhất ({__version__}).")

        def failed(msg: str) -> None:
            if manual:
                QApplication.restoreOverrideCursor()
                self.statusBar().clearMessage()
                QMessageBox.warning(self, "Kiểm tra cập nhật", msg)

        checker.found.connect(found)
        checker.latest.connect(latest)
        checker.failed.connect(failed)
        checker.start()

    def _offer_update(self, rel) -> None:
        dlg = UpdateDialog(rel, updater.can_self_install(), self)
        dlg.exec()
        if dlg.choice == "skip":
            self.settings.setValue("update/skip", rel.version)
        elif dlg.choice == "open_page":
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(rel.page_url))
        elif dlg.choice == "install":
            self._install_update(rel)

    def _install_update(self, rel) -> None:
        """Đóng toàn bộ PDF Studio (hỏi lưu tài liệu), rồi tiến trình cập nhật riêng tải và cài."""
        if QMessageBox.question(
                self, "Cập nhật PDF Studio",
                f"Để cập nhật lên {rel.version}, PDF Studio sẽ đóng toàn bộ cửa sổ và tài liệu "
                "(hỏi lưu những tài liệu chưa lưu), sau đó tải và cài bản mới, xong tự mở lại.\n\n"
                "Tiếp tục?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        self._pending_update = rel
        if not self.close():                # người dùng huỷ ở bước hỏi lưu
            self._pending_update = None

    def about(self) -> None:
        from PySide6 import __version__ as qt_version
        AboutDialog(self, extra=f"PyMuPDF {fitz.VersionBind} · PySide6 {qt_version}").exec()


class _OutlineJob(QThread):
    """Lấy mục lục cho tài liệu chưa có dấu trang ở một TIẾN TRÌNH riêng (PyMuPDF không an toàn
    khi nhiều luồng cùng dùng; trang bản đồ nặng cũng không làm chậm cửa sổ). Không hiện hộp
    tiến trình; huỷ được khi đóng thẻ/cửa sổ."""

    finishedWith = Signal(object, str)
    TIMEOUT_S = 180

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self._stop = False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        import multiprocessing as mp
        import time
        flat, source = [], "headings"
        try:
            with mp.get_context("spawn").Pool(1) as pool:
                res = pool.apply_async(outline_ops.auto_outline_file, (self.path,))
                t0 = time.monotonic()
                while not self._stop and time.monotonic() - t0 < self.TIMEOUT_S:
                    try:
                        flat, source = res.get(timeout=0.25)
                        break
                    except mp.TimeoutError:
                        continue
                # thoát khối with → pool.terminate(): dừng tiến trình con nếu còn chạy
        except Exception:  # noqa: BLE001
            flat, source = [], "headings"
        self.finishedWith.emit(flat, source)


class _Abort(Exception):
    pass


def _cleanup(path: str, is_tmp: bool) -> None:
    if is_tmp:
        try:
            os.remove(path)
        except OSError:
            pass


def _open_external(path: str) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))
