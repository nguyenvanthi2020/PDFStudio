"""Hộp thoại chữ ký: tạo mới (vẽ tay / từ ảnh / gõ tên) và quản lý thư viện."""

from __future__ import annotations

import io

from PIL import Image
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QIcon,
                           QImage, QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog,
                               QFontComboBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton,
                               QRadioButton, QSlider, QSpinBox, QTabWidget,
                               QVBoxLayout, QWidget)

from ..core.signature_store import (Signature, SignatureStore,
                                    clean_signature_image, crop_to_content)
from .icons import icon

INK_COLORS = [("Xanh mực", QColor(13, 43, 160)), ("Đen", QColor(20, 20, 20)),
              ("Đỏ", QColor(190, 20, 20))]
SCRIPT_FONTS = ["Segoe Script", "Lucida Handwriting", "Brush Script MT", "Mistral",
                "Monotype Corsiva", "Freestyle Script", "Ink Free", "Times New Roman"]


# ------------------------------------------------------------- chuyển đổi ảnh
def qimage_to_pil(img: QImage) -> Image.Image:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return Image.open(io.BytesIO(bytes(ba))).convert("RGBA")


def pil_to_qpixmap(img: Image.Image) -> QPixmap:
    b = io.BytesIO()
    img.save(b, format="PNG")
    pm = QPixmap()
    pm.loadFromData(b.getvalue(), "PNG")
    return pm


def _checker(size: QSize) -> QPixmap:
    """Nền ô bàn cờ nhạt để thấy rõ vùng trong suốt."""
    pm = QPixmap(size)
    pm.fill(Qt.white)
    p = QPainter(pm)
    c = QColor(236, 236, 236)
    s = 10
    for y in range(0, size.height(), s):
        for x in range(0, size.width(), s):
            if (x // s + y // s) % 2:
                p.fillRect(x, y, s, s, c)
    p.end()
    return pm


# --------------------------------------------------------------------- vẽ tay
class SignaturePad(QWidget):
    """Bảng vẽ chữ ký bằng chuột/bút cảm ứng."""

    SCALE = 3   # xuất ảnh gấp 3 lần kích thước hiển thị cho sắc nét khi in

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(520, 200)
        self.setCursor(Qt.CrossCursor)
        self.setAttribute(Qt.WA_StaticContents)
        self._strokes: list[QPainterPath] = []
        self._current: QPainterPath | None = None
        self._last: QPointF | None = None
        self.color = INK_COLORS[0][1]
        self.width_px = 3.0

    def clear(self) -> None:
        self._strokes.clear()
        self.update()

    def undo_stroke(self) -> None:
        if self._strokes:
            self._strokes.pop()
            self.update()

    def is_empty(self) -> bool:
        return not self._strokes

    def _pen(self) -> QPen:
        return QPen(self.color, self.width_px, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        p.setPen(QPen(QColor(200, 200, 200), 1, Qt.DashLine))
        base = int(self.height() * 0.72)
        p.drawLine(24, base, self.width() - 24, base)
        p.setPen(QColor(170, 170, 170))
        p.drawText(28, base + 18, "Ký phía trên đường kẻ")
        p.setPen(self._pen())
        for path in self._strokes + ([self._current] if self._current else []):
            p.drawPath(path)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            pos = e.position()
            self._current = QPainterPath(pos)
            self._current.lineTo(pos + QPointF(0.1, 0.1))   # chấm khi chỉ bấm
            self._last = pos

    def mouseMoveEvent(self, e) -> None:
        if self._current is not None:
            pos = e.position()
            # làm mượt nét bằng đường cong qua trung điểm
            mid = (self._last + pos) / 2
            self._current.quadTo(self._last, mid)
            self._last = pos
            self.update()

    def mouseReleaseEvent(self, _e) -> None:
        if self._current is not None:
            self._strokes.append(self._current)
            self._current = None
            self.update()

    def to_image(self) -> Image.Image:
        s = self.SCALE
        img = QImage(self.width() * s, self.height() * s, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(s, s)
        p.setPen(self._pen())
        for path in self._strokes:
            p.drawPath(path)
        p.end()
        return crop_to_content(qimage_to_pil(img), margin=8)


def _color_combo() -> QComboBox:
    cb = QComboBox()
    for name, c in INK_COLORS:
        pm = QPixmap(14, 14)
        pm.fill(c)
        cb.addItem(QIcon(pm), name, c)
    return cb


# ------------------------------------------------------------- tạo chữ ký mới
class SignatureCreateDialog(QDialog):
    def __init__(self, store: SignatureStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.created: Signature | None = None
        self.setWindowTitle("Thêm chữ ký")
        self.setWindowIcon(icon("signature_add"))
        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("vd: Chữ ký đầy đủ, Ký nháy…")
        form.addRow("Tên chữ ký:", self.name)
        lay.addLayout(form)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._draw_tab(), icon("draw"), "Vẽ tay")
        self.tabs.addTab(self._photo_tab(), icon("image"), "Từ ảnh chụp/scan")
        self.tabs.addTab(self._type_tab(), icon("keyboard"), "Gõ tên")
        lay.addWidget(self.tabs)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Lưu chữ ký")
        bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    # ---- tab vẽ tay
    def _draw_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.pad = SignaturePad()
        v.addWidget(self.pad, 1)
        row = QHBoxLayout()
        self.pad_color = _color_combo()
        self.pad_color.currentIndexChanged.connect(
            lambda _i: self._set_pad(color=self.pad_color.currentData()))
        self.pad_width = QSpinBox()
        self.pad_width.setRange(1, 10)
        self.pad_width.setValue(3)
        self.pad_width.valueChanged.connect(lambda v_: self._set_pad(width=v_))
        b_undo = QPushButton(icon("undo"), "Bỏ nét cuối")
        b_undo.clicked.connect(self.pad.undo_stroke)
        b_clear = QPushButton(icon("close"), "Xoá hết")
        b_clear.clicked.connect(self.pad.clear)
        for wid in (QLabel("Màu:"), self.pad_color, QLabel("Độ dày:"), self.pad_width):
            row.addWidget(wid)
        row.addStretch()
        row.addWidget(b_undo)
        row.addWidget(b_clear)
        v.addLayout(row)
        return w

    def _set_pad(self, color: QColor | None = None, width: int | None = None) -> None:
        if color is not None:
            self.pad.color = color
        if width is not None:
            self.pad.width_px = float(width)
        self.pad.update()

    # ---- tab ảnh chụp
    def _photo_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        self.photo_path = QLineEdit()
        self.photo_path.setReadOnly(True)
        self.photo_path.setPlaceholderText("Ảnh chữ ký ký trên giấy trắng (JPG/PNG)")
        b = QPushButton(icon("open"), "Chọn ảnh…")
        b.clicked.connect(self._pick_photo)
        row.addWidget(self.photo_path, 1)
        row.addWidget(b)
        v.addLayout(row)

        form = QFormLayout()
        self.threshold = QSlider(Qt.Horizontal)
        self.threshold.setRange(120, 245)
        self.threshold.setValue(200)
        self.threshold.valueChanged.connect(self._refresh_photo)
        form.addRow("Ngưỡng xoá nền:", self.threshold)
        self.photo_ink = QButtonGroup(self)
        ink_row = QHBoxLayout()
        for i, (label, c) in enumerate([("Giữ màu gốc", None)] + INK_COLORS):
            rb = QRadioButton(label)
            rb.setProperty("ink", c)
            rb.toggled.connect(self._refresh_photo)
            self.photo_ink.addButton(rb, i)
            ink_row.addWidget(rb)
            if i == 0:
                rb.setChecked(True)
        ink_row.addStretch()
        form.addRow("Màu mực:", ink_row)
        v.addLayout(form)
        self.photo_preview = QLabel("Chưa chọn ảnh")
        self.photo_preview.setAlignment(Qt.AlignCenter)
        self.photo_preview.setMinimumHeight(170)
        self.photo_preview.setStyleSheet("border:1px solid #ccc")
        v.addWidget(self.photo_preview, 1)
        tip = QLabel("<i>Mẹo: ký bằng bút đậm trên giấy trắng, chụp thẳng, đủ sáng. "
                     "Kéo thanh ngưỡng nếu còn vết nền hoặc nét bị mất.</i>")
        tip.setWordWrap(True)
        v.addWidget(tip)
        self._photo_src: Image.Image | None = None
        self._photo_result: Image.Image | None = None
        return w

    def _pick_photo(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Chọn ảnh chữ ký", "",
                                           "Ảnh (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)")
        if not f:
            return
        try:
            with Image.open(f) as im:
                im.load()
                src = im.copy()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Lỗi", f"Không đọc được ảnh:\n{e}")
            return
        src.thumbnail((2400, 2400))
        self._photo_src = src
        self.photo_path.setText(f)
        self._refresh_photo()

    def _refresh_photo(self, *_a) -> None:
        if self._photo_src is None:
            return
        btn = self.photo_ink.checkedButton()
        c = btn.property("ink") if btn else None
        ink = (c.red(), c.green(), c.blue()) if isinstance(c, QColor) else None
        try:
            self._photo_result = clean_signature_image(
                self._photo_src, threshold=self.threshold.value(), ink=ink)
        except ValueError as e:
            self._photo_result = None
            self.photo_preview.setText(str(e))
            return
        self._show_preview(self.photo_preview, self._photo_result)

    # ---- tab gõ tên
    def _type_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self.typed = QLineEdit()
        self.typed.setPlaceholderText("Nhập họ tên, vd: Nguyễn Văn Thi")
        self.font_box = QFontComboBox()
        families = set(QFontDatabase.families())
        for f in SCRIPT_FONTS:
            if f in families:
                self.font_box.setCurrentFont(QFont(f))
                break
        self.type_color = _color_combo()
        self.type_preview = QLabel()
        self.type_preview.setAlignment(Qt.AlignCenter)
        self.type_preview.setMinimumHeight(150)
        self.type_preview.setStyleSheet("border:1px solid #ccc")
        for sig in (self.typed.textChanged, self.font_box.currentFontChanged,
                    self.type_color.currentIndexChanged):
            sig.connect(self._refresh_typed)
        form.addRow("Họ tên:", self.typed)
        form.addRow("Phông chữ:", self.font_box)
        form.addRow("Màu:", self.type_color)
        form.addRow(self.type_preview)
        note = QLabel("<i>Nên chọn phông có đủ dấu tiếng Việt (vd Segoe Script, "
                      "Times New Roman Italic).</i>")
        note.setWordWrap(True)
        form.addRow(note)
        return w

    def _typed_image(self) -> Image.Image | None:
        text = self.typed.text().strip()
        if not text:
            return None
        font = QFont(self.font_box.currentFont())
        font.setPointSizeF(72)
        font.setItalic(True)
        fm = QFontMetricsF(font)
        w, h = int(fm.horizontalAdvance(text) + 80), int(fm.height() + 60)
        img = QImage(w, h, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(font)
        p.setPen(self.type_color.currentData())
        p.drawText(40, int(30 + fm.ascent()), text)
        p.end()
        return crop_to_content(qimage_to_pil(img), margin=8)

    def _refresh_typed(self, *_a) -> None:
        img = self._typed_image()
        if img is None:
            self.type_preview.clear()
        else:
            self._show_preview(self.type_preview, img)

    # ---- chung
    @staticmethod
    def _show_preview(label: QLabel, img: Image.Image) -> None:
        pm = pil_to_qpixmap(img)
        box = QSize(max(label.width() - 20, 200), max(label.height() - 20, 120))
        pm = pm.scaled(box, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        bg = _checker(pm.size())
        p = QPainter(bg)
        p.drawPixmap(0, 0, pm)
        p.end()
        label.setPixmap(bg)

    def _save(self) -> None:
        tab = self.tabs.currentIndex()
        try:
            if tab == 0:
                if self.pad.is_empty():
                    raise ValueError("Bạn chưa vẽ chữ ký.")
                img = self.pad.to_image()
            elif tab == 1:
                if self._photo_result is None:
                    raise ValueError("Chưa chọn ảnh hoặc ảnh không có nét chữ ký.")
                img = self._photo_result
            else:
                img = self._typed_image()
                if img is None:
                    raise ValueError("Bạn chưa nhập tên.")
        except ValueError as e:
            QMessageBox.warning(self, "Thêm chữ ký", str(e))
            return
        default = ["Chữ ký vẽ tay", "Chữ ký từ ảnh", self.typed.text().strip()][tab]
        self.created = self.store.add_image(img, self.name.text().strip() or default or "Chữ ký")
        self.accept()


# ------------------------------------------------------------ quản lý thư viện
class SignatureManagerDialog(QDialog):
    """Danh sách chữ ký: thêm, đổi tên, xoá, chọn để chèn."""

    def __init__(self, store: SignatureStore, can_insert: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.chosen_id: str | None = None
        self.setWindowTitle("Quản lý chữ ký")
        self.setWindowIcon(icon("signature_manage"))
        self.resize(640, 420)
        lay = QHBoxLayout(self)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(180, 80))
        self.list.setGridSize(QSize(200, 120))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(lambda _it: self._insert() if can_insert else self._rename())
        lay.addWidget(self.list, 1)

        col = QVBoxLayout()
        self.b_add = QPushButton(icon("signature_add"), "Thêm chữ ký…")
        self.b_rename = QPushButton(icon("rename"), "Đổi tên…")
        self.b_delete = QPushButton(icon("signature_delete"), "Xoá chữ ký")
        self.b_insert = QPushButton(icon("signature"), "Chèn vào trang")
        self.b_insert.setDefault(True)
        self.b_insert.setVisible(can_insert)
        b_close = QPushButton("Đóng")
        self.b_add.clicked.connect(self._add)
        self.b_rename.clicked.connect(self._rename)
        self.b_delete.clicked.connect(self._delete)
        self.b_insert.clicked.connect(self._insert)
        b_close.clicked.connect(self.reject)
        for b in (self.b_add, self.b_rename, self.b_delete):
            col.addWidget(b)
        col.addStretch()
        col.addWidget(self.b_insert)
        col.addWidget(b_close)
        lay.addLayout(col)
        self.list.currentItemChanged.connect(lambda *_: self._update_buttons())
        self._reload()

    def _reload(self, select: str | None = None) -> None:
        self.list.clear()
        for s in self.store.list():
            pm = QPixmap(str(s.path)).scaled(QSize(180, 80), Qt.KeepAspectRatio,
                                             Qt.SmoothTransformation)
            canvas = QPixmap(180, 80)
            canvas.fill(Qt.white)
            p = QPainter(canvas)
            p.drawPixmap((180 - pm.width()) // 2, (80 - pm.height()) // 2, pm)
            p.end()
            it = QListWidgetItem(QIcon(canvas), s.name)
            it.setData(Qt.UserRole, s.id)
            it.setToolTip(f"{s.name}\nTạo lúc: {s.created.replace('T', ' ')}")
            self.list.addItem(it)
            if s.id == select:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        if not self.list.count():
            self.list.addItem(QListWidgetItem("(Chưa có chữ ký – bấm \"Thêm chữ ký…\")"))
            self.list.item(0).setFlags(Qt.NoItemFlags)
        self._update_buttons()

    def _current_id(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _update_buttons(self) -> None:
        has = self._current_id() is not None
        for b in (self.b_rename, self.b_delete, self.b_insert):
            b.setEnabled(has)

    def _add(self) -> None:
        dlg = SignatureCreateDialog(self.store, self)
        if dlg.exec() and dlg.created:
            self._reload(select=dlg.created.id)

    def _rename(self) -> None:
        sid = self._current_id()
        sig = self.store.get(sid) if sid else None
        if sig is None:
            return
        name, ok = QInputDialog.getText(self, "Đổi tên chữ ký", "Tên mới:", text=sig.name)
        if ok and name.strip():
            self.store.rename(sid, name)
            self._reload(select=sid)

    def _delete(self) -> None:
        sid = self._current_id()
        sig = self.store.get(sid) if sid else None
        if sig is None:
            return
        if QMessageBox.question(
                self, "Xoá chữ ký",
                f"Xoá \"{sig.name}\" khỏi thư viện?\n\n"
                "Các chữ ký đã chèn vào tài liệu trước đó vẫn giữ nguyên.") == QMessageBox.Yes:
            self.store.delete(sid)
            self._reload()

    def _insert(self) -> None:
        sid = self._current_id()
        if sid:
            self.chosen_id = sid
            self.accept()
