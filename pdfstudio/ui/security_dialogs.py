"""Hộp thoại menu Bảo mật và hộp thoại Giới thiệu."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QSlider, QSpinBox, QVBoxLayout,
                               QWidget)

from .. import (APP_NAME, AUTHOR_EMAIL, AUTHOR_NAME, AUTHOR_ORG, FEATURES, LICENSE_NAME,
                LICENSE_URL, SOURCE_URL, THIRD_PARTY, __version__)
from ..core import security as sec
from .icons import app_icon, icon


def _bb(dlg: QDialog, ok: str) -> QDialogButtonBox:
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok)
    bb.button(QDialogButtonBox.Cancel).setText("Huỷ")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def _pw_field() -> QLineEdit:
    e = QLineEdit()
    e.setEchoMode(QLineEdit.Password)
    return e


def password_strength(pw: str) -> tuple[str, str]:
    """(nhận xét, màu) – đánh giá đơn giản độ mạnh mật khẩu."""
    if not pw:
        return "", "#64748b"
    kinds = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw),
                 any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw)])
    if len(pw) >= 12 and kinds >= 3:
        return "Mạnh", "#166534"
    if len(pw) >= 8 and kinds >= 2:
        return "Trung bình", "#b45309"
    return "Yếu – nên dùng ≥ 8 ký tự, có chữ hoa, số, ký hiệu", "#b91c1c"


# --------------------------------------------------------- dấu bản quyền
WM_COLORS = [("Xám", (0.55, 0.55, 0.55)), ("Đỏ", (0.8, 0.1, 0.1)), ("Xanh", (0.1, 0.3, 0.75))]


class WatermarkEditor(QWidget):
    """Các ô nhập nội dung dấu bản quyền – dùng lại ở hai hộp thoại."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        f = QFormLayout(self)
        f.setContentsMargins(0, 0, 0, 0)
        self.text = QLineEdit("BẢN QUYỀN – KHÔNG SAO CHÉP")
        self.line2 = QLineEdit()
        self.line2.setPlaceholderText("vd: Gửi Phòng Kế hoạch – 12/12/2026 (không bắt buộc)")
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(5, 60)
        self.opacity.setValue(15)
        self.op_label = QLabel("15%")
        self.opacity.valueChanged.connect(lambda v: self.op_label.setText(f"{v}%"))
        orow = QHBoxLayout()
        orow.addWidget(self.opacity, 1)
        orow.addWidget(self.op_label)
        self.angle = QSpinBox()
        self.angle.setRange(-90, 90)
        self.angle.setValue(45)
        self.angle.setSuffix("°")
        self.color = QComboBox()
        for name, rgb in WM_COLORS:
            self.color.addItem(name, rgb)
        f.addRow("Nội dung:", self.text)
        f.addRow("Dòng phụ:", self.line2)
        f.addRow("Độ đậm:", orow)
        f.addRow("Góc xoay:", self.angle)
        f.addRow("Màu:", self.color)

    def value(self) -> sec.Watermark:
        return sec.Watermark(text=self.text.text(), line2=self.line2.text(),
                             opacity=self.opacity.value() / 100, angle=float(self.angle.value()),
                             color=tuple(self.color.currentData()))


class WatermarkDialog(QDialog):
    def __init__(self, page_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Đóng dấu bản quyền")
        self.setWindowIcon(icon("watermark"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        self.editor = WatermarkEditor()
        lay.addWidget(self.editor)
        f = QFormLayout()
        self.pages = QLineEdit()
        self.pages.setPlaceholderText(f"Để trống = tất cả {page_count} trang")
        f.addRow("Trang:", self.pages)
        lay.addLayout(f)
        note = QLabel("<i>Dấu mờ in chéo giữa trang, hiện cả khi xem và khi in – giúp răn đe và "
                      "truy vết nếu tài liệu bị phát tán. Ctrl+Z để hoàn tác.</i>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_bb(self, "Đóng dấu"))


# ------------------------------------------------------------ đặt mật khẩu
class EncryptDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Đặt mật khẩu và quyền")
        self.setWindowIcon(icon("lock"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)

        g1 = QGroupBox("Mật khẩu mở file")
        f1 = QFormLayout(g1)
        self.use_user = QCheckBox("Yêu cầu mật khẩu khi mở file")
        self.use_user.setChecked(True)
        self.user = _pw_field()
        self.user2 = _pw_field()
        self.user_hint = QLabel()
        f1.addRow(self.use_user)
        f1.addRow("Mật khẩu:", self.user)
        f1.addRow("Nhập lại:", self.user2)
        f1.addRow("", self.user_hint)
        self.use_user.toggled.connect(lambda on: (self.user.setEnabled(on), self.user2.setEnabled(on)))
        self.user.textChanged.connect(lambda t: self._hint(self.user_hint, t))
        lay.addWidget(g1)

        g2 = QGroupBox("Mật khẩu chủ và quyền của người mở file")
        v2 = QVBoxLayout(g2)
        f2 = QFormLayout()
        self.owner = _pw_field()
        self.owner2 = _pw_field()
        self.owner_hint = QLabel()
        self.owner.textChanged.connect(lambda t: self._hint(self.owner_hint, t))
        f2.addRow("Mật khẩu chủ:", self.owner)
        f2.addRow("Nhập lại:", self.owner2)
        f2.addRow("", self.owner_hint)
        v2.addLayout(f2)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Mức bảo vệ:"))
        self.preset = QComboBox()
        self.preset.addItem("Tuỳ chỉnh", None)
        for key, (label, _allowed) in sec.PRESETS.items():
            self.preset.addItem(label, key)
        prow.addWidget(self.preset, 1)
        v2.addLayout(prow)
        v2.addWidget(QLabel("Người mở bằng mật khẩu mở file (hoặc không mật khẩu) được phép:"))
        grid = QGridLayout()
        self.perm_boxes: dict[str, QCheckBox] = {}
        for i, (key, (_flag, label)) in enumerate(sec.PERMISSIONS.items()):
            cb = QCheckBox(label)
            cb.setChecked(key in ("print", "print_hq", "accessibility"))
            self.perm_boxes[key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        v2.addLayout(grid)
        lay.addWidget(g2)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        for cb in self.perm_boxes.values():
            cb.toggled.connect(self._sync_preset)
        self.preset.setCurrentIndex(self.preset.findData("no_edit"))

        g3 = QGroupBox("Bảo vệ tăng cường (không phụ thuộc phần mềm đọc PDF)")
        v3 = QVBoxLayout(g3)
        self.use_wm = QCheckBox("Đóng dấu bản quyền (chữ mờ chéo trang)")
        self.wm = WatermarkEditor()
        self.wm.setEnabled(False)
        self.use_wm.toggled.connect(self.wm.setEnabled)
        v3.addWidget(self.use_wm)
        v3.addWidget(self.wm)
        rrow = QHBoxLayout()
        self.use_raster = QCheckBox("Chuyển mọi trang thành ảnh – chống sao chép, sửa chữ triệt để")
        self.raster_dpi = QSpinBox()
        self.raster_dpi.setRange(72, 300)
        self.raster_dpi.setValue(150)
        self.raster_dpi.setSuffix(" DPI")
        self.raster_dpi.setEnabled(False)
        self.use_raster.toggled.connect(self.raster_dpi.setEnabled)
        rrow.addWidget(self.use_raster, 1)
        rrow.addWidget(self.raster_dpi)
        v3.addLayout(rrow)
        rnote = QLabel("<i>Trang thành ảnh: không còn chữ để chọn, chép, tìm; file nặng hơn. "
                       "Dấu bản quyền được in chìm vào ảnh nên rất khó xoá.</i>")
        rnote.setWordWrap(True)
        v3.addWidget(rnote)
        lay.addWidget(g3)

        note = QLabel("Mã hoá <b>AES-256</b>. Mật khẩu chủ dùng để gỡ bảo mật hoặc đổi quyền – "
                      "<b>hãy ghi nhớ</b>: mất mật khẩu thì không khôi phục được. Giới hạn in/sao chép/"
                      "sửa được Adobe Acrobat, Foxit, trình duyệt… tuân thủ, nhưng không ngăn được chụp "
                      "màn hình. Ứng dụng không lưu mật khẩu.")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_bb(self, "Lưu bản bảo mật…"))

    def _apply_preset(self, *_a) -> None:
        key = self.preset.currentData()
        if key is None:
            return
        allowed = sec.PRESETS[key][1]
        self._syncing = True
        for k, cb in self.perm_boxes.items():
            cb.setChecked(k in allowed)
        self._syncing = False

    def _sync_preset(self, *_a) -> None:
        if getattr(self, "_syncing", False):
            return
        current = self.allowed
        for i in range(1, self.preset.count()):
            if sec.PRESETS[self.preset.itemData(i)][1] == current:
                self.preset.blockSignals(True)
                self.preset.setCurrentIndex(i)
                self.preset.blockSignals(False)
                return
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(0)
        self.preset.blockSignals(False)

    @property
    def watermark(self) -> sec.Watermark | None:
        return self.wm.value() if self.use_wm.isChecked() else None

    @property
    def rasterize_dpi(self) -> int | None:
        return self.raster_dpi.value() if self.use_raster.isChecked() else None

    @staticmethod
    def _hint(label: QLabel, pw: str) -> None:
        text, color = password_strength(pw)
        label.setText(f"<span style='color:{color}'>{text}</span>")

    def accept(self) -> None:
        if self.use_user.isChecked():
            if not self.user.text():
                QMessageBox.warning(self, "Thiếu mật khẩu", "Nhập mật khẩu mở file, hoặc bỏ chọn ô yêu cầu.")
                return
            if self.user.text() != self.user2.text():
                QMessageBox.warning(self, "Không khớp", "Hai lần nhập mật khẩu mở file không giống nhau.")
                return
        if not self.owner.text() or self.owner.text() != self.owner2.text():
            QMessageBox.warning(self, "Mật khẩu chủ", "Nhập mật khẩu chủ và nhập lại giống nhau.")
            return
        if self.use_user.isChecked() and self.user.text() == self.owner.text():
            QMessageBox.warning(self, "Mật khẩu chủ", "Mật khẩu chủ phải khác mật khẩu mở file.")
            return
        if self.use_wm.isChecked() and not self.wm.text.text().strip():
            QMessageBox.warning(self, "Dấu bản quyền", "Nhập nội dung dấu bản quyền.")
            return
        super().accept()

    @property
    def user_password(self) -> str:
        return self.user.text() if self.use_user.isChecked() else ""

    @property
    def owner_password(self) -> str:
        return self.owner.text()

    @property
    def allowed(self) -> set[str]:
        return {k for k, cb in self.perm_boxes.items() if cb.isChecked()}


# ------------------------------------------------------- tìm thông tin cần che
class RedactSearchDialog(QDialog):
    def __init__(self, page_count: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tìm và đánh dấu thông tin cần che")
        self.setWindowIcon(icon("redact_find"))
        self.setMinimumWidth(500)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        self.text = QLineEdit()
        self.text.setPlaceholderText("vd: Nguyễn Văn A")
        f.addRow("Cụm từ:", self.text)
        lay.addLayout(f)
        g = QGroupBox("Mẫu thông tin cá nhân")
        v = QVBoxLayout(g)
        self.pattern_boxes: dict[str, QCheckBox] = {}
        for key, (label, _rx) in sec.PATTERNS.items():
            cb = QCheckBox(label)
            self.pattern_boxes[key] = cb
            v.addWidget(cb)
        lay.addWidget(g)
        f2 = QFormLayout()
        self.regex = QLineEdit()
        self.regex.setPlaceholderText(r"Biểu thức chính quy (nâng cao), vd: HĐ-\d{4}")
        self.pages = QLineEdit()
        self.pages.setPlaceholderText(f"Để trống = tất cả {page_count} trang; vd 1-3, 7")
        f2.addRow("Biểu thức:", self.regex)
        f2.addRow("Trang:", self.pages)
        lay.addLayout(f2)
        note = QLabel("<i>Bước này chỉ <b>đánh dấu</b> (khung đỏ). Xem lại, bấm công cụ Xoá để bỏ "
                      "vùng đánh dấu nhầm, rồi dùng <b>Áp dụng che vĩnh viễn</b>.</i>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_bb(self, "Tìm và đánh dấu"))

    @property
    def patterns(self) -> list[str]:
        return [k for k, cb in self.pattern_boxes.items() if cb.isChecked()]


# -------------------------------------------------------- xoá thông tin ẩn
class ScrubDialog(QDialog):
    DEFAULTS = {"metadata", "xml_metadata", "embedded_files", "attached_files", "javascript",
                "thumbnails"}

    def __init__(self, info: sec.SecurityInfo, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Xoá thông tin ẩn")
        self.setWindowIcon(icon("scrub"))
        lay = QVBoxLayout(self)
        found = []
        if info.metadata:
            found.append("thông tin tài liệu: " + ", ".join(f"{k}={v}" for k, v in list(info.metadata.items())[:4]))
        if info.embedded_files:
            found.append(f"{info.embedded_files} tệp đính kèm")
        if info.has_javascript:
            found.append("mã JavaScript")
        lab = QLabel("Tìm thấy: " + ("; ".join(found) if found else "không có thông tin ẩn đáng kể."))
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.boxes: dict[str, QCheckBox] = {}
        for key, label in sec.SCRUB_OPTIONS.items():
            cb = QCheckBox(label)
            cb.setChecked(key in self.DEFAULTS)
            self.boxes[key] = cb
            lay.addWidget(cb)
        note = QLabel("<i>Nên chạy trước khi gửi file ra ngoài. Thay đổi có hiệu lực khi lưu; "
                      "Ctrl+Z để hoàn tác.</i>")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(_bb(self, "Xoá"))

    @property
    def options(self) -> set[str]:
        return {k for k, cb in self.boxes.items() if cb.isChecked()}


# ------------------------------------------------------ thông tin bảo mật
class SecurityInfoDialog(QDialog):
    def __init__(self, info: sec.SecurityInfo, file_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Thông tin bảo mật – {file_name}")
        self.setWindowIcon(icon("shield_info"))
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        yes, no = "<span style='color:#166534'>✔</span>", "<span style='color:#b91c1c'>✖</span>"
        rows = [
            ("Mã hoá", info.method),
            ("Cần mật khẩu khi mở", "Có" if info.needs_password else "Không"),
            ("Quyền hiện tại", "Toàn quyền (chủ)" if info.owner_access else "Bị giới hạn"),
        ]
        f = QFormLayout()
        for k, v in rows:
            f.addRow(f"<b>{k}:</b>", QLabel(v))
        lay.addLayout(f)
        g = QGroupBox("Quyền được phép")
        grid = QGridLayout(g)
        for i, (key, (_flag, label)) in enumerate(sec.PERMISSIONS.items()):
            grid.addWidget(QLabel(f"{yes if info.permissions[key] else no} {label}"), i // 2, i % 2)
        lay.addWidget(g)
        g2 = QGroupBox("Thông tin có thể lộ khi chia sẻ")
        v = QVBoxLayout(g2)
        meta = "\n".join(f"{k}: {val}" for k, val in info.metadata.items()) or "(trống)"
        t = QPlainTextEdit(
            f"Thông tin tài liệu:\n{meta}\n\nTệp đính kèm: {info.embedded_files}\n"
            f"JavaScript: {'có' if info.has_javascript else 'không'}\n"
            f"Chú thích: {info.annotations}\nVùng đang chờ che: {info.pending_redactions}")
        t.setReadOnly(True)
        t.setMinimumHeight(150)
        v.addWidget(t)
        lay.addWidget(g2)
        row = QHBoxLayout()
        row.addStretch()
        b = QPushButton("Đóng")
        b.clicked.connect(self.accept)
        row.addWidget(b)
        lay.addLayout(row)


# ---------------------------------------------------------------- giới thiệu
class AboutDialog(QDialog):
    def __init__(self, parent=None, extra: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Giới thiệu {APP_NAME}")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(72, 72))
        head.addWidget(logo, 0, Qt.AlignTop)
        title = QLabel(f"<div style='font-size:20px;font-weight:600'>{APP_NAME}</div>"
                       f"<div style='color:#64748b'>Phiên bản {__version__}</div>"
                       "<div style='margin-top:6px'>Đọc, chỉnh sửa, ký, bảo mật và chuyển đổi PDF – "
                       "hỗ trợ đầy đủ tiếng Việt.</div>")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        lay.addLayout(head)

        feats = QLabel("<b>Chức năng chính</b><ul style='margin-left:-20px'>"
                       + "".join(f"<li>{f}</li>" for f in FEATURES) + "</ul>")
        feats.setWordWrap(True)
        lay.addWidget(feats)

        g = QGroupBox("Tác giả")
        v = QVBoxLayout(g)
        author = QLabel(
            f"Ứng dụng được phát triển bởi <b>{AUTHOR_NAME}</b> ({AUTHOR_ORG}) và Trợ lý AI Claude. "
            "Mọi ý kiến đóng góp xin vui lòng liên hệ với tác giả theo địa chỉ Email: "
            f"<a href='mailto:{AUTHOR_EMAIL}?subject={APP_NAME}%20{__version__}%20-%20G%C3%B3p%20%C3%BD'>"
            f"{AUTHOR_EMAIL}</a>")
        author.setWordWrap(True)
        author.setOpenExternalLinks(True)
        author.setTextInteractionFlags(Qt.TextBrowserInteraction)
        v.addWidget(author)
        lay.addWidget(g)

        g = QGroupBox("Giấy phép mã nguồn mở")
        v = QVBoxLayout(g)
        lic = QLabel(
            f"{APP_NAME} là <b>phần mềm miễn phí, mã nguồn mở</b>, phát hành theo giấy phép "
            f"<a href='{LICENSE_URL}'>{LICENSE_NAME}</a>. Bạn được tự do dùng (kể cả trong cơ quan, "
            "doanh nghiệp), sao chép, sửa đổi và phân phối lại, với điều kiện bản phân phối lại "
            "cũng công khai mã nguồn theo cùng giấy phép.<br>"
            f"Mã nguồn: <a href='{SOURCE_URL}'>{SOURCE_URL.replace('https://', '')}</a><br>"
            "<span style='color:#64748b'>Phần mềm được cung cấp \"nguyên trạng\", không kèm bất kỳ "
            "bảo đảm nào (xem điều 15–16 của giấy phép).</span>")
        lic.setWordWrap(True)
        lic.setOpenExternalLinks(True)
        lic.setTextInteractionFlags(Qt.TextBrowserInteraction)
        v.addWidget(lic)
        btns = QHBoxLayout()
        b_lic = QPushButton("Xem toàn văn giấy phép…")
        b_lic.clicked.connect(lambda: LicenseDialog(self).exec())
        b_3rd = QPushButton("Thư viện mã nguồn mở…")
        b_3rd.clicked.connect(self._third_party)
        btns.addWidget(b_lic)
        btns.addWidget(b_3rd)
        btns.addStretch()
        v.addLayout(btns)
        lay.addWidget(g)

        if extra:
            small = QLabel(f"<span style='color:#64748b;font-size:11px'>{extra}</span>")
            small.setWordWrap(True)
            lay.addWidget(small)
        row = QHBoxLayout()
        row.addStretch()
        b = QPushButton("Đóng")
        b.setDefault(True)
        b.clicked.connect(self.accept)
        row.addWidget(b)
        lay.addLayout(row)


    def _third_party(self) -> None:
        rows = "".join(f"<tr><td>{n}</td><td style='padding-left:16px'>{lc}</td></tr>"
                       for n, lc in THIRD_PARTY)
        QMessageBox.information(
            self, "Thư viện mã nguồn mở",
            f"<p>{APP_NAME} được xây dựng trên các thư viện mã nguồn mở sau:</p>"
            f"<table>{rows}</table><p>Xin cảm ơn các tác giả và cộng đồng phát triển.</p>")


class LicenseDialog(QDialog):
    """Hiện toàn văn file LICENSE đóng gói kèm ứng dụng."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from ..resources import license_path

        self.setWindowTitle("Giấy phép – " + LICENSE_NAME)
        self.resize(720, 640)
        lay = QVBoxLayout(self)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        path = license_path()
        if path is not None:
            text.setPlainText(path.read_text(encoding="utf-8", errors="replace"))
            f = text.font()
            f.setFamily("Consolas")
            text.setFont(f)
        else:
            text.setPlainText(f"Không tìm thấy file LICENSE. Xem toàn văn tại:\n{LICENSE_URL}")
        lay.addWidget(text)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Đóng")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


# ------------------------------------------------- ứng dụng mặc định cho PDF
class DefaultAppDialog(QDialog):
    """Đăng ký PDF Studio với Windows và mở trang chọn ứng dụng mặc định."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from .. import winassoc
        self.wa = winassoc
        self.setWindowTitle("Đặt PDF Studio làm ứng dụng mặc định cho PDF")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        self.state = QLabel()
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        steps = QLabel(
            "<b>Cách làm</b><ol style='margin-left:-20px'>"
            "<li>Bấm <b>Đăng ký và mở cài đặt Windows</b>.</li>"
            "<li>Windows 11: trong trang <i>PDF Studio</i> vừa mở, bấm ô <b>.pdf</b> → chọn "
            "<b>PDF Studio</b> → <b>Set default</b>.<br>"
            "Windows 10: <i>Choose default apps by file type</i> → dòng <b>.pdf</b> → chọn PDF Studio.</li>"
            "<li>Từ đó, nhấp đúp file PDF sẽ mở trong PDF Studio; nhiều file mở thành nhiều thẻ "
            "trong cùng một cửa sổ.</li></ol>"
            "<i>Windows không cho phần mềm tự đặt mình làm mặc định – bước chọn cuối cùng "
            "do bạn bấm. Nếu di chuyển thư mục cài đặt, hãy đăng ký lại.</i>")
        steps.setWordWrap(True)
        lay.addWidget(steps)
        row = QHBoxLayout()
        self.b_reg = QPushButton(icon("open"), "Đăng ký và mở cài đặt Windows")
        self.b_reg.setDefault(True)
        self.b_unreg = QPushButton("Gỡ đăng ký")
        b_close = QPushButton("Đóng")
        self.b_reg.clicked.connect(self._register)
        self.b_unreg.clicked.connect(self._unregister)
        b_close.clicked.connect(self.accept)
        row.addWidget(self.b_reg)
        row.addWidget(self.b_unreg)
        row.addStretch()
        row.addWidget(b_close)
        lay.addLayout(row)
        self._refresh()

    def _refresh(self) -> None:
        wa = self.wa
        target = wa.launch_target()
        if not target.frozen:
            mode = ("<span style='color:#b45309'>Đang chạy từ mã nguồn: Windows sẽ mở PDF bằng "
                    "<code>pythonw main.py</code>. Nên dùng bản cài đặt PDFStudio.exe.</span><br>")
        else:
            mode = ""
        if wa.is_default():
            st = "<span style='color:#166534'><b>✔ PDF Studio đang là ứng dụng mặc định mở file PDF.</b></span>"
        elif wa.is_registered():
            st = ("<b>PDF Studio đã đăng ký với Windows</b> nhưng chưa phải mặc định "
                  f"(hiện tại: {wa.current_default() or 'chưa xác định'}).")
        else:
            st = "<b>PDF Studio chưa đăng ký với Windows.</b>"
        self.state.setText(mode + st)
        self.b_unreg.setEnabled(wa.is_registered())

    def _register(self) -> None:
        try:
            self.wa.register()
            self.wa.open_default_apps_settings()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Không đăng ký được", str(e))
        self._refresh()

    def _unregister(self) -> None:
        try:
            self.wa.unregister()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Không gỡ được", str(e))
        self._refresh()
