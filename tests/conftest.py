"""Thiết lập chung cho bộ kiểm thử."""
import os

import pytest
import tempfile
from pathlib import Path

# Lưu thiết lập vào file .ini tạm thay vì Registry, để kiểm thử không ghi tệp tạm vào
# danh sách "Tệp mở gần đây" và các tuỳ chọn thật của người dùng.
_INI = Path(tempfile.gettempdir()) / f"pdfstudio_test_settings_{os.getpid()}.ini"
os.environ.setdefault("PDFSTUDIO_SETTINGS_INI", str(_INI))
os.environ.setdefault("PDFSTUDIO_NO_UPDATE_CHECK", "1")
os.environ.setdefault("PDFSTUDIO_NO_AUTO_OUTLINE", "1")   # mục lục tự động chạy tiến trình con
os.environ.setdefault("PDFSTUDIO_NO_FONT_SCAN", "1")     # không quét font ở luồng nền khi kiểm thử


def pytest_sessionfinish(session, exitstatus):
    try:
        _INI.unlink()
    except OSError:
        pass


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """Hộp thoại QMessageBox trong kiểm thử (chạy ẩn) sẽ chờ bấm mãi → báo lỗi ngay thay vì treo."""
    try:
        from PySide6.QtWidgets import QMessageBox
    except ImportError:
        yield
        return

    def boom(*args, **_kw):
        text = " | ".join(str(a) for a in args[1:3])
        raise RuntimeError(f"Kiểm thử mở hộp thoại QMessageBox (sẽ treo): {text}")
    for name in ("question", "information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(boom))
    try:   # nút X khi đang mở nhiều tệp: mặc định "đóng toàn bộ" (bài kiểm thử nào cần thì tự đổi)
        from pdfstudio.ui.main_window import MainWindow
        monkeypatch.setattr(MainWindow, "_ask_close_which", lambda self: "all")
    except ImportError:
        pass
    yield
