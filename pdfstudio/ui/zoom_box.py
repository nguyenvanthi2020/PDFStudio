"""Ô tỉ lệ thu phóng: chọn mức có sẵn hoặc gõ số % tuỳ ý (dùng trên thanh công cụ và thanh trạng thái)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QWidget

from ..utils import FIT_PAGE, FIT_WIDTH, ZOOM_PRESETS, parse_zoom, zoom_label

_TIP = ("Tỉ lệ thu phóng – chọn trong danh sách hoặc gõ số % (vd 135) rồi nhấn Enter.\n"
        "Gõ \"trang\" để vừa trang, \"rộng\" để vừa chiều rộng.")


class ZoomBox(QComboBox):
    zoomRequested = Signal(float)      # hệ số, 1.0 = 100%
    fitRequested = Signal(str)         # FIT_PAGE | FIT_WIDTH
    invalidInput = Signal(str)

    def __init__(self, parent: QWidget | None = None, compact: bool = False) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(14)
        self.setToolTip(_TIP)
        self.setStatusTip(_TIP.splitlines()[0])
        self.addItem("Vừa trang", FIT_PAGE)
        self.addItem("Vừa chiều rộng", FIT_WIDTH)
        self.insertSeparator(self.count())
        for p in ZOOM_PRESETS:
            self.addItem(f"{p}%", p / 100.0)
        self.setMinimumContentsLength(6 if compact else 7)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        if compact:
            self.setFrame(False)
        self.lineEdit().setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._value = 1.0
        self.set_value(1.0)
        self.activated.connect(self._on_activated)
        self.lineEdit().returnPressed.connect(self._on_entered)
        self.lineEdit().editingFinished.connect(self._restore)

    # ------------------------------------------------------------ hiển thị
    def set_value(self, z: float) -> None:
        """Cập nhật số đang hiện (không phát tín hiệu). Không đè chữ khi người dùng đang gõ."""
        self._value = z
        if self.lineEdit().hasFocus() and self.lineEdit().isModified():
            return
        self.blockSignals(True)
        self.setCurrentIndex(-1)
        self.setEditText(zoom_label(z))
        self.lineEdit().setModified(False)
        self.blockSignals(False)

    def _restore(self) -> None:
        if not self.lineEdit().hasFocus():
            self.lineEdit().setModified(False)
            self.set_value(self._value)

    # ------------------------------------------------------------ nhập liệu
    def _emit(self, v) -> None:
        if v in (FIT_PAGE, FIT_WIDTH):
            self.fitRequested.emit(v)
        else:
            self.zoomRequested.emit(float(v))

    def _on_activated(self, index: int) -> None:
        data = self.itemData(index)
        if data is None:
            return
        self.lineEdit().setModified(False)
        self._emit(data)

    def _on_entered(self) -> None:
        text = self.currentText()
        v = parse_zoom(text)
        self.lineEdit().setModified(False)
        if v is None:
            self.invalidInput.emit(text)
            self.set_value(self._value)
            return
        self._emit(v)
        if v not in (FIT_PAGE, FIT_WIDTH):
            self.set_value(v)       # hiện ngay; tín hiệu zoomChanged sẽ chỉnh lại nếu bị giới hạn

    def wheelEvent(self, e) -> None:
        # Không đổi tỉ lệ khi chỉ lăn chuột ngang qua ô (tránh vô tình thu phóng)
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()
