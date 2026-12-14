"""Nơi lưu thiết lập của ứng dụng (Registry trên Windows).

PDFSTUDIO_SETTINGS_INI=<đường dẫn .ini> → lưu vào file riêng; bộ kiểm thử dùng cách này để
không ghi tệp tạm vào danh sách "Tệp mở gần đây" của người dùng.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QSettings


def app_settings() -> QSettings:
    ini = os.environ.get("PDFSTUDIO_SETTINGS_INI")
    if ini:
        return QSettings(ini, QSettings.IniFormat)
    return QSettings("PDFStudio", "PDFStudio")
