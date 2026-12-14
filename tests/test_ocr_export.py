"""OCR → Word / Excel / PowerPoint / TXT (bước OCR được giả lập để không cần Tesseract)."""
import shutil

import pytest

fitz = pytest.importorskip("pymupdf")
from pdfstudio.core import ocr, ocr_export  # noqa: E402


def _pdf(path):
    doc = fitz.open()
    for i in range(2):
        p = doc.new_page()
        p.insert_text((72, 80), f"BAO CAO TRANG {i + 1}", fontsize=22)
        p.insert_textbox(fitz.Rect(72, 110, 520, 200),
                         "Dong thu nhat cua doan van va dong thu hai cua doan van "
                         "se duoc noi lai thanh mot doan.", fontsize=11)
        p.insert_text((72, 260), "Ma so      Ten       Dien tich", fontsize=11)
        p.insert_text((72, 276), "01          Rung A    12,5", fontsize=11)
    doc.save(path)


@pytest.fixture
def fake_ocr(monkeypatch):
    calls = []

    def fake(src, dst, lang, dpi, skip, pages, progress=None, cancelled=None):
        calls.append((lang, pages))
        shutil.copy(src, dst)
        if progress:
            progress(1, 1, "xong")
        return {"ocr": 2, "skipped": 0}
    monkeypatch.setattr(ocr, "ocr_document", fake)
    return calls


def test_join_lines():
    assert ocr_export.join_lines(["Rừng ngập ", " mặn ven biển"]) == "Rừng ngập mặn ven biển"
    assert ocr_export.join_lines(["the infor-", "mation"]) == "the information"
    assert ocr_export.join_lines(["Hà Nội -", "Hải Phòng"]) == "Hà Nội - Hải Phòng"


@pytest.mark.parametrize("fmt", ["docx", "xlsx", "pptx", "txt", "pdf"])
def test_formats(tmp_path, fake_ocr, fmt):
    src = tmp_path / "scan.pdf"
    _pdf(src)
    dst = tmp_path / f"out.{fmt}"
    seen = []
    st = ocr_export.ocr_export(str(src), str(dst), fmt=fmt, progress=lambda *a: seen.append(a))
    assert dst.is_file() and dst.stat().st_size > 0 and st["ocr"] == 2 and fake_ocr
    if fmt != "pdf":
        assert all(0 <= a[0] <= a[1] == 100 for a in seen)
    if fmt == "docx":
        import docx
        d = docx.Document(str(dst))
        texts = [p.text for p in d.paragraphs]
        assert any("BAO CAO TRANG 1" in t for t in texts)
        assert any("thanh mot doan" in t and "Dong thu nhat" in t for t in texts)
        head = next(p for p in d.paragraphs if p.text == "BAO CAO TRANG 2")
        assert head.runs[0].bold and head.paragraph_format.page_break_before
    elif fmt == "txt":
        assert "BAO CAO TRANG 2" in dst.read_text(encoding="utf-8")
    elif fmt == "pptx":
        import pptx
        prs = pptx.Presentation(str(dst))
        assert len(prs.slides) == 2


def test_cover_text_paints_white(tmp_path):
    from pdfstudio.core import to_pptx as tp
    doc = fitz.open()
    p = doc.new_page(width=200, height=100)
    p.draw_rect(fitz.Rect(0, 0, 200, 100), color=None, fill=(0.5, 0.5, 0.5))
    p.insert_text((20, 50), "Chu", fontsize=20)
    lines = tp._horizontal_lines(p)
    pix = fitz.Pixmap(tp._background_without_text(doc, 0, lines, 72, cover=True))
    x0, y0, x1, y1 = lines[0]["bbox"]
    assert pix.pixel(int((x0 + x1) / 2), int((y0 + y1) / 2)) == (255, 255, 255)
    assert pix.pixel(190, 90) != (255, 255, 255)


def test_unknown_format(tmp_path):
    with pytest.raises(ValueError):
        ocr_export.ocr_export("a.pdf", "b.x", fmt="odt")
