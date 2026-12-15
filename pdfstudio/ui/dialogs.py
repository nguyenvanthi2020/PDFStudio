"""Các hộp thoại: sửa chữ, tìm/thay, chuyển đổi, tách, gộp, OCR, so sánh."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QPlainTextEdit, QPushButton,
                               QRadioButton, QSpinBox, QVBoxLayout, QWidget)


def _buttons(dlg: QDialog, ok_text: str = "Đồng ý") -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


# ------------------------------------------------------------------ Sửa chữ
class TextEditDialog(QDialog):
    def __init__(self, original: str, size: float, font: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sửa chữ")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        info = QLabel(f"Font gốc: <b>{font or '?'}</b> – cỡ {size:.1f} pt")
        lay.addWidget(info)
        lay.addWidget(QLabel("Chữ gốc:"))
        orig = QLineEdit(original)
        orig.setReadOnly(True)
        lay.addWidget(orig)
        lay.addWidget(QLabel("Chữ mới (để trống = xoá):"))
        self.edit = QLineEdit(original)
        self.edit.selectAll()
        lay.addWidget(self.edit)
        self.fit = QCheckBox("Tự thu nhỏ cỡ chữ nếu chữ mới dài hơn nhiều")
        self.fit.setChecked(True)
        lay.addWidget(self.fit)
        note = QLabel("<i>Chữ mới dùng font Unicode của hệ thống (Arial/Times) "
                      "nên có thể hơi khác font gốc.</i>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_buttons(self, "Thay thế"))

    @property
    def new_text(self) -> str:
        return self.edit.text()


# ---------------------------------------------------------------- Tìm & thay
class FindReplaceDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tìm và thay thế")
        form = QFormLayout(self)
        self.find = QLineEdit()
        self.replace = QLineEdit()
        self.case = QCheckBox("Phân biệt hoa/thường")
        self.case.setChecked(True)
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("Để trống = mọi trang; vd 1-3, 7")
        form.addRow("Tìm:", self.find)
        form.addRow("Thay bằng:", self.replace)
        form.addRow("Trang:", self.pages)
        form.addRow("", self.case)
        note = QLabel("<i>Chỉ thay được cụm từ nằm trọn trên một dòng.</i>")
        form.addRow(note)
        form.addRow(_buttons(self, "Thay tất cả"))


# ------------------------------------------------------------- Chuyển đổi
class ExportDialog(QDialog):
    """Chọn trang và tuỳ chọn cho Word / Excel / Ảnh / Text."""

    def __init__(self, kind: str, page_count: int, scanned: float, parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        titles = {"word": "Chuyển sang Word", "excel": "Chuyển sang Excel",
                  "images": "Xuất ảnh", "text": "Xuất văn bản",
                  "pptx": "Chuyển sang PowerPoint"}
        self.setWindowTitle(titles[kind])
        lay = QVBoxLayout(self)
        if scanned >= 0.5:
            warn = QLabel("⚠ Tài liệu có vẻ là bản scan (không có lớp chữ). "
                          "Nên chạy <b>OCR</b> trước, nếu không kết quả chỉ chứa ảnh.")
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#b45309")
            lay.addWidget(warn)
        form = QFormLayout()
        self.pages = QLineEdit()
        self.pages.setPlaceholderText(f"Để trống = tất cả {page_count} trang; vd 1-3, 5")
        form.addRow("Trang:", self.pages)

        self.mode = QComboBox()
        self.one_sheet = QCheckBox("Gộp mọi bảng vào một sheet")
        self.numbers = QCheckBox("Chuyển chuỗi số (1.234,5 / 1,234.5) thành số")
        self.numbers.setChecked(True)
        self.dpi = QSpinBox()
        self.fmt = QComboBox()
        if kind == "excel":
            self.mode.addItem("Tự động (bảng, nếu không có thì lấy chữ)", "auto")
            self.mode.addItem("Chỉ lấy bảng", "tables")
            self.mode.addItem("Mỗi dòng chữ một hàng", "text")
            form.addRow("Cách trích:", self.mode)
            form.addRow("", self.one_sheet)
            form.addRow("", self.numbers)
        elif kind == "images":
            self.dpi.setRange(36, 600)
            self.dpi.setValue(150)
            self.fmt.addItems(["png", "jpg"])
            form.addRow("Độ phân giải (DPI):", self.dpi)
            form.addRow("Định dạng:", self.fmt)
        elif kind == "pptx":
            self.mode.addItem("Sửa được chữ (nền ảnh + hộp chữ PowerPoint)", "editable")
            self.mode.addItem("Giữ nguyên hình thức (mỗi trang một ảnh)", "image")
            form.addRow("Cách chuyển:", self.mode)
            self.slide = QComboBox()
            self.slide.addItem("Cùng khổ trang PDF", "page")
            self.slide.addItem("Màn ảnh rộng 16:9 (đặt trang vừa khung)", "16:9")
            form.addRow("Khổ trang chiếu:", self.slide)
            self.dpi.setRange(72, 300)
            self.dpi.setValue(150)
            self.dpi.setToolTip("Độ nét của ảnh trang; 150 đủ cho trình chiếu, 200–300 khi cần in")
            form.addRow("Độ phân giải ảnh (DPI):", self.dpi)
            self.notes = QCheckBox("Chép chữ của trang vào phần ghi chú (Notes) của trang chiếu")
            self.notes.setChecked(True)
            form.addRow("", self.notes)
            hint = QLabel("Sửa được chữ: chữ thành hộp chữ đúng vị trí, cỡ, màu; hình, bảng, nét vẽ "
                          "nằm ở ảnh nền. Phông chữ không có trên máy sẽ được PowerPoint thay thế.")
            hint.setWordWrap(True)
            hint.setStyleSheet("color:#64748b")
            form.addRow("", hint)
        lay.addLayout(form)
        lay.addWidget(_buttons(self, "Chuyển đổi"))


# ------------------------------------------------------------------- Tách
class SplitDialog(QDialog):
    def __init__(self, page_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tách PDF")
        lay = QVBoxLayout(self)
        self.by_every = QRadioButton("Cứ mỗi")
        self.every = QSpinBox()
        self.every.setRange(1, max(1, page_count))
        self.every.setValue(1)
        row = QHBoxLayout()
        row.addWidget(self.by_every)
        row.addWidget(self.every)
        row.addWidget(QLabel("trang thành một file"))
        row.addStretch()
        lay.addLayout(row)
        self.by_groups = QRadioButton("Theo nhóm (cách nhau bởi dấu ;):")
        self.groups = QLineEdit()
        self.groups.setPlaceholderText("vd: 1-3; 4-10; 11-")
        lay.addWidget(self.by_groups)
        lay.addWidget(self.groups)
        self.by_every.setChecked(True)
        lay.addWidget(_buttons(self, "Tách"))


# ------------------------------------------------------------------- Gộp
class MergeDialog(QDialog):
    def __init__(self, initial: list[str] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Gộp nhiều PDF")
        self.resize(560, 380)
        lay = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        for p in initial or []:
            self.list.addItem(p)
        lay.addWidget(self.list, 1)
        col = QVBoxLayout()
        for text, slot in (("Thêm file…", self._add), ("Bỏ", self._remove),
                           ("Lên", lambda: self._move(-1)), ("Xuống", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            col.addWidget(b)
        col.addStretch()
        col.addWidget(_buttons(self, "Gộp"))
        lay.addLayout(col)

    def _add(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn PDF", "", "PDF (*.pdf)")
        for f in files:
            self.list.addItem(f)

    def _remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def _move(self, d: int) -> None:
        r = self.list.currentRow()
        if r < 0 or not (0 <= r + d < self.list.count()):
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)

    def files(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]


# -------------------------------------------------------------------- OCR
class OcrDialog(QDialog):
    def __init__(self, languages: list[str], page_count: int, parent=None,
                 engine: str = "tesseract", ai_installed: bool = False,
                 ocr_font: str = "Times New Roman") -> None:
        super().__init__(parent)
        self.setWindowTitle("Nhận dạng chữ (OCR)")
        form = QFormLayout(self)
        from ..core.ocr_export import ENGINES
        self.engine = QComboBox()
        for key, label in ENGINES.items():
            if key == "ai" and not ai_installed:
                label += " – chưa cài"
            self.engine.addItem(label, key)
        self.engine.setCurrentIndex(max(0, list(ENGINES).index(engine) if engine in ENGINES else 0))
        self.engine.setToolTip("Tesseract: có sẵn, nhanh.\nOCR-AI (PaddleOCR + VietOCR): đọc chính xác "
                               "hơn bản scan mờ, chữ nhỏ, bảng không kẻ ô; cần tải gói OCR-AI "
                               "(Công cụ ▸ Gói OCR-AI…).")
        form.addRow("Bộ máy nhận dạng:", self.engine)
        self.lang = QComboBox()
        self.lang.setEditable(True)
        prefs = ["vie+eng", "vie", "eng"]
        for p in prefs:
            self.lang.addItem(p)
        for l in languages:
            if l not in prefs and l != "osd":
                self.lang.addItem(l)
        self.dpi = QSpinBox()
        self.dpi.setRange(150, 600)
        self.dpi.setSingleStep(50)
        self.dpi.setValue(300)
        self.skip = QCheckBox("Bỏ qua trang đã có chữ")
        self.skip.setChecked(True)
        self.pages = QLineEdit()
        self.pages.setPlaceholderText(f"Để trống = tất cả {page_count} trang")
        form.addRow("Ngôn ngữ:", self.lang)
        form.addRow("DPI:", self.dpi)
        form.addRow("Trang:", self.pages)
        form.addRow("", self.skip)
        from ..core.ocr_export import FORMATS
        self.fmt = QComboBox()
        for key, (label, _ext, _f) in FORMATS.items():
            self.fmt.addItem(label, key)
        self.fmt.setToolTip("PDF: giữ nguyên trang gốc, thêm lớp chữ ẩn để tìm kiếm/sao chép.\n"
                            "Word/Excel/PowerPoint/TXT: dựng lại tài liệu sửa được, giữ bảng (cả ô "
                            "gộp), hình, dấu, chữ ký, cỡ chữ, chữ đậm, căn lề.")
        form.addRow("Lưu kết quả dạng:", self.fmt)
        from .page_dialogs import FontCombo
        self.ocr_font = FontCombo(ocr_font)
        self.ocr_font.setToolTip("Font chữ của tệp Word / Excel / PowerPoint kết quả")
        form.addRow("Font chữ kết quả:", self.ocr_font)
        self.fmt_hint = QLabel()
        self.fmt_hint.setWordWrap(True)
        self.fmt_hint.setStyleSheet("color:#64748b")
        form.addRow("", self.fmt_hint)
        hints = {
            "pdf": "Trang gốc giữ nguyên; trang scan nằm ngang/ngược được tự xoay khi nhận dạng.",
            "docx": "Đoạn văn, bảng, hình nối tiếp nhau – dễ sửa, gõ thêm. Trang ngang giữ khổ ngang.",
            "docx_layout": "Mỗi đoạn, bảng, hình đúng vị trí như bản scan – giống bản gốc nhất, "
                           "sửa khó hơn.",
            "xlsx": "Mỗi bảng một sheet, giữ ô gộp, số 1.234.567 thành số; chữ ngoài bảng ở sheet "
                    "“Văn bản”.",
            "pptx": "Mỗi trang một trang chiếu: chữ và bảng sửa được trên nền ảnh scan.",
            "txt": "Chữ theo thứ tự đọc; bảng thành các cột cách nhau bằng tab.",
        }

        def on_fmt(_i: int = 0) -> None:
            key = self.fmt.currentData()
            self.fmt_hint.setText(hints.get(key, ""))
            self.skip.setEnabled(key == "pdf")       # Word/Excel…: nhận dạng mọi trang đã chọn
            self.ocr_font.setEnabled(key not in ("pdf", "txt"))
        self.fmt.currentIndexChanged.connect(on_fmt)
        on_fmt()
        def on_engine(_i: int = 0) -> None:
            ai = self.engine.currentData() == "ai"
            self.lang.setEnabled(not ai)          # OCR-AI: mô hình VietOCR (tiếng Việt + Latinh)
        self.engine.currentIndexChanged.connect(on_engine)
        on_engine()
        if languages and "vie" not in languages:
            w = QLabel("⚠ Tesseract chưa có gói tiếng Việt (vie.traineddata).")
            w.setStyleSheet("color:#b91c1c")
            form.addRow(w)
        elif not languages:
            w = QLabel("⚠ Không tìm thấy Tesseract – xem README để cài đặt.")
            w.setStyleSheet("color:#b91c1c")
            form.addRow(w)
        form.addRow(_buttons(self, "Chạy OCR"))


# ---------------------------------------------------------------- So sánh
class _FilePicker(QWidget):
    def __init__(self, initial: str = "", parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(initial)
        btn = QPushButton("…")
        btn.setFixedWidth(32)
        btn.clicked.connect(self._pick)
        lay.addWidget(self.edit)
        lay.addWidget(btn)

    def _pick(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Chọn PDF", "", "PDF (*.pdf)")
        if f:
            self.edit.setText(f)

    @property
    def path(self) -> str:
        return self.edit.text().strip()


class CompareSetupDialog(QDialog):
    def __init__(self, path_a: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("So sánh hai PDF")
        self.setMinimumWidth(560)
        form = QFormLayout(self)
        self.a = _FilePicker(path_a)
        self.b = _FilePicker()
        self.ignore_case = QCheckBox("Không phân biệt hoa/thường")
        self.ignore_hf = QCheckBox("Bỏ qua đầu trang/chân trang (số trang…)")
        self.ignore_hf.setChecked(True)
        form.addRow("Bản cũ (A):", self.a)
        form.addRow("Bản mới (B):", self.b)
        form.addRow("", self.ignore_case)
        form.addRow("", self.ignore_hf)
        form.addRow(_buttons(self, "So sánh"))

    def accept(self) -> None:
        if Path(self.a.path).is_file() and Path(self.b.path).is_file():
            super().accept()


class NoteDialog(QDialog):
    def __init__(self, title: str, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        self.edit = QPlainTextEdit(text)
        self.edit.setMinimumSize(360, 140)
        lay.addWidget(self.edit)
        self.font_size = QSpinBox()
        self.font_size.setRange(6, 72)
        self.font_size.setValue(11)
        row = QHBoxLayout()
        self.font_size_label = QLabel("Cỡ chữ:")
        row.addWidget(self.font_size_label)
        row.addWidget(self.font_size)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(_buttons(self))
        self.edit.setFocus(Qt.OtherFocusReason)

    def show_size(self, visible: bool) -> None:
        self.font_size.setVisible(visible)
        self.font_size_label.setVisible(visible)

    @property
    def text(self) -> str:
        return self.edit.toPlainText()
