"""Giao diện cập nhật: kiểm tra nền khi khởi động, hộp thoại báo phiên bản mới."""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QTextBrowser,
                               QVBoxLayout)

from .. import __version__
from ..core import updater


class UpdateChecker(QThread):
    """Gọi GitHub ở luồng nền để không làm chậm giao diện."""

    found = Signal(object)        # Release
    latest = Signal()             # đã là bản mới nhất
    failed = Signal(str)

    def __init__(self, parent=None, url: str = updater.API_LATEST) -> None:
        super().__init__(parent)
        self._url = url

    def run(self) -> None:
        try:
            rel = updater.check(__version__, self._url)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))
            return
        if rel:
            self.found.emit(rel)
        else:
            self.latest.emit()


class UpdateDialog(QDialog):
    """Kết quả: 'install' | 'open_page' | 'skip' | 'later' (thuộc tính choice)."""

    def __init__(self, rel: updater.Release, can_install: bool, parent=None) -> None:
        super().__init__(parent)
        self.choice = "later"
        self.setWindowTitle("Có phiên bản mới")
        self.resize(560, 440)
        lay = QVBoxLayout(self)
        head = QLabel(f"<h3>PDF Studio {rel.version} đã phát hành</h3>"
                      f"Bạn đang dùng bản {__version__}"
                      + (f" · phát hành ngày {rel.published}" if rel.published else ""))
        lay.addWidget(head)
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(rel.notes or "_Không có mô tả._")
        lay.addWidget(notes, 1)
        if can_install and rel.installable:
            mb = f" ({rel.size / 1048576:.0f} MB)" if rel.size else ""
            hint = (f"Bấm <b>Cập nhật ngay</b> để tải bộ cài{mb}. Sau khi tải xong, PDF Studio "
                    "sẽ đóng (hỏi lưu tài liệu nếu cần), cài đè bản mới và tự mở lại.")
        elif not can_install:
            hint = ("Bạn đang chạy từ mã nguồn: cập nhật bằng <code>git pull</code> "
                    "(hoặc GitHub Desktop → Fetch/Pull), hoặc tải bộ cài từ trang phát hành.")
        else:
            hint = "Bản phát hành này chưa có bộ cài đính kèm; mở trang phát hành để xem chi tiết."
        tip = QLabel(hint)
        tip.setWordWrap(True)
        lay.addWidget(tip)

        row = QHBoxLayout()
        skip = QPushButton("Bỏ qua bản này")
        skip.setToolTip("Không tự nhắc lại phiên bản này nữa (vẫn kiểm tra được bằng tay)")
        skip.clicked.connect(lambda: self._done("skip"))
        row.addWidget(skip)
        row.addStretch()
        later = QPushButton("Để sau")
        later.clicked.connect(lambda: self._done("later"))
        row.addWidget(later)
        page = QPushButton("Mở trang phát hành")
        page.clicked.connect(lambda: self._done("open_page"))
        row.addWidget(page)
        if can_install and rel.installable:
            go = QPushButton("Cập nhật ngay")
            go.setDefault(True)
            go.clicked.connect(lambda: self._done("install"))
            row.addWidget(go)
        else:
            page.setDefault(True)
        lay.addLayout(row)

    def _done(self, choice: str) -> None:
        self.choice = choice
        self.accept() if choice in ("install", "open_page") else self.reject()
