"""Cửa sổ Hướng dẫn sử dụng: đọc file hướng dẫn đóng gói sẵn trong ứng dụng.

Mở trong cửa sổ riêng nên không ảnh hưởng tài liệu đang làm việc.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QFileDialog, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QSplitter, QToolBar, QTreeWidget,
                               QTreeWidgetItem)

from .. import APP_NAME, __version__
from ..resources import MANUAL_NAME, manual_path
from .icons import app_icon, icon
from .pdf_view import PdfView

class HelpWindow(QMainWindow):
    _instance: HelpWindow | None = None

    @classmethod
    def show_manual(cls, parent=None) -> None:
        """Mở (hoặc đưa lên trên) cửa sổ hướng dẫn – chỉ một cửa sổ tại một thời điểm."""
        path = manual_path()
        if path is None:
            QMessageBox.warning(parent, "Hướng dẫn sử dụng",
                                "Không tìm thấy file hướng dẫn trong thư mục cài đặt "
                                f"(pdfstudio/assets/{MANUAL_NAME}). Hãy cài lại ứng dụng.")
            return
        if cls._instance is None:
            cls._instance = HelpWindow(path, parent)
        w = cls._instance
        w.show()
        w.raise_()
        w.activateWindow()

    def __init__(self, path: Path, parent=None) -> None:
        super().__init__(parent)
        self.path = path
        self.doc = fitz.open(str(path))
        self.setWindowTitle(f"Hướng dẫn sử dụng – {APP_NAME} {__version__}")
        self.setWindowIcon(app_icon())
        self.resize(1100, 820)
        self.setAttribute(Qt.WA_DeleteOnClose)

        self.view = PdfView(lambda: self.doc)
        self.view.zoom = 1.1
        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.setMinimumWidth(240)
        self._fill_toc()
        self.toc.itemClicked.connect(lambda it, _c: self.view.go_to_page(it.data(0, Qt.UserRole)))

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.toc)
        split.addWidget(self.view)
        split.setSizes([280, 820])
        self.setCentralWidget(split)

        tb = QToolBar("Hướng dẫn", self)
        self.addToolBar(tb)
        for ico, tip, slot in (("zoom_out", "Thu nhỏ", lambda: self.view.set_zoom(self.view.zoom / 1.2)),
                               ("zoom_in", "Phóng to", lambda: self.view.set_zoom(self.view.zoom * 1.2)),
                               ("fit_width", "Vừa chiều rộng", self.view.fit_width)):
            a = tb.addAction(icon(ico), tip, slot)
            a.setToolTip(tip)
        tb.addSeparator()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm trong hướng dẫn… (Enter: kết quả tiếp)")
        self.search.addAction(icon("search"), QLineEdit.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(320)
        self.search.returnPressed.connect(self._search_next)
        tb.addWidget(self.search)
        tb.addSeparator()
        a = tb.addAction(icon("save_as"), "Lưu bản sao…", self._save_copy)
        a.setToolTip("Lưu bản sao file hướng dẫn (để in hoặc gửi người khác)")
        self.status = QLabel()
        self.statusBar().addPermanentWidget(self.status)
        self.view.currentPageChanged.connect(
            lambda p: self.status.setText(f" Trang {p + 1}/{self.doc.page_count} "))
        QShortcut(QKeySequence.Find, self, activated=self.search.setFocus)
        QShortcut(QKeySequence("Esc"), self, activated=self.close)

        self._hits: list[tuple[int, fitz.Rect]] = []
        self._pos = -1
        self._query = ""

    def _fill_toc(self) -> None:
        parents: dict[int, QTreeWidgetItem] = {}
        toc = self.doc.get_toc(simple=True)
        for lvl, title, page in toc:
            it = QTreeWidgetItem([title])
            it.setData(0, Qt.UserRole, max(0, page - 1))
            if lvl == 1 or (lvl - 1) not in parents:
                self.toc.addTopLevelItem(it)
            else:
                parents[lvl - 1].addChild(it)
            parents[lvl] = it
        if not toc:
            self.toc.addTopLevelItem(QTreeWidgetItem(["(Tài liệu không có mục lục)"]))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not getattr(self, "_loaded", False):
            self._loaded = True
            self.view.reload(keep_position=False)

    def _search_next(self) -> None:
        q = self.search.text().strip()
        if not q:
            self.view.clear_marks()
            return
        if q != self._query:
            self._query = q
            self._hits = [(p.number, r) for p in self.doc for r in p.search_for(q)]
            self._pos = -1
            self.view.show_marks(self._hits)
        if not self._hits:
            self.statusBar().showMessage("Không tìm thấy", 3000)
            return
        self._pos = (self._pos + 1) % len(self._hits)
        page, _r = self._hits[self._pos]
        self.view.go_to_page(page)
        self.statusBar().showMessage(f"Kết quả {self._pos + 1}/{len(self._hits)} – trang {page + 1}", 4000)

    def _save_copy(self) -> None:
        f, _ = QFileDialog.getSaveFileName(self, "Lưu bản sao hướng dẫn",
                                           f"Huong dan su dung PDF Studio {__version__}.pdf",
                                           "PDF (*.pdf)")
        if f:
            shutil.copyfile(self.path, f)
            self.statusBar().showMessage(f"Đã lưu: {f}", 5000)

    def closeEvent(self, e) -> None:
        HelpWindow._instance = None
        self.doc.close()
        super().closeEvent(e)
