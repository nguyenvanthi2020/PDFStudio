"""Chỉ chạy một cửa sổ PDF Studio: lần mở sau chuyển file cho cửa sổ đang chạy."""

from __future__ import annotations

import sys
from typing import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from ..ipc import decode, encode, server_name


def _allow_foreground() -> None:
    """Cho phép cửa sổ đang chạy tự đưa lên trên cùng (Windows chặn mặc định)."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:  # noqa: BLE001
            pass


def send_to_running(paths: list[str], timeout_ms: int = 800) -> bool:
    """Gửi danh sách file cho bản đang chạy. True = đã có bản chạy và đã nhận."""
    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    _allow_foreground()
    sock.write(encode(paths))
    sock.flush()
    ok = sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """Lắng nghe các lần mở sau; gọi on_files(danh sách đường dẫn)."""

    def __init__(self, on_files: Callable[[list[str]], None], parent=None) -> None:
        super().__init__(parent)
        self._on_files = on_files
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.UserAccessOption)
        name = server_name()
        if not self._server.listen(name):
            QLocalServer.removeServer(name)      # kênh cũ còn sót sau khi bị tắt đột ngột
            self._server.listen(name)
        self._server.newConnection.connect(self._accept)

    def _accept(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            buf = bytearray()

            def read(s=sock, b=buf) -> None:
                b.extend(bytes(s.readAll()))
                if b.endswith(b"\n"):
                    self._on_files(decode(bytes(b)))
                    s.disconnectFromServer()

            sock.readyRead.connect(read)
            sock.disconnected.connect(sock.deleteLater)

    def close(self) -> None:
        """Thôi lắng nghe (để một bản PDF Studio khác dùng được tên kênh)."""
        self._server.close()
