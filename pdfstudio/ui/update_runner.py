"""Tiến trình cập nhật riêng: chạy SAU KHI PDF Studio đã đóng hoàn toàn.

PDFStudio.exe --update <tệp thông tin bản phát hành .json> --wait-pid <pid cửa sổ cũ>

1. Chờ cửa sổ PDF Studio cũ thoát hẳn (đã hỏi lưu tài liệu trước khi đóng).
2. Tải bộ cài, đối chiếu SHA-256 (có thanh tiến trình, huỷ được).
3. Tắt mọi tiến trình PDFStudio.exe còn lại của người dùng (tiến trình vẽ, theo dõi máy in…).
4. Chạy bộ cài im lặng rồi thoát; bộ cài cài đè và tự mở lại PDF Studio.
Trong lúc cập nhật, mở PDF Studio lần nữa chỉ đưa cửa sổ cập nhật lên trước.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QVBoxLayout)

from ..core import updater


# ------------------------------------------------------------------ phía cửa sổ chính
def write_release(rel: updater.Release, folder: str | os.PathLike) -> str:
    Path(folder).mkdir(parents=True, exist_ok=True)
    f = Path(folder) / "release.json"
    f.write_text(json.dumps(asdict(rel), ensure_ascii=False), encoding="utf-8")
    return str(f)


def read_release(path: str) -> updater.Release:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return updater.Release(**{k: v for k, v in data.items()
                              if k in updater.Release.__dataclass_fields__})


def spawn_updater(rel: updater.Release, temp_dir: str) -> None:
    """Gọi từ cửa sổ chính ngay trước khi thoát."""
    info = write_release(rel, temp_dir)
    exe = sys.executable
    args = [exe, "--update", info, "--wait-pid", str(os.getpid())]
    if not getattr(sys, "frozen", False):                 # chạy từ mã nguồn (thử nghiệm)
        args.insert(1, str(Path(__file__).resolve().parents[2] / "main.py"))
    flags = 0
    if sys.platform.startswith("win"):
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, creationflags=flags, close_fds=True)  # noqa: S603


# ------------------------------------------------------------------ tiện ích hệ thống
def wait_pid(pid: int, timeout_s: float = 60) -> bool:
    """Chờ tiến trình pid thoát. True nếu đã thoát."""
    if pid <= 0:
        return True
    if sys.platform.startswith("win"):
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x00100000, False, pid)              # SYNCHRONIZE
        if not h:
            return True                                           # không còn tiến trình
        try:
            return k32.WaitForSingleObject(h, int(timeout_s * 1000)) == 0
        finally:
            k32.CloseHandle(h)
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def kill_other_instances() -> None:
    """Tắt mọi PDFStudio.exe khác của người dùng hiện tại (trừ chính tiến trình này)."""
    if not (sys.platform.startswith("win") and getattr(sys, "frozen", False)):
        return
    exe = Path(sys.executable).name
    user = os.environ.get("USERNAME", "")
    cmd = ["taskkill", "/F", "/FI", f"IMAGENAME eq {exe}", "/FI", f"PID ne {os.getpid()}"]
    if user:
        cmd += ["/FI", f"USERNAME eq {user}"]
    subprocess.run(cmd, capture_output=True, creationflags=0x08000000, check=False)  # noqa: S603


def relaunch_app() -> None:
    if getattr(sys, "frozen", False):
        flags = 0x00000008 if sys.platform.startswith("win") else 0      # DETACHED_PROCESS
        subprocess.Popen([sys.executable], creationflags=flags, close_fds=True)  # noqa: S603


# ------------------------------------------------------------------ cửa sổ cập nhật
class _Download(QThread):
    progress = Signal(int, int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, rel: updater.Release, dest: str) -> None:
        super().__init__()
        self.rel, self.dest = rel, dest
        self.cancel = False

    def run(self) -> None:
        try:
            path = updater.download(self.rel, self.dest,
                                    progress=lambda i, n, m: self.progress.emit(i, n, m),
                                    cancelled=lambda: self.cancel)
            self.done.emit(path)
        except InterruptedError:
            self.failed.emit("")
        except Exception as e:  # noqa: BLE001
            self.failed.emit(str(e))


class UpdateWindow(QDialog):
    def __init__(self, rel: updater.Release, wait_for: int, dest: str) -> None:
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.rel, self.wait_for, self.dest = rel, wait_for, dest
        self.installed = False
        self.setWindowTitle(f"Cập nhật PDF Studio {rel.version}")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        self.title = QLabel(f"<b>Đang cập nhật PDF Studio lên phiên bản {rel.version}</b>")
        lay.addWidget(self.title)
        self.status = QLabel("Đang chờ PDF Studio đóng hẳn…")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        lay.addWidget(self.bar)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn = QPushButton("Huỷ")
        self.btn.clicked.connect(self._cancel)
        row.addWidget(self.btn)
        lay.addLayout(row)
        self.job: _Download | None = None
        QTimer.singleShot(200, self._wait_old)

    def _wait_old(self) -> None:
        if not wait_pid(self.wait_for, 0.05):
            if not hasattr(self, "_t0"):
                self._t0 = time.time()
            if time.time() - self._t0 < 60:
                QTimer.singleShot(250, self._wait_old)
                return
        self._start_download()

    def _start_download(self) -> None:
        self.status.setText("Đang tải bộ cài…")
        self.job = _Download(self.rel, self.dest)
        self.job.progress.connect(self._on_progress)
        self.job.done.connect(self._install)
        self.job.failed.connect(self._failed)
        self.job.start()

    def _on_progress(self, i: int, n: int, msg: str) -> None:
        self.bar.setRange(0, max(n, 1))
        self.bar.setValue(min(i, n))
        self.status.setText(msg)

    def _install(self, path: str) -> None:
        self.job.wait()
        self.status.setText("Đang cài đặt bản mới… PDF Studio sẽ tự mở lại khi xong.")
        self.bar.setRange(0, 0)
        self.btn.setEnabled(False)
        QApplication.processEvents()
        kill_other_instances()
        try:
            updater.launch_installer(path)
        except OSError as e:
            self._failed(f"Không chạy được bộ cài:\n{e}")
            return
        self.installed = True
        QTimer.singleShot(800, self.accept)

    def _failed(self, msg: str) -> None:
        if self.job is not None:
            self.job.wait()
        if not msg:                         # người dùng huỷ
            self.reject()
            return
        box = QMessageBox(QMessageBox.Warning, "Cập nhật thất bại", msg, parent=self)
        retry = box.addButton("Thử lại", QMessageBox.AcceptRole)
        page = box.addButton("Mở trang tải về", QMessageBox.ActionRole)
        box.addButton("Đóng", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is retry:
            self._start_download()
            return
        if box.clickedButton() is page:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(self.rel.page_url))
        self.reject()

    def _cancel(self) -> None:
        if self.job is not None and self.job.isRunning():
            self.job.cancel = True
        else:
            self.reject()

    def closeEvent(self, ev) -> None:
        if self.job is not None and self.job.isRunning():
            self.job.cancel = True
            ev.ignore()
            return
        super().closeEvent(ev)

    def raise_to_front(self, _paths=None) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()


def run_update_mode(argv: list[str]) -> int:
    """Điểm vào của PDFStudio.exe --update …"""
    info = argv[argv.index("--update") + 1]
    pid = int(argv[argv.index("--wait-pid") + 1]) if "--wait-pid" in argv else 0
    app = QApplication.instance() or QApplication(argv)
    app.setStyle("Fusion")
    from .icons import app_icon
    app.setWindowIcon(app_icon())
    rel = read_release(info)
    win = UpdateWindow(rel, pid, str(Path(info).parent))
    from .single_instance import InstanceServer
    server = InstanceServer(win.raise_to_front, app)      # mở PDF Studio lúc này → đưa cửa sổ này lên
    win.show()
    win.exec()
    server.close()
    if not win.installed:
        relaunch_app()                  # huỷ/lỗi: mở lại PDF Studio để người dùng làm tiếp
    return 0
