"""Hộp thoại "Tạo PDF từ tệp khác": chọn tệp Word/Excel/PowerPoint/ảnh/văn bản và tuỳ chọn."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QRadioButton, QVBoxLayout, QWidget)

from ..core import to_pdf as tp
from .icons import icon
from .app_settings import app_settings

_KIND_ICON = {"image": "image", "word": "word", "excel": "excel", "powerpoint": "powerpoint",
              "text": "text_file", "pdf": "open"}
_PAGES = [("A4", "A4"), ("A3", "A3"), ("A5", "A5"), ("Letter", "Letter"), ("Legal", "Legal"),
          ("Theo kích thước ảnh", "image")]
_ORIENT = [("Tự động theo ảnh", "auto"), ("Dọc", "portrait"), ("Ngang", "landscape")]


class _FileList(QListWidget):
    """Danh sách tệp nguồn, nhận kéo thả từ Explorer và kéo để sắp xếp."""

    def __init__(self, on_drop) -> None:
        super().__init__()
        self._on_drop = on_drop
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            self._on_drop([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class ConvertToPdfDialog(QDialog):
    def __init__(self, files: list[str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tạo PDF từ tệp khác")
        self.setWindowIcon(icon("to_pdf"))
        self.resize(760, 640)
        self.settings = app_settings()
        self.status = tp.engines_status()
        self.options: tp.ConvertOptions | None = None
        self.open_after = True

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Chọn tệp Word, Excel, PowerPoint, ảnh, văn bản (.txt) hoặc PDF. "
                             "Kéo để đổi thứ tự (thứ tự trang khi gộp)."))
        row = QHBoxLayout()
        self.list = _FileList(self.add_files)
        self.list.setIconSize(QSize(20, 20))
        self.list.model().rowsInserted.connect(self._refresh)
        self.list.model().rowsRemoved.connect(self._refresh)
        row.addWidget(self.list, 1)
        col = QVBoxLayout()
        for text, ico, slot in (("Thêm tệp…", "page_add", self._browse),
                                ("Xoá", "delete", self._remove),
                                ("Lên", None, lambda: self._move(-1)),
                                ("Xuống", None, lambda: self._move(1)),
                                ("Xoá hết", None, self.list.clear)):
            b = QPushButton(icon(ico), text) if ico else QPushButton(text)
            b.clicked.connect(slot)
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col)
        lay.addLayout(row, 1)
        self.count_label = QLabel()
        self.count_label.setStyleSheet("color:#64748b")
        lay.addWidget(self.count_label)

        # ---- kết quả
        g = QGroupBox("Kết quả")
        gl = QGridLayout(g)
        self.rb_merge = QRadioButton("Gộp tất cả thành một tệp PDF (mỗi tệp một dấu trang)")
        self.rb_each = QRadioButton("Mỗi tệp thành một PDF riêng")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_merge)
        grp.addButton(self.rb_each)
        gl.addWidget(self.rb_merge, 0, 0, 1, 3)
        gl.addWidget(self.rb_each, 1, 0, 1, 3)
        self.rb_beside = QRadioButton("Lưu cạnh tệp gốc")
        self.rb_folder = QRadioButton("Lưu vào thư mục:")
        grp2 = QButtonGroup(self)
        grp2.addButton(self.rb_beside)
        grp2.addButton(self.rb_folder)
        self.out_dir = QLineEdit(self.settings.value("topdf/out_dir", ""))
        b = QPushButton("Chọn…")
        b.clicked.connect(self._pick_dir)
        gl.addWidget(self.rb_beside, 2, 1)
        gl.addWidget(self.rb_folder, 3, 1)
        gl.addWidget(self.out_dir, 3, 2)
        gl.addWidget(b, 3, 3)
        gl.setColumnMinimumWidth(0, 18)
        gl.setColumnStretch(2, 1)
        self.cb_open = QCheckBox("Mở PDF trong PDF Studio sau khi tạo")
        gl.addWidget(self.cb_open, 4, 0, 1, 4)
        lay.addWidget(g)

        # ---- ảnh
        g = QGroupBox("Ảnh")
        fl = QFormLayout(g)
        self.page = QComboBox()
        for t, v in _PAGES:
            self.page.addItem(t, v)
        self.orient = QComboBox()
        for t, v in _ORIENT:
            self.orient.addItem(t, v)
        self.margin = QDoubleSpinBox()
        self.margin.setRange(0, 50)
        self.margin.setSuffix(" mm")
        self.margin.setDecimals(0)
        self.upscale = QCheckBox("Phóng ảnh nhỏ cho vừa khổ giấy")
        h = QHBoxLayout()
        h.addWidget(self.page)
        h.addWidget(QLabel("  Hướng:"))
        h.addWidget(self.orient)
        h.addWidget(QLabel("  Lề:"))
        h.addWidget(self.margin)
        h.addStretch(1)
        fl.addRow("Khổ giấy:", h)
        fl.addRow("", self.upscale)
        lay.addWidget(g)

        # ---- văn phòng
        g = QGroupBox("Word / Excel / PowerPoint")
        fl = QFormLayout(g)
        self.engine = QComboBox()
        for key in ("auto", "msoffice", "libreoffice", "basic"):
            self.engine.addItem(tp.ENGINE_LABEL[key], key)
        fl.addRow("Cách chuyển:", self.engine)
        self.excel_scope = QComboBox()
        self.excel_scope.addItem("Cả sổ tính (mọi trang tính)", "workbook")
        self.excel_scope.addItem("Chỉ trang tính đang chọn khi lưu", "sheet")
        fl.addRow("Excel:", self.excel_scope)
        s = self.status

        def mark(ok: bool) -> str:
            return "<span style='color:#16a34a'>✔ có</span>" if ok else \
                   "<span style='color:#94a3b8'>✘ chưa cài</span>"
        self.engine_info = QLabel(
            f"Trên máy này: Microsoft Word {mark(s['word'])}, Excel {mark(s['excel'])}, "
            f"PowerPoint {mark(s['powerpoint'])}; LibreOffice {mark(s['libreoffice'])}.")
        self.engine_info.setWordWrap(True)
        fl.addRow("", self.engine_info)
        self.warn = QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color:#b45309")
        self.warn.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.warn.setOpenExternalLinks(True)
        fl.addRow("", self.warn)
        self.engine.currentIndexChanged.connect(self._refresh)
        lay.addWidget(g)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_btn = bb.button(QDialogButtonBox.Ok)
        self.ok_btn.setText("Tạo PDF")
        bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._load_settings()
        self.rb_merge.toggled.connect(self._refresh)
        self.rb_folder.toggled.connect(self._refresh)
        self.add_files(files or [])
        self._refresh()

    # ------------------------------------------------------------ cài đặt
    def _load_settings(self) -> None:
        st = self.settings

        def sel(combo: QComboBox, value) -> None:
            i = combo.findData(value)
            combo.setCurrentIndex(max(0, i))
        sel(self.page, st.value("topdf/page", "A4"))
        sel(self.orient, st.value("topdf/orient", "auto"))
        sel(self.engine, st.value("topdf/engine", "auto"))
        sel(self.excel_scope, st.value("topdf/excel_scope", "workbook"))
        self.margin.setValue(float(st.value("topdf/margin", 10)))
        self.upscale.setChecked(str(st.value("topdf/upscale", "false")).lower() == "true")
        (self.rb_each if str(st.value("topdf/merge", "false")).lower() != "true"
         else self.rb_merge).setChecked(True)
        (self.rb_folder if str(st.value("topdf/use_dir", "false")).lower() == "true"
         else self.rb_beside).setChecked(True)
        self.cb_open.setChecked(str(st.value("topdf/open", "true")).lower() == "true")

    def _save_settings(self) -> None:
        st = self.settings
        st.setValue("topdf/page", self.page.currentData())
        st.setValue("topdf/orient", self.orient.currentData())
        st.setValue("topdf/engine", self.engine.currentData())
        st.setValue("topdf/excel_scope", self.excel_scope.currentData())
        st.setValue("topdf/margin", self.margin.value())
        st.setValue("topdf/upscale", "true" if self.upscale.isChecked() else "false")
        st.setValue("topdf/merge", "true" if self.rb_merge.isChecked() else "false")
        st.setValue("topdf/use_dir", "true" if self.rb_folder.isChecked() else "false")
        st.setValue("topdf/out_dir", self.out_dir.text().strip())
        st.setValue("topdf/open", "true" if self.cb_open.isChecked() else "false")

    # ------------------------------------------------------------ danh sách
    def files(self) -> list[str]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]

    def add_files(self, paths: list[str]) -> None:
        have = {Path(p).resolve() for p in self.files()}
        skipped = []
        for p in paths:
            path = Path(p)
            if path.is_dir():
                continue
            kind = tp.classify(path)
            if kind is None:
                skipped.append(path.name)
                continue
            if path.resolve() in have:
                continue
            have.add(path.resolve())
            it = QListWidgetItem(icon(_KIND_ICON.get(kind, "open")),
                                 f"{path.name}   ·   {tp.KIND_LABEL[kind]}   ·   {path.parent}")
            it.setData(Qt.UserRole, str(path))
            it.setToolTip(str(path))
            self.list.addItem(it)
        if skipped:
            QMessageBox.information(self, "Bỏ qua", "Không hỗ trợ các tệp:\n" + "\n".join(skipped[:20]))

    def _browse(self) -> None:
        start = self.settings.value("topdf/last_dir", self.settings.value("last_dir", ""))
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn tệp", start, tp.file_filter())
        if files:
            self.settings.setValue("topdf/last_dir", str(Path(files[0]).parent))
            self.add_files(files)

    def _remove(self) -> None:
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def _move(self, step: int) -> None:
        rows = sorted((self.list.row(it) for it in self.list.selectedItems()), reverse=step > 0)
        for r in rows:
            nr = r + step
            if 0 <= nr < self.list.count():
                it = self.list.takeItem(r)
                self.list.insertItem(nr, it)
                it.setSelected(True)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu PDF", self.out_dir.text())
        if d:
            self.out_dir.setText(d)
            self.rb_folder.setChecked(True)

    # ------------------------------------------------------------ trạng thái
    def _refresh(self, *_a) -> None:
        files = self.files()
        kinds = [tp.classify(f) for f in files]
        counts: dict[str, int] = {}
        for k in kinds:
            counts[tp.KIND_LABEL[k]] = counts.get(tp.KIND_LABEL[k], 0) + 1
        self.count_label.setText(
            f"{len(files)} tệp" + (": " + ", ".join(f"{v} {k}" for k, v in counts.items())
                                   if counts else " – bấm Thêm tệp… hoặc kéo thả tệp vào đây"))
        each = not self.rb_merge.isChecked()
        for w in (self.rb_beside, self.rb_folder):
            w.setEnabled(each)
        self.out_dir.setEnabled(each and self.rb_folder.isChecked())
        self.ok_btn.setEnabled(bool(files))
        self.warn.setText(self._warning(files))

    def _warning(self, files: list[str]) -> str:
        eng = self.engine.currentData()
        s = self.status
        bad, basic = [], False
        for f in files:
            kind, ext = tp.classify(f), Path(f).suffix.lower()
            if kind not in ("word", "excel", "powerpoint"):
                continue
            has_ms, has_lo = s.get(kind, False), s["libreoffice"]
            can_basic = ext in tp.BASIC_EXT
            ok = {"auto": has_ms or has_lo or can_basic, "msoffice": has_ms,
                  "libreoffice": has_lo, "basic": can_basic}[eng]
            if not ok:
                bad.append(Path(f).name)
            elif eng == "basic" or (eng == "auto" and not (has_ms or has_lo)):
                basic = True
        msgs = []
        if bad:
            msgs.append("Không chuyển được với cách đã chọn: " + ", ".join(bad[:5])
                        + ("…" if len(bad) > 5 else "")
                        + ". Cần Microsoft Office hoặc LibreOffice (miễn phí, "
                          "<a href='https://www.libreoffice.org/download/'>libreoffice.org</a>).")
        if basic:
            msgs.append("Tệp Word/Excel sẽ được chuyển theo cách đơn giản: chỉ giữ chữ và bảng, "
                        "mất định dạng và hình ảnh.")
        return " ".join(msgs)

    # ------------------------------------------------------------ xác nhận
    def accept(self) -> None:
        files = self.files()
        if not files:
            return
        opts = tp.ConvertOptions(
            engine=self.engine.currentData(),
            merge=self.rb_merge.isChecked(),
            excel_scope=self.excel_scope.currentData(),
            image=tp.ImageOptions(page=self.page.currentData(),
                                  orientation=self.orient.currentData(),
                                  margin_mm=self.margin.value(),
                                  upscale=self.upscale.isChecked()))
        if opts.merge:
            first = Path(files[0])
            default = str(first.with_suffix(".pdf")) if len(files) == 1 else \
                str(first.parent / "Tai_lieu_gop.pdf")
            out, _ = QFileDialog.getSaveFileName(self, "Lưu PDF gộp", default, "PDF (*.pdf)")
            if not out:
                return
            if not out.lower().endswith(".pdf"):
                out += ".pdf"
            if any(Path(out).resolve() == Path(f).resolve() for f in files):
                QMessageBox.warning(self, "Trùng tên", "Không thể ghi đè lên một tệp nguồn. "
                                    "Hãy chọn tên khác.")
                return
            opts.out_path = out
        elif self.rb_folder.isChecked():
            d = self.out_dir.text().strip()
            if not d or not Path(d).is_dir():
                QMessageBox.warning(self, "Thư mục", "Hãy chọn thư mục lưu PDF (đã tồn tại).")
                return
            opts.out_dir = d
        self.options = opts
        self.open_after = self.cb_open.isChecked()
        self._save_settings()
        super().accept()
