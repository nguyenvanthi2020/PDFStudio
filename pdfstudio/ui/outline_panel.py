"""Bảng Mục lục: khung điều hướng theo dấu trang (bookmark) của PDF, giống Navigation của Word.

- Bấm một mục để nhảy tới trang/vị trí của mục đó; mục đang đọc được tô sáng khi cuộn.
- Ô tìm lọc các mục theo tên (không phân biệt dấu).
- Tài liệu chưa có mục lục: nút "Dò tiêu đề" đoán mục lục từ các dòng tiêu đề; kết quả có thể
  "Lưu thành dấu trang" vào PDF.
"""

from __future__ import annotations

import unicodedata

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator, QVBoxLayout,
                               QWidget)

from ..core.outline import Entry, build_tree, current_index
from .icons import icon

ROLE = Qt.UserRole


def fold(s: str) -> str:
    """Bỏ dấu, chữ thường: 'Mục Tiêu' → 'muc tieu' (để tìm không phân biệt dấu)."""
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


class OutlinePanel(QWidget):
    entryActivated = Signal(int, float)      # trang (từ 0), y (pt)
    detectRequested = Signal()
    saveRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._flat: list[Entry] = []
        self._items: list[QTreeWidgetItem] = []
        self._current = -1
        self._pin = -1
        self.detected = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm trong mục lục…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        top.addWidget(self.search, 1)
        self.btn_expand = QToolButton()
        self.btn_expand.setText("+")
        self.btn_expand.setToolTip("Mở rộng tất cả")
        self.btn_expand.clicked.connect(lambda: self.tree.expandAll())
        self.btn_collapse = QToolButton()
        self.btn_collapse.setText("−")
        self.btn_collapse.setToolTip("Thu gọn về cấp 1")
        self.btn_collapse.clicked.connect(self._collapse)
        top.addWidget(self.btn_expand)
        top.addWidget(self.btn_collapse)
        lay.addLayout(top)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#b45309; padding:2px 4px")
        self.note.hide()
        lay.addWidget(self.note)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setIndentation(14)
        self.tree.itemClicked.connect(self._on_click)
        self.tree.itemActivated.connect(self._on_click)
        lay.addWidget(self.tree, 1)

        self._empty_text = ("Tài liệu này chưa có mục lục (dấu trang) và không tìm thấy dòng tiêu "
                            "đề nào.\n\nBấm “Dò tiêu đề” để thử lại (PHẦN, CHƯƠNG, 1., 1.1., "
                            "2.2.1…, chữ đậm hoặc cỡ lớn). Tài liệu scan cần chạy OCR trước.")
        self.empty = QLabel(self._empty_text)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.empty.setStyleSheet("color:#64748b; padding:8px")
        lay.addWidget(self.empty)

        row = QHBoxLayout()
        self.btn_detect = QPushButton(icon("search"), "Dò tiêu đề")
        self.btn_detect.setToolTip("Đoán mục lục từ các dòng tiêu đề trong tài liệu")
        self.btn_detect.clicked.connect(self.detectRequested)
        self.btn_save = QPushButton("Lưu thành dấu trang")
        self.btn_save.setToolTip("Ghi mục lục vừa dò vào PDF (lưu file để giữ lại)")
        self.btn_save.clicked.connect(self.saveRequested)
        row.addWidget(self.btn_detect)
        row.addWidget(self.btn_save)
        row.addStretch(1)
        lay.addLayout(row)
        self.set_entries([], has_doc=False)

    # ------------------------------------------------------------ dữ liệu
    @property
    def entries(self) -> list[Entry]:
        return self._flat

    def set_loading(self) -> None:
        self.set_entries([], has_doc=True)
        self.empty.setText("Đang lấy mục lục…")
        self.btn_detect.hide()

    def set_entries(self, flat: list[Entry], detected: bool = False, has_doc: bool = True,
                    source: str = "headings") -> None:
        self._flat = list(flat)
        self.detected = detected and bool(flat)
        self._current = -1
        self.tree.clear()
        self._items = []
        bold = QFont()
        bold.setBold(True)
        roots = build_tree([Entry(e.level, e.title, e.page, e.y) for e in self._flat])
        counter = iter(range(len(self._flat)))

        def add(parent, nodes):
            for node in nodes:
                idx = next(counter)
                it = QTreeWidgetItem([node.title])
                it.setData(0, ROLE, idx)
                it.setToolTip(0, f"{node.title}\nTrang {node.page + 1}" if node.page >= 0
                              else node.title)
                if node.level == 1:
                    it.setFont(0, bold)
                self._items.append(it)
                (parent.addChild(it) if parent else self.tree.addTopLevelItem(it))
                add(it, node.children)
        add(None, roots)
        self._expand_default()
        has = bool(self._flat)
        self.tree.setVisible(has)
        self.empty.setText(self._empty_text)
        self.empty.setVisible(not has and has_doc)
        self.search.setEnabled(has)
        self.btn_expand.setEnabled(has)
        self.btn_collapse.setEnabled(has)
        self.btn_detect.setVisible(has_doc and (not has or self.detected))
        self.btn_detect.setText("Dò lại" if self.detected else "Dò tiêu đề")
        self.btn_save.setVisible(self.detected)
        if self.detected:
            how = ("lấy từ trang MỤC LỤC của tài liệu" if source == "links"
                   else "dò tự động từ các dòng tiêu đề")
            self.note.setText(f"Tài liệu chưa có dấu trang; mục lục này được {how} "
                              f"({len(self._flat)} mục). Bấm “Lưu thành dấu trang” để ghi vào file.")
        self.note.setVisible(self.detected)
        if self.search.text():
            self._filter(self.search.text())

    def _expand_default(self) -> None:
        """Mở sẵn hai cấp đầu (như Navigation của Word); tài liệu nhỏ thì mở hết."""
        if len(self._flat) <= 60:
            self.tree.expandAll()
            return
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setExpanded(True)

    def _collapse(self) -> None:
        self.tree.collapseAll()

    # ------------------------------------------------------------ tương tác
    def _on_click(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        idx = item.data(0, ROLE)
        if idx is None or not (0 <= idx < len(self._flat)):
            return
        e = self._flat[idx]
        if e.page >= 0:
            self._current = idx              # giữ đúng mục vừa bấm khi khung xem cuộn tới
            self._pin = idx
            self.entryActivated.emit(e.page, e.y)

    def _filter(self, text: str) -> None:
        key = fold(text)
        it = QTreeWidgetItemIterator(self.tree)
        matches = set()
        while it.value():
            item = it.value()
            if not key or key in fold(item.text(0)):
                matches.add(id(item))
                p = item.parent()
                while p:                         # giữ cả các mục cha để thấy vị trí
                    matches.add(id(p))
                    p = p.parent()
            it += 1
        it = QTreeWidgetItemIterator(self.tree)
        while it.value():
            item = it.value()
            item.setHidden(id(item) not in matches)
            if key and id(item) in matches:
                item.setExpanded(True)
            it += 1

    def highlight(self, page: int, y: float | None = None) -> None:
        """Tô mục đang đọc theo vị trí cuộn (không phát tín hiệu nhảy trang)."""
        idx = current_index(self._flat, page, y)
        if self._pin >= 0:                   # vừa bấm một mục: lần cuộn tới mục đó giữ nguyên
            pin, self._pin = self._pin, -1
            e = self._flat[pin]
            if e.page == page and abs(e.y - (y if y is not None else e.y)) < 80:
                return
        if idx == self._current or not (0 <= idx < len(self._items)):
            return
        self._current = idx
        item = self._items[idx]
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(item)
        self.tree.blockSignals(False)
        self.tree.scrollToItem(item)
