"""Tiến trình vẽ trang riêng (file nặng không làm treo cửa sổ) và lớp nội dung (OCG)."""

import multiprocessing as mp

import pytest

fitz = pytest.importorskip("pymupdf")

from pdfstudio.core import layers as layer_ops  # noqa: E402
from pdfstudio.core import render_worker  # noqa: E402


def _layered_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=600, height=400)
    a = doc.add_ocg("Ranh giới xã", on=True)
    b = doc.add_ocg("Hiện trạng rừng", on=True)
    page.draw_rect(fitz.Rect(50, 50, 550, 350), color=(1, 0, 0), width=8, oc=a)
    page.draw_rect(fitz.Rect(100, 100, 300, 300), color=None, fill=(0, 0.6, 0), oc=b)
    doc.new_page(width=3000, height=2000)          # trang khổ lớn → vẽ theo ô
    return doc.tobytes()


def test_layers_list_and_toggle():
    doc = fitz.open(stream=_layered_pdf(), filetype="pdf")
    lays = layer_ops.list_layers(doc)
    names = [lay.text for lay in lays]
    assert "Ranh giới xã" in names and "Hiện trạng rừng" in names
    assert layer_ops.has_layers(doc)
    green = next(lay for lay in lays if lay.text == "Hiện trạng rừng")
    px_on = doc[0].get_pixmap(clip=fitz.Rect(150, 150, 160, 160)).pixel(5, 5)
    layer_ops.set_visible(doc, green.number, False)
    assert not next(x for x in layer_ops.list_layers(doc) if x.text == "Hiện trạng rừng").on
    px_off = doc[0].get_pixmap(clip=fitz.Rect(150, 150, 160, 160)).pixel(5, 5)
    assert px_on != px_off and px_off[:3] == (255, 255, 255)


def test_hiding_layer_is_not_an_edit(tmp_path):
    from pdfstudio.core.document import PdfDocument

    p = tmp_path / "ban_do.pdf"
    p.write_bytes(_layered_pdf())
    d = PdfDocument()
    d.open(p)
    lay = layer_ops.list_layers(d.doc)[0]
    d.set_layer_visible(lay.number, False)
    assert not d.has_changes()          # chỉ đổi cách xem → không hỏi lưu khi đóng
    d.close()


def test_undo_memory_budget(tmp_path, monkeypatch):
    from pdfstudio.core import document

    monkeypatch.setattr(document, "UNDO_BUDGET_MB", 0)     # ép giới hạn nhỏ nhất
    p = tmp_path / "a.pdf"
    p.write_bytes(_layered_pdf())
    d = document.PdfDocument()
    d.open(p)
    for _ in range(5):
        d.checkpoint()
    assert len(d._undo) == 1                # luôn còn ít nhất một bước hoàn tác
    d.close()


def test_worker_process_renders_tiles_and_layers():
    ctx = mp.get_context("spawn")
    req_r, req_w = ctx.Pipe(duplex=False)
    resp_r, resp_w = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=render_worker.serve, args=(req_r, resp_w), daemon=True)
    proc.start()
    try:
        data = _layered_pdf()
        doc = fitz.open(stream=data, filetype="pdf")
        states = layer_ops.states(doc)
        req_w.send(("open", 1, "1:1", ("bytes", data), None, states))
        msg = resp_r.recv()
        assert msg[:4] == ("opened", 1, "1:1", 2)
        # cả trang 0 ở tỉ lệ 1, và một ô 512×512 của trang khổ lớn ở tỉ lệ 2
        req_w.send(("jobs", (1, "view"), 1, [(10, 0, 1.0, None, 1),
                                             (11, 1, 2.0, (256, 256, 512, 512), 0)]))
        got = {}
        for _ in range(2):
            m = resp_r.recv()
            assert m[0] == "img", m
            got[m[3]] = m
        assert got[10][6:8] == (600, 400)
        assert got[11][4:8] == (512, 512, 512, 512)          # x, y, w, h (điểm ảnh)
        # tắt lớp màu xanh → ảnh vẽ lại khác ảnh cũ
        green = next(lay for lay in layer_ops.list_layers(doc) if lay.text == "Hiện trạng rừng")
        req_w.send(("layers", 1, "1:1", [(green.number, False)]))
        req_w.send(("jobs", (1, "view"), 2, [(12, 0, 1.0, None, 1)]))
        m = resp_r.recv()
        assert m[0] == "img" and m[3] == 12 and m[-1] != got[10][-1]
        req_w.send(("quit",))
        proc.join(5)
        assert not proc.is_alive()
    finally:
        if proc.is_alive():
            proc.terminate()


def test_heavy_map_timing():
    """Đo thời gian với một bản đồ nặng thật (đặt đường dẫn vào biến PDFSTUDIO_HEAVY_PDF).

    Ví dụ:  $env:PDFSTUDIO_HEAVY_PDF="D:\\BanDo\\NamNung_KV1.pdf"; python -m pytest -q -s -k heavy
    """
    import os
    import time

    path = os.environ.get("PDFSTUDIO_HEAVY_PDF")
    if not path or not os.path.isfile(path):
        pytest.skip("chưa đặt PDFSTUDIO_HEAVY_PDF")
    doc = fitz.open(path)
    page = doc[0]
    t0 = time.perf_counter()
    dl = page.get_displaylist(annots=True)
    t1 = time.perf_counter()
    dl.get_pixmap(matrix=fitz.Matrix(0.5, 0.5), alpha=False)
    t2 = time.perf_counter()
    r = page.rect
    dl.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False,
                  clip=fitz.Rect(r.x0, r.y0, r.x0 + 512, r.y0 + 512))
    t3 = time.perf_counter()
    dl.get_pixmap(matrix=fitz.Matrix(0.06, 0.06), alpha=False)
    t4 = time.perf_counter()
    print(f"\n  đọc trang (một lần): {t1 - t0:.2f} s | ảnh xem trước: {t2 - t1:.2f} s | "
          f"một ô 1024 px: {t3 - t2:.2f} s | hình thu nhỏ vẽ lại: {t4 - t3:.2f} s")
