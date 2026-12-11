"""Trang bắt đầu hiện trong thẻ trống: mở tệp, tạo PDF từ tệp khác, danh sách tệp gần đây."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QPushButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from .icons import app_icon, icon


class StartPage(QWidget):
    openRequested = Signal()
    createRequested = Signal()
    fileChosen = Signal(str)
    removeRequested = Signal(str)
    clearRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(40, 32, 40, 32)
        box = QWidget()
        box.setMaximumWidth(760)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(56, 56))
        head.addWidget(logo)
        head.addSpacing(10)
        title = QLabel(f"<span style='font-size:20pt;font-weight:600'>{APP_NAME}</span>"
                       f"&nbsp;&nbsp;<span style='color:#64748b'>phiên bản {__version__}</span>")
        head.addWidget(title)
        head.addStretch(1)
        lay.addLayout(head)
        lay.addSpacing(12)

        row = QHBoxLayout()
        for text, ico, sig in (("Mở tệp PDF…", "open", self.openRequested),
                               ("Tạo PDF từ Word, Excel, ảnh…", "to_pdf", self.createRequested)):
            b = QPushButton(icon(ico), "  " + text)
            b.setIconSize(QSize(24, 24))
            b.setMinimumHeight(44)
            b.clicked.connect(sig.emit)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(18)

        self.recent_title = QLabel("<b>Tệp mở gần đây</b>")
        lay.addWidget(self.recent_title)
        self.list = QListWidget()
        self.list.setIconSize(QSize(20, 20))
        self.list.setAlternatingRowColors(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.itemActivated.connect(lambda it: self.fileChosen.emit(it.data(Qt.UserRole)))
        self.list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.list, 1)
        self.hint = QLabel("Nhấp đúp để mở lại. Có thể kéo thả tệp PDF, Word, Excel, ảnh… "
                           "vào cửa sổ này.")
        self.hint.setStyleSheet("color:#64748b")
        lay.addWidget(self.hint)

        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(box, 4)
        h.addStretch(1)
        outer.addLayout(h, 1)

    def set_recent(self, paths: list[str]) -> None:
        self.list.clear()
        for p in paths:
            path = Path(p)
            exists = path.is_file()
            it = QListWidgetItem(icon("open" if exists else "close"),
                                 f"{path.name}\n{path.parent}")
            it.setData(Qt.UserRole, p)
            it.setToolTip(p if exists else p + "\n(không còn tồn tại)")
            it.setSizeHint(QSize(0, 44))
            if not exists:
                it.setForeground(QColor("#94a3b8"))
            self.list.addItem(it)
        empty = not paths
        self.recent_title.setText("<b>Tệp mở gần đây</b>" + (" – chưa có" if empty else ""))

    def _menu(self, pos) -> None:
        it = self.list.itemAt(pos)
        m = QMenu(self)
        if it is not None:
            path = it.data(Qt.UserRole)
            m.addAction(icon("open"), "Mở").triggered.connect(
                lambda: self.fileChosen.emit(path))
            m.addAction(icon("delete"), "Xoá khỏi danh sách").triggered.connect(
                lambda: self.removeRequested.emit(path))
            m.addSeparator()
        if self.list.count():
            m.addAction("Xoá toàn bộ danh sách").triggered.connect(self.clearRequested.emit)
        if not m.isEmpty():
            m.exec(self.list.viewport().mapToGlobal(pos))
