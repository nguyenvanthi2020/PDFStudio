"""Hộp thoại cài/gỡ máy in ảo PDF Studio Printer."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout)

from .. import printer


class PrinterDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(printer.PRINTER_NAME)
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        intro = QLabel(
            f"<b>{printer.PRINTER_NAME}</b> là máy in ảo: từ Word, Excel, trình duyệt, AutoCAD… "
            f"chọn In ▸ <b>{printer.PRINTER_NAME}</b>, tài liệu được chuyển thành PDF và mở ngay "
            "trong PDF Studio để xem, ký, chỉnh sửa hoặc gộp.<br><br>"
            f"Bản in được lưu ở <code>{printer.output_dir()}</code> với tên "
            "<i>Bản in &lt;ngày giờ&gt;.pdf</i>; dùng <i>Lưu thành…</i> để đặt tên và nơi lưu khác.")
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.RichText)
        lay.addWidget(intro)
        self.status = QLabel()
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        note = QLabel("Cài hoặc gỡ máy in cần quyền quản trị: Windows sẽ hỏi xác nhận một lần.")
        note.setStyleSheet("color:#64748b")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        self.btn = QPushButton()
        self.btn.clicked.connect(self._toggle)
        row.addWidget(self.btn)
        folder = QPushButton("Mở thư mục Bản in")
        folder.clicked.connect(self._open_folder)
        row.addWidget(folder)
        row.addStretch(1)
        close = QPushButton("Đóng")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self._refresh()

    def _refresh(self) -> None:
        on = printer.is_installed()
        if on:
            self.status.setText("✔ Máy in đã được cài.")
            self.status.setStyleSheet("color:#15803d; font-weight:bold")
            self.btn.setText("Gỡ máy in")
        else:
            self.status.setText("Máy in chưa được cài.")
            self.status.setStyleSheet("color:#b45309; font-weight:bold")
            self.btn.setText("Cài máy in")
        self.btn.setEnabled(printer.IS_WIN)

    def _toggle(self) -> None:
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ok, msg = printer.uninstall() if printer.is_installed() else printer.install()
        finally:
            QApplication.restoreOverrideCursor()
        (QMessageBox.information if ok else QMessageBox.warning)(self, printer.PRINTER_NAME, msg)
        self._refresh()

    def _open_folder(self) -> None:
        d = printer.output_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))
