"""OCR → Word / Excel / PowerPoint / TXT: luồng xuất (bước phân tích trang được giả lập)."""
import pytest

pytest.importorskip("pymupdf")
from pdfstudio.core import ocr, ocr_export  # noqa: E402


def test_join_lines():
    assert ocr_export.join_lines(["Rừng ngập ", " mặn ven biển"]) == "Rừng ngập mặn ven biển"
    assert ocr_export.join_lines(["the infor-", "mation"]) == "the information"
    assert ocr_export.join_lines(["Hà Nội -", "Hải Phòng"]) == "Hà Nội - Hải Phòng"


def test_formats_listed():
    assert list(ocr_export.FORMATS) == ["pdf", "docx", "docx_layout", "xlsx", "pptx", "txt"]


@pytest.mark.parametrize("fmt", ["docx", "docx_layout", "xlsx", "pptx", "txt"])
def test_export_formats(tmp_path, monkeypatch, fmt):
    pytest.importorskip("cv2")
    from test_ocr_layout import _fake_layout
    calls = []

    def fake(src, pages, lang, dpi, keep_image=False, progress=None, cancelled=None, engine=None):
        calls.append((lang, dpi, keep_image))
        if progress:
            progress(1, 1, "xong")
        return [_fake_layout()]
    monkeypatch.setattr(ocr_export, "analyze_pages", fake)
    dst = tmp_path / ("out" + ocr_export.FORMATS[fmt][1])
    seen = []
    st = ocr_export.ocr_export("x.pdf", str(dst), fmt=fmt, dpi=300,
                               progress=lambda *a: seen.append(a))
    assert dst.is_file() and dst.stat().st_size > 0
    assert st["ocr"] == 1 and st["tables"] == 1 and st["figures"] == 1
    assert calls == [("vie+eng", 300, fmt == "pptx")]
    assert all(0 <= a[0] <= a[1] == 100 for a in seen)


def test_unknown_format():
    with pytest.raises(ValueError):
        ocr_export.ocr_export("a.pdf", "b.x", fmt="odt")


def test_map_back_rotations():
    # trang gốc 100 × 200; điểm (10, 20) sau khi xoay 90° ngược chiều kim đồng hồ nằm ở (20, 90)
    assert ocr._map_back(20, 90, 90, 100, 200) == (10, 20)
    assert ocr._map_back(180, 10, 270, 100, 200) == (10, 20)
    assert ocr._map_back(90, 180, 180, 100, 200) == (10, 20)
    assert ocr._map_back(10, 20, 0, 100, 200) == (10, 20)
