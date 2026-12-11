"""Chạy tác vụ nặng (OCR, chuyển đổi, so sánh) ở luồng nền để giao diện không bị treo."""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QProgressDialog, QWidget


class _Job(QObject):
    progress = Signal(int, int, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], kwargs: dict) -> None:
        super().__init__()
        self._fn = fn
        self._kwargs = kwargs
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            result = self._fn(
                progress=lambda i, n, msg: self.progress.emit(i, n, msg),
                cancelled=lambda: self._cancel,
                **self._kwargs,
            )
            self.done.emit(result)
        except InterruptedError:
            self.failed.emit("Đã huỷ tác vụ.")
        except Exception as e:  # noqa: BLE001 – báo mọi lỗi cho người dùng
            traceback.print_exc()
            self.failed.emit(f"{type(e).__name__}: {e}")


class TaskRunner(QObject):
    """Chạy fn(progress=..., cancelled=..., **kwargs) trong QThread với hộp tiến trình.

    fn phải nhận hai tham số từ khoá `progress` và `cancelled`.
    """

    def __init__(self, parent: QWidget, title: str, fn: Callable[..., Any],
                 on_done: Callable[[Any], None],
                 on_error: Callable[[str], None] | None = None, **kwargs) -> None:
        super().__init__(parent)
        self._thread = QThread(self)
        self._job = _Job(fn, kwargs)
        self._job.moveToThread(self._thread)

        self._dlg = QProgressDialog(title, "Huỷ", 0, 0, parent)
        self._dlg.setWindowTitle(title)
        self._dlg.setMinimumDuration(300)
        self._dlg.setAutoClose(False)
        self._dlg.setAutoReset(False)
        # Đặt cờ huỷ trực tiếp (luồng nền đang bận nên không nhận được slot xếp hàng)
        self._dlg.canceled.connect(lambda: self._job.cancel())

        self._on_done_cb = on_done
        self._on_error_cb = on_error or (lambda _m: None)
        self._thread.started.connect(self._job.run)
        # Kết nối tới phương thức của QObject ở luồng chính → Qt tự chuyển về luồng giao diện
        self._job.progress.connect(self._on_progress)
        self._job.done.connect(self._on_done)
        self._job.failed.connect(self._on_failed)

    def start(self) -> None:
        self._thread.start()

    def _on_progress(self, i: int, n: int, msg: str) -> None:
        if n > 0:
            self._dlg.setMaximum(n)
            self._dlg.setValue(min(i, n))
        self._dlg.setLabelText(msg)

    def _on_done(self, result: Any) -> None:
        self._finish(self._on_done_cb, result)

    def _on_failed(self, message: str) -> None:
        self._finish(self._on_error_cb, message)

    def _finish(self, callback: Callable[[Any], None], value: Any) -> None:
        self._dlg.close()
        self._thread.quit()
        self._thread.wait()
        try:
            callback(value)
        finally:
            self.deleteLater()


def run_task(parent: QWidget, title: str, fn: Callable[..., Any],
             on_done: Callable[[Any], None],
             on_error: Callable[[str], None] | None = None, **kwargs) -> TaskRunner:
    runner = TaskRunner(parent, title, fn, on_done, on_error, **kwargs)
    runner.start()
    return runner
