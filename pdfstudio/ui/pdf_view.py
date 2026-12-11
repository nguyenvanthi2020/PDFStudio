"""Khung xem PDF: cuộn liên tục, phóng to/thu nhỏ, render lười (chỉ trang đang thấy),
và xử lý chuột theo công cụ đang chọn (tô sáng, khung, vẽ tay, ghi chú, sửa chữ…)."""

from __future__ import annotations

from enum import Enum
from typing import Callable

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QGraphicsPathItem,
                               QGraphicsPixmapItem, QGraphicsRectItem,
                               QGraphicsScene, QGraphicsView)

PAGE_GAP = 16
MIN_ZOOM, MAX_ZOOM = 0.2, 6.0


class Tool(Enum):
    HAND = "hand"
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


RECT_TOOLS = {Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.RECT, Tool.TEXT,
              Tool.SIGNATURE, Tool.DIGITAL_SIGN, Tool.REDACT}
STAMP_TOOLS = {Tool.SIGNATURE, Tool.DIGITAL_SIGN}
CLICK_TOOLS = {Tool.NOTE, Tool.EDIT_TEXT, Tool.ERASE, Tool.SIG_DELETE}


def pixmap_to_qpixmap(pix: fitz.Pixmap) -> QPixmap:
    fmt = QImage.Format_RGB888 if pix.n == 3 else QImage.Format_RGBA8888
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()
    return QPixmap.fromImage(img)


class _PageFrame(QGraphicsRectItem):
    def __init__(self, index: int, rect: QRectF) -> None:
        super().__init__(rect)
        self.index = index
        self.setBrush(QBrush(Qt.white))
        self.setPen(QPen(QColor(200, 200, 200)))
        self.image = QGraphicsPixmapItem(self)
        self.image.setPos(rect.topLeft())
        self.image.setTransformationMode(Qt.SmoothTransformation)
        self.rendered_zoom: float | None = None


class PdfView(QGraphicsView):
    rectDrawn = Signal(int, object)          # trang, fitz.Rect (toạ độ chưa xoay)
    pointClicked = Signal(int, object)       # trang, fitz.Point (chưa xoay)
    inkDrawn = Signal(int, object)           # trang, list[list[(x, y)]]
    currentPageChanged = Signal(int)
    zoomChanged = Signal(float)
    toolCancelled = Signal()                 # Esc → quay về công cụ cuộn

    def __init__(self, doc_provider: Callable[[], fitz.Document | None], parent=None) -> None:
        super().__init__(parent)
        self._doc = doc_provider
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
        if tool not in STAMP_TOOLS:
            self._hide_stamp()
        self.tool = tool
        if tool == Tool.HAND:
            self.setDragMode(QGraphicsView.ScrollHandDrag)
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.setDragMode(QGraphicsView.NoDrag)
            cursor = Qt.IBeamCursor if tool in (Tool.EDIT_TEXT, Tool.HIGHLIGHT,
                                                Tool.UNDERLINE, Tool.STRIKE) else Qt.CrossCursor
            self.viewport().setCursor(cursor)

    # ----------------------------------------------------------------- bố cục
    def reload(self, keep_position: bool = True) -> None:
        """Dựng lại toàn bộ trang (gọi sau khi mở file, hoàn tác, thêm/xoá trang)."""
        page = self.current_page() if keep_position else 0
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
        y = PAGE_GAP
        max_w = 0.0
        for i in range(doc.page_count):
            r = doc[i].rect
            w, h = r.width * self.zoom, r.height * self.zoom
            frame = _PageFrame(i, QRectF(-w / 2, y, w, h))
            self._scene.addItem(frame)
            self._frames.append(frame)
            y += h + PAGE_GAP
            max_w = max(max_w, w)
        self._scene.setSceneRect(QRectF(-max_w / 2 - PAGE_GAP, 0, max_w + 2 * PAGE_GAP, y))
        if keep_position and self._frames:
            self.go_to_page(min(page, len(self._frames) - 1))
        self._render_timer.start()

    def refresh_page(self, index: int) -> None:
        if 0 <= index < len(self._frames):
            self._frames[index].rendered_zoom = None
            self._render_visible()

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
        dpr = self.devicePixelRatioF()
        for f in self._frames:
            r = f.rect()
            if keep.intersects(r):
                if f.rendered_zoom != self.zoom:
                    pix = doc[f.index].get_pixmap(
                        matrix=fitz.Matrix(self.zoom * dpr, self.zoom * dpr),
                        annots=True, alpha=False)
                    qp = pixmap_to_qpixmap(pix)
                    qp.setDevicePixelRatio(dpr)
                    f.image.setPixmap(qp)
                    f.image.setPos(r.topLeft())
                    f.rendered_zoom = self.zoom
            elif not far.intersects(r) and f.rendered_zoom is not None:
                f.image.setPixmap(QPixmap())   # giải phóng bộ nhớ trang ở xa
                f.rendered_zoom = None

    # ---------------------------------------------------------------- điều hướng
    def current_page(self) -> int:
        if not self._frames:
            return 0
        center = self.mapToScene(self.viewport().rect().center())
        for f in self._frames:
            r = f.rect()
            if center.y() <= r.bottom() + PAGE_GAP / 2:
                return f.index
        return self._frames[-1].index

    def go_to_page(self, index: int, y_offset: float = 0.0) -> None:
        if 0 <= index < len(self._frames):
            r = self._frames[index].rect()
            self.verticalScrollBar().setValue(
                int(self.mapFromScene(QPointF(0, r.top() - PAGE_GAP / 2 + y_offset)).y()
                    + self.verticalScrollBar().value()))
            self._render_timer.start()

    def set_zoom(self, z: float) -> None:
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
        self.reload(keep_position=False)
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
        self._render_timer.start()

    def mousePressEvent(self, e) -> None:
        if self.tool == Tool.HAND or e.button() != Qt.LeftButton:
            return super().mousePressEvent(e)
        sp = self.mapToScene(e.position().toPoint())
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

    def keyPressEvent(self, e) -> None:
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
