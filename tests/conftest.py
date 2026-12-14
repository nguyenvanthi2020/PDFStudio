"""Thiết lập chung cho bộ kiểm thử."""
import os
import tempfile
from pathlib import Path

# Lưu thiết lập vào file .ini tạm thay vì Registry, để kiểm thử không ghi tệp tạm vào
# danh sách "Tệp mở gần đây" và các tuỳ chọn thật của người dùng.
_INI = Path(tempfile.gettempdir()) / f"pdfstudio_test_settings_{os.getpid()}.ini"
os.environ.setdefault("PDFSTUDIO_SETTINGS_INI", str(_INI))
os.environ.setdefault("PDFSTUDIO_NO_UPDATE_CHECK", "1")


def pytest_sessionfinish(session, exitstatus):
    try:
        _INI.unlink()
    except OSError:
        pass
