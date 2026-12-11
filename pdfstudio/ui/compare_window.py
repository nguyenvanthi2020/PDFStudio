"""Cửa sổ so sánh: hai bản đặt cạnh nhau, cuộn đồng bộ, danh sách khác biệt."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPushButton, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from ..core.compare import CompareResult, html_report
from .pdf_view import PdfView

_KIND_VI = {"insert": "Thêm", "delete": "Xoá", "replace": "Sửa"}


class CompareWindow(QMainWindow):
    def __init__(self, result: CompareResult, parent=None) -> None:
        super().__init__(parent)
        self.res = result
        self.setWindowTitle(f"So sánh: {Path(result.path_a).name} ↔ {Path(result.path_b).name}")
        self.resize(1400, 900)
        self.setAttribute(Qt.WA_DeleteOnClose)

        self.view_a = PdfView(lambda: self.res.doc_a)
        self.view_b = PdfView(lambda: self.res.doc_b)
        for v in (self.view_a, self.view_b):
            v.zoom = 1.0

        def pane(title: str, view: PdfView) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(title)
            lab.setStyleSheet("font-weight:bold;padding:4px")
            lay.addWidget(lab)
            lay.addWidget(view)
            return w

        top = QSplitter(Qt.Horizontal)
        top.addWidget(pane(f"A (đỏ = bị xoá/sửa): {Path(result.path_a).name}", self.view_a))
        top.addWidget(pane(f"B (xanh = thêm/sửa): {Path(result.path_b).name}", self.view_b))

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["#", "Loại", "Trang A", "Nội dung A", "Trang B", "Nội dung B"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        for n, ch in enumerate(result.changes, 1):
            it = QTreeWidgetItem([
                str(n), _KIND_VI[ch.kind],
                "" if ch.a_page is None else str(ch.a_page + 1), ch.a_text[:200],
                "" if ch.b_page is None else str(ch.b_page + 1), ch.b_text[:200],
            ])
            it.setData(0, Qt.UserRole, n - 1)
            self.tree.addTopLevelItem(it)
        for col, w in enumerate((40, 50, 60, 420, 60, 420)):
            self.tree.setColumnWidth(col, w)
        self.tree.currentItemChanged.connect(self._jump)

        bar = QHBoxLayout()
        c = result.counts
        bar.addWidget(QLabel(
            f"Độ giống: <b>{result.similarity:.1%}</b> &nbsp; Sửa: <b>{c.get('replace', 0)}</b>"
            f" &nbsp; Thêm: <b>{c.get('insert', 0)}</b> &nbsp; Xoá: <b>{c.get('delete', 0)}</b>"))
        bar.addStretch()
        self.sync = QCheckBox("Cuộn đồng bộ")
        self.sync.setChecked(True)
        bar.addWidget(self.sync)
        for text, slot in (("Xuất báo cáo HTML…", self._export_html),
                           ("Lưu PDF đã tô màu…", self._export_pdfs)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            bar.addWidget(b)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(4, 4, 4, 4)
        bl.addLayout(bar)
        bl.addWidget(self.tree)

        split = QSplitter(Qt.Vertical)
        split.addWidget(top)
        split.addWidget(bottom)
        split.setSizes([620, 260])
        self.setCentralWidget(split)

        self._syncing = False
        self.view_a.verticalScrollBar().valueChanged.connect(
            lambda _v: self._sync_scroll(self.view_a, self.view_b))
        self.view_b.verticalScrollBar().valueChanged.connect(
            lambda _v: self._sync_scroll(self.view_b, self.view_a))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if not getattr(self, "_loaded", False):
            self._loaded = True
            self.view_a.reload(keep_position=False)
            self.view_b.reload(keep_position=False)

    def _sync_scroll(self, src: PdfView, dst: PdfView) -> None:
        if self._syncing or not self.sync.isChecked():
            return
        self._syncing = True
        s, d = src.verticalScrollBar(), dst.verticalScrollBar()
        if s.maximum() > 0:
            d.setValue(int(s.value() / s.maximum() * d.maximum()))
        self._syncing = False

    def _jump(self, item: QTreeWidgetItem | None, _prev=None) -> None:
        if item is None:
            return
        ch = self.res.changes[item.data(0, Qt.UserRole)]
        self._syncing = True
        if ch.a_page is not None:
            self.view_a.go_to_page(ch.a_page)
            self.view_a.show_marks([(w.page, w.rect) for w in ch.a_words if w.rect is not None])
        if ch.b_page is not None:
            self.view_b.go_to_page(ch.b_page)
            self.view_b.show_marks([(w.page, w.rect) for w in ch.b_words if w.rect is not None])
        self._syncing = False

    def _export_html(self) -> None:
        f, _ = QFileDialog.getSaveFileName(self, "Lưu báo cáo", "bao_cao_so_sanh.html", "HTML (*.html)")
        if f:
            Path(f).write_text(html_report(self.res), encoding="utf-8")
            QMessageBox.information(self, "Đã lưu", f"Đã lưu báo cáo:\n{f}")

    def _export_pdfs(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu")
        if not d:
            return
        fa = Path(d) / f"{Path(self.res.path_a).stem}_A_sosanh.pdf"
        fb = Path(d) / f"{Path(self.res.path_b).stem}_B_sosanh.pdf"
        self.res.doc_a.save(str(fa), garbage=3, deflate=True)
        self.res.doc_b.save(str(fb), garbage=3, deflate=True)
        QMessageBox.information(self, "Đã lưu", f"Đã lưu:\n{fa}\n{fb}")

    def closeEvent(self, e) -> None:
        self.res.doc_a.close()
        self.res.doc_b.close()
        super().closeEvent(e)
