"""Bảng hình thu nhỏ: chọn nhiều trang, kéo thả để sắp xếp lại."""

from __future__ import annotations

from typing import Callable

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from .pdf_view import pixmap_to_qpixmap

THUMB_W = 130


class ThumbnailPanel(QListWidget):
    pageActivated = Signal(int)
    pageMoved = Signal(int, int)        # từ, tới (chỉ số sau khi di chuyển)

    def __init__(self, doc_provider: Callable[[], fitz.Document | None], parent=None) -> None:
        super().__init__(parent)
        self._doc = doc_provider
        self.setViewMode(QListWidget.ListMode)
        self.setFlow(QListWidget.TopToBottom)
        self.setIconSize(QSize(THUMB_W, int(THUMB_W * 1.42)))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSpacing(6)
        self.setMinimumWidth(THUMB_W + 40)
        self.itemClicked.connect(lambda it: self.pageActivated.emit(self.row(it)))
        self.model().rowsMoved.connect(self._on_rows_moved)
        self._pending: list[int] = []
        self._timer = QTimer(self, interval=0)
        self._timer.timeout.connect(self._render_batch)
        self._suppress = False

    def rebuild(self) -> None:
        self._suppress = True
        self.clear()
        doc = self._doc()
        if doc is None:
            self._suppress = False
            return
        blank = QPixmap(THUMB_W, int(THUMB_W * 1.42))
        blank.fill(Qt.white)
        for i in range(doc.page_count):
            it = QListWidgetItem(QIcon(blank), str(i + 1))
            it.setTextAlignment(Qt.AlignHCenter)
            self.addItem(it)
        self._pending = list(range(doc.page_count))
        self._timer.start()
        self._suppress = False

    def refresh_page(self, index: int) -> None:
        if 0 <= index < self.count():
            self._pending.insert(0, index)
            self._timer.start()

    def _render_batch(self) -> None:
        doc = self._doc()
        if doc is None or not self._pending:
            self._timer.stop()
            return
        for _ in range(4):   # vài trang mỗi lượt để giao diện vẫn mượt
            if not self._pending:
                break
            i = self._pending.pop(0)
            if i >= doc.page_count or i >= self.count():
                continue
            page = doc[i]
            zoom = THUMB_W / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            self.item(i).setIcon(QIcon(pixmap_to_qpixmap(pix)))

    def set_current(self, index: int) -> None:
        if 0 <= index < self.count() and self.currentRow() != index:
            self.blockSignals(True)
            self.setCurrentRow(index)
            self.blockSignals(False)
            self.scrollToItem(self.item(index))

    def selected_pages(self) -> list[int]:
        rows = sorted(self.row(it) for it in self.selectedItems())
        return rows or ([self.currentRow()] if self.currentRow() >= 0 else [])

    def _on_rows_moved(self, _parent, start, end, _dest, dest_row) -> None:
        if self._suppress:
            return
        if end != start:
            # Chỉ hỗ trợ kéo từng trang; kéo nhiều trang → khôi phục danh sách
            QTimer.singleShot(0, self.rebuild)
            return
        final = dest_row if dest_row < start else dest_row - 1
        if final != start:
            # Báo cho cửa sổ chính sau khi Qt xong thao tác kéo thả
            QTimer.singleShot(0, lambda: self.pageMoved.emit(start, final))
