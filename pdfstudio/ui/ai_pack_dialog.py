"""Hộp thoại quản lý gói OCR-AI: xem trạng thái, tải (CPU/GPU), cài từ tệp, gỡ, chạy thử."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout)

from ..core import ai_pack
from .workers import run_task

DEVICES = {"auto": "Tự chọn (dùng GPU nếu gói GPU và card NVIDIA sẵn sàng)",
           "cpu": "Luôn dùng CPU", "cuda": "Luôn dùng GPU NVIDIA (CUDA)"}


def device_setting(settings) -> str:
    v = str(settings.value("ocr_ai/device", "auto"))
    return v if v in DEVICES else "auto"


class AiPackDialog(QDialog):
    """Gói OCR-AI (PaddleOCR + VietOCR) tải và cài riêng, chỉ khi người dùng cần."""

    def __init__(self, settings, parent=None, intro: str = "") -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Gói OCR-AI")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        about = QLabel(
            (intro + "\n\n" if intro else "")
            + "OCR-AI dùng PaddleOCR (dò dòng chữ, nhận bố cục trang) và VietOCR (đọc tiếng Việt) – "
              "chính xác hơn Tesseract với bản scan mờ, nghiêng, chữ nhỏ, bảng không kẻ ô. "
              "Thư viện AI khá nặng nên được đóng gói riêng, chỉ tải khi cần; PDF Studio vẫn "
              "dùng được Tesseract như cũ.")
        about.setWordWrap(True)
        lay.addWidget(about)

        form = QFormLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow("Trạng thái:", self.status)
        self.device = QComboBox()
        for k, v in DEVICES.items():
            self.device.addItem(v, k)
        self.device.setCurrentIndex(list(DEVICES).index(device_setting(settings)))
        self.device.currentIndexChanged.connect(
            lambda _i: self.settings.setValue("ocr_ai/device", self.device.currentData()))
        form.addRow("Thiết bị chạy:", self.device)
        lay.addLayout(form)

        self.gpu_hint = QLabel()
        self.gpu_hint.setWordWrap(True)
        self.gpu_hint.setStyleSheet("color:#64748b")
        lay.addWidget(self.gpu_hint)

        row = QHBoxLayout()
        self.b_cpu = QPushButton(f"Tải gói CPU (~{ai_pack.APPROX_MB['cpu']} MB)")
        self.b_gpu = QPushButton(f"Tải gói GPU NVIDIA (~{ai_pack.APPROX_MB['gpu'] // 100 / 10:g} GB)")
        self.b_file = QPushButton("Cài từ tệp…")
        self.b_test = QPushButton("Chạy thử")
        self.b_remove = QPushButton("Gỡ gói")
        self.b_cpu.clicked.connect(lambda: self.download("cpu"))
        self.b_gpu.clicked.connect(lambda: self.download("gpu"))
        self.b_file.clicked.connect(self.install_file)
        self.b_test.clicked.connect(self.test)
        self.b_remove.clicked.connect(self.remove)
        for b in (self.b_cpu, self.b_gpu, self.b_file, self.b_test, self.b_remove):
            row.addWidget(b)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)
        self.refresh()

    # ------------------------------------------------------------------ trạng thái
    def refresh(self) -> None:
        m = ai_pack.installed()
        if m:
            size = ai_pack.size_on_disk() / 1073741824
            self.status.setText(
                f"✔ Đã cài gói {m.get('flavor', 'cpu').upper()} phiên bản {m.get('version', '?')} "
                f"({m.get('engine', 'PaddleOCR + VietOCR')}), {size:.1f} GB\n{m['root']}")
        else:
            self.status.setText("Chưa cài. Hãy tải gói phù hợp, hoặc “Cài từ tệp…” nếu đã có "
                                "tệp PDFStudio_AI_Pack_….zip (máy không có mạng).")
        nvidia = ai_pack.has_nvidia()
        self.gpu_hint.setText(
            "Phát hiện card NVIDIA – nên dùng gói GPU để nhận dạng nhanh hơn nhiều lần."
            if nvidia else
            "Không thấy card NVIDIA – dùng gói CPU (gói GPU chỉ chạy trên card NVIDIA).")
        self.b_gpu.setDefault(nvidia)
        self.b_cpu.setDefault(not nvidia)
        self.b_test.setEnabled(bool(m))
        self.b_remove.setEnabled(bool(m))
        self.device.setEnabled(bool(m) and m.get("flavor") == "gpu")

    # ------------------------------------------------------------------ thao tác
    def download(self, flavor: str) -> None:
        try:
            rel = ai_pack.latest(flavor)
        except ai_pack.AiPackError as e:
            QMessageBox.warning(self, "Gói OCR-AI", str(e))
            return
        if rel is None:
            QMessageBox.warning(self, "Gói OCR-AI",
                                f"Chưa có gói OCR-AI bản {flavor.upper()} trên trang phát hành.")
            return
        mb = rel.size / 1048576
        if QMessageBox.question(
                self, "Tải gói OCR-AI",
                f"Tải gói OCR-AI {flavor.upper()} phiên bản {rel.version} "
                f"({mb:,.0f} MB, {len(rel.parts)} phần) và cài vào máy?\n"
                "Có thể mất vài chục phút tuỳ tốc độ mạng.") != QMessageBox.Yes:
            return
        self._run("Đang tải gói OCR-AI…", ai_pack.install_release, rel=rel)

    def install_file(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn tệp gói OCR-AI (chọn đủ các phần .001, .002… nếu gói bị chia)", "",
            "Gói OCR-AI (PDFStudio_AI_Pack_*.zip PDFStudio_AI_Pack_*.zip.*);;Tất cả (*.*)")
        if files:
            self._run("Đang cài gói OCR-AI…", ai_pack.install_files, files=files)

    def _run(self, title: str, fn, **kw) -> None:
        def done(m) -> None:
            self.refresh()
            QMessageBox.information(self, "Gói OCR-AI",
                                    f"Đã cài gói OCR-AI {m.get('flavor', '').upper()} "
                                    f"phiên bản {m.get('version', '')}.")

        def fail(msg: str) -> None:
            self.refresh()
            QMessageBox.warning(self, "Gói OCR-AI", msg)
        run_task(self, title, fn, done, fail, **kw)

    def test(self) -> None:
        def job(progress, cancelled, device):
            progress(0, 0, "Đang khởi động bộ máy OCR-AI (lần đầu có thể mất 1–2 phút)…")
            with ai_pack.AiClient.start(device, cancelled=cancelled) as c:
                return c.request("ping", timeout=60).get("device", c.device)

        run_task(self, "Chạy thử OCR-AI…", job,
                 lambda dev: QMessageBox.information(
                     self, "Gói OCR-AI", f"Bộ máy OCR-AI hoạt động tốt (chạy trên {str(dev).upper()})."),
                 lambda m: QMessageBox.warning(self, "Gói OCR-AI", m),
                 device=self.device.currentData())

    def remove(self) -> None:
        if QMessageBox.question(self, "Gỡ gói OCR-AI",
                                "Gỡ gói OCR-AI khỏi máy? (Tesseract vẫn dùng được.)") != QMessageBox.Yes:
            return
        try:
            ai_pack.uninstall()
        except OSError as e:
            QMessageBox.warning(self, "Gói OCR-AI", f"Không gỡ được (đang chạy?): {e}")
        self.refresh()
