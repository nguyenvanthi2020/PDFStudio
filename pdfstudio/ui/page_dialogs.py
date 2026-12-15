"""Hộp thoại hình học trang (căn thẳng, xén, khổ giấy) và chọn font chữ."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QTransform
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QSlider, QVBoxLayout, QWidget)

from .dialogs import _buttons


# ------------------------------------------------------------------ chọn trang áp dụng
class PageScope(QWidget):
    """Trang hiện tại / các trang đang chọn / tất cả / phạm vi tự nhập."""

    def __init__(self, page_count: int, current: int, selected: list[int], parent=None) -> None:
        super().__init__(parent)
        self.page_count, self.current, self.selected = page_count, current, selected
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        self.r_current = QRadioButton(f"Trang hiện tại ({current + 1})")
        self.r_sel = QRadioButton(f"Các trang đang chọn ở khung Trang ({len(selected)} trang)")
        self.r_all = QRadioButton(f"Tất cả {page_count} trang")
        self.r_range = QRadioButton("Các trang:")
        self.range = QLineEdit()
        self.range.setPlaceholderText("vd 1-3, 5, 8-")
        for r in (self.r_current, self.r_sel, self.r_all, self.r_range):
            self.group.addButton(r)
        lay.addWidget(self.r_current)
        if len(selected) > 1:
            lay.addWidget(self.r_sel)
        lay.addWidget(self.r_all)
        row = QHBoxLayout()
        row.addWidget(self.r_range)
        row.addWidget(self.range, 1)
        lay.addLayout(row)
        (self.r_sel if len(selected) > 1 else self.r_current).setChecked(True)
        self.range.textEdited.connect(lambda _t: self.r_range.setChecked(True))

    def pages(self) -> list[int]:
        from ..utils import parse_page_ranges
        if self.r_all.isChecked():
            return list(range(self.page_count))
        if self.r_sel.isChecked():
            return list(self.selected)
        if self.r_range.isChecked():
            return parse_page_ranges(self.range.text(), self.page_count)
        return [self.current]


# ------------------------------------------------------------------ căn thẳng
class _Preview(QWidget):
    """Ảnh trang xoay theo góc đang chỉnh, có lưới để canh dòng chữ."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.img = QImage()
        self.angle = 0.0
        self.setMinimumSize(420, 520)

    def set_image(self, img: QImage) -> None:
        self.img = img
        self.update()

    def set_angle(self, a: float) -> None:
        self.angle = a
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(82, 86, 89))
        if not self.img.isNull():
            s = min((self.width() - 16) / self.img.width(), (self.height() - 16) / self.img.height())
            w, h = self.img.width() * s, self.img.height() * s
            c = QPointF(self.width() / 2, self.height() / 2)
            p.save()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setClipRect(QRectF(c.x() - w / 2, c.y() - h / 2, w, h))
            p.fillRect(QRectF(c.x() - w / 2, c.y() - h / 2, w, h), Qt.white)
            # góc dương = xoay ngược chiều kim đồng hồ khi nhìn (y hướng xuống → âm cho Qt)
            p.setTransform(QTransform().translate(c.x(), c.y()).rotate(-self.angle)
                           .translate(-w / 2, -h / 2))
            p.drawImage(QRectF(0, 0, w, h), self.img)
            p.restore()
            p.setPen(QPen(QColor(37, 99, 235, 110), 1))
            step = max(12.0, h / 30)
            y = c.y() - h / 2
            while y < c.y() + h / 2:
                p.drawLine(QPointF(c.x() - w / 2, y), QPointF(c.x() + w / 2, y))
                y += step
            x = c.x() - w / 2
            while x < c.x() + w / 2:
                p.drawLine(QPointF(x, c.y() - h / 2), QPointF(x, c.y() + h / 2))
                x += step * 2
        p.end()


class DeskewDialog(QDialog):
    """Căn thẳng trang scan bị nghiêng: tự nhận góc, hoặc kéo thanh trượt chỉnh tay."""

    def __init__(self, page_count: int, current: int, selected: list[int],
                 render: Callable[[int], QImage], detect: Callable[[int], float],
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Căn thẳng trang scan")
        self._detect = detect
        self.current = current
        lay = QHBoxLayout(self)
        self.preview = _Preview()
        self.preview.set_image(render(current))
        lay.addWidget(self.preview, 1)
        side = QVBoxLayout()
        lay.addLayout(side)
        hint = QLabel("Kéo thanh trượt cho tới khi dòng chữ song song với lưới xanh, "
                      "hoặc bấm “Tự nhận góc”.")
        hint.setWordWrap(True)
        hint.setMaximumWidth(320)
        side.addWidget(hint)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(-150, 150)                  # × 0,1 độ
        self.spin = QDoubleSpinBox()
        self.spin.setRange(-15, 15)
        self.spin.setSingleStep(0.1)
        self.spin.setDecimals(1)
        self.spin.setSuffix("°")
        row.addWidget(self.slider, 1)
        row.addWidget(self.spin)
        side.addLayout(row)
        self.slider.valueChanged.connect(lambda v: self.spin.setValue(v / 10))
        self.spin.valueChanged.connect(self._on_angle)
        b_auto = QPushButton("Tự nhận góc")
        b_auto.clicked.connect(self._auto)
        b_zero = QPushButton("Về 0°")
        b_zero.clicked.connect(lambda: self.spin.setValue(0))
        r2 = QHBoxLayout()
        r2.addWidget(b_auto)
        r2.addWidget(b_zero)
        side.addLayout(r2)
        side.addSpacing(8)
        side.addWidget(QLabel("<b>Áp dụng cho</b>"))
        self.scope = PageScope(page_count, current, selected)
        side.addWidget(self.scope)
        self.per_page = QCheckBox("Tự nhận góc riêng cho từng trang\n(bỏ chọn: mọi trang xoay cùng góc trên)")
        self.per_page.setChecked(False)
        side.addWidget(self.per_page)
        side.addStretch()
        side.addWidget(_buttons(self, "Căn thẳng"))
        QTimer.singleShot(0, self._auto)

    def _on_angle(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(v * 10))
        self.slider.blockSignals(False)
        self.preview.set_angle(v)

    def _auto(self) -> None:
        self.setCursor(Qt.WaitCursor)
        try:
            self.spin.setValue(round(self._detect(self.current), 1))
        finally:
            self.unsetCursor()

    @property
    def angle(self) -> float:
        return self.spin.value()


# ------------------------------------------------------------------ xén trang
class CropApplyDialog(QDialog):
    """Sau khi kéo khung xén: áp dụng cho những trang nào."""

    def __init__(self, page_count: int, current: int, selected: list[int], size_text: str,
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Xén trang")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Vùng giữ lại: {size_text}"))
        self.scope = PageScope(page_count, current, selected)
        lay.addWidget(self.scope)
        note = QLabel("Phần bị xén chỉ bị ẩn đi (vẫn còn trong tệp) – dùng Trang ▸ Bỏ xén trang "
                      "để lấy lại.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#64748b")
        lay.addWidget(note)
        lay.addWidget(_buttons(self, "Xén"))


class AutoCropDialog(QDialog):
    def __init__(self, page_count: int, current: int, selected: list[int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tự xén lề trắng")
        lay = QVBoxLayout(self)
        info = QLabel("Cắt bỏ lề trắng thừa và viền đen của bản scan, giữ lại vùng có nội dung.")
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        self.pad = QDoubleSpinBox()
        self.pad.setRange(0, 72)
        self.pad.setValue(5)
        self.pad.setSuffix(" mm")
        form.addRow("Chừa lề quanh nội dung:", self.pad)
        lay.addLayout(form)
        self.scope = PageScope(page_count, current, selected)
        lay.addWidget(self.scope)
        lay.addWidget(_buttons(self, "Xén"))

    @property
    def pad_pt(self) -> float:
        return self.pad.value() * 72 / 25.4


# ------------------------------------------------------------------ khổ giấy
class PageSizeDialog(QDialog):
    def __init__(self, page_count: int, current: int, selected: list[int], cur_size: str,
                 parent=None) -> None:
        super().__init__(parent)
        from ..core.page_geometry import PAPER
        self.setWindowTitle("Đổi khổ giấy")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Khổ trang hiện tại: {cur_size}"))
        form = QFormLayout()
        self.paper = QComboBox()
        for name, (w, h) in PAPER.items():
            self.paper.addItem(f"{name}  ({w * 25.4 / 72:.0f} × {h * 25.4 / 72:.0f} mm)", name)
        self.paper.setCurrentIndex(list(PAPER).index("A4"))
        form.addRow("Khổ giấy mới:", self.paper)
        self.orient = QComboBox()
        for key, text in (("auto", "Theo hướng trang gốc"), ("portrait", "Đứng"),
                          ("landscape", "Ngang")):
            self.orient.addItem(text, key)
        form.addRow("Hướng giấy:", self.orient)
        self.fit = QComboBox()
        self.fit.addItem("Co/giãn nội dung cho vừa khổ mới", True)
        self.fit.addItem("Giữ nguyên cỡ nội dung, đặt giữa trang", False)
        form.addRow("Nội dung:", self.fit)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 50)
        self.margin.setSuffix(" mm")
        form.addRow("Lề:", self.margin)
        lay.addLayout(form)
        self.scope = PageScope(page_count, current, selected)
        lay.addWidget(self.scope)
        note = QLabel("Chú thích trên trang được gộp vào nội dung trang (không sửa riêng được nữa).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#64748b")
        lay.addWidget(note)
        lay.addWidget(_buttons(self, "Đổi khổ"))
        self.fit.currentIndexChanged.connect(lambda _i: self.margin.setEnabled(self.fit.currentData()))


# ------------------------------------------------------------------ font chữ
class FontCombo(QComboBox):
    """Danh sách font có đủ chữ tiếng Việt và nhúng được vào PDF (gõ để tìm nhanh)."""

    fontChosen = Signal(str)

    def __init__(self, current: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumContentsLength(16)
        self._filled = False                 # danh sách font chỉ nạp khi cần (lần đầu quét font)
        if current:
            self.set_family(current)
        self.activated.connect(lambda _i: self.fontChosen.emit(self.family()))
        self.lineEdit().editingFinished.connect(self._commit_typed)

    def _fill(self) -> None:
        if self._filled:
            return
        from PySide6.QtWidgets import QApplication

        from ..core import fonts
        self._filled = True
        text = self.currentText()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            fams = fonts.families()
        finally:
            QApplication.restoreOverrideCursor()
        self.blockSignals(True)
        for f in fams:
            self.addItem(f)
            self.setItemData(self.count() - 1, QFont(f, 11), Qt.FontRole)
        i = self.findText(text, Qt.MatchFixedString) if text else -1
        if i >= 0:
            self.setCurrentIndex(i)
        else:
            self.setEditText(text)
        self.blockSignals(False)

    def showPopup(self) -> None:
        self._fill()
        super().showPopup()

    def _commit_typed(self) -> None:
        self._fill()
        i = self.findText(self.currentText(), Qt.MatchFixedString)
        if i >= 0:
            self.setCurrentIndex(i)
            self.fontChosen.emit(self.family())

    def set_family(self, name: str | None) -> None:
        if not name:
            return
        if not self._filled:
            self.setEditText(name)
            return
        i = self.findText(name, Qt.MatchFixedString)
        if i >= 0:
            self.setCurrentIndex(i)
        else:
            self.setEditText(name)

    def family(self) -> str:
        return self.currentText().strip()


class DefaultFontDialog(QDialog):
    """Font mặc định của ứng dụng: dùng khi thêm chữ, sửa chữ (nếu máy không có font gốc),
    đóng dấu, tạo PDF… và cho tệp Word do OCR tạo ra."""

    def __init__(self, current: str, ocr_font: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Font chữ mặc định")
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.font_box = FontCombo(current)
        self.ocr = FontCombo(ocr_font)
        form.addRow("Chữ thêm/sửa trên trang:", self.font_box)
        form.addRow("Tệp Word/Excel/PowerPoint do OCR tạo:", self.ocr)
        lay.addLayout(form)
        self.sample = QLabel("Rừng ngập mặn ven biển Bắc Bộ – Đước, Vẹt, Sú, Mắm. 0123456789")
        self.sample.setMinimumHeight(48)
        self.sample.setStyleSheet("background:white;border:1px solid #cbd5e1;padding:6px")
        lay.addWidget(self.sample)
        note = QLabel("Danh sách chỉ gồm font có đủ dấu tiếng Việt. Font mới cài cần mở lại "
                      "PDF Studio mới hiện.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#64748b")
        lay.addWidget(note)
        lay.addWidget(_buttons(self))
        self.font_box.currentTextChanged.connect(lambda f: self.sample.setFont(QFont(f, 13)))
        self.sample.setFont(QFont(self.font_box.family(), 13))
