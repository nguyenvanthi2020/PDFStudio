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

from PySide6.QtWidgets import QApplication  # noqa: E402

from pdfstudio.ui.main_window import MainWindow  # noqa: E402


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
