"""Khung xem PDF: cuộn liên tục, phóng to/thu nhỏ, render lười (chỉ trang đang thấy),
và xử lý chuột theo công cụ đang chọn (tô sáng, khung, vẽ tay, ghi chú, sửa chữ…).

Vẽ trang cho file nặng (bản đồ khổ lớn, hàng triệu nét vẽ):
  • Việc vẽ chạy ở tiến trình riêng (render_service) → cửa sổ không bao giờ treo.
  • Trang nhỏ: vẽ cả trang một lần. Trang lớn hoặc phóng to nhiều: hiện ngay một ảnh xem
    trước độ phân giải thấp, rồi vẽ nét từng ô 1024×1024 px chỉ ở vùng đang nhìn thấy.
  • Số điểm ảnh mỗi lần vẽ luôn có giới hạn → không cạn bộ nhớ dù phóng tới 600%.
"""

from __future__ import annotations

from enum import Enum
from typing import Callable

from collections import OrderedDict

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QGraphicsLineItem, QGraphicsPathItem,
                               QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView)

from ..utils import tile_clip, tile_grid

PAGE_GAP = 16
MIN_ZOOM, MAX_ZOOM = 0.2, 6.0
PAGE_MODE_MAX_PX = 4_500_000     # trang nhỏ hơn mức này (điểm ảnh) thì vẽ cả trang một lần
TILE = 1024                      # cạnh ô vẽ (điểm ảnh thiết bị) cho trang lớn
BASE_MAX_SIDE = 1400             # ảnh xem trước của trang lớn: cạnh dài tối đa (px)
BASE_CACHE_MB = 160              # bộ nhớ đệm ảnh xem trước (hiện ngay khi đổi tỉ lệ)


class Tool(Enum):
    PAGE = "page"            # chọn trang, kéo để đổi thứ tự trang
    HAND = "hand"
    SELECT = "select"
    HIGHLIGHT = "highlight"
    UNDERLINE = "underline"
    STRIKE = "strike"
    RECT = "rect"
    INK = "ink"
    NOTE = "note"
    TEXT = "text"
    EDIT_TEXT = "edit_text"
    ERASE = "erase"
    SIGNATURE = "signature"
    SIG_DELETE = "sig_delete"
    DIGITAL_SIGN = "digital_sign"
    REDACT = "redact"
    CROP = "crop"


RECT_TOOLS = {Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.RECT, Tool.TEXT,
              Tool.SIGNATURE, Tool.DIGITAL_SIGN, Tool.REDACT, Tool.CROP}
STAMP_TOOLS = {Tool.SIGNATURE, Tool.DIGITAL_SIGN}
CLICK_TOOLS = {Tool.NOTE, Tool.ERASE, Tool.SIG_DELETE}
TEXT_TOOLS = {Tool.SELECT, Tool.EDIT_TEXT}   # bôi đen chữ bằng kéo chuột
DRAG_PX = 4          # kéo chuột quá chừng này (điểm ảnh) mới tính là bôi đen


def _rect_dist(r: QRectF, p: QPointF) -> float:
    dx = max(r.left() - p.x(), 0.0, p.x() - r.right())
    dy = max(r.top() - p.y(), 0.0, p.y() - r.bottom())
    return dx + dy


def pixmap_to_qimage(pix: fitz.Pixmap) -> QImage:
    fmt = QImage.Format_RGB888 if pix.n == 3 else (
        QImage.Format_Grayscale8 if pix.n == 1 else QImage.Format_RGBA8888)
    return QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()


def pixmap_to_qpixmap(pix: fitz.Pixmap) -> QPixmap:
    return QPixmap.fromImage(pixmap_to_qimage(pix))


class _PageFrame(QGraphicsRectItem):
    def __init__(self, index: int, rect: QRectF) -> None:
        super().__init__(rect)
        self.index = index
        self.setBrush(QBrush(Qt.white))
        self.setPen(QPen(QColor(200, 200, 200)))
        self.image = QGraphicsPixmapItem(self)          # cả trang, hoặc ảnh xem trước kéo giãn
        self.image.setPos(rect.topLeft())
        self.image.setTransformationMode(Qt.SmoothTransformation)
        self.rendered_scale: float | None = None        # ảnh cả trang đúng tỉ lệ hiện tại
        self.preview_only = False                      # đang hiện ảnh xem trước kéo giãn
        self.tiles: dict[tuple[int, int], QGraphicsPixmapItem] = {}

    def clear_images(self) -> None:
        self.image.setPixmap(QPixmap())
        self.image.setScale(1.0)
        self.rendered_scale = None
        self.preview_only = False
        for it in self.tiles.values():
            if it.scene() is not None:
                it.scene().removeItem(it)
        self.tiles.clear()


class PdfView(QGraphicsView):
    rectDrawn = Signal(int, object)          # trang, fitz.Rect (toạ độ chưa xoay)
    pointClicked = Signal(int, object)       # trang, fitz.Point (chưa xoay)
    inkDrawn = Signal(int, object)           # trang, list[list[(x, y)]]
    currentPageChanged = Signal(int)
    pageSelectionChanged = Signal(list)      # các trang đang chọn bằng công cụ Chọn trang
    pagesMoveRequested = Signal(list, int)   # trang cần chuyển, chỗ chèn (trước trang …)
    pdfsDropped = Signal(list, int)          # tệp PDF kéo thả vào trang: đường dẫn, chỗ chèn
    zoomChanged = Signal(float)
    toolCancelled = Signal()                 # Esc → quay về công cụ cuộn
    renderBusy = Signal(bool)                # đang chờ tiến trình vẽ (trang nặng) quá 0,6 giây

    def __init__(self, doc_provider: Callable[[], fitz.Document | None], parent=None,
                 client=None) -> None:
        super().__init__(parent)
        self._doc = doc_provider
        self.client = client                     # RenderClient (tiến trình vẽ) hoặc None
        self._base: OrderedDict[int, QImage] = OrderedDict()   # ảnh xem trước theo trang
        self._inflight: set = set()
        # page -> khoá ảnh xem trước trên đĩa (None: không dùng, vd tài liệu đã sửa)
        self.preview_key: Callable[[int], str | None] = lambda _p: None
        self._disk_tried: set[int] = set()
        self._busy = False
        self._busy_timer = QTimer(self, singleShot=True, interval=600)
        self._busy_timer.timeout.connect(lambda: self._set_busy(bool(self._inflight)))
        if client is not None:
            client.imageReady.connect(self._on_image)
            client.jobsDropped.connect(self._on_dropped)
            client.reset.connect(self.invalidate_render)
            client.synced.connect(self._on_synced)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setBackgroundBrush(QColor(82, 86, 89))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)

        self.zoom = 1.25
        self.tool = Tool.HAND
        self._frames: list[_PageFrame] = []
        self._overlays: list[QGraphicsRectItem] = []
        self._last_page = -1

        self._drag_start: QPointF | None = None
        self._drag_page: int | None = None
        self._rubber: QGraphicsRectItem | None = None
        self._ink_item: QGraphicsPathItem | None = None
        self._ink_points: list[QPointF] = []
        self._ink_strokes: list[list[tuple[float, float]]] = []
        self._ink_page: int | None = None

        self.inline = None                       # InlineText (sửa chữ tại chỗ) – do cửa sổ chính gắn
        self.cols = 1                            # số trang mỗi hàng (thu nhỏ → xếp lưới)
        self.page_sel: list[int] = []            # trang đang chọn (công cụ Chọn trang)
        self._sel_anchor = 0
        self._sel_items: list[QGraphicsRectItem] = []
        self._pg_press: tuple[int, QPointF] | None = None
        self._pg_drag = False
        self._drop_line: QGraphicsLineItem | None = None
        self._drop_at: int | None = None
        self.setAcceptDrops(True)
        self._txt_press: tuple[int, QPointF] | None = None
        self._txt_drag = False
        self._to_scene = False
        # Ảnh xem trước chữ ký đi theo con trỏ
        self._stamp_pixmap: QPixmap | None = None
        self._stamp_width_pt = 150.0
        self._stamp_item: QGraphicsPixmapItem | None = None
        self.viewport().setMouseTracking(True)

        self._render_timer = QTimer(self, singleShot=True, interval=40)
        self._render_timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.set_tool(Tool.HAND)

    # ----------------------------------------------------------------- công cụ
    def set_stamp_preview(self, pixmap: QPixmap | None, width_pt: float = 150.0) -> None:
        """Ảnh mờ đi theo chuột khi đang đặt chữ ký."""
        self._stamp_pixmap = pixmap
        self._stamp_width_pt = width_pt
        self._hide_stamp()

    def _hide_stamp(self) -> None:
        if self._stamp_item is not None and self._stamp_item.scene() is self._scene:
            self._scene.removeItem(self._stamp_item)
        self._stamp_item = None

    def _update_stamp(self, sp: QPointF) -> None:
        if self.tool not in STAMP_TOOLS or self._stamp_pixmap is None or self._frame_at(sp) is None:
            self._hide_stamp()
            return
        w = self._stamp_width_pt * self.zoom
        pm = self._stamp_pixmap
        h = w * pm.height() / max(pm.width(), 1)
        if self._stamp_item is None:
            self._stamp_item = QGraphicsPixmapItem()
            self._stamp_item.setOpacity(0.55)
            self._stamp_item.setZValue(30)
            self._stamp_item.setTransformationMode(Qt.SmoothTransformation)
            self._scene.addItem(self._stamp_item)
        dpr = self.devicePixelRatioF()
        if self._stamp_item.pixmap().width() != int(w * dpr):
            scaled = pm.scaledToWidth(max(1, int(w * dpr)), Qt.SmoothTransformation)
            scaled.setDevicePixelRatio(dpr)
            self._stamp_item.setPixmap(scaled)
        self._stamp_item.setPos(sp.x() - w / 2, sp.y() - h / 2)

    def set_tool(self, tool: Tool) -> None:
        self.finish_ink()
        if self.inline is not None:
            if tool != Tool.EDIT_TEXT:
                self.inline.commit()
            if tool not in TEXT_TOOLS:
                self.inline.clear_selection()
        if tool not in STAMP_TOOLS:
            self._hide_stamp()
        if tool != Tool.PAGE and self.page_sel:
            self.set_page_selection([])          # khung chọn trang chỉ hiện với công cụ Chọn trang
        self.tool = tool
        if tool == Tool.HAND:
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.setDragMode(QGraphicsView.NoDrag)
            if tool == Tool.PAGE:
                self.viewport().setCursor(Qt.ArrowCursor)
                return
            cursor = Qt.IBeamCursor if tool in (Tool.EDIT_TEXT, Tool.SELECT, Tool.HIGHLIGHT,
                                                Tool.UNDERLINE, Tool.STRIKE) else Qt.CrossCursor
            self.viewport().setCursor(cursor)

    # ----------------------------------------------------------------- bố cục
    def reload(self, keep_position: bool = True, structural: bool = True) -> None:
        """Dựng lại toàn bộ trang (gọi sau khi mở file, hoàn tác, thêm/xoá trang).
        structural=False: chỉ bố trí lại (đổi tỉ lệ) – nội dung tài liệu không đổi."""
        if structural:
            self._base.clear()
            self._disk_tried.clear()
            if self.client is not None:
                self.client.note_change(None)
        self._inflight.clear()
        page = self.current_page() if keep_position else 0
        if self.inline is not None:
            self.inline.discard()    # khung soạn chữ nằm trong cảnh sắp bị xoá
        self._txt_press = None
        self._to_scene = False
        self._scene.clear()          # xoá cả các item tạm (khung chọn, nét vẽ)
        self._frames.clear()
        self._overlays.clear()
        self._rubber = None
        self._ink_item = None
        self._stamp_item = None
        self._ink_strokes = []
        self._ink_page = None
        self._drag_start = None
        doc = self._doc()
        if doc is None:
            self._scene.setSceneRect(QRectF())
            return
        sizes = [(doc[i].rect.width * self.zoom, doc[i].rect.height * self.zoom)
                 for i in range(doc.page_count)]
        self.cols = self._grid_cols(sizes)
        y = PAGE_GAP
        max_w = 0.0
        for start in range(0, len(sizes), self.cols):
            row = sizes[start:start + self.cols]
            row_w = sum(w for w, _h in row) + PAGE_GAP * (len(row) - 1)
            row_h = max(h for _w, h in row)
            x = -row_w / 2
            for k, (w, h) in enumerate(row):
                frame = _PageFrame(start + k, QRectF(x, y, w, h))
                self._scene.addItem(frame)
                self._frames.append(frame)
                x += w + PAGE_GAP
            y += row_h + PAGE_GAP
            max_w = max(max_w, row_w)
        self._scene.setSceneRect(QRectF(-max_w / 2 - PAGE_GAP, 0, max_w + 2 * PAGE_GAP, y))
        self._sel_items = []
        self._drop_line = None
        self.page_sel = [p for p in self.page_sel if p < len(self._frames)]
        self._draw_page_sel()
        if keep_position and self._frames:
            self.go_to_page(min(page, len(self._frames) - 1))
        self._render_timer.start()

    def _grid_cols(self, sizes) -> int:
        """Thu nhỏ đủ để vừa nhiều trang trên một hàng → xếp lưới."""
        if not sizes:
            return 1
        avail = self.viewport().width() - 2 * PAGE_GAP - 4
        w = max(sw for sw, _h in sizes)
        return max(1, int((avail + PAGE_GAP) // (w + PAGE_GAP)))

    def refresh_page(self, index: int) -> None:
        """Nội dung trang `index` vừa đổi (chú thích, sửa chữ, chữ ký…) → vẽ lại ngay."""
        self._base.pop(index, None)
        if self.client is not None:
            self.client.note_change(index)
        if 0 <= index < len(self._frames):
            self._frames[index].clear_images()
            self._inflight = {t for t in self._inflight if t[1] != index}
            self._render_visible()

    def invalidate_render(self) -> None:
        """Vẽ lại mọi trang (đổi lớp hiển thị, mất tiến trình vẽ…)."""
        self._base.clear()
        self._disk_tried.clear()
        self._inflight.clear()
        self._check_idle()
        for f in self._frames:
            f.clear_images()
        self._render_timer.start()

    def _on_scroll(self) -> None:
        self._render_timer.start()
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.currentPageChanged.emit(p)

    def _render_visible(self) -> None:
        doc = self._doc()
        if doc is None or not self._frames:
            return
        vis = self.mapToScene(self.viewport().rect()).boundingRect()
        margin = vis.height()
        keep = vis.adjusted(0, -margin, 0, margin)
        far = vis.adjusted(0, -4 * margin, 0, 4 * margin)
        worker = self.client is not None and self.client.usable()
        center = self.current_page()
        jobs: list[tuple] = []
        for f in self._frames:
            r = f.rect()
            if keep.intersects(r):
                prio = 0 if f.index == center else (1 if vis.intersects(r) else 2)
                self._ensure(doc, f, vis, prio, worker, jobs)
            elif not far.intersects(r) and (f.rendered_scale is not None or f.tiles
                                             or f.preview_only):
                f.clear_images()                 # giải phóng bộ nhớ trang ở xa
        if worker and jobs:
            self._inflight.update(j[0] for j in jobs)
            self.client.request("view", jobs)
            if not self._busy:
                self._busy_timer.start()

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self.renderBusy.emit(busy)

    def _check_idle(self) -> None:
        if not self._inflight:
            self._busy_timer.stop()
            self._set_busy(False)

    def _scale(self) -> float:
        return self.zoom * self.devicePixelRatioF()

    def _ensure(self, doc, f: _PageFrame, vis: QRectF, prio: int, worker: bool,
                jobs: list) -> None:
        """Bảo đảm trang f có ảnh đúng tỉ lệ (vẽ tại chỗ hoặc xin tiến trình vẽ)."""
        pno, r, s = f.index, f.rect(), self._scale()
        local = not worker or pno in self.client.dirty_pages
        pw, ph = r.width() / self.zoom, r.height() / self.zoom      # pt
        dev_w, dev_h = pw * s, ph * s
        if f.image.pixmap().isNull() and pno not in self._base and pno not in self._disk_tried \
                and not local and dev_w * dev_h > PAGE_MODE_MAX_PX:
            self._disk_tried.add(pno)
            from . import preview_cache
            cached = preview_cache.load(self.preview_key(pno))
            if cached is not None:
                self._base[pno] = cached          # ảnh của lần mở trước – hiện ngay
        if f.image.pixmap().isNull() and pno in self._base:
            self._show_preview(f, self._base[pno])
        if dev_w * dev_h <= PAGE_MODE_MAX_PX:
            if f.rendered_scale == s:
                return
            tag = ("page", pno, s)
            if local:
                self._set_page_image(f, self._render_local(doc, pno, s, None), s)
            elif tag not in self._inflight:
                jobs.append((tag, pno, s, None, prio))
            return
        # Trang lớn: ảnh xem trước + các ô nét ở vùng đang thấy
        if pno not in self._base and not local:
            sb = min(s, BASE_MAX_SIDE / max(pw, ph, 1))
            tag = ("base", pno, sb)
            if tag not in self._inflight:
                # Sau các ô đang nhìn thấy: với bản đồ nặng, vẽ cả trang tốn vài giây, còn
                # từng ô ở vùng nhìn thấy chỉ vài phần trăm giây.
                jobs.append((tag, pno, sb, None, 4))
        area = vis.intersected(r)
        if area.isEmpty():
            area = QRectF(r.left(), r.top(), r.width(), min(r.height(), vis.height()))
        dpr = self.devicePixelRatioF()
        x0, y0 = (area.left() - r.left()) * dpr, (area.top() - r.top()) * dpr
        x1, y1 = (area.right() - r.left()) * dpr, (area.bottom() - r.top()) * dpr
        pad = TILE / 4
        for tx, ty in tile_grid(dev_w, dev_h, x0 - pad, y0 - pad, x1 + pad, y1 + pad):
            if (tx, ty) in f.tiles:
                continue
            clip = tile_clip(tx, ty, s, dev_w, dev_h)
            if local:
                pix = doc[pno].get_pixmap(matrix=fitz.Matrix(s, s), clip=fitz.Rect(clip),
                                          alpha=False, annots=True)
                self._add_tile(f, (tx, ty), pixmap_to_qimage(pix), pix.x, pix.y)
            else:
                tag = ("tile", pno, s, tx, ty)
                if tag not in self._inflight:
                    jobs.append((tag, pno, s, clip, prio))

    @staticmethod
    def _render_local(doc, pno: int, s: float, clip) -> QImage:
        pix = doc[pno].get_pixmap(matrix=fitz.Matrix(s, s), alpha=False, annots=True,
                                  clip=fitz.Rect(clip) if clip else None)
        return pixmap_to_qimage(pix)

    # ------------------------------------------------------------ đặt ảnh lên trang
    def _show_preview(self, f: _PageFrame, img: QImage) -> None:
        """Ảnh độ phân giải thấp kéo giãn vừa trang (hiện tức thì, chờ ảnh nét)."""
        if img.isNull():
            return
        f.image.setPixmap(QPixmap.fromImage(img))
        f.image.setScale(f.rect().width() / img.width())
        f.image.setPos(f.rect().topLeft())
        f.rendered_scale = None
        f.preview_only = True

    def _set_page_image(self, f: _PageFrame, img: QImage, s: float) -> None:
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(self.devicePixelRatioF())
        f.image.setScale(1.0)
        f.image.setPixmap(qp)
        f.image.setPos(f.rect().topLeft())
        f.rendered_scale = s
        f.preview_only = False
        self._remember_base(f.index, img)

    def _add_tile(self, f: _PageFrame, key, img: QImage, x: int, y: int) -> None:
        dpr = self.devicePixelRatioF()
        qp = QPixmap.fromImage(img)
        qp.setDevicePixelRatio(dpr)
        item = QGraphicsPixmapItem(qp, f)
        item.setTransformationMode(Qt.SmoothTransformation)
        item.setPos(f.rect().left() + x / dpr, f.rect().top() + y / dpr)
        f.tiles[key] = item

    def _remember_base(self, pno: int, img: QImage) -> None:
        if max(img.width(), img.height()) > BASE_MAX_SIDE:
            img = img.scaled(BASE_MAX_SIDE, BASE_MAX_SIDE, Qt.KeepAspectRatio,
                             Qt.SmoothTransformation)
        self._base[pno] = img
        self._base.move_to_end(pno)
        budget = BASE_CACHE_MB * 1024 * 1024
        while len(self._base) > 1 and sum(i.sizeInBytes() for i in self._base.values()) > budget:
            self._base.popitem(last=False)

    # ------------------------------------------------------------ kết quả từ tiến trình vẽ
    def _on_image(self, chan: str, tag, img: QImage, x: int, y: int) -> None:
        if chan != "view":
            return
        self._inflight.discard(tag)
        self._check_idle()
        kind, pno = tag[0], tag[1]
        if pno >= len(self._frames) or (self.client and pno in self.client.dirty_pages):
            return
        f = self._frames[pno]
        s = self._scale()
        if kind == "base":
            self._remember_base(pno, img)
            if f.rendered_scale is None:
                self._show_preview(f, img)
            from . import preview_cache
            preview_cache.save(self.preview_key(pno), img)
        elif kind == "page":
            if abs(tag[2] - s) < 1e-6:
                self._set_page_image(f, img, s)
        elif kind == "tile":
            key = (tag[3], tag[4])
            if abs(tag[2] - s) < 1e-6 and key not in f.tiles:
                self._add_tile(f, key, img, x, y)

    def _on_synced(self) -> None:
        self._inflight.clear()          # việc gửi trước khi đồng bộ sẽ không trả về nữa
        self._render_timer.start()

    def _on_dropped(self, chan: str, tags) -> None:
        if chan == "view":
            self._inflight.difference_update(tags)
            self._check_idle()

    # ---------------------------------------------------------------- điều hướng
    def current_page(self) -> int:
        if not self._frames:
            return 0
        center = self.mapToScene(self.viewport().rect().center())
        if self.cols > 1:
            row = [f for f in self._frames
                   if f.rect().top() - PAGE_GAP / 2 <= center.y() <= f.rect().bottom() + PAGE_GAP / 2]
            if row:
                return min(row, key=lambda f: abs(f.rect().center().x() - center.x())).index
        for f in self._frames:
            r = f.rect()
            if center.y() <= r.bottom() + PAGE_GAP / 2:
                return f.index
        return self._frames[-1].index

    def top_position(self, margin_px: float = 24.0) -> tuple[int, float]:
        """(trang, y theo pt) của điểm gần mép trên khung nhìn – dùng để tô mục lục đang đọc."""
        if not self._frames:
            return 0, 0.0
        top = self.mapToScene(self.viewport().rect().topLeft()).y() + margin_px
        for f in self._frames:
            r = f.rect()
            if top <= r.bottom() + PAGE_GAP / 2:
                return f.index, max(0.0, (top - r.top()) / max(self.zoom, 1e-6))
        f = self._frames[-1]
        return f.index, f.rect().height() / max(self.zoom, 1e-6)

    def go_to_page(self, index: int, y_offset: float = 0.0) -> None:
        """y_offset: khoảng cách từ đỉnh trang, đơn vị cảnh (= pt × zoom)."""
        if 0 <= index < len(self._frames):
            r = self._frames[index].rect()
            self.verticalScrollBar().setValue(
                int(self.mapFromScene(QPointF(0, r.top() - PAGE_GAP / 2 + y_offset)).y()
                    + self.verticalScrollBar().value()))
            self._render_timer.start()

    def set_zoom(self, z: float) -> None:
        if self.inline is not None and self.inline.editing:
            self.inline.commit()             # cảnh sắp dựng lại → ghi đoạn đang sửa
        z = max(MIN_ZOOM, min(MAX_ZOOM, z))
        if abs(z - self.zoom) < 1e-3:
            return
        page = self.current_page()
        frac = 0.0
        if self._frames:
            r = self._frames[page].rect()
            top = self.mapToScene(0, 0).y()
            frac = (top - r.top()) / max(r.height(), 1)
        self.zoom = z
        self.reload(keep_position=False, structural=False)
        if self._frames:
            r = self._frames[page].rect()
            self.go_to_page(page, y_offset=frac * r.height() + PAGE_GAP / 2)
        self.zoomChanged.emit(self.zoom)

    def fit_width(self) -> None:
        doc = self._doc()
        if doc is None or doc.page_count == 0:
            return
        w = max(doc[i].rect.width for i in range(min(doc.page_count, 20)))
        avail = self.viewport().width() - 2 * PAGE_GAP - 4
        self.set_zoom(avail / w)

    def fit_page(self) -> None:
        doc = self._doc()
        if doc is None or doc.page_count == 0:
            return
        r = doc[self.current_page()].rect
        self.set_zoom(min((self.viewport().width() - 2 * PAGE_GAP) / r.width,
                          (self.viewport().height() - 2 * PAGE_GAP) / r.height))

    # ---------------------------------------------------- chuyển đổi toạ độ
    def _frame_at(self, scene_pt: QPointF) -> _PageFrame | None:
        for f in self._frames:
            if f.rect().contains(scene_pt):
                return f
        return None

    def _to_pdf(self, frame: _PageFrame, scene_pt: QPointF) -> fitz.Point:
        """Toạ độ cảnh → toạ độ PDF chưa xoay (dùng cho chú thích/văn bản)."""
        r = frame.rect()
        x = (min(max(scene_pt.x(), r.left()), r.right()) - r.left()) / self.zoom
        y = (min(max(scene_pt.y(), r.top()), r.bottom()) - r.top()) / self.zoom
        page = self._doc()[frame.index]
        return fitz.Point(x, y) * page.derotation_matrix

    def _from_pdf_rect(self, index: int, rect: fitz.Rect) -> QRectF:
        page = self._doc()[index]
        rr = fitz.Rect(rect) * page.rotation_matrix
        rr.normalize()
        fr = self._frames[index].rect()
        return QRectF(fr.left() + rr.x0 * self.zoom, fr.top() + rr.y0 * self.zoom,
                      rr.width * self.zoom, rr.height * self.zoom)

    # ------------------------------------------------------------- tô kết quả tìm
    def show_marks(self, marks: list[tuple[int, fitz.Rect]],
                   color: QColor = QColor(255, 140, 0, 90)) -> None:
        self.clear_marks()
        for idx, rect in marks:
            if 0 <= idx < len(self._frames):
                item = QGraphicsRectItem(self._from_pdf_rect(idx, rect))
                item.setBrush(color)
                item.setPen(QPen(Qt.NoPen))
                item.setZValue(10)
                self._scene.addItem(item)
                self._overlays.append(item)

    def clear_marks(self) -> None:
        for it in self._overlays:
            if it.scene() is self._scene:
                self._scene.removeItem(it)
        self._overlays.clear()

    # -------------------------------------------------------------------- chuột
    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            factor = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
            self.set_zoom(self.zoom * factor)
            e.accept()
        else:
            super().wheelEvent(e)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        doc = self._doc()
        if doc is not None and self._frames:
            sizes = [(f.rect().width(), f.rect().height()) for f in self._frames]
            if self._grid_cols(sizes) != self.cols:      # đổi số trang mỗi hàng → xếp lại
                self.reload(keep_position=True, structural=False)
                return
        self._render_timer.start()

    # ------------------------------------------------------------ chọn & sắp xếp trang
    def _draw_page_sel(self) -> None:
        for it in self._sel_items:
            if it.scene() is self._scene:
                self._scene.removeItem(it)
        self._sel_items = []
        for p in self.page_sel:
            if 0 <= p < len(self._frames):
                it = QGraphicsRectItem(self._frames[p].rect().adjusted(-4, -4, 4, 4))
                it.setPen(QPen(QColor(37, 99, 235), 3))
                it.setBrush(QColor(37, 99, 235, 28))
                it.setZValue(25)
                self._scene.addItem(it)
                self._sel_items.append(it)

    def set_page_selection(self, pages: list[int], emit: bool = False) -> None:
        self.page_sel = sorted({p for p in pages if 0 <= p < len(self._frames)})
        self._draw_page_sel()
        if emit:
            self.pageSelectionChanged.emit(list(self.page_sel))

    def _drop_target(self, sp: QPointF) -> tuple[int, QPointF, QPointF] | None:
        """Chỗ chèn khi thả trang tại sp: (chèn trước trang i, hai đầu vạch báo chỗ chèn)."""
        if not self._frames:
            return None
        f = self._frame_at(sp) or min(
            self._frames, key=lambda fr: (fr.rect().center() - sp).manhattanLength())
        r = f.rect()
        if self.cols > 1:
            after = sp.x() > r.center().x()
            x = (r.right() if after else r.left()) + (PAGE_GAP / 2 if after else -PAGE_GAP / 2)
            return f.index + after, QPointF(x, r.top()), QPointF(x, r.bottom())
        after = sp.y() > r.center().y()
        y = (r.bottom() + PAGE_GAP / 2) if after else (r.top() - PAGE_GAP / 2)
        return f.index + after, QPointF(r.left(), y), QPointF(r.right(), y)

    # ------------------------------------------------------------ kéo thả tệp PDF vào trang
    def insert_index_at(self, sp: QPointF) -> int:
        """Chỗ ghép tệp thả tại sp: ở khe giữa hai trang → chèn vào giữa; trên một trang →
        ghép vào sau trang đó."""
        f = self._frame_at(sp)
        if f is not None:
            return f.index + 1
        if not self._frames:
            return 0
        near = min(self._frames, key=lambda fr: _rect_dist(fr.rect(), sp))
        r = near.rect()
        if r.top() <= sp.y() <= r.bottom():           # khe ngang giữa hai trang cùng hàng
            return near.index + (sp.x() > r.center().x())
        return near.index + (sp.y() > r.center().y())  # khe giữa hai hàng / hai trang dọc

    def _show_insert_line(self, index: int) -> None:
        if not self._frames:
            return
        last = index >= len(self._frames)
        r = self._frames[min(index, len(self._frames) - 1)].rect()
        if self.cols > 1:
            x = r.right() + PAGE_GAP / 2 if last else r.left() - PAGE_GAP / 2
            a, b = QPointF(x, r.top()), QPointF(x, r.bottom())
        else:
            y = r.bottom() + PAGE_GAP / 2 if last else r.top() - PAGE_GAP / 2
            a, b = QPointF(r.left(), y), QPointF(r.right(), y)
        if self._drop_line is None:
            self._drop_line = QGraphicsLineItem()
            self._drop_line.setPen(QPen(QColor(22, 163, 74), 5))
            self._drop_line.setZValue(30)
            self._scene.addItem(self._drop_line)
        self._drop_line.setLine(a.x(), a.y(), b.x(), b.y())

    def _hide_insert_line(self) -> None:
        if self._drop_line is not None and self._drop_line.scene() is self._scene:
            self._scene.removeItem(self._drop_line)
        self._drop_line = None

    @staticmethod
    def _dropped_pdfs(e) -> list[str]:
        md = e.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]

    def dragEnterEvent(self, e) -> None:
        if self._doc() is not None and self._frames and self._dropped_pdfs(e):
            e.acceptProposedAction()
        else:
            e.ignore()                       # tệp khác / chưa mở tài liệu → cửa sổ chính xử lý

    def dragMoveEvent(self, e) -> None:
        if self._doc() is None or not self._dropped_pdfs(e):
            e.ignore()
            return
        sp = self.mapToScene(e.position().toPoint())
        self._show_insert_line(self.insert_index_at(sp))
        vp = e.position()
        if vp.y() < 30:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 20)
        elif vp.y() > self.viewport().height() - 30:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 20)
        e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:
        self._hide_insert_line()
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        pdfs = self._dropped_pdfs(e)
        self._hide_insert_line()
        if self._doc() is None or not pdfs:
            e.ignore()
            return
        at = self.insert_index_at(self.mapToScene(e.position().toPoint()))
        e.acceptProposedAction()
        self.pdfsDropped.emit(pdfs, at)

    def _page_press(self, e, sp: QPointF) -> None:
        f = self._frame_at(sp)
        if f is None:
            self.set_page_selection([], emit=True)
            return
        mod = e.modifiers()
        if mod & Qt.ShiftModifier:
            a, b = sorted((self._sel_anchor, f.index))
            self.set_page_selection(list(range(a, b + 1)), emit=True)
        elif mod & Qt.ControlModifier:
            sel = set(self.page_sel) ^ {f.index}
            self._sel_anchor = f.index
            self.set_page_selection(list(sel), emit=True)
        else:
            if f.index not in self.page_sel:
                self.set_page_selection([f.index], emit=True)
            self._sel_anchor = f.index
        self._pg_press = (f.index, sp)
        self._pg_drag = False

    def _page_move(self, sp: QPointF) -> None:
        pno, start = self._pg_press
        if not self._pg_drag:
            d = self.mapFromScene(sp) - self.mapFromScene(start)
            if abs(d.x()) + abs(d.y()) < DRAG_PX * 2 or pno not in self.page_sel:
                return
            self._pg_drag = True
            self.viewport().setCursor(Qt.ClosedHandCursor)
        t = self._drop_target(sp)
        if t is None:
            return
        self._drop_at, a, b = t
        if self._drop_line is None:
            self._drop_line = QGraphicsLineItem()
            self._drop_line.setPen(QPen(QColor(220, 38, 38), 4))
            self._drop_line.setZValue(30)
            self._scene.addItem(self._drop_line)
        self._drop_line.setLine(a.x(), a.y(), b.x(), b.y())
        # tự cuộn khi kéo sát mép khung nhìn
        vp = self.mapFromScene(sp)
        if vp.y() < 30:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 20)
        elif vp.y() > self.viewport().height() - 30:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 20)

    def _page_release(self) -> None:
        drag, at = self._pg_drag, self._drop_at
        self._pg_press = None
        self._pg_drag = False
        self._drop_at = None
        if self._drop_line is not None and self._drop_line.scene() is self._scene:
            self._scene.removeItem(self._drop_line)
        self._drop_line = None
        self.viewport().setCursor(Qt.ArrowCursor)
        if drag and at is not None and self.page_sel:
            self.pagesMoveRequested.emit(list(self.page_sel), at)

    def _edit_text_press(self, e, sp: QPointF) -> None:
        if self.inline is not None and self.inline.editing and self.inline.contains(sp):
            self._to_scene = True                # chuột trong khung soạn → để ô chữ xử lý
            return super().mousePressEvent(e)
        frame = self._frame_at(sp)
        if frame is None:
            if self.inline is not None and self.inline.editing:
                self.inline.commit()
            return
        self._txt_press = (frame.index, sp)
        self._txt_drag = False

    def mousePressEvent(self, e) -> None:
        if self.tool == Tool.HAND or e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        if self.tool == Tool.PAGE:
            return self._page_press(e, sp)
        if self.tool in TEXT_TOOLS:
            return self._edit_text_press(e, sp)
        if self.inline is not None and self.inline.editing:    # công cụ Thêm chữ đang gõ
            if self.inline.contains(sp):
                self._to_scene = True
                return super().mousePressEvent(e)
            self.inline.commit()
            return
        frame = self._frame_at(sp)
        if frame is None:
            return
        if self.tool == Tool.INK and self._ink_page not in (None, frame.index):
            self.finish_ink()   # chuyển sang trang khác → kết thúc nét vẽ cũ
        self._drag_start, self._drag_page = sp, frame.index
        if self.tool in RECT_TOOLS:
            self._rubber = QGraphicsRectItem(QRectF(sp, sp))
            self._rubber.setPen(QPen(QColor(30, 120, 220), 1, Qt.DashLine))
            self._rubber.setBrush(QColor(30, 120, 220, 40))
            self._rubber.setZValue(20)
            self._scene.addItem(self._rubber)
        elif self.tool == Tool.INK:
            self._ink_page = frame.index
            self._ink_points = [sp]
            if self._ink_item is None:
                self._ink_item = QGraphicsPathItem()
                self._ink_item.setPen(QPen(QColor(25, 90, 220), 2 * self.zoom,
                                           Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                self._ink_item.setZValue(20)
                self._scene.addItem(self._ink_item)
                self._ink_path = QPainterPath()
            self._ink_path.moveTo(sp)

    def mouseMoveEvent(self, e) -> None:
        sp = self.mapToScene(e.position().toPoint())
        if self._to_scene:
            return super().mouseMoveEvent(e)
        if self._pg_press is not None:
            return self._page_move(sp)
        if self._txt_press is not None:
            pno, start = self._txt_press
            if not self._txt_drag:
                d = self.mapFromScene(sp) - self.mapFromScene(start)
                if abs(d.x()) + abs(d.y()) < DRAG_PX:
                    return
                self._txt_drag = True
                self.inline.begin_select(pno)
            fr = self._frames[pno]
            self.inline.select(pno, self._to_pdf(fr, start), self._to_pdf(fr, sp))
            return
        if self.tool in STAMP_TOOLS and self._rubber is None:
            self._update_stamp(sp)
        if self._drag_start is None:
            return super().mouseMoveEvent(e)
        if self._rubber is not None:
            self._hide_stamp()
            self._rubber.setRect(QRectF(self._drag_start, sp).normalized())
        elif self.tool == Tool.INK and self._ink_item is not None:
            self._ink_points.append(sp)
            self._ink_path.lineTo(sp)
            self._ink_item.setPath(self._ink_path)

    def mouseReleaseEvent(self, e) -> None:
        if self._to_scene:
            self._to_scene = False
            return super().mouseReleaseEvent(e)
        if self._pg_press is not None:
            return self._page_release()
        if self._txt_press is not None:
            pno, start = self._txt_press
            self._txt_press = None
            if self._txt_drag:
                self.inline.finish_select()
            elif self.tool == Tool.SELECT:
                self.inline.clear_selection()
            else:
                self.pointClicked.emit(pno, self._to_pdf(self._frames[pno], start))
            return
        if self._drag_start is None:
            return super().mouseReleaseEvent(e)
        sp = self.mapToScene(e.position().toPoint())
        frame = self._frames[self._drag_page]
        start = self._drag_start
        self._drag_start = None
        if self._rubber is not None:
            self._scene.removeItem(self._rubber)
            self._rubber = None
            a, b = self._to_pdf(frame, start), self._to_pdf(frame, sp)
            rect = fitz.Rect(a, b)
            rect.normalize()
            if rect.width < 3 and rect.height < 3:
                # click không kéo: tạo vùng mặc định cho công cụ chèn chữ
                if self.tool == Tool.TEXT:
                    rect = fitz.Rect(a.x, a.y, a.x + 200, a.y + 40)
                elif self.tool in STAMP_TOOLS:
                    rect = fitz.Rect(a, a)   # khung rỗng → dùng kích thước mặc định
                else:
                    return
            self.rectDrawn.emit(frame.index, rect)
        elif self.tool == Tool.INK:
            pts = [self._to_pdf(frame, p) for p in self._ink_points]
            if len(pts) >= 2:
                self._ink_strokes.append([(p.x, p.y) for p in pts])
            self._ink_points = []
        elif self.tool in CLICK_TOOLS:
            self.pointClicked.emit(frame.index, self._to_pdf(frame, sp))

    def leaveEvent(self, e) -> None:
        self._hide_stamp()
        super().leaveEvent(e)

    def finish_ink(self) -> None:
        """Ghi các nét vẽ tay đang chờ thành một chú thích (Enter hoặc đổi công cụ)."""
        if self._ink_strokes and self._ink_page is not None:
            self.inkDrawn.emit(self._ink_page, list(self._ink_strokes))
        self._ink_strokes = []
        self._ink_page = None
        if self._ink_item is not None and self._ink_item.scene() is self._scene:
            self._scene.removeItem(self._ink_item)
        self._ink_item = None

    _EDIT_KEYS = {Qt.Key_B, Qt.Key_I, Qt.Key_U, Qt.Key_L, Qt.Key_E, Qt.Key_R, Qt.Key_J,
                  Qt.Key_Equal, Qt.Key_Plus, Qt.Key_Return, Qt.Key_Enter}

    def event(self, e) -> bool:
        # Đang gõ trong khung soạn: giữ các phím tắt định dạng (Ctrl+B/I/U, Ctrl+L/E/R/J,
        # Ctrl+=…) cho khung soạn thay vì lệnh của cửa sổ (xoay trang, đổi công cụ…)
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.ShortcutOverride and self.inline is not None and self.inline.editing:
            mod = e.modifiers()
            plain = not (mod & (Qt.ControlModifier | Qt.AltModifier)) and e.text()
            if plain or (mod & Qt.ControlModifier and e.key() in self._EDIT_KEYS):
                e.accept()          # gõ chữ (kể cả H, V, P…) không kích hoạt phím tắt công cụ
                return True
        return super().event(e)

    def contextMenuEvent(self, e) -> None:
        if self.tool not in TEXT_TOOLS or self.inline is None:
            return super().contextMenuEvent(e)
        if self.inline.editing:
            return super().contextMenuEvent(e)     # menu Cắt/Chép/Dán của ô chữ
        sp = self.mapToScene(e.pos())
        frame = self._frame_at(sp)
        self.inline.context_menu(e.globalPos(), frame.index if frame else None,
                                 self._to_pdf(frame, sp) if frame else None)

    def keyPressEvent(self, e) -> None:
        if self.inline is not None and (self.tool in TEXT_TOOLS or self.inline.editing):
            if self.inline.key(e):
                return
            if self.inline.editing:
                return super().keyPressEvent(e)    # gõ chữ vào ô đang sửa
        if self.tool == Tool.PAGE:
            if e.key() == Qt.Key_A and e.modifiers() & Qt.ControlModifier:
                self.set_page_selection(list(range(len(self._frames))), emit=True)
                return
            if e.key() == Qt.Key_Escape and self.page_sel:
                self.set_page_selection([], emit=True)
                return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.tool == Tool.INK:
            self.finish_ink()
        elif e.key() == Qt.Key_Escape:
            self._ink_strokes = []
            self.finish_ink()
            self._hide_stamp()
            if self.tool != Tool.HAND:
                self.toolCancelled.emit()
        else:
            super().keyPressEvent(e)
