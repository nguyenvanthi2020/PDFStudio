"""Mục lục: đọc, dò tiêu đề, ghi dấu trang."""
import pytest

fitz = pytest.importorskip("pymupdf")
from pdfstudio.core import outline as ol  # noqa: E402


def _book(path):
    doc = fitz.open()
    toc = doc.new_page()
    toc.insert_text((72, 60), "CONTENTS", fontsize=16, fontname="hebo")
    for k in range(6):
        toc.insert_text((72, 100 + 20 * k), f"{k + 1}.1. Item {k} ..................... {k + 3}",
                        fontsize=11, fontname="hebo")
    body = "Body text of the report goes here and it is long enough to dominate. " * 2
    plan = [("CHAPTER 1 INTRODUCTION", 16), ("1.1. Background", 12), ("1.2. Goals", 12),
            ("CHAPTER 2 METHODS", 16), ("2.1. Data", 12), ("2.1.1. Sources", 12)]
    for title, size in plan:
        p = doc.new_page()
        p.insert_text((72, 40), "Running header", fontsize=9)
        p.insert_text((72, 100), title, fontsize=size, fontname="hebo")
        for k in range(12):
            p.insert_text((72, 140 + 16 * k), body[:90], fontsize=11)
    doc.save(path)


def test_detect_and_save_headings(tmp_path):
    f = tmp_path / "book.pdf"
    _book(f)
    flat = ol.detect_headings_file(str(f))
    got = [(e.level, e.title, e.page) for e in flat]
    assert got == [(1, "CHAPTER 1 INTRODUCTION", 1), (2, "1.1. Background", 2),
                   (2, "1.2. Goals", 3), (1, "CHAPTER 2 METHODS", 4), (2, "2.1. Data", 5),
                   (3, "2.1.1. Sources", 6)]
    with fitz.open(f) as doc:
        assert ol.read_toc(doc) == []
        assert ol.save_as_bookmarks(doc, flat) == 6
        back = ol.read_toc(doc)
    assert [(e.level, e.title, e.page) for e in back] == got
    assert all(80 < e.y < 100 for e in back)          # nhảy tới đúng dòng tiêu đề, không phải đầu trang
    tree = ol.build_tree(back)
    assert [len(t.children) for t in tree] == [2, 1] and len(tree[1].children[0].children) == 1
    assert ol.current_index(back, 3) == 2 and ol.current_index(back, 0) == -1
    assert ol.current_index(back, 3, y=10) == 1          # đầu trang 4, chưa tới tiêu đề "1.2."


def test_normalize_levels():
    flat = [ol.Entry(3, "a", 0), ol.Entry(1, "b", 1), ol.Entry(4, "c", 2)]
    assert [e.level for e in ol.normalize_levels(flat)] == [1, 1, 2]


def test_toc_from_links(tmp_path):
    doc = fitz.open()
    for _ in range(4):
        doc.new_page()
    toc = doc[0]          # lấy trang sau khi đã thêm đủ trang (đối tượng trang cũ bị vô hiệu)
    items = [(72, "MO DAU", 1, 300), (90, "1. Su can thiet", 1, 500),
             (72, "PHAN 1. CO SO", 2, 120), (90, "1.1. Nguyen ly", 2, 400),
             (108, "1.1.1. Chi tiet", 3, 650)]
    for k, (x, title, page, y) in enumerate(items):
        base = 100 + 20 * k
        toc.insert_text((x, base), f"{title} " + "." * 40 + f" {page}", fontsize=11)
        rect = fitz.Rect(x - 2, base - 12, 540, base + 4)
        toc.insert_link({"kind": fitz.LINK_GOTO, "from": rect, "page": page,
                         "to": fitz.Point(72, y - 20)})
        doc[page].insert_text((72, y), title, fontsize=14, fontname="hebo")
    f = tmp_path / "toc_links.pdf"
    doc.save(f)
    flat, source = ol.auto_outline_file(str(f))
    assert source == "links"
    assert [(e.level, e.title, e.page) for e in flat] == [
        (1, "MO DAU", 1), (2, "1. Su can thiet", 1), (1, "PHAN 1. CO SO", 2),
        (2, "1.1. Nguyen ly", 2), (3, "1.1.1. Chi tiet", 3)]
    ys = [e.y for e in flat]
    for e, (_x, _t, _p, y) in zip(flat, items):
        assert y - 18 < e.y < y, (e.title, e.y)    # đúng dòng tiêu đề (đỉnh chữ ở trên đường chân chữ)
    assert ys


def test_clean_toc_title():
    assert ol._clean_toc_title("MỞ ĐẦU ........................... 1") == "MỞ ĐẦU"
    assert ol._clean_toc_title("2.2.1. Thiết lập hệ tọa độ ....... 6") == "2.2.1. Thiết lập hệ tọa độ"
    assert ol._clean_toc_title("Tiếng Việt.....................23") == "Tiếng Việt"
