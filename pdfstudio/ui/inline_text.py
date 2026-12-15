"""Làm việc với chữ trên trang (kiểu Word / Acrobat).

Công cụ "Chọn chữ" (V): CHỈ chọn và sao chép – kéo chuột bôi đen, Ctrl+C, Ctrl+A.
Công cụ "Sửa chữ" (Ctrl+E):
  • bấm vào chữ có sẵn → khung soạn hiện tại chỗ, kèm thanh định dạng nổi phía trên đoạn;
    gõ, xoá, Enter xuống dòng; Ctrl+Enter / ✓ / bấm ra ngoài để ghi, Esc để huỷ;
  • bấm vào chỗ trống → gõ chữ mới; kéo chuột → bôi đen để sao chép, xoá, đổi định dạng.
Thanh định dạng nổi: font, cỡ, đậm, nghiêng, gạch chân, gạch ngang, màu, canh trái / giữa /
phải (canh lề áp dụng cho cả đoạn đang sửa).

Mọi thay đổi ghi vào trang qua core/text_edit.py, có hoàn tác (Ctrl+Z).
"""

from __future__ import annotations

import pymupdf as fitz  # PyMuPDF
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QGuiApplication, QPen, QTextCursor
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDoubleSpinBox, QFrame,
                               QGraphicsRectItem, QGraphicsTextItem, QHBoxLayout, QMenu,
                               QToolButton)

from ..core import text_edit as te

SCALE = 4.0          # chữ trong khung soạn vẽ ở cỡ ×4 rồi thu lại → cỡ lẻ (10,5 pt) vẫn đúng


class FormatBar(QFrame):
    """Thanh định dạng nổi, hiện phía trên đoạn chữ đang sửa / vùng đang bôi đen."""

    changed = Signal()
    scriptClicked = Signal(str)          # "sub" | "sup" (nút đã bật) hoặc "" (đã tắt cả hai)
    cancelClicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from .icons import icon
        from .page_dialogs import FontCombo
        self.setObjectName("fmtbar")
        self.setStyleSheet("#fmtbar{background:#ffffff;border:1px solid #94a3b8;border-radius:6px}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(3)
        self.font_box = FontCombo()
        self.font_box.setToolTip("Font chữ (chỉ các font có đủ dấu tiếng Việt)")
        self.font_box.setMinimumWidth(170)
        self.size_box = QDoubleSpinBox()
        self.size_box.setRange(4, 144)
        self.size_box.setSingleStep(0.5)
        self.size_box.setDecimals(1)
        self.size_box.setValue(11)
        self.size_box.setToolTip("Cỡ chữ (pt)")
        self.size_box.setKeyboardTracking(False)

        def tb(text: str, tip: str, css: str) -> QToolButton:
            b = QToolButton()
            b.setText(text)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setStyleSheet(f"QToolButton{{{css};min-width:22px}}")
            return b
        self.bold = tb("B", "Đậm (Ctrl+B)", "font-weight:bold")
        self.italic = tb("I", "Nghiêng (Ctrl+I)", "font-style:italic")
        self.underline = tb("U", "Gạch chân (Ctrl+U)", "text-decoration:underline")
        self.strike = tb("S", "Gạch ngang", "text-decoration:line-through")
        self.sub = tb("X₂", "Chỉ số dưới (Ctrl+=) – vd H₂O", "")
        self.sup = tb("X²", "Chỉ số trên (Ctrl+Shift+=) – vd m², x³", "")
        self.color_btn = QToolButton()
        self.color_btn.setText("A")
        self.color_btn.setToolTip("Màu chữ")
        self.align_group = QButtonGroup(self)
        self.align_group.setExclusive(True)
        self.aligns: dict[str, QToolButton] = {}
        for key, ico, tip in (("left", "align_left", "Canh trái (Ctrl+L)"),
                              ("center", "align_center", "Canh giữa (Ctrl+E)"),
                              ("right", "align_right", "Canh phải (Ctrl+R)"),
                              ("justify", "align_justify", "Canh đều hai bên (Ctrl+J)")):
            b = QToolButton()
            b.setIcon(icon(ico))
            b.setCheckable(True)
            b.setToolTip(tip + " (cả đoạn)")
            self.align_group.addButton(b)
            self.aligns[key] = b
        self.spacing = 1.0
        self.spacing_btn = QToolButton()
        self.spacing_btn.setIcon(icon("line_spacing"))
        self.spacing_btn.setToolTip("Giãn dòng (cả đoạn)")
        self.spacing_btn.setPopupMode(QToolButton.InstantPopup)
        self.spacing_menu = QMenu(self.spacing_btn)
        self.spacing_actions = {}
        for v in te.LINE_SPACINGS:
            a = self.spacing_menu.addAction(f"{v:g}".replace(".", ","))
            a.setCheckable(True)
            a.triggered.connect(lambda _c=False, v=v: self._set_spacing(v, emit=True))
            self.spacing_actions[v] = a
        self.spacing_btn.setMenu(self.spacing_menu)
        self.cancel = QToolButton()
        self.cancel.setText("✕")
        self.cancel.setToolTip("Huỷ đoạn đang sửa (Esc). Bấm ra ngoài đoạn hoặc Ctrl+Enter để ghi "
                               "vào trang")
        for w in (self.font_box, self.size_box, self.bold, self.italic, self.underline,
                  self.strike, self.sub, self.sup, self.color_btn, *self.aligns.values(),
                  self.spacing_btn, self.cancel):
            lay.addWidget(w)
        self._color = QColor(0, 0, 0)
        self._paint_color()
        self._quiet = False
        self.font_box.fontChosen.connect(lambda _f: self._emit())
        self.size_box.valueChanged.connect(lambda _v: self._emit())
        for b in (self.bold, self.italic, self.underline, self.strike):
            b.toggled.connect(lambda _b: self._emit())
        self.align_group.buttonClicked.connect(lambda _b: self._emit())
        self.sub.clicked.connect(lambda on: self._script("sub", on))
        self.sup.clicked.connect(lambda on: self._script("sup", on))
        self.color_btn.clicked.connect(self._pick_color)
        self.cancel.clicked.connect(self.cancelClicked)
        self.set_editing(False)
        self.hide()

    def _script(self, kind: str, on: bool) -> None:
        other = self.sup if kind == "sub" else self.sub
        if on:
            other.setChecked(False)
        if not self._quiet:
            self.scriptClicked.emit(kind if on else "")

    def script(self) -> str | None:
        return "sub" if self.sub.isChecked() else "sup" if self.sup.isChecked() else None

    def set_script(self, sc: str | None) -> None:
        self._quiet = True
        try:
            self.sub.setChecked(sc == "sub")
            self.sup.setChecked(sc == "sup")
        finally:
            self._quiet = False

    def _emit(self) -> None:
        if not self._quiet:
            self.changed.emit()

    def _paint_color(self) -> None:
        self.color_btn.setStyleSheet(f"QToolButton{{color:{self._color.name()};font-weight:bold;"
                                     f"border-bottom:3px solid {self._color.name()};min-width:22px}}")

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Màu chữ")
        if c.isValid():
            self._color = c
            self._paint_color()
            self._emit()

    def _set_spacing(self, v: float, emit: bool = False) -> None:
        self.spacing = v
        for k, a in self.spacing_actions.items():
            a.setChecked(k == v)
        self.spacing_btn.setToolTip(f"Giãn dòng: {v:g} (cả đoạn)".replace(".", ","))
        if emit:
            self._emit()

    def set_spacing(self, v: float) -> None:
        self._set_spacing(v)

    def set_editing(self, on: bool) -> None:
        """on: đang sửa một đoạn (có nút Ghi/Huỷ, canh lề, giãn dòng); off: định dạng vùng bôi đen."""
        for w in (self.cancel, *self.aligns.values(), self.spacing_btn):
            w.setVisible(on)
        self.adjustSize()

    def set_align(self, align: str) -> None:
        self._quiet = True
        try:
            self.aligns.get(align, self.aligns["left"]).setChecked(True)
        finally:
            self._quiet = False

    def align(self) -> str:
        return next((k for k, b in self.aligns.items() if b.isChecked()), "left")

    def set_style(self, st: te.TextStyle, family: str) -> None:
        self._quiet = True
        try:
            self.font_box.set_family(family)
            self.size_box.setValue(st.size)
            self.bold.setChecked(st.bold)
            self.italic.setChecked(st.italic)
            self.underline.setChecked(st.underline)
            self.strike.setChecked(st.strike)
            self.sub.setChecked(st.script == "sub")
            self.sup.setChecked(st.script == "sup")
            self._color = QColor.fromRgbF(*st.color)
            self._paint_color()
        finally:
            self._quiet = False

    def style(self) -> te.TextStyle:
        c = self._color
        return te.TextStyle(self.font_box.family() or None, self.size_box.value(),
                            (c.redF(), c.greenF(), c.blueF()), self.bold.isChecked(),
                            self.italic.isChecked(), self.underline.isChecked(),
                            self.strike.isChecked(), None, self.script())


class InlineText(QObject):
    """Bộ điều khiển chữ tại chỗ cho một PdfView.

    host có: doc() → fitz.Document, apply(trang, hàm(page), thông báo) → ghi có hoàn tác,
    status(chữ), default_family(), can_modify(), edit_with_dialog(trang, điểm) cho trang
    bị xoay."""

    def __init__(self, view, host) -> None:
        super().__init__(view)
        self.view = view
        self.host = host
        self.page: int | None = None
        self.block: te.TextBlock | None = None
        self.new_at: fitz.Point | None = None
        self.item: QGraphicsTextItem | None = None
        self.bg: QGraphicsRectItem | None = None
        self.sel_page: int | None = None
        self.sel_words: list[te.Word] = []
        self._sel_items: list[QGraphicsRectItem] = []
        self._initial: te.TextStyle | None = None
        self._initial_align = "left"
        self._initial_spacing = 1.0
        self._pending = False
        self._reflow = False
        self._box_w = 0.0
        self._words_cache: tuple[int, list] | None = None
        self._bar: FormatBar | None = None
        view.horizontalScrollBar().valueChanged.connect(self._place_bar)
        view.verticalScrollBar().valueChanged.connect(self._place_bar)

    @property
    def bar(self) -> FormatBar:
        if self._bar is None:
            self._bar = FormatBar(self.view.viewport())
            self._bar.changed.connect(self.format_changed)
            self._bar.scriptClicked.connect(self.script_clicked)
            self._bar.cancelClicked.connect(self.cancel)
        return self._bar

    def _select_only(self) -> bool:
        """Công cụ Chọn chữ: chỉ chọn và sao chép."""
        return getattr(self.view.tool, "value", "") == "select"

    def _place_bar(self, *_a) -> None:
        b = self._bar
        if b is None or not b.isVisible():
            return
        if self.item is not None and self.bg is not None:
            r = self.bg.rect()
        elif self._sel_items:
            r = QRectF(self._sel_items[0].rect())
            for it in self._sel_items[1:]:
                r = r.united(it.rect())
        else:
            b.hide()
            return
        b.adjustSize()
        p = self.view.mapFromScene(r.topLeft())
        x = max(4, min(p.x(), self.view.viewport().width() - b.width() - 4))
        y = p.y() - b.height() - 6
        if y < 4:
            y = self.view.mapFromScene(r.bottomLeft()).y() + 6
        b.move(x, y)

    def _show_bar(self, editing: bool) -> None:
        b = self.bar
        b.set_editing(editing)
        b.show()
        b.raise_()
        self._place_bar()

    def _hide_bar(self) -> None:
        if self._bar is not None:
            self._bar.hide()

    # ------------------------------------------------------------ trạng thái
    @property
    def editing(self) -> bool:
        return self.item is not None

    def contains(self, scene_pt: QPointF) -> bool:
        return self.item is not None and self.item.sceneBoundingRect().adjusted(
            -4, -4, 4, 4).contains(scene_pt)

    def _family(self, st: te.TextStyle) -> str:
        return st.family or self.host.default_family()

    def _guard(self) -> bool:
        if not self.host.can_modify():
            self.host.status("Tài liệu bị tác giả giới hạn quyền sửa (Bảo mật ▸ Gỡ bảo mật)")
            return False
        return True

    # ------------------------------------------------------------ bắt đầu sửa / thêm
    def click(self, page_no: int, pt: fitz.Point) -> None:
        """Bấm (không kéo) trên trang với công cụ Sửa chữ."""
        if self.editing:
            self.commit()
            return
        self.clear_selection()
        if not self._guard():
            return
        page = self.host.doc()[page_no]
        if page.rotation:
            self.host.edit_with_dialog(page_no, pt)        # trang xoay: dùng hộp thoại cũ
            return
        block = te.block_at(page, pt)
        if block is not None:
            self._open(page_no, block.style, block.text, block.bbox, block=block, click=pt)
        else:
            self.start_new(page_no, pt)

    def start_new(self, page_no: int, pt: fitz.Point) -> None:
        """Gõ chữ mới tại điểm pt (góc trên trái dòng đầu), theo định dạng trên thanh."""
        if self.editing:
            self.commit()
        if not self._guard():
            return
        st = self.bar.style()
        if not st.family:
            st.family = self.host.default_family()
        self._open(page_no, st, "", fitz.Rect(pt.x, pt.y, pt.x + 200, pt.y + st.size * 1.3),
                   new_at=pt)

    def _open(self, page_no: int, st: te.TextStyle, text: str, rect: fitz.Rect,
              block: te.TextBlock | None = None, new_at: fitz.Point | None = None,
              click: fitz.Point | None = None) -> None:
        v = self.view
        self.page, self.block, self.new_at = page_no, block, new_at
        self._pending = False
        self._reflow = False
        self._box_w = v._from_pdf_rect(page_no, block.bbox).width() if block is not None else 0.0
        sr = v._from_pdf_rect(page_no, rect)
        self._base_rect = sr.adjusted(-2, -2, 2, 2)
        self.bg = QGraphicsRectItem(self._base_rect)
        self.bg.setBrush(QBrush(Qt.white))
        self.bg.setPen(QPen(QColor(37, 99, 235), 1, Qt.DashLine))
        self.bg.setZValue(40)
        v.scene().addItem(self.bg)
        self.item = QGraphicsTextItem()
        self.item.document().setDocumentMargin(0)
        self.item.setZValue(41)
        self.item.setTextInteractionFlags(Qt.TextEditorInteraction)
        v.scene().addItem(self.item)
        self.bar.set_style(st, self._family(st))
        self.bar.set_script(None)
        self._fill_item(block.runs() if block is not None else [[(text, None)]])
        self._initial_align = block.align if block is not None else "left"
        self.bar.set_align(self._initial_align)
        self._initial_spacing = block.line_spacing if block is not None else 1.0
        self.bar.set_spacing(self._initial_spacing)
        self._initial = self.bar.style()
        self._apply_item_style(st)
        top = block.lines[0].bbox.y0 if block else rect.y0
        self.item.setPos(v._from_pdf_rect(page_no, fitz.Rect(rect.x0, top, rect.x0 + 1, top + 1))
                         .topLeft())
        self.item.document().contentsChanged.connect(self._grow_bg)
        self.item.document().contentsChanged.connect(self._notify)
        self._grow_bg()
        self.item.setFocus()
        v.setFocus()
        cur = self.item.textCursor()
        if click is not None and text:
            local = self.item.mapFromScene(v._from_pdf_rect(
                page_no, fitz.Rect(click.x, click.y, click.x + 1, click.y + 1)).topLeft())
            pos = self.item.document().documentLayout().hitTest(local, Qt.FuzzyHit)
            cur.setPosition(max(0, pos))
        else:
            cur.movePosition(QTextCursor.End)
        self.item.setTextCursor(cur)
        self._apply_item_align()
        self._pending = False              # nạp chữ, canh lề ban đầu không phải là sửa
        notify = getattr(self.host, "changed", None)
        if notify:
            notify()
        self._show_bar(True)
        self.host.status("Đang sửa chữ: Enter xuống dòng · Ctrl+Enter hoặc bấm ra ngoài để ghi · "
                         "Esc huỷ")

    def _apply_item_style(self, st: te.TextStyle) -> None:
        if self.item is None:
            return
        f = QFont(self._family(st))
        f.setPixelSize(max(1, round(st.size * SCALE)))
        f.setBold(st.bold)
        f.setItalic(st.italic)
        f.setUnderline(st.underline)
        f.setStrikeOut(st.strike)
        self.item.setFont(f)
        self.item.setScale(self.view.zoom / SCALE)
        self.item.setDefaultTextColor(QColor.fromRgbF(*st.color))

    def _fill_item(self, runs: list[list]) -> None:
        """Nạp chữ vào khung soạn, giữ chỉ số dưới / trên có sẵn (m², H₂O…)."""
        from PySide6.QtGui import QTextCharFormat
        cur = QTextCursor(self.item.document())
        for i, line in enumerate(runs):
            if i:
                cur.insertBlock()
            for txt, sc in line:
                f = QTextCharFormat()
                f.setVerticalAlignment(QTextCharFormat.AlignSubScript if sc == "sub" else
                                       QTextCharFormat.AlignSuperScript if sc == "sup" else
                                       QTextCharFormat.AlignNormal)
                cur.insertText(txt, f)

    def item_runs(self) -> list[list]:
        """Các mẩu thường / chỉ số dưới / trên của từng dòng trong khung soạn."""
        from PySide6.QtGui import QTextCharFormat
        out = []
        blk = self.item.document().begin()
        while blk.isValid():
            text = blk.text()
            line = []
            for fr in blk.textFormats():
                va = fr.format.verticalAlignment()
                sc = ("sub" if va == QTextCharFormat.AlignSubScript else
                      "sup" if va == QTextCharFormat.AlignSuperScript else None)
                piece = text[fr.start:fr.start + fr.length]
                if line and line[-1][1] == sc:
                    line[-1] = (line[-1][0] + piece, sc)
                else:
                    line.append((piece, sc))
            out.append(line or [("", None)])
            blk = blk.next()
        return out

    def script_clicked(self, kind: str) -> None:
        """Nút chỉ số dưới / trên: khi sửa → áp cho chữ đang bôi đen trong khung soạn (hoặc chữ
        gõ tiếp theo); khi bôi đen trên trang → đổi cả vùng chọn."""
        if self.item is not None:
            from PySide6.QtGui import QTextCharFormat
            f = QTextCharFormat()
            f.setVerticalAlignment(QTextCharFormat.AlignSubScript if kind == "sub" else
                                   QTextCharFormat.AlignSuperScript if kind == "sup" else
                                   QTextCharFormat.AlignNormal)
            cur = self.item.textCursor()
            cur.mergeCharFormat(f)
            self.item.setTextCursor(cur)
            self._notify()
            self.item.setFocus()
            self.view.setFocus()
        elif self.sel_words:
            self._apply_restyle()

    def _apply_item_align(self) -> None:
        if self.item is None:
            return
        from PySide6.QtGui import QTextBlockFormat
        align = self.bar.align()
        al = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight,
              "justify": Qt.AlignJustify}[align]
        doc = self.item.document()
        scale = max(self.item.scale(), 1e-6)
        if align == "justify" and not self._reflow and self.block is not None:
            doc.setTextWidth(self._box_w / scale)   # đặt bề rộng trước khi nối dòng
            self._reflow_paragraphs()
        if self._reflow:
            # bề rộng cố định = bề rộng đoạn gốc (không lấy theo khung nền → khung không nở dần)
            doc.setTextWidth(self._box_w / scale)
        elif align != "left" and self._box_w:
            doc.setTextWidth(-1)               # không tự xuống dòng: dòng dài hơn thì khung rộng ra
            doc.setTextWidth(max(doc.idealWidth(), self._box_w / scale))
        elif align != "left":
            doc.setTextWidth(-1)
            doc.setTextWidth(doc.idealWidth())
        else:
            doc.setTextWidth(-1)
        cur = QTextCursor(doc)
        cur.select(QTextCursor.Document)
        bf = QTextBlockFormat()
        bf.setAlignment(al)
        # giãn dòng xem trước trong khung soạn
        bf.setLineHeight(self.bar.spacing * 100 * te.SINGLE_PITCH / 1.17, 1)   # 1 = ProportionalHeight
        cur.mergeBlockFormat(bf)

    def _reflow_paragraphs(self) -> None:
        """Canh đều: nối các dòng của một đoạn thành một đoạn liền (dòng trống tách đoạn) để chữ
        tự xuống dòng trong bề rộng đoạn gốc và dàn đều hai bên như Word."""
        lines = self.item_runs()
        paras: list[list] = []
        cur: list = []
        for ln in lines:
            text = "".join(t for t, _s in ln)
            if not text.strip():
                if cur:
                    paras.append(cur)
                    cur = []
                paras.append([("", None)])
                continue
            ln = list(ln)
            ln[0] = (ln[0][0].lstrip(), ln[0][1])
            ln[-1] = (ln[-1][0].rstrip(), ln[-1][1])
            if cur:
                cur.append((" ", None))
            cur.extend(ln)
        if cur:
            paras.append(cur)
        self.item.document().clear()
        self._fill_item(paras)
        self._reflow = True

    def _grow_bg(self) -> None:
        """Khung nền = vùng đoạn gốc ∪ vùng chữ đang soạn (tính lại từ đầu, không cộng dồn)."""
        if self.item is None or self.bg is None:
            return
        self.bg.setRect(self._base_rect.united(self.item.sceneBoundingRect().adjusted(-2, -2, 2, 2)))
        self._place_bar()

    def _notify(self) -> None:
        """Đang gõ / đổi định dạng trong khung soạn → báo cửa sổ (nút Lưu sáng lên)."""
        self._pending = True
        notify = getattr(self.host, "changed", None)
        if notify:
            notify()

    @property
    def pending(self) -> bool:
        """Khung soạn có thay đổi chưa ghi vào trang."""
        return self.item is not None and self._pending

    def format_changed(self) -> None:
        """Người dùng đổi font/cỡ/kiểu/màu trên thanh định dạng."""
        if self.item is not None:
            self._notify()
            self._apply_item_style(self.bar.style())
            self._apply_item_align()
            self._grow_bg()
            self.item.setFocus()
            self.view.setFocus()
        elif self.sel_words:
            self._apply_restyle()
        # không sửa, không chọn: định dạng này dùng cho chữ gõ mới tiếp theo

    # ------------------------------------------------------------ ghi / huỷ
    def _do(self, page_no, fn, msg) -> None:
        self._words_cache = None
        self.host.apply(page_no, fn, msg)

    def commit(self) -> None:
        if self.item is None:
            return
        if self._reflow:
            # canh đều: mỗi đoạn được ngắt dòng theo số đo font thật trong PDF, vừa bề rộng đoạn gốc
            wst = self.bar.style()
            width = self.block.bbox.width if self.block is not None else 400.0
            runs = []
            for para in self.item_runs():
                if not "".join(t for t, _s in para).strip():
                    runs.append([("", None)])
                else:
                    runs.extend(te.wrap_runs(para, width, wst))
            text = "\n".join("".join(t for t, _s in ln) for ln in runs)
        else:
            text = self.item.toPlainText().replace("\u2029", "\n")
            runs = self.item_runs()
        st = self.bar.style()
        st.script = None                    # chỉ số dưới/trên nằm trong từng mẩu (runs)
        align = self.bar.align()
        if self.block is not None and st == self._initial:
            st = self.block.style          # không đổi định dạng → dòng không sửa giữ nguyên
        if self.block is None or align != self._initial_align:
            st = te.TextStyle(st.family, st.size, st.color, st.bold, st.italic, st.underline,
                              st.strike, align if (self.block is not None or align != "left")
                              else None)
        if self.bar.spacing != self._initial_spacing or self.block is None:
            st = te.TextStyle(st.family, st.size, st.color, st.bold, st.italic, st.underline,
                              st.strike, st.align, None, self.bar.spacing)
        page_no, block, new_at = self.page, self.block, self.new_at
        self._close()
        if block is not None:
            def fn(page, block=block, text=text, st=st, runs=runs):
                return te.rewrite_block(page, block, text, st, runs)
            self._do(page_no, fn, "Đã sửa chữ (Ctrl+Z để hoàn tác)")
        elif new_at is not None and text.strip():
            def fn2(page, text=text, st=st, at=new_at, runs=runs):
                te.insert_lines(page, at, text, st, runs)
                return True
            self._do(page_no, fn2, "Đã thêm chữ (Ctrl+Z để hoàn tác)")

    def cancel(self) -> None:
        if self.item is None:
            return
        self._close()
        self.host.status("Đã huỷ sửa chữ")

    def _close(self) -> None:
        sc = self.view.scene()
        for it in (self.item, self.bg):
            if it is not None and it.scene() is sc:
                sc.removeItem(it)
        self.item = self.bg = None
        self.block = self.new_at = None
        self._pending = False
        self._hide_bar()
        notify = getattr(self.host, "changed", None)
        if notify:
            notify()

    def discard(self) -> None:
        """Cảnh sắp bị dựng lại (đổi tỉ lệ, hoàn tác…): bỏ khung soạn và vùng chọn, không ghi.
        Cửa sổ chính gọi commit() trước những thao tác cần giữ phần đang gõ (lưu, đổi công cụ…)."""
        self._sel_items = []                 # các item sắp bị xoá cùng cảnh
        self.item = self.bg = None
        self.block = self.new_at = None
        self.sel_words = []
        self.sel_page = None
        self._words_cache = None
        self._hide_bar()

    # ------------------------------------------------------------ bôi đen
    def begin_select(self, page_no: int) -> None:
        if self.editing:
            self.commit()
        self.clear_selection()
        self._words_cache = (page_no, te.page_words(self.host.doc()[page_no]))

    def select(self, page_no: int, a: fitz.Point, b: fitz.Point) -> None:
        cache = self._words_cache
        if cache is None or cache[0] != page_no:
            self.begin_select(page_no)
            cache = self._words_cache
        self.sel_page = page_no
        self.sel_words = te.words_between(None, a, b, words=cache[1])
        self._draw_selection()

    def finish_select(self) -> None:
        """Thả chuột sau khi bôi đen: thanh định dạng hiện kiểu chữ của vùng chọn."""
        if not self.sel_words:
            return
        if self._select_only():
            self.host.status(f"Đã chọn {len(self.sel_words)} từ · Ctrl+C sao chép")
            return
        st = te.style_at_words(self.host.doc()[self.sel_page], self.sel_words)
        self.bar.set_style(st, self._family(st))
        self._show_bar(False)
        self.host.status(f"Đã chọn {len(self.sel_words)} từ · Ctrl+C sao chép · Delete xoá · "
                         "đổi font/cỡ/kiểu/màu trên thanh định dạng")

    def select_all(self, page_no: int) -> None:
        if self.editing:
            self.commit()
        self.sel_page = page_no
        self.sel_words = te.page_words(self.host.doc()[page_no])
        self._draw_selection()
        self.finish_select()

    def _draw_selection(self) -> None:
        sc = self.view.scene()
        for it in self._sel_items:
            if it.scene() is sc:
                sc.removeItem(it)
        self._sel_items = []
        if self.sel_page is None:
            return
        for w in self.sel_words:
            it = QGraphicsRectItem(self.view._from_pdf_rect(self.sel_page, w.rect))
            it.setBrush(QColor(37, 99, 235, 70))
            it.setPen(QPen(Qt.NoPen))
            it.setZValue(35)
            sc.addItem(it)
            self._sel_items.append(it)

    def clear_selection(self) -> None:
        self.sel_words = []
        self.sel_page = None
        self._draw_selection()
        if self.item is None:
            self._hide_bar()

    @property
    def has_selection(self) -> bool:
        return bool(self.sel_words)

    def copy(self) -> None:
        if self.sel_words:
            QGuiApplication.clipboard().setText(te.words_text(self.sel_words))
            self.host.status(f"Đã sao chép {len(self.sel_words)} từ")

    def delete_selection(self) -> None:
        if not self.sel_words or self._select_only() or not self._guard():
            return
        page_no, words = self.sel_page, list(self.sel_words)
        self.clear_selection()
        self._do(page_no, lambda page: te.delete_words(page, words) > 0,
                 f"Đã xoá {len(words)} từ (Ctrl+Z để hoàn tác)")

    def _apply_restyle(self) -> None:
        if self._select_only() or not self._guard():
            return
        st = self.bar.style()
        page_no, words = self.sel_page, list(self.sel_words)
        self.clear_selection()
        if not words:
            return
        self._do(page_no, lambda page: (te.restyle_words(page, words, st), True)[1],
                 "Đã đổi định dạng chữ (Ctrl+Z để hoàn tác)")
        # giữ vùng chọn trên chữ vừa ghi lại để đổi tiếp (cỡ, màu…): cùng số từ, bắt đầu
        # từ từ đầu tiên của vùng cũ
        first = fitz.Point(words[0].rect.x0 + 0.5, (words[0].rect.y0 + words[0].rect.y1) / 2)
        allw = te.page_words(self.host.doc()[page_no])
        self._words_cache = (page_no, allw)
        if allw:
            i0 = te._nearest(allw, first)
            self.sel_page = page_no
            self.sel_words = allw[i0:i0 + len(words)]
            self._draw_selection()
            self._show_bar(False)

    def restyle_selection(self) -> None:
        """Menu chuột phải "Đổi font…": đưa con trỏ tới ô font trên thanh định dạng."""
        if self.sel_words and not self._select_only():
            self.finish_select()
            self.bar.font_box.setFocus()
            self.bar.font_box.showPopup()

    def context_menu(self, global_pos, page_no: int | None, pt: fitz.Point | None) -> None:
        m = QMenu(self.view)
        only = self._select_only()
        if self.sel_words:
            m.addAction("Sao chép\tCtrl+C", self.copy)
            if not only:
                m.addAction("Xoá chữ đã chọn\tDelete", self.delete_selection)
                m.addAction("Đổi font / cỡ / kiểu / màu…", self.restyle_selection)
            m.addSeparator()
        if page_no is not None and pt is not None:
            if not only:
                m.addAction("Sửa / thêm chữ tại đây", lambda: self.click(page_no, pt))
            m.addAction("Chọn tất cả chữ trên trang\tCtrl+A", lambda: self.select_all(page_no))
        if not m.isEmpty():
            m.exec(global_pos)

    # ------------------------------------------------------------ phím
    def key(self, e) -> bool:
        """True nếu đã xử lý phím."""
        k, mod = e.key(), e.modifiers()
        ctrl = bool(mod & Qt.ControlModifier)
        if self.editing:
            if k == Qt.Key_Escape:
                self.cancel()
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter) and ctrl:
                self.commit()
                return True
            for key, btn in ((Qt.Key_B, self.bar.bold), (Qt.Key_I, self.bar.italic),
                             (Qt.Key_U, self.bar.underline)):
                if ctrl and k == key:
                    btn.toggle()
                    return True
            for key, al in ((Qt.Key_L, "left"), (Qt.Key_E, "center"), (Qt.Key_R, "right"),
                            (Qt.Key_J, "justify")):
                if ctrl and k == key:
                    self.bar.aligns[al].click()
                    return True
            if ctrl and k in (Qt.Key_Equal, Qt.Key_Plus):
                btn = self.bar.sup if (mod & Qt.ShiftModifier or k == Qt.Key_Plus) else self.bar.sub
                btn.click()
                return True
            return False
        if self.sel_words:
            if ctrl and k == Qt.Key_C:
                self.copy()
                return True
            if k == Qt.Key_Escape:
                self.clear_selection()
                return True
            if self._select_only():
                return False
            if k in (Qt.Key_Delete, Qt.Key_Backspace):
                self.delete_selection()
                return True
            if k == Qt.Key_Escape:
                self.clear_selection()
                return True
            for key, btn in ((Qt.Key_B, self.bar.bold), (Qt.Key_I, self.bar.italic),
                             (Qt.Key_U, self.bar.underline)):
                if ctrl and k == key:
                    btn.toggle()
                    return True
        if ctrl and k == Qt.Key_A:
            self.select_all(self.view.current_page())
            return True
        return False
