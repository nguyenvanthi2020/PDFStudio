"""Kiểm thử giao diện nhiều thẻ – chạy ẩn (offscreen), cần PySide6 + PyMuPDF."""

import os

import pytest

fitz = pytest.importorskip("pymupdf")
pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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
