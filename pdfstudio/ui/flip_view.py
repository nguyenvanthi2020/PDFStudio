"""Chế độ đọc kiểu lật trang: một trang hoặc hai trang như quyển sách mở, có hiệu ứng lật.

Phím: → / PageDown / Space / bấm nửa phải: trang sau; ← / PageUp / Backspace / bấm nửa trái:
trang trước; Home / End: đầu / cuối; D: một trang ⇄ hai trang; F11: toàn màn hình; Esc: thoát.
Trang được vẽ ở tiến trình vẽ riêng (như khung xem chính) nên file nặng không làm treo cửa sổ.
"""

from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QLinearGradient, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from ..utils import book_spreads, spread_geometry, spread_index
from .icons import icon

CHAN = "flip"
CACHE_MAX = 14
BAR_H = 44


class _Book(QWidget):
    """Vùng vẽ hai trang và hiệu ứng lật."""

    def __init__(self, owner: FlipView) -> None:
        super().__init__(owner)
        self.o = owner
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor("#3b4252"))
        g.setColorAt(1, QColor("#242933"))
        p.fillRect(self.rect(), g)
        self.o.paint_book(p, self.width(), self.height())
        p.end()

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.LeftButton:
            self.o.next() if ev.position().x() >= self.width() / 2 else self.o.prev()

    def wheelEvent(self, ev) -> None:
        d = ev.angleDelta().y()
        if d < 0:
            self.o.next()
        elif d > 0:
            self.o.prev()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.o.request_images()


class FlipView(QWidget):
    closed = Signal(int)              # trang đang đọc khi thoát (để khung xem chính nhảy tới)

    def __init__(self, pdf, client=None, start_page: int = 0, parent=None,
                 double: bool = True) -> None:
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(f"Đọc kiểu lật trang – {pdf.path.name if pdf.path else 'PDF'}")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.pdf = pdf
        self.client = client if client is not None and client.usable() else None
        self.n = pdf.page_count
        self.sizes = [(pdf.doc[i].rect.width, pdf.doc[i].rect.height) for i in range(self.n)]
        self.double = double and self.n > 1
        self.spreads = book_spreads(self.n, self.double)
        self.k = spread_index(self.spreads, start_page)
        self._cache: OrderedDict[int, tuple[float, QImage]] = OrderedDict()
        self._want: dict[int, float] = {}
        self._inflight: set[tuple[int, float]] = set()
        self._anim_from: int | None = None
        self._anim_dir = 1
        self._t = 1.0
        self._local_timer = QTimer(self, singleShot=True, interval=0)
        self._local_timer.timeout.connect(self._render_local_step)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.book = _Book(self)
        lay.addWidget(self.book, 1)
        bar = QWidget()
        bar.setFixedHeight(BAR_H)
        bar.setObjectName("flipbar")
        bar.setStyleSheet("#flipbar{background:#1f232b} QLabel{color:#e5e7eb}")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 4, 10, 4)

        def btn(text, tip, slot, ico=None):
            b = QToolButton()
            b.setText(text)
            if ico:
                b.setIcon(icon(ico))
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setStyleSheet("color:#e5e7eb; font-size:15px")
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b
        btn("⏮", "Trang đầu (Home)", self.first)
        btn("◀", "Trang trước (←)", self.prev)
        self.label = QLabel()
        self.label.setStyleSheet("color:#e5e7eb; padding:0 12px")
        row.addWidget(self.label)
        btn("▶", "Trang sau (→)", self.next)
        btn("⏭", "Trang cuối (End)", self.last)
        row.addStretch(1)
        self.mode = QComboBox()
        self.mode.addItem("Hai trang (như sách)", True)
        self.mode.addItem("Một trang", False)
        self.mode.setCurrentIndex(0 if self.double else 1)
        self.mode.setEnabled(self.n > 1)
        self.mode.setToolTip("D: đổi một trang ⇄ hai trang")
        self.mode.setFocusPolicy(Qt.NoFocus)
        self.mode.currentIndexChanged.connect(lambda _i: self.set_double(self.mode.currentData()))
        row.addWidget(self.mode)
        btn("⛶", "Toàn màn hình (F11)", self.toggle_fullscreen)
        btn("✕", "Thoát chế độ lật trang (Esc)", self.close)
        lay.addWidget(bar)

        self.anim = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=480)
        self.anim.setEasingCurve(QEasingCurve.InOutQuad)
        self.anim.valueChanged.connect(self._on_anim)
        self.anim.finished.connect(self._anim_done)

        keys = {
            (Qt.Key_Right, Qt.Key_PageDown, Qt.Key_Space, Qt.Key_Down): self.next,
            (Qt.Key_Left, Qt.Key_PageUp, Qt.Key_Backspace, Qt.Key_Up): self.prev,
            (Qt.Key_Home,): self.first, (Qt.Key_End,): self.last,
            (Qt.Key_D,): lambda: self.set_double(not self.double),
            (Qt.Key_F11,): self.toggle_fullscreen, (Qt.Key_Escape,): self._escape,
        }
        for ks, slot in keys.items():
            for k in ks:
                QShortcut(QKeySequence(k), self, activated=slot)
        if self.client is not None:
            self.client.imageReady.connect(self._on_image)
            self.client.jobsDropped.connect(self._on_dropped)
        self._update_label()
        self.resize(1200, 800)

    # ------------------------------------------------------------ điều hướng
    @property
    def current_page(self) -> int:
        a, b = self.spreads[self.k]
        return b if a is None else a

    def go(self, k: int) -> None:
        k = max(0, min(k, len(self.spreads) - 1))
        if k == self.k:
            return
        if self.anim.state() == QVariantAnimation.Running:
            self.anim.stop()
            self._anim_done()
        self._anim_from, self._anim_dir = self.k, (1 if k > self.k else -1)
        self.k = k
        self._t = 0.0
        self._update_label()
        self.request_images()
        if abs(k - self._anim_from) == 1:
            self.anim.start()
        else:                          # nhảy xa (Home/End): không cần hiệu ứng
            self._anim_done()

    def next(self) -> None:
        self.go(self.k + 1)

    def prev(self) -> None:
        self.go(self.k - 1)

    def first(self) -> None:
        self.go(0)

    def last(self) -> None:
        self.go(len(self.spreads) - 1)

    def set_double(self, on: bool) -> None:
        on = bool(on) and self.n > 1
        if on == self.double:
            return
        page = self.current_page
        self.double = on
        self.spreads = book_spreads(self.n, on)
        self.k = spread_index(self.spreads, page)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(0 if on else 1)
        self.mode.blockSignals(False)
        self._anim_from = None
        self._t = 1.0
        self._update_label()
        self.request_images()

    def toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _escape(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
        else:
            self.close()

    def _update_label(self) -> None:
        pages = [p + 1 for p in self.spreads[self.k] if p is not None]
        txt = "–".join(map(str, pages))
        self.label.setText(f"Trang {txt} / {self.n}")

    def closeEvent(self, ev) -> None:
        if self.client is not None:
            for sig, slot in ((self.client.imageReady, self._on_image),
                              (self.client.jobsDropped, self._on_dropped)):
                try:
                    sig.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self.closed.emit(self.current_page)
        super().closeEvent(ev)

    # ------------------------------------------------------------ ảnh trang
    def _geometry(self, k: int):
        a, b = self.spreads[k]
        return spread_geometry(self.sizes[a] if a is not None else None,
                               self.sizes[b] if b is not None else None,
                               self.book.width(), self.book.height(), self.double)

    def request_images(self) -> None:
        """Xin ảnh cho cặp trang hiện tại và hai cặp kề bên (đọc trước)."""
        if not self.spreads:
            return
        dpr = self.devicePixelRatioF()
        want: dict[int, float] = {}
        for k in (self.k, self.k + 1, self.k - 1, self.k + 2):
            if 0 <= k < len(self.spreads):
                s = round(self._geometry(k)[0] * dpr, 3)
                for p in self.spreads[k]:
                    if p is not None:
                        want.setdefault(p, s)
        self._want = want
        missing = [(p, s) for p, s in want.items()
                   if not (p in self._cache and abs(self._cache[p][0] - s) < 1e-3)]
        if not missing:
            return
        if self.client is not None and self.client.usable():
            jobs = [((CHAN, p, s), p, s, None, 2 if i < 2 else 4)
                    for i, (p, s) in enumerate(missing)]
            self._inflight = {(p, s) for p, s in missing}
            self.client.request(CHAN, jobs)
        else:
            self._local_timer.start()

    def _render_local_step(self) -> None:
        from .pdf_view import PdfView
        for p, s in self._want.items():
            if not (p in self._cache and abs(self._cache[p][0] - s) < 1e-3):
                self._store(p, s, PdfView._render_local(self.pdf.doc, p, s, None))
                self._local_timer.start()
                return

    def _on_image(self, chan: str, tag, img: QImage, _x: int, _y: int) -> None:
        if chan != CHAN:
            return
        _c, p, s = tag
        self._inflight.discard((p, s))
        self._store(p, s, img)

    def _on_dropped(self, chan: str, _tags) -> None:
        if chan == CHAN:
            self._inflight.clear()

    def _store(self, p: int, s: float, img: QImage) -> None:
        self._cache[p] = (s, img)
        self._cache.move_to_end(p)
        while len(self._cache) > CACHE_MAX:
            self._cache.popitem(last=False)
        self.book.update()

    # ------------------------------------------------------------ vẽ
    def _on_anim(self, v) -> None:
        self._t = float(v)
        self.book.update()

    def _anim_done(self) -> None:
        self._t = 1.0
        self._anim_from = None
        self.book.update()

    def _draw_page(self, p: QPainter, page: int | None, box, sx: float = 1.0,
                   anchor_right: bool = False, shade: float = 0.0) -> None:
        """Vẽ một trang vào ô box; sx < 1: trang đang gập quanh gáy (co theo chiều ngang)."""
        if page is None or box is None or sx <= 0.001:
            return
        x, y, w, h = box
        ww = w * sx
        rx = x + w - ww if anchor_right else x
        r = QRectF(rx, y, ww, h)
        p.fillRect(r.translated(4, 5), QColor(0, 0, 0, 70))            # bóng đổ
        entry = self._cache.get(page)
        if entry is not None:
            p.drawImage(r, entry[1])
        else:
            p.fillRect(r, QColor("white"))
            if sx > 0.6:
                p.setPen(QColor("#94a3b8"))
                p.drawText(r, Qt.AlignCenter, "Đang tải…")
        if shade > 0:
            g = QLinearGradient(r.topLeft(), r.topRight())
            dark = QColor(0, 0, 0, int(140 * shade))
            clear = QColor(0, 0, 0, int(25 * shade))
            g.setColorAt(0, clear if anchor_right else dark)
            g.setColorAt(1, dark if anchor_right else clear)
            p.fillRect(r, g)

    def _draw_spine(self, p: QPainter, spine: float, top: float, h: float) -> None:
        g = QLinearGradient(QPointF(spine - 14, 0), QPointF(spine + 14, 0))
        g.setColorAt(0, QColor(0, 0, 0, 0))
        g.setColorAt(0.5, QColor(0, 0, 0, 60))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(spine - 14, top, 28, h), g)
        p.setPen(QPen(QColor(0, 0, 0, 50), 1))
        p.drawLine(QPointF(spine, top), QPointF(spine, top + h))

    def paint_book(self, p: QPainter, W: int, H: int) -> None:
        if not self.spreads:
            return
        cur = self.spreads[self.k]
        _s, lb, rb, spine = spread_geometry(
            self.sizes[cur[0]] if cur[0] is not None else None,
            self.sizes[cur[1]] if cur[1] is not None else None, W, H, self.double)
        if self._anim_from is None or self._t >= 1.0:
            self._draw_page(p, cur[0], lb)
            self._draw_page(p, cur[1], rb)
            if self.double:
                boxes = [b for b in (lb, rb) if b]
                self._draw_spine(p, spine, min(b[1] for b in boxes), max(b[3] for b in boxes))
            return

        old = self.spreads[self._anim_from]
        _s2, olb, orb, ospine = spread_geometry(
            self.sizes[old[0]] if old[0] is not None else None,
            self.sizes[old[1]] if old[1] is not None else None, W, H, self.double)
        t = self._t
        if not self.double:
            # Một trang: trang cũ gập về mép trái (lật sang trang sau) hoặc trang mới mở ra từ
            # mép trái (quay lại trang trước).
            if self._anim_dir > 0:
                self._draw_page(p, cur[1], rb)
                self._draw_page(p, old[1], orb, sx=1 - t, shade=t)
            else:
                self._draw_page(p, old[1], orb)
                self._draw_page(p, cur[1], rb, sx=t, shade=1 - t)
            return
        if self._anim_dir > 0:
            # Lật sang phải → trái: nền là trang trái cũ + trang phải mới; trang phải cũ gập về gáy,
            # rồi trang trái mới mở ra từ gáy.
            self._draw_page(p, old[0], olb)
            self._draw_page(p, cur[1], rb)
            if t < 0.5:
                self._draw_page(p, old[1], orb, sx=1 - 2 * t, shade=2 * t)
            else:
                self._draw_page(p, cur[0], lb, sx=2 * t - 1, anchor_right=True, shade=2 - 2 * t)
        else:
            self._draw_page(p, cur[0], lb)
            self._draw_page(p, old[1], orb)
            if t < 0.5:
                self._draw_page(p, old[0], olb, sx=1 - 2 * t, anchor_right=True, shade=2 * t)
            else:
                self._draw_page(p, cur[1], rb, sx=2 * t - 1, shade=2 - 2 * t)
        boxes = [b for b in (lb, rb, olb, orb) if b]
        self._draw_spine(p, spine, min(b[1] for b in boxes), max(b[3] for b in boxes))
