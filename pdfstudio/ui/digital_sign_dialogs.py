"""Hộp thoại ký số (chọn chứng thư/token, hình hiển thị) và kết quả kiểm tra chữ ký số."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QRadioButton, QSplitter, QStackedWidget,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..core import digital_sign as ds
from ..core.signature_store import SignatureStore
from .icons import icon
from .signature_dialogs import pil_to_qpixmap

REASONS = ["Phê duyệt", "Xác nhận nội dung", "Đồng ý", "Tôi là tác giả tài liệu", "Đã kiểm tra"]
TEXT_COLORS = [("Đỏ", (200, 20, 20)), ("Xanh", (13, 43, 160)), ("Đen", (20, 20, 20))]


# ------------------------------------------------------- tạo chứng thư thử
class TestCertDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tạo chứng thư thử nghiệm")
        self.setWindowIcon(icon("certificate"))
        self.result_path: str | None = None
        self.result_password = ""
        form = QFormLayout(self)
        warn = QLabel("Chứng thư <b>tự ký</b>, chỉ dùng để thử chức năng ký số hoặc ký "
                      "tài liệu nội bộ. <b>Không có giá trị pháp lý</b> như chứng thư do "
                      "nhà cung cấp dịch vụ chữ ký số cấp.")
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#b45309")
        form.addRow(warn)
        self.cn = QLineEdit()
        self.org = QLineEdit()
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        form.addRow("Họ tên (CN):", self.cn)
        form.addRow("Cơ quan:", self.org)
        form.addRow("Mật khẩu:", self.pw)
        form.addRow("Nhập lại:", self.pw2)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Tạo và lưu…")
        bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
        bb.accepted.connect(self._create)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _create(self) -> None:
        if not self.cn.text().strip():
            QMessageBox.warning(self, "Thiếu thông tin", "Nhập họ tên.")
            return
        if len(self.pw.text()) < 4 or self.pw.text() != self.pw2.text():
            QMessageBox.warning(self, "Mật khẩu", "Mật khẩu ≥ 4 ký tự và hai lần nhập phải giống nhau.")
            return
        f, _ = QFileDialog.getSaveFileName(self, "Lưu chứng thư", "chung_thu_thu_nghiem.pfx",
                                           "Chứng thư (*.pfx *.p12)")
        if not f:
            return
        ds.make_test_certificate(f, self.pw.text(), self.cn.text().strip(), self.org.text().strip())
        self.result_path, self.result_password = f, self.pw.text()
        self.accept()


# ------------------------------------------------------------- ký số
class DigitalSignDialog(QDialog):
    """Thu thập: chứng thư (pfx/token), thông tin ký, hình hiển thị, dấu thời gian."""

    def __init__(self, settings: QSettings, sig_store: SignatureStore, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.sig_store = sig_store
        self.spec: ds.SignerSpec | None = None
        self.opts: ds.SignOptions | None = None
        self._cert: ds.CertInfo | None = None
        self._token_certs: list[ds.TokenCert] = []
        self.setWindowTitle("Ký số tài liệu")
        self.setWindowIcon(icon("digital_sign"))
        self.setMinimumWidth(640)

        root = QVBoxLayout(self)
        root.addWidget(self._cert_group())
        mid = QHBoxLayout()
        mid.addWidget(self._info_group(), 1)
        mid.addWidget(self._appearance_group(), 1)
        root.addLayout(mid)
        root.addWidget(self._preview_group())

        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
        self.bb.accepted.connect(self._accept)
        self.bb.rejected.connect(self.reject)
        root.addWidget(self.bb)

        self._load_settings()
        self._on_kind()
        self._on_visible()
        self._refresh_preview()

    # ---------------------------------------------------------- chứng thư
    def _cert_group(self) -> QGroupBox:
        g = QGroupBox("Chứng thư số")
        v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.r_pfx = QRadioButton("File chứng thư (.pfx / .p12)")
        self.r_token = QRadioButton("USB token")
        self.r_pfx.setIcon(icon("certificate"))
        self.r_token.setIcon(icon("token"))
        grp = QButtonGroup(self)
        grp.addButton(self.r_pfx)
        grp.addButton(self.r_token)
        self.r_pfx.toggled.connect(self._on_kind)
        row.addWidget(self.r_pfx)
        row.addWidget(self.r_token)
        row.addStretch()
        b_test = QPushButton("Tạo chứng thư thử nghiệm…")
        b_test.setFlat(True)
        b_test.clicked.connect(self._make_test_cert)
        row.addWidget(b_test)
        v.addLayout(row)

        self.stack = QStackedWidget()
        # --- pfx
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        prow = QHBoxLayout()
        self.pfx_path = QLineEdit()
        b = QPushButton(icon("open"), "")
        b.setToolTip("Chọn file chứng thư")
        b.clicked.connect(self._pick_pfx)
        prow.addWidget(self.pfx_path, 1)
        prow.addWidget(b)
        f.addRow("File:", prow)
        self.pfx_pw = QLineEdit()
        self.pfx_pw.setEchoMode(QLineEdit.Password)
        self.pfx_pw.returnPressed.connect(self._check_pfx)
        b_chk = QPushButton("Kiểm tra")
        b_chk.clicked.connect(self._check_pfx)
        pw_row = QHBoxLayout()
        pw_row.addWidget(self.pfx_pw, 1)
        pw_row.addWidget(b_chk)
        f.addRow("Mật khẩu:", pw_row)
        self.stack.addWidget(w)
        # --- token
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        lrow = QHBoxLayout()
        self.lib = QComboBox()
        self.lib.setEditable(True)
        self.lib.setToolTip("Thư viện PKCS#11 (.dll) do phần mềm USB token cài vào máy")
        for p in ds.find_pkcs11_libraries():
            self.lib.addItem(p)
        b = QPushButton(icon("open"), "")
        b.setToolTip("Chọn file .dll của token")
        b.clicked.connect(self._pick_lib)
        lrow.addWidget(self.lib, 1)
        lrow.addWidget(b)
        f.addRow("Thư viện token:", lrow)
        self.pin = QLineEdit()
        self.pin.setEchoMode(QLineEdit.Password)
        self.pin.setPlaceholderText("Để trống nếu token tự hiện ô nhập PIN")
        b_read = QPushButton(icon("token"), "Đọc token")
        b_read.clicked.connect(self._read_token)
        pin_row = QHBoxLayout()
        pin_row.addWidget(self.pin, 1)
        pin_row.addWidget(b_read)
        f.addRow("Mã PIN:", pin_row)
        self.token_cert = QComboBox()
        self.token_cert.currentIndexChanged.connect(self._on_token_cert)
        f.addRow("Chứng thư:", self.token_cert)
        self.stack.addWidget(w)
        v.addWidget(self.stack)

        self.cert_label = QLabel("Chưa chọn chứng thư")
        self.cert_label.setWordWrap(True)
        self.cert_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.cert_label.setStyleSheet("background:#f8fafc;border:1px solid #e2e8f0;padding:6px")
        v.addWidget(self.cert_label)
        return g

    def _on_kind(self, *_a) -> None:
        self.stack.setCurrentIndex(0 if self.r_pfx.isChecked() else 1)
        self._set_cert(None)
        if self.r_token.isChecked() and self._token_certs:
            self._on_token_cert()

    def _set_cert(self, info: ds.CertInfo | None, error: str = "") -> None:
        self._cert = info
        if info:
            color = "#166534" if info.valid_now else "#b91c1c"
            self.cert_label.setText(f"<span style='color:{color}'>"
                                    + info.summary().replace("\n", "<br>") + "</span>")
        else:
            self.cert_label.setText(f"<span style='color:#b91c1c'>{error}</span>" if error
                                    else "Chưa chọn chứng thư")
        self._refresh_preview()

    def _pick_pfx(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Chọn chứng thư", self.pfx_path.text(),
                                           "Chứng thư (*.pfx *.p12)")
        if f:
            self.pfx_path.setText(f)
            self.pfx_pw.setFocus()

    def _check_pfx(self) -> bool:
        try:
            self._set_cert(ds.load_pfx_info(self.pfx_path.text(), self.pfx_pw.text()))
            return True
        except FileNotFoundError:
            self._set_cert(None, "Không tìm thấy file chứng thư")
        except ds.SigningError as e:
            self._set_cert(None, str(e))
        return False

    def _pick_lib(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Chọn thư viện PKCS#11 của token",
                                           r"C:\Windows\System32", "Thư viện (*.dll *.so *.dylib)")
        if f:
            self.lib.setCurrentText(f)

    def _read_token(self) -> None:
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._token_certs = ds.list_token_certificates(self.lib.currentText().strip(),
                                                           self.pin.text() or None)
        except ds.SigningError as e:
            self._token_certs = []
            QGuiApplication.restoreOverrideCursor()
            self._set_cert(None, str(e))
            return
        finally:
            if QGuiApplication.overrideCursor():
                QGuiApplication.restoreOverrideCursor()
        self.token_cert.clear()
        for t in self._token_certs:
            mark = "" if t.info.valid_now else " (hết hạn)"
            self.token_cert.addItem(f"{t.info.subject_cn} – {t.info.issuer_cn}{mark}  [{t.token_label}]")
        if not self._token_certs:
            self._set_cert(None, "Token không có chứng thư nào.")

    def _on_token_cert(self, *_a) -> None:
        i = self.token_cert.currentIndex()
        if 0 <= i < len(self._token_certs):
            self._set_cert(self._token_certs[i].info)

    def _make_test_cert(self) -> None:
        dlg = TestCertDialog(self)
        if dlg.exec() and dlg.result_path:
            self.r_pfx.setChecked(True)
            self.pfx_path.setText(dlg.result_path)
            self.pfx_pw.setText(dlg.result_password)
            self._check_pfx()

    # ------------------------------------------------------- thông tin ký
    def _info_group(self) -> QGroupBox:
        g = QGroupBox("Thông tin ký")
        f = QFormLayout(g)
        self.reason = QComboBox()
        self.reason.setEditable(True)
        self.reason.addItems(REASONS)
        self.location = QLineEdit()
        self.location.setPlaceholderText("vd: Hà Nội")
        self.contact = QLineEdit()
        self.contact.setPlaceholderText("email / điện thoại (không bắt buộc)")
        self.use_tsa = QCheckBox("Đóng dấu thời gian (cần Internet)")
        self.tsa = QLineEdit(ds.DEFAULT_TSA)
        self.use_tsa.toggled.connect(self.tsa.setEnabled)
        for w_ in (self.reason, self.location):
            sig = w_.currentTextChanged if isinstance(w_, QComboBox) else w_.textChanged
            sig.connect(self._refresh_preview)
        f.addRow("Lý do:", self.reason)
        f.addRow("Nơi ký:", self.location)
        f.addRow("Liên hệ:", self.contact)
        f.addRow(self.use_tsa)
        f.addRow("Máy chủ TSA:", self.tsa)
        return g

    # ------------------------------------------------------- hình hiển thị
    def _appearance_group(self) -> QGroupBox:
        g = QGroupBox("Hình chữ ký trên trang")
        f = QFormLayout(g)
        self.visible = QCheckBox("Hiển thị chữ ký trên trang")
        self.visible.setChecked(True)
        self.visible.toggled.connect(self._on_visible)
        f.addRow(self.visible)
        self.sig_image = QComboBox()
        self.sig_image.addItem("(Không dùng ảnh chữ ký)", None)
        for s in self.sig_store.list():
            self.sig_image.addItem(icon("signature"), s.name, str(s.path))
        self.show_name = QCheckBox("Tên người ký")
        self.show_date = QCheckBox("Ngày giờ ký")
        self.show_reason = QCheckBox("Lý do")
        self.show_loc = QCheckBox("Nơi ký")
        for c in (self.show_name, self.show_date, self.show_reason):
            c.setChecked(True)
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("Dòng thêm, vd chức vụ")
        self.color = QComboBox()
        for name, rgb in TEXT_COLORS:
            pm = QPixmap(14, 14)
            pm.fill(QColor(*rgb))
            self.color.addItem(QIcon(pm), name, rgb)
        f.addRow("Ảnh chữ ký:", self.sig_image)
        checks = QHBoxLayout()
        for c in (self.show_name, self.show_date, self.show_reason, self.show_loc):
            checks.addWidget(c)
        f.addRow("Hiện:", checks)
        f.addRow("Dòng thêm:", self.extra)
        f.addRow("Màu chữ:", self.color)
        self._appearance_widgets = [self.sig_image, self.show_name, self.show_date,
                                    self.show_reason, self.show_loc, self.extra, self.color]
        for w_ in (self.sig_image, self.color):
            w_.currentIndexChanged.connect(self._refresh_preview)
        for c in (self.show_name, self.show_date, self.show_reason, self.show_loc):
            c.toggled.connect(self._refresh_preview)
        self.extra.textChanged.connect(self._refresh_preview)
        return g

    def _preview_group(self) -> QGroupBox:
        g = QGroupBox("Xem trước")
        v = QVBoxLayout(g)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(110)
        v.addWidget(self.preview)
        return g

    def _on_visible(self, *_a) -> None:
        on = self.visible.isChecked()
        for w_ in self._appearance_widgets:
            w_.setEnabled(on)
        self.bb.button(QDialogButtonBox.Ok).setText("Chọn vị trí và ký…" if on else "Ký (ẩn)")
        self._refresh_preview()

    def appearance(self) -> ds.Appearance:
        return ds.Appearance(
            visible=self.visible.isChecked(),
            image_path=self.sig_image.currentData(),
            show_name=self.show_name.isChecked(),
            show_date=self.show_date.isChecked(),
            show_reason=self.show_reason.isChecked(),
            show_location=self.show_loc.isChecked(),
            extra_text=self.extra.text(),
            color=tuple(self.color.currentData() or (200, 20, 20)),
        )

    def preview_pixmap(self, box=ds.DEFAULT_BOX) -> QPixmap:
        name = self._cert.subject_cn if self._cert else "Tên người ký"
        img = ds.build_appearance_image(self.appearance(), box[0], box[1], name, datetime.now(),
                                        self.reason.currentText(), self.location.text())
        return pil_to_qpixmap(img)

    def _refresh_preview(self, *_a) -> None:
        if not hasattr(self, "preview"):
            return
        if not self.visible.isChecked():
            self.preview.setText("<i>Chữ ký ẩn: không hiện trên trang, chỉ xem được khi kiểm tra chữ ký số.</i>")
            return
        pm = self.preview_pixmap().scaledToHeight(100, Qt.SmoothTransformation)
        bg = QPixmap(pm.size())
        bg.fill(Qt.white)
        p = QPainter(bg)
        p.setPen(QColor(203, 213, 225))
        p.drawRect(0, 0, bg.width() - 1, bg.height() - 1)
        p.drawPixmap(0, 0, pm)
        p.end()
        self.preview.setPixmap(bg)

    # ---------------------------------------------------------- lưu / đọc
    def _load_settings(self) -> None:
        s = self.settings
        kind = s.value("dsign/kind", "pfx")
        (self.r_token if kind == "pkcs11" else self.r_pfx).setChecked(True)
        self.pfx_path.setText(s.value("dsign/pfx", ""))
        lib = s.value("dsign/lib", "")
        if lib:
            self.lib.setCurrentText(lib)
        self.reason.setCurrentText(s.value("dsign/reason", REASONS[0]))
        self.location.setText(s.value("dsign/location", ""))
        self.contact.setText(s.value("dsign/contact", ""))
        self.use_tsa.setChecked(s.value("dsign/use_tsa", "false") == "true")
        self.tsa.setText(s.value("dsign/tsa", ds.DEFAULT_TSA))
        self.tsa.setEnabled(self.use_tsa.isChecked())
        self.visible.setChecked(s.value("dsign/visible", "true") == "true")
        img = s.value("dsign/image", "")
        i = self.sig_image.findData(img) if img else -1
        if i >= 0:
            self.sig_image.setCurrentIndex(i)
        self.show_loc.setChecked(s.value("dsign/show_loc", "false") == "true")
        self.extra.setText(s.value("dsign/extra", ""))
        ci = int(s.value("dsign/color", 0))
        if 0 <= ci < self.color.count():
            self.color.setCurrentIndex(ci)

    def _save_settings(self) -> None:
        # KHÔNG lưu mật khẩu / mã PIN
        s = self.settings
        s.setValue("dsign/kind", "pkcs11" if self.r_token.isChecked() else "pfx")
        s.setValue("dsign/pfx", self.pfx_path.text())
        s.setValue("dsign/lib", self.lib.currentText())
        s.setValue("dsign/reason", self.reason.currentText())
        s.setValue("dsign/location", self.location.text())
        s.setValue("dsign/contact", self.contact.text())
        s.setValue("dsign/use_tsa", "true" if self.use_tsa.isChecked() else "false")
        s.setValue("dsign/tsa", self.tsa.text())
        s.setValue("dsign/visible", "true" if self.visible.isChecked() else "false")
        s.setValue("dsign/image", self.sig_image.currentData() or "")
        s.setValue("dsign/show_loc", "true" if self.show_loc.isChecked() else "false")
        s.setValue("dsign/extra", self.extra.text())
        s.setValue("dsign/color", self.color.currentIndex())

    def _accept(self) -> None:
        if self.r_pfx.isChecked():
            if not self._check_pfx():
                QMessageBox.warning(self, "Chứng thư", "Chọn file chứng thư và nhập đúng mật khẩu.")
                return
            spec = ds.SignerSpec(kind="pfx", pfx_path=self.pfx_path.text(),
                                 password=self.pfx_pw.text(), signer_name=self._cert.subject_cn)
        else:
            i = self.token_cert.currentIndex()
            if not (0 <= i < len(self._token_certs)):
                QMessageBox.warning(self, "USB token", "Bấm \"Đọc token\" rồi chọn chứng thư.")
                return
            t = self._token_certs[i]
            spec = ds.SignerSpec(kind="pkcs11", lib_path=self.lib.currentText().strip(),
                                 password=self.pin.text(), token_label=t.token_label,
                                 cert_id=t.cert_id, cert_label=t.cert_label,
                                 signer_name=t.info.subject_cn)
        if not self._cert.valid_now and QMessageBox.question(
                self, "Chứng thư hết hiệu lực",
                "Chứng thư đã hết hạn hoặc chưa có hiệu lực. Chữ ký sẽ bị đánh giá là không hợp lệ.\n"
                "Vẫn ký?") != QMessageBox.Yes:
            return
        self.spec = spec
        self.opts = ds.SignOptions(
            appearance=self.appearance(),
            reason=self.reason.currentText().strip(),
            location=self.location.text().strip(),
            contact=self.contact.text().strip(),
            tsa_url=self.tsa.text().strip() if self.use_tsa.isChecked() else "",
        )
        self._save_settings()
        self.accept()


# ------------------------------------------------------- kết quả kiểm tra
class VerifyResultDialog(QDialog):
    goToSignature = Signal(int, object)      # trang, rect
    rootsChanged = Signal()

    _MARK = {"ok": ("✔", QColor(22, 101, 52)), "warn": ("⚠", QColor(180, 83, 9)),
             "bad": ("✖", QColor(185, 28, 28))}

    def __init__(self, path: str, results: list[ds.SignatureStatus], trust_dir: str,
                 parent=None) -> None:
        super().__init__(parent)
        self.results = results
        self.trust_dir = trust_dir
        self.setWindowTitle(f"Chữ ký số – {Path(path).name}")
        self.setWindowIcon(icon("verify"))
        self.resize(860, 560)
        lay = QVBoxLayout(self)
        if not results:
            lay.addWidget(QLabel("Tài liệu không có chữ ký số."))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Người ký", "Thời gian ký", "Cấp bởi", "Kết luận"])
        self.tree.setRootIsDecorated(False)
        for i, r in enumerate(results):
            mark, color = self._MARK[r.level]
            it = QTreeWidgetItem([mark, r.signer, r.signing_time, r.issuer, r.verdict])
            it.setForeground(0, color)
            it.setForeground(4, color)
            it.setData(0, Qt.UserRole, i)
            self.tree.addTopLevelItem(it)
        for col, w in enumerate((30, 200, 140, 170, 300)):
            self.tree.setColumnWidth(col, w)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.details)
        split.setSizes([200, 300])
        lay.addWidget(split, 1)
        self.tree.currentItemChanged.connect(self._show)

        note = QLabel("<i>⚠ \"Chưa xác minh tin cậy\" thường do máy chưa có chứng thư gốc của "
                      "nhà cung cấp (vd Root CA quốc gia). Thêm file chứng thư gốc (.cer/.crt) "
                      "để xác minh.</i>")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        b_go = QPushButton("Đến vị trí chữ ký")
        b_go.clicked.connect(self._go)
        b_root = QPushButton(icon("certificate"), "Thêm chứng thư gốc tin cậy…")
        b_root.clicked.connect(self._add_root)
        b_close = QPushButton("Đóng")
        b_close.clicked.connect(self.accept)
        row.addWidget(b_go)
        row.addWidget(b_root)
        row.addStretch()
        row.addWidget(b_close)
        lay.addLayout(row)
        if results:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _current(self) -> ds.SignatureStatus | None:
        it = self.tree.currentItem()
        return self.results[it.data(0, Qt.UserRole)] if it else None

    def _show(self, *_a) -> None:
        r = self._current()
        if r is None:
            return
        yn = lambda b: "Có" if b else "KHÔNG"  # noqa: E731
        head = (f"Trường chữ ký: {r.field_name}\n"
                f"Người ký: {r.signer}\nCấp bởi: {r.issuer}\nThời gian ký: {r.signing_time}"
                f"{' (dấu thời gian TSA)' if r.timestamped else ' (giờ máy người ký)'}\n"
                f"Nội dung nguyên vẹn: {yn(r.intact)}\nChữ ký mật mã hợp lệ: {yn(r.valid)}\n"
                f"Chứng thư tin cậy: {yn(r.trusted)}\n"
                f"Bao phủ toàn bộ file: {yn(r.covers_whole_file)}"
                f"{' – thay đổi sau khi ký: ' + r.modified_after if r.modified_after else ''}\n"
                f"\nKẾT LUẬN: {r.verdict}\n\n{'-' * 60}\nChi tiết kỹ thuật (pyHanko):\n")
        self.details.setPlainText(head + r.details)

    def _go(self) -> None:
        r = self._current()
        if r and r.page is not None:
            self.goToSignature.emit(r.page, r.rect)
        elif r:
            QMessageBox.information(self, "Chữ ký ẩn", "Chữ ký này không hiển thị trên trang.")

    def _add_root(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn chứng thư gốc tin cậy", "",
                                                "Chứng thư (*.cer *.crt *.pem *.der)")
        if not files:
            return
        Path(self.trust_dir).mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.copy2(f, Path(self.trust_dir) / Path(f).name)
        QMessageBox.information(self, "Đã thêm", f"Đã thêm {len(files)} chứng thư gốc. Kiểm tra lại…")
        self.rootsChanged.emit()
        self.accept()
