"""Phía giao diện của tiến trình vẽ trang (xem core/render_worker.py).

RenderService – một tiến trình vẽ dùng chung cho cả ứng dụng; một luồng nhỏ nhận kết quả rồi
chuyển về luồng giao diện qua tín hiệu Qt (luồng này không đụng tới PyMuPDF).
RenderClient  – mỗi thẻ tài liệu một client: đồng bộ nội dung tài liệu (kể cả thay đổi chưa
lưu) sang tiến trình vẽ, gửi yêu cầu vẽ, nhận ảnh.

Nếu không khởi động được tiến trình vẽ (hoặc nó gặp sự cố hai lần), mọi thứ tự quay về vẽ
ngay trong cửa sổ như trước – vẫn dùng được, chỉ có thể chậm hơn với file rất nặng.
"""

from __future__ import annotations

import itertools
import multiprocessing as mp
import os
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QImage

from ..core import layers as layer_ops
from ..core import render_worker

SYNC_DELAY_MS = 600       # gom các chỉnh sửa liên tiếp rồi mới đồng bộ sang tiến trình vẽ
MAX_RESTARTS = 1


class _Receiver(QThread):
    received = Signal(object)
    lost = Signal()

    def __init__(self, conn) -> None:
        super().__init__()
        self.conn = conn

    def run(self) -> None:
        while True:
            try:
                msg = self.conn.recv()
            except (EOFError, OSError):
                self.lost.emit()
                return
            self.received.emit(msg)


class RenderService(QObject):
    message = Signal(object)
    lost = Signal()

    _instance: RenderService | None = None

    @classmethod
    def instance(cls) -> RenderService:
        if cls._instance is None:
            cls._instance = RenderService()
        return cls._instance

    def __init__(self) -> None:
        super().__init__()
        self._proc = None
        self._req = None
        self._recv: _Receiver | None = None
        self._restarts = 0
        self.disabled = os.environ.get("PDFSTUDIO_INPROCESS_RENDER") == "1"

    @property
    def available(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    def ensure_started(self) -> bool:
        if self.available:
            return True
        if self.disabled or self._restarts > MAX_RESTARTS:
            return False
        try:
            ctx = mp.get_context("spawn")
            req_r, req_w = ctx.Pipe(duplex=False)
            resp_r, resp_w = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=render_worker.serve, args=(req_r, resp_w),
                               name="PDFStudio-render", daemon=True)
            proc.start()
            req_r.close()
            resp_w.close()
        except Exception:  # noqa: BLE001 – không tạo được tiến trình: vẽ tại chỗ
            self._restarts = MAX_RESTARTS + 1
            return False
        self._proc, self._req = proc, req_w
        self._recv = _Receiver(resp_r)
        self._recv.received.connect(self.message)
        self._recv.lost.connect(self._on_lost)
        self._recv.start()
        self._restarts += 1
        return True

    def send(self, msg) -> bool:
        if not self.available or self._req is None:
            return False
        try:
            self._req.send(msg)
            return True
        except (OSError, ValueError, BrokenPipeError):
            self._on_lost()
            return False

    def _on_lost(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.is_alive():
                self._proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        self._proc = None
        self._req = None
        self.lost.emit()

    def shutdown(self) -> None:
        if self._proc is None:
            return
        try:
            self._req.send(("quit",))
            self._proc.join(1.5)
            if self._proc.is_alive():
                self._proc.terminate()
        except Exception:  # noqa: BLE001
            pass
        self._proc = None
        self._req = None
        if self._recv is not None:
            self._recv.wait(1000)


_client_ids = itertools.count(1)
_job_ids = itertools.count(1)


class RenderClient(QObject):
    """Cầu nối giữa một PdfDocument và tiến trình vẽ."""

    imageReady = Signal(str, object, object, int, int)   # kênh, nhãn việc, QImage, x, y (px)
    jobsDropped = Signal(str, object)                    # kênh, [nhãn]
    synced = Signal()
    reset = Signal()                                     # mất tiến trình vẽ → vẽ lại tại chỗ

    def __init__(self, pdf, service: RenderService | None = None) -> None:
        super().__init__()
        self.pdf = pdf
        self.service = service or RenderService.instance()
        self.id = next(_client_ids)
        self.key: str | None = None
        self._uid = None
        self._failed_uid = None
        self._sync_no = 0
        self.dirty_pages: set[int] = set()
        self._gens: dict[str, int] = {}
        self._tags: dict[int, tuple[str, object]] = {}
        self._timer = QTimer(self, singleShot=True, interval=SYNC_DELAY_MS)
        self._timer.timeout.connect(self.sync)
        self.service.message.connect(self._on_message)
        self.service.lost.connect(self._on_lost)

    # ------------------------------------------------------------ trạng thái
    def usable(self) -> bool:
        """Có dùng tiến trình vẽ cho tài liệu hiện tại không (tự đồng bộ nếu cần)."""
        if not self.pdf.is_open or self._failed_uid == self.pdf.uid:
            return False
        if not self.service.ensure_started():
            return False
        if self.key is None or self._uid != self.pdf.uid:
            self.sync()
        return self.key is not None

    def note_change(self, page: int | None = None) -> None:
        """Tài liệu vừa thay đổi. page=None: đổi cấu trúc (thêm/xoá/xoay trang…) → đồng bộ ngay;
        page=i: sửa nội dung trang i → trang đó vẽ tại chỗ cho tới khi đồng bộ xong."""
        if self.key is None:
            return
        if page is None:
            self._timer.stop()
            self.sync()
        else:
            self.dirty_pages.add(page)
            self._timer.start()

    def sync(self) -> None:
        self._timer.stop()
        pdf = self.pdf
        if not pdf.is_open:
            self.close()
            return
        if not self.service.ensure_started():
            self.key = None
            return
        try:
            source = self._source()
        except Exception:  # noqa: BLE001
            self.key = None
            return
        self._sync_no += 1
        key = f"{self.id}:{self._sync_no}"
        states = layer_ops.states(pdf.doc)
        if not self.service.send(("open", self.id, key, source, pdf.password, states)):
            self.key = None
            return
        self.key, self._uid = key, pdf.uid
        self.dirty_pages.clear()
        self._tags.clear()
        self.synced.emit()

    def _source(self):
        pdf = self.pdf
        path = pdf.path
        if (path is not None and not pdf.has_changes() and pdf.original_size is not None
                and Path(path).is_file() and Path(path).stat().st_size == pdf.original_size):
            return ("path", str(path))
        return ("bytes", pdf.serialize())

    def send_layers(self) -> None:
        if self.key is not None and self.pdf.is_open:
            self.service.send(("layers", self.id, self.key, layer_ops.states(self.pdf.doc)))
            self._tags.clear()

    def close(self) -> None:
        self._timer.stop()
        if self.key is not None:
            self.service.send(("close", self.id))
        self.key = None
        self._uid = None
        self._tags.clear()

    # ------------------------------------------------------------ yêu cầu vẽ
    def request(self, chan: str, jobs: list[tuple]) -> None:
        """jobs: [(nhãn, trang, tỉ lệ, clip|None, ưu tiên)] – nhãn do bên gọi tự đặt."""
        if self.key is None:
            return
        gen = self._gens.get(chan, 0) + 1
        self._gens[chan] = gen
        wire = []
        for tag, page, scale, clip, prio in jobs:
            jid = next(_job_ids)
            self._tags[jid] = (chan, tag)
            wire.append((jid, page, scale, clip, prio))
        self.service.send(("jobs", (self.id, chan), gen, wire))

    # ------------------------------------------------------------ kết quả
    def _on_message(self, msg) -> None:
        op = msg[0]
        if op == "img":
            _, client, key, jid, x, y, w, h, stride, n, samples = msg
            if client != self.id:
                return
            info = self._tags.pop(jid, None)
            if info is None or key != self.key:
                return
            fmt = QImage.Format_RGB888 if n == 3 else (
                QImage.Format_Grayscale8 if n == 1 else QImage.Format_RGBA8888)
            img = QImage(samples, w, h, stride, fmt).copy()
            self.imageReady.emit(info[0], info[1], img, x, y)
        elif op in ("dropped", "err"):
            if msg[1] != self.id:
                return
            ids = msg[2] if op == "dropped" else [msg[3]]
            by_chan: dict[str, list] = {}
            for jid in ids:
                info = self._tags.pop(jid, None)
                if info is not None:
                    by_chan.setdefault(info[0], []).append(info[1])
            for chan, tags in by_chan.items():
                self.jobsDropped.emit(chan, tags)
        elif op == "openfail":
            if msg[1] == self.id and msg[2] == self.key:
                self.key = None
                self._failed_uid = self._uid            # tiến trình vẽ không mở được → vẽ tại chỗ
                self.reset.emit()

    def _on_lost(self) -> None:
        self.key = None
        self._uid = None
        self._tags.clear()
        self.reset.emit()
