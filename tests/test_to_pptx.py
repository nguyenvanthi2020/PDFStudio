"""PDF → PowerPoint."""
import pymupdf as fitz
import pytest

from pdfstudio.core import to_pptx as tp

pptx = pytest.importorskip("pptx")


def _pdf(path, pages=2):
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=842, height=595)
        p.insert_text((72, 100), f"Tieu de trang {i + 1}", fontsize=24, fontname="helv",
                      color=(0.8, 0, 0))
        p.insert_text((72, 140), "Noi dung chu thuong", fontsize=12, fontname="helv")
        p.draw_rect(fitz.Rect(400, 300, 600, 450), color=(0, 0, 1), fill=(0.8, 0.9, 1))
        p.insert_text((300, 500), "Chu xoay", fontsize=12, rotate=90)
    doc.save(path)


def test_pure_helpers():
    w, h, k = tp.slide_size_for(842, 595)
    assert (w, h) == (842 * 12700, 595 * 12700) and k == 12700
    w, h, _ = tp.slide_size_for(5000, 3000)          # khổ lớn: thu về ≤ 56 inch
    assert max(w, h) <= tp.MAX_SLIDE_EMU
    assert tp.slide_size_for(842, 595, "16:9")[:2] == tp.WIDE_16_9
    assert tp.clean_font_name("ABCDEF+Arial-BoldMT") == "Arial"
    assert tp.clean_font_name("TimesNewRomanPSMT") == "Times New Roman"
    assert tp.rgb_of(0xCC0000) == (204, 0, 0)


@pytest.mark.parametrize("mode", ["image", "editable"])
def test_convert(tmp_path, mode):
    src, dst = tmp_path / "a.pdf", tmp_path / "a.pptx"
    _pdf(src)
    calls = []
    r = tp.to_pptx(str(src), str(dst), mode=mode, dpi=72, progress=lambda *a: calls.append(a))
    assert r["slides"] == 2 and calls
    prs = pptx.Presentation(str(dst))
    assert len(prs.slides) == 2
    s = prs.slides[0]
    texts = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame]
    if mode == "editable":
        assert any("Tieu de trang 1" in t for t in texts)
        assert not any("xoay" in t for t in texts)       # chữ xoay giữ trong ảnh nền
        run = next(sh for sh in s.shapes if sh.has_text_frame
                   and "Tieu de" in sh.text_frame.text).text_frame.paragraphs[0].runs[0]
        assert abs(run.font.size.pt - 24) < 0.5
        assert run.font.color.rgb == pptx.dml.color.RGBColor(204, 0, 0)
        assert r["text_boxes"] >= 4
    else:
        assert texts == [] and r["text_boxes"] == 0
    assert "Noi dung" in s.notes_slide.notes_text_frame.text


def test_background_has_no_text(tmp_path):
    src = tmp_path / "a.pdf"
    _pdf(src, 1)
    with fitz.open(src) as doc:
        lines = tp._horizontal_lines(doc[0])
        png = tp._background_without_text(doc, 0, lines, 72)
    pdfbg = fitz.open()
    pdfbg.new_page().insert_image(fitz.Rect(0, 0, 842, 595), stream=png)
    assert "Tieu de" not in pdfbg[0].get_text()
    pix = fitz.Pixmap(png)
    # vùng hình chữ nhật xanh vẫn còn
    assert pix.pixel(500, 375) != (255, 255, 255)


def test_page_selection_and_cancel(tmp_path):
    src, dst = tmp_path / "a.pdf", tmp_path / "b.pptx"
    _pdf(src, 3)
    assert tp.to_pptx(str(src), str(dst), pages=[2], dpi=50)["slides"] == 1
    with pytest.raises(InterruptedError):
        tp.to_pptx(str(src), str(dst), dpi=50, cancelled=lambda: True)
