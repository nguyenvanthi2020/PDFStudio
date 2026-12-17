"""Kiểm thử giao diện nhiều thẻ – chạy ẩn (offscreen), cần PySide6 + PyMuPDF."""

import os

import pytest

fitz = pytest.importorskip("pymupdf")
pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Các kiểm thử giao diện vẽ trang ngay trong tiến trình (nhanh, không đợi); tiến trình vẽ
# riêng được kiểm thử ở test_render_view_with_worker bên dưới.
os.environ.setdefault("PDFSTUDIO_INPROCESS_RENDER", "1")
os.environ.setdefault("PDFSTUDIO_NO_UPDATE_CHECK", "1")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from pdfstudio.ui.main_window import MainWindow  # noqa: E402
from pdfstudio.ui.pdf_view import Tool  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _pdf(path, n):
    d = fitz.open()
    for i in range(n):
        d.new_page().insert_text((72, 72), f"Trang {i + 1}")
    d.save(path)
    return str(path)


def test_tabs_open_switch_close(app, tmp_path):
    a, b = _pdf(tmp_path / "a.pdf", 2), _pdf(tmp_path / "b.pdf", 3)
    w = MainWindow()
    assert w.tabs.count() == 1 and w.tab.is_blank
    w.open_file(a)
    assert w.tabs.count() == 1 and w.pdf.page_count == 2      # dùng luôn thẻ trống
    w.open_files([b])
    assert w.tabs.count() == 2 and w.pdf.page_count == 3
    w.open_file(a)                                            # đã mở → chỉ chuyển thẻ
    assert w.tabs.count() == 2 and w.pdf.page_count == 2
    w.tabs.setCurrentIndex(1)
    assert w.thumbs.count() == 3                              # bảng trang theo thẻ hiện tại
    assert w.close_tab(1) and w.tabs.count() == 1
    assert w.close_tab(0) and w.tabs.count() == 1 and w.tab.is_blank
    w.close()


def test_start_page_recent_and_reopen(app, tmp_path):
    from pdfstudio.recent import RecentFiles

    a, b = _pdf(tmp_path / "a.pdf", 1), _pdf(tmp_path / "b.pdf", 1)
    w = MainWindow()
    saved = w.recent.items                     # khôi phục danh sách thật của người dùng sau test
    try:
        w.recent = RecentFiles()
        assert w.tab._stack.currentWidget() is w.tab.start       # thẻ trống → trang bắt đầu
        w.open_file(a)
        assert w.tab._stack.currentWidget() is w.tab.view
        w.open_file(b)
        assert [p.endswith(n) for p, n in zip(w.recent.items, ("b.pdf", "a.pdf"))] == [True, True]
        w._fill_recent_menu()
        assert any("b.pdf" in act.text() for act in w.recent_menu.actions())
        w.close_tab(w.tabs.currentIndex())                         # đóng b
        assert w.a_reopen.isEnabled()
        w.reopen_closed()
        assert w.pdf.path.name == "b.pdf"
        w.recent.add(str(tmp_path / "mat.pdf"))
        assert len(w.recent.prune_missing()) == 1
    finally:
        w.recent = RecentFiles(saved)
        w._recent_changed()
        for i in range(w.tabs.count()):
            w.tabs.widget(i).pdf.close()
        w.close()


def test_zoom_box(app, tmp_path):
    a = _pdf(tmp_path / "z.pdf", 2)
    w = MainWindow()
    try:
        w.open_file(a)
        w.zoom_box.setEditText("135")
        w.zoom_box.lineEdit().returnPressed.emit()
        assert abs(w.view.zoom - 1.35) < 1e-6
        assert w.status_zoom.currentText() == "135%"             # hai ô luôn khớp nhau
        w.status_zoom.setEditText("abc")
        w.status_zoom.lineEdit().returnPressed.emit()
        assert abs(w.view.zoom - 1.35) < 1e-6                    # gõ sai: giữ nguyên
        w.view.set_zoom(2.0)
        assert w.zoom_box.currentText() == "200%"
    finally:
        w.pdf.close()
        w.close()


def test_layers_panel(app, tmp_path):
    d = fitz.open()
    page = d.new_page()
    a = d.add_ocg("Ranh giới", on=True)
    b = d.add_ocg("Nhãn", on=True)
    page.draw_rect(fitz.Rect(50, 50, 200, 200), color=(1, 0, 0), oc=a)
    page.insert_text((60, 100), "Xã Đắk Wil", oc=b)
    p = tmp_path / "lop.pdf"
    d.save(p)
    w = MainWindow()
    try:
        w.open_file(str(p))
        names = [w.layers.tree.topLevelItem(i).text(0)
                 for i in range(w.layers.tree.topLevelItemCount())]
        assert "Ranh giới" in names and "Nhãn" in names
        item = next(w.layers.tree.topLevelItem(i) for i in range(len(names))
                    if w.layers.tree.topLevelItem(i).text(0) == "Nhãn")
        from PySide6.QtCore import Qt
        item.setCheckState(0, Qt.Unchecked)                    # ẩn lớp Nhãn
        from pdfstudio.core.layers import list_layers
        assert not next(x for x in list_layers(w.pdf.doc) if x.text == "Nhãn").on
        assert not w.pdf.has_changes()                         # không coi là đã sửa
        w._on_all_layers(True)
        assert all(x.on for x in list_layers(w.pdf.doc))
    finally:
        w.pdf.close()
        w.close()


def test_render_view_with_worker(app, tmp_path):
    """Khung xem nhận ảnh từ tiến trình vẽ riêng (trang thường và trang khổ lớn vẽ theo ô)."""
    import time

    from pdfstudio.core.document import PdfDocument
    from pdfstudio.ui.pdf_view import PdfView
    from pdfstudio.ui.render_service import RenderClient, RenderService

    d = fitz.open()
    d.new_page().insert_text((72, 72), "Trang thường")
    big = d.new_page(width=4000, height=3000)
    big.draw_rect(fitz.Rect(10, 10, 3990, 2990), color=(0, 0, 1), width=20)
    p = tmp_path / "nang.pdf"
    d.save(p)
    pdf = PdfDocument()
    pdf.open(p)
    service = RenderService()
    service.disabled = False
    client = RenderClient(pdf, service)
    view = PdfView(lambda: pdf.doc, client=client)
    view.resize(900, 700)
    view.show()
    try:
        view.reload(keep_position=False)
        deadline = time.time() + 20
        while time.time() < deadline and view._frames[0].rendered_scale is None:
            app.processEvents()
            time.sleep(0.02)
        assert service.available
        assert view._frames[0].rendered_scale is not None       # ảnh cả trang từ tiến trình vẽ
        view.go_to_page(1)
        view._render_visible()
        deadline = time.time() + 20
        while time.time() < deadline and not view._frames[1].tiles:
            app.processEvents()
            time.sleep(0.02)
        assert view._frames[1].tiles                             # trang khổ lớn: các ô nét
    finally:
        client.close()
        service.shutdown()
        view.close()
        pdf.close()


def test_preview_cache_roundtrip(app, tmp_path, monkeypatch):
    from PySide6.QtGui import QImage

    from pdfstudio.ui import preview_cache

    monkeypatch.setattr(preview_cache, "cache_dir", lambda: tmp_path)
    f = tmp_path / "map.pdf"
    f.write_bytes(b"%PDF-1.4 thu")
    k1 = preview_cache.make_key(f, 0, [(1, True)])
    assert k1 != preview_cache.make_key(f, 0, [(1, False)])        # đổi lớp → khoá khác
    img = QImage(40, 30, QImage.Format_RGB888)
    img.fill(0x336699)
    preview_cache.save(k1, img)
    back = preview_cache.load(k1)
    assert back is not None and (back.width(), back.height()) == (40, 30)
    f.write_bytes(b"%PDF-1.4 da sua noi dung")                     # file đổi → ảnh cũ hết hiệu lực
    assert preview_cache.make_key(f, 0, [(1, True)]) != k1


def test_side_docks_only_with_document(app, tmp_path):
    a = _pdf(tmp_path / "a.pdf", 2)
    w = MainWindow()
    docks = (w.thumb_dock, w.layers_dock)
    assert all(d.isHidden() for d in docks)                    # chưa mở tài liệu: ẩn
    assert not w.thumb_dock.toggleViewAction().isEnabled()
    w.open_file(a)
    assert not any(d.isHidden() for d in docks)
    assert w.thumbs.sizeHint().width() < 260                    # khung Trang gọn
    w.layers_dock.close()                                       # người dùng bấm × khung Lớp
    w.close_tab(0)
    assert all(d.isHidden() for d in docks)
    w.open_file(a)
    assert not w.thumb_dock.isHidden() and w.layers_dock.isHidden()   # nhớ lựa chọn tắt
    w.layers_dock.toggleViewAction().trigger()                  # bật lại từ menu Xem
    assert not w.layers_dock.isHidden() and w._dock_want[w.layers_dock]
    w.close()


def test_tests_do_not_touch_real_settings(app):
    assert os.environ.get("PDFSTUDIO_SETTINGS_INI")
    w = MainWindow()
    assert w.settings.fileName().endswith(".ini")
    w.close()


def _pdf_with_toc(path, n=6):
    d = fitz.open()
    for i in range(n):
        d.new_page().insert_text((72, 72), f"Trang {i + 1}")
    d.set_toc([[1, "Mo dau", 1], [2, "Muc tieu", 2], [1, "Phan 1", 3], [2, "Du lieu", 5]])
    d.save(path)
    return str(path)


def test_outline_panel(app, tmp_path):
    from pdfstudio.ui.outline_panel import fold
    assert fold("Mục Tiêu Đất") == "muc tieu dat"
    w = MainWindow()
    w.open_file(_pdf_with_toc(tmp_path / "toc.pdf"))
    ol = w.outline
    assert len(ol.entries) == 4 and ol.tree.topLevelItemCount() == 2 and not ol.detected
    assert not w.outline_dock.isHidden()
    jumped = []
    ol.entryActivated.connect(lambda p, y: jumped.append(p))
    ol._on_click(ol._items[3])
    assert jumped == [4]
    ol.highlight(3)                               # đang đọc trang 4 → mục "Phan 1"
    assert ol.tree.currentItem().text(0) == "Phan 1"
    ol.search.setText("du lieu")
    vis = [it.text(0) for it in ol._items if not it.isHidden()]
    assert vis == ["Phan 1", "Du lieu"]
    w.open_file(_pdf(tmp_path / "plain.pdf", 2))  # không có mục lục → nút Dò tiêu đề
    assert w.outline.entries == [] and not w.outline.btn_detect.isHidden()
    from pdfstudio.core.outline import Entry
    w.tab.detected_outline = [Entry(1, "A", 0, 10.0), Entry(2, "B", 1, 0.0)]
    w._refresh_outline()
    assert w.outline.detected and not w.outline.btn_save.isHidden()
    w.save_outline()
    assert len(w.pdf.doc.get_toc()) == 2 and w.pdf.modified and not w.outline.detected
    w.undo()
    assert w.pdf.doc.get_toc() == []
    w.pdf.modified = False                     # không để hộp thoại "Lưu lại?" chặn kiểm thử
    w.close()


def test_flip_view(app, tmp_path):
    from pdfstudio.ui.flip_view import FlipView
    from pdfstudio.core.document import PdfDocument
    pdf = PdfDocument()
    pdf.open(_pdf(tmp_path / "f.pdf", 5))
    v = FlipView(pdf, None, start_page=3, double=True)
    v.resize(900, 600)
    assert v.spreads[v.k] == (3, 4) and v.label.text() == "Trang 4–5 / 5"
    v.prev()
    assert v.spreads[v.k] == (1, 2)
    v._t = 0.3                                  # vẽ giữa hiệu ứng lật (không lỗi)
    v.book.grab()
    v._t = 0.8
    v.book.grab()
    v.anim.stop()
    v._anim_done()
    v.set_double(False)
    assert v.spreads[v.k] == (None, 1) and v.label.text() == "Trang 2 / 5"
    v.request_images()
    for _ in range(10):
        app.processEvents()
    assert 1 in v._cache                        # vẽ tại chỗ khi không có tiến trình vẽ
    v.next()
    v.last()
    assert v.current_page == 4
    got = []
    v.closed.connect(got.append)
    v.close()
    assert got == [4]
    pdf.close()


def test_update_release_roundtrip(app, tmp_path):
    from pdfstudio.core.updater import Release
    from pdfstudio.ui import update_runner as ur
    rel = Release("1.2.0", "v1.2.0", "PDF Studio 1.2.0", "## Mới", "https://x", "PDFStudio_Setup_1.2.0.exe",
                  "https://x/a.exe", 123, "ab" * 32, "2026-12-20")
    f = ur.write_release(rel, tmp_path / "u")
    assert ur.read_release(f) == rel
    assert ur.wait_pid(0) is True


def test_ocr_ai_dialogs(app, tmp_path, monkeypatch):
    monkeypatch.setenv("PDFSTUDIO_AI_DIR", str(tmp_path / "ai"))
    from pdfstudio.ui.ai_pack_dialog import AiPackDialog, device_setting
    from pdfstudio.ui.dialogs import OcrDialog
    w = MainWindow()
    assert w.a_ai_pack.isEnabled() and w.a_ai_pack.text() == "Gói OCR-AI…"
    d = OcrDialog(["vie", "eng"], 3, w, engine="ai", ai_installed=False)
    assert d.engine.currentData() == "ai" and "chưa cài" in d.engine.currentText()
    assert not d.lang.isEnabled()
    d.engine.setCurrentIndex(0)
    assert d.engine.currentData() == "tesseract" and d.lang.isEnabled()
    p = AiPackDialog(w.settings, w)
    assert "Chưa cài" in p.status.text()
    assert not p.b_remove.isEnabled() and not p.b_test.isEnabled()
    assert device_setting(w.settings) in ("auto", "cpu", "cuda")
    w.close()


def _use_fake_fonts():
    from pdfstudio.config import vietnamese_font
    from pdfstudio.core import fonts
    f = vietnamese_font()
    fonts.set_faces([fonts.Face("Arial", "Regular", f, 0, False, False, True)] if f else [])


def test_inline_text_edit_select_delete(app, tmp_path):
    from pdfstudio.core import text_edit as te
    _use_fake_fonts()

    def _t(win):                                       # PyMuPDF trả dấu cách không ngắt (U+00A0)
        return win.pdf.page(0).get_text().replace("\u00a0", " ")
    a = _pdf(tmp_path / "a.pdf", 1)
    w = MainWindow()
    w.open_file(a)
    w.set_tool(Tool.EDIT_TEXT)
    il = w.view.inline
    page = w.pdf.page(0)
    r = page.search_for("Trang 1")[0]
    il.click(0, r.tl + (2, 3))                         # bấm vào chữ có sẵn → khung soạn tại chỗ
    assert il.editing and il.item.toPlainText() == "Trang 1"
    assert il.bar.isVisibleTo(w.view.viewport()) and il.bar.cancel.isVisibleTo(il.bar)
    assert il.bar.align() == "left"
    assert not w.a_save.isEnabled()                    # chưa gõ gì: nút Lưu còn tối
    il.item.setPlainText("Trang đã sửa tại chỗ")
    assert il.pending and w.a_save.isEnabled()        # đang gõ dở: nút Lưu sáng lên
    il.commit()
    assert not il.editing and "Trang đã sửa tại chỗ" in _t(w)
    assert w.pdf.modified
    w.undo()
    assert "Trang 1" in _t(w)
    il.click(0, fitz.Point(300, 400))                  # chỉ số dưới khi gõ: H₂O
    il.item.setPlainText("H2O")
    cur = il.item.textCursor()
    cur.setPosition(1)
    from PySide6.QtGui import QTextCursor
    cur.setPosition(2, QTextCursor.KeepAnchor)
    il.item.setTextCursor(cur)
    il.bar.sub.click()
    assert il.item_runs() == [[("H", None), ("2", "sub"), ("O", None)]]
    il.commit()
    assert "H" in _t(w) and "O" in _t(w)
    il.click(0, fitz.Point(300, 500))                  # chỗ trống → gõ chữ mới
    assert il.editing and il.new_at is not None
    il.item.setPlainText("Chữ mới\nDòng hai")
    il.commit()
    assert "Chữ mới" in _t(w) and "Dòng hai" in _t(w)
    il.click(0, fitz.Point(300, 650))
    il.cancel()                                        # Esc: không ghi gì
    assert not il.editing
    p = w.pdf.page(0)
    r1, r2 = p.search_for("Chữ")[0], p.search_for("hai")[0]
    il.select(0, r1.tl + (1, 3), r2.br - (1, 3))
    assert il.has_selection
    il.copy()
    assert QApplication.clipboard().text() == "Chữ mới\nDòng hai"
    il.finish_select()
    assert il.bar.isVisibleTo(w.view.viewport()) and not il.bar.cancel.isVisibleTo(il.bar)
    il.bar.size_box.setValue(18)                       # đổi cỡ trên thanh định dạng → áp dụng ngay
    assert il.has_selection                            # vẫn giữ vùng chọn để đổi tiếp
    il.bar.underline.setChecked(True)
    p = w.pdf.page(0)
    words = te.words_between(p, p.search_for("Chữ")[0].tl + (1, 3), p.search_for("Chữ")[0].tl + (1, 3))
    assert abs(te.style_at_words(p, words).size - 18) < 0.6
    il.select(0, p.search_for("Chữ")[0].tl + (1, 3), p.search_for("mới")[0].br - (1, 3))
    il.delete_selection()
    assert "Chữ mới" not in _t(w)
    il.click(0, fitz.Point(300, 700))                  # đang gõ dở thì lưu → tự ghi trước
    il.item.setPlainText("Ghi khi lưu")
    out = tmp_path / "luu.pdf"
    w.pdf.path = out
    assert w.save()                                    # lưu: ghi đoạn đang gõ rồi lưu
    assert "Ghi khi lưu" in _t(w) and not w.a_save.isEnabled()   # lưu xong: nút Lưu tối lại
    w.set_tool(Tool.SELECT)                            # công cụ Chọn chữ: chỉ chọn và sao chép
    p = w.pdf.page(0)
    r = p.search_for("Ghi")[0]
    il.select(0, r.tl + (1, 3), r.br - (1, 3))
    il.finish_select()
    assert not il.bar.isVisibleTo(w.view.viewport())   # không có thanh định dạng
    il.copy()
    assert QApplication.clipboard().text() == "Ghi"
    il.delete_selection()                              # bị bỏ qua ở công cụ Chọn chữ
    assert "Ghi khi lưu" in _t(w)
    w.set_tool(Tool.HAND)
    # canh giữa một đoạn khi sửa
    w.set_tool(Tool.EDIT_TEXT)
    r = w.pdf.page(0).search_for("Ghi")[0]
    il.click(0, r.tl + (1, 3))
    il.bar.aligns["center"].click()
    w0 = il.bg.rect().width()
    for _ in range(3):                                 # bấm canh đều nhiều lần: khung không nở ra
        il.bar.aligns["justify"].click()
    assert il.bg.rect().width() <= w0 + 6
    assert il._reflow and len(il.item_runs()) == 1
    il.bar.spacing_actions[1.5].trigger()
    assert il.bar.spacing == 1.5 and il.bar.aligns["justify"].isVisibleTo(il.bar)
    il.commit()
    assert "Ghi khi lưu" in _t(w)
    w.pdf.modified = False
    w.close()


def test_page_geometry_dialogs(app, tmp_path):
    from pdfstudio.ui.page_dialogs import (AutoCropDialog, CropApplyDialog, DefaultFontDialog,
                                           DeskewDialog, PageSizeDialog)
    _use_fake_fonts()
    a = _pdf(tmp_path / "a.pdf", 3)
    w = MainWindow()
    w.open_file(a)
    d = DeskewDialog(3, 1, [], w._page_image, lambda p: 1.25, w)
    app.processEvents()
    assert d.angle == pytest.approx(1.2, abs=0.11)    # tự nhận góc khi mở
    d.slider.setValue(-35)
    assert d.angle == pytest.approx(-3.5)
    assert d.scope.pages() == [1]
    d.scope.r_range.setChecked(True)
    d.scope.range.setText("1-2")
    assert d.scope.pages() == [0, 1]
    w._apply_deskew({0: 2.0})
    assert w.pdf.modified and w.pdf.page(0).rect.width == pytest.approx(595, abs=1)
    c = CropApplyDialog(3, 0, [0, 2], "100 × 100 mm", w)
    assert c.scope.pages() == [0, 2]
    c.scope.r_all.setChecked(True)
    assert c.scope.pages() == [0, 1, 2]
    s = PageSizeDialog(3, 0, [], "210 × 297 mm", w)
    assert s.paper.currentData() == "A4" and s.fit.currentData() is True
    ac = AutoCropDialog(3, 0, [], w)
    assert ac.pad_pt == pytest.approx(5 * 72 / 25.4)
    f = DefaultFontDialog("Arial", "Arial", w)
    f.font_box.showPopup()
    f.font_box.hidePopup()
    assert f.font_box.family() == "Arial"
    w.pdf.modified = False
    w.close()


def test_close_window_asks_all_or_current(app, tmp_path, monkeypatch):
    a, b = _pdf(tmp_path / "a.pdf", 1), _pdf(tmp_path / "b.pdf", 2)
    w = MainWindow()
    w.open_files([a, b])
    assert w._open_docs() == 2
    monkeypatch.setattr(MainWindow, "_ask_close_which", lambda self: "current")
    assert not w.close()                               # chỉ đóng tệp đang xem, cửa sổ còn
    assert w._open_docs() == 1 and w.pdf.page_count == 1
    monkeypatch.setattr(MainWindow, "_ask_close_which", lambda self: "cancel")
    w.open_file(b)
    assert not w.close() and w._open_docs() == 2       # Huỷ: không đóng gì
    w.quit_all()                                       # Tệp ▸ Thoát: đóng hết, không hỏi
    assert not w.isVisible()


def test_grid_layout_and_page_tool(app, tmp_path):
    a = _pdf(tmp_path / "a.pdf", 6)
    w = MainWindow()
    w.resize(1400, 900)
    w.show()
    w.open_file(a)
    app.processEvents()
    v = w.view
    v.set_zoom(0.25)                                   # thu nhỏ → xếp lưới nhiều trang một hàng
    assert v.cols > 1
    f0, f1 = v._frames[0].rect(), v._frames[1].rect()
    assert abs(f0.top() - f1.top()) < 1 and f1.left() > f0.right()
    w.set_tool(Tool.PAGE)
    v.set_page_selection([0, 1], emit=True)
    assert w.thumbs.selected_pages() == [0, 1]
    at, _p, _q = v._drop_target(v._frames[4].rect().center() + QPointF(5, 0))
    assert at == 5                                     # nửa phải trang 5 → chèn sau trang 5
    w._on_pages_moved([0, 1], at)
    texts = [w.pdf.page(i).get_text().strip() for i in range(6)]
    assert texts == ["Trang 3", "Trang 4", "Trang 5", "Trang 1", "Trang 2", "Trang 6"]
    assert v.page_sel == [3, 4]
    w.undo()
    v.set_zoom(1.25)
    assert v.cols == 1
    w.pdf.modified = False
    w.close()


def test_drop_pdf_into_view_inserts_at_gap(app, tmp_path):
    a = _pdf(tmp_path / "a.pdf", 3)
    b = _pdf(tmp_path / "b.pdf", 2)
    w = MainWindow()
    w.resize(1200, 900)
    w.show()
    w.open_file(a)
    app.processEvents()
    v = w.view
    r0, r1 = v._frames[0].rect(), v._frames[1].rect()
    assert v.insert_index_at(r0.center()) == 1               # trên trang 1 → ghép sau trang 1
    gap = QPointF(r0.center().x(), (r0.bottom() + r1.top()) / 2)
    assert v.insert_index_at(gap) == 1                       # khe giữa trang 1 và 2
    above = QPointF(r0.center().x(), r0.top() - 5)
    assert v.insert_index_at(above) == 0                     # phía trên trang đầu
    w._on_pdfs_dropped([b], 1)
    texts = [w.pdf.page(i).get_text().strip() for i in range(w.pdf.page_count)]
    assert texts == ["Trang 1", "Trang 1", "Trang 2", "Trang 2", "Trang 3"]
    w.undo()
    assert w.pdf.page_count == 3
    w._open_dropped_in_tabs([b])                             # thả vào khung Trang → thẻ mới
    assert w.tabs.count() == 2 and w.pdf.page_count == 2
    for i in range(w.tabs.count()):
        w.tabs.widget(i).pdf.modified = False
    w.close()
