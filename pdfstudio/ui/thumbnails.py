"""Bảng hình thu nhỏ: chọn nhiều trang, kéo thả để sắp xếp lại.

Chỉ vẽ hình của các trang đang thấy trong bảng (và vài trang kế tiếp); việc vẽ chạy ở tiến
trình vẽ riêng nên tài liệu hàng nghìn trang hay bản đồ rất nặng cũng không làm treo cửa sổ."""

from __future__ import annotations

from typing import Callable

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QItemSelectionModel, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from .pdf_view import pixmap_to_qpixmap

THUMB_W = 130


class ThumbnailPanel(QListWidget):
    pageActivated = Signal(int)
    pageMoved = Signal(int, int)        # từ, tới (chỉ số sau khi di chuyển)
    pagesMoved = Signal(list, int)      # nhiều trang liền nhau, chỗ chèn (theo thứ tự cũ)
    filesDropped = Signal(list)         # tệp kéo từ ngoài vào khung Trang → mở ở thẻ mới

    def __init__(self, doc_provider: Callable[[], fitz.Document | None], parent=None,
                 client_provider: Callable[[], object] | None = None) -> None:
        super().__init__(parent)
        self._doc = doc_provider
        self._client_provider = client_provider or (lambda: None)
        self._client = None
        self._done: set[int] = set()
        self._inflight: set[int] = set()
        self.setViewMode(QListWidget.ListMode)
        self.setFlow(QListWidget.TopToBottom)
        self.setIconSize(QSize(THUMB_W, int(THUMB_W * 1.42)))
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setSpacing(6)
        self.setMinimumWidth(THUMB_W + 40)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.itemClicked.connect(lambda it: self.pageActivated.emit(self.row(it)))
        self.model().rowsMoved.connect(self._on_rows_moved)
        self._timer = QTimer(self, singleShot=True, interval=60)
        self._timer.timeout.connect(self._request_visible)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._timer.start())
        self._suppress = False

    def sizeHint(self) -> QSize:
        """Độ rộng mặc định của khung Trang: vừa hình thu nhỏ + thanh cuộn."""
        return QSize(THUMB_W + 56, 400)

    def _bind_client(self) -> None:
        client = self._client_provider()
        if client is self._client:
            return
        if self._client is not None:
            for sig, slot in ((self._client.imageReady, self._on_image),
                              (self._client.jobsDropped, self._on_dropped),
                              (self._client.synced, self._on_synced),
                              (self._client.reset, self._on_synced)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._client = client
        if client is not None:
            client.imageReady.connect(self._on_image)
            client.jobsDropped.connect(self._on_dropped)
            client.synced.connect(self._on_synced)
            client.reset.connect(self._on_synced)

    def rebuild(self) -> None:
        self._bind_client()
        self._suppress = True
        self.clear()
        self._done.clear()
        self._inflight.clear()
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
        self._suppress = False
        self._timer.start()

    def refresh_page(self, index: int) -> None:
        """Trang vừa sửa: vẽ lại hình thu nhỏ sau khi nội dung đã đồng bộ sang tiến trình vẽ."""
        self._done.discard(index)
        self._inflight.discard(index)
        self._timer.start(900)

    def invalidate_all(self) -> None:
        self._done.clear()
        self._inflight.clear()
        self._timer.start()

    def _visible_rows(self) -> list[int]:
        n = self.count()
        if n == 0:
            return []
        vr = self.viewport().rect()
        top = self.indexAt(QPoint(vr.left() + 10, vr.top() + 5))
        first = top.row() if top.isValid() else 0
        bottom = self.indexAt(QPoint(vr.left() + 10, vr.bottom() - 5))
        last = bottom.row() if bottom.isValid() else min(n - 1, first + 8)
        return list(range(max(0, first - 2), min(n, last + 6)))

    def _request_visible(self) -> None:
        doc = self._doc()
        if doc is None:
            return
        rows = [i for i in self._visible_rows()
                if i not in self._done and i not in self._inflight and i < doc.page_count]
        if not rows:
            return
        client = self._client
        if client is not None and client.usable():
            dpr = self.devicePixelRatioF()
            jobs = []
            for i in rows:
                if i in client.dirty_pages:
                    continue             # chờ đồng bộ xong (tín hiệu synced) rồi mới vẽ
                w = max(doc[i].rect.width, 1)
                jobs.append((("thumb", i), i, THUMB_W * dpr / w, None, 5))
                self._inflight.add(i)
            if jobs:
                client.request("thumb", jobs)
            return
        # Không có tiến trình vẽ: vẽ tại chỗ từng ít một để giao diện vẫn phản hồi
        for i in rows[:3]:
            page = doc[i]
            zoom = THUMB_W / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            self.item(i).setIcon(QIcon(pixmap_to_qpixmap(pix)))
            self._done.add(i)
        if len(rows) > 3:
            self._timer.start(0)

    def _on_image(self, chan: str, tag, img, _x: int, _y: int) -> None:
        if chan != "thumb":
            return
        i = tag[1]
        self._inflight.discard(i)
        if 0 <= i < self.count():
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            self.item(i).setIcon(QIcon(pm))
            self._done.add(i)

    def _on_dropped(self, chan: str, tags) -> None:
        if chan == "thumb":
            for t in tags:
                self._inflight.discard(t[1])
            self._timer.start()

    def _on_synced(self) -> None:
        self._inflight.clear()
        self._timer.start()

    def set_current(self, index: int) -> None:
        if 0 <= index < self.count() and self.currentRow() != index:
            self.blockSignals(True)
            self.setCurrentRow(index)
            self.blockSignals(False)
            self.scrollToItem(self.item(index))

    # ---------------------------------------------- kéo tệp từ ngoài vào: mở ở thẻ mới
    @staticmethod
    def _external_files(e) -> list[str]:
        md = e.mimeData()
        if e.source() is not None or not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]

    def dragEnterEvent(self, e) -> None:
        if self._external_files(e):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e) -> None:
        if self._external_files(e):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e) -> None:
        files = self._external_files(e)
        if files:
            e.acceptProposedAction()
            QTimer.singleShot(0, lambda: self.filesDropped.emit(files))
        else:
            super().dropEvent(e)

    def select_pages(self, pages: list[int]) -> None:
        """Chọn các trang (đồng bộ với công cụ Chọn trang ở khung xem), không phát tín hiệu."""
        self.blockSignals(True)
        try:
            self.clearSelection()
            for p in pages:
                if 0 <= p < self.count():
                    self.item(p).setSelected(True)
            if pages and 0 <= pages[0] < self.count():
                self.setCurrentRow(pages[0], QItemSelectionModel.NoUpdate)
                self.scrollToItem(self.item(pages[0]))
        finally:
            self.blockSignals(False)

    def selected_pages(self) -> list[int]:
        rows = sorted(self.row(it) for it in self.selectedItems())
        return rows or ([self.currentRow()] if self.currentRow() >= 0 else [])

    def _on_rows_moved(self, _parent, start, end, _dest, dest_row) -> None:
        if self._suppress:
            return
        if end != start:
            # kéo nhiều trang liền nhau → cửa sổ chính chuyển cả nhóm
            pages = list(range(start, end + 1))
            QTimer.singleShot(0, lambda: self.pagesMoved.emit(pages, dest_row))
            return
        final = dest_row if dest_row < start else dest_row - 1
        if final != start:
            # Báo cho cửa sổ chính sau khi Qt xong thao tác kéo thả
            QTimer.singleShot(0, lambda: self.pageMoved.emit(start, final))
