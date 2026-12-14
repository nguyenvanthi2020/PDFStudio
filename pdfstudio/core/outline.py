"""Mục lục (dấu trang / bookmark) của PDF và dò tiêu đề khi tài liệu chưa có mục lục.

Không phụ thuộc Qt.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

import pymupdf as fitz  # PyMuPDF

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]


@dataclass
class Entry:
    level: int
    title: str
    page: int                 # chỉ số trang, từ 0; -1 = không trỏ vào trang trong tài liệu
    y: float = 0.0            # toạ độ đỉnh trên trang (pt), 0 = đầu trang
    children: list[Entry] = field(default_factory=list)


# ------------------------------------------------------------------ đọc mục lục có sẵn
def read_toc(doc: fitz.Document) -> list[Entry]:
    """Danh sách phẳng các mục theo thứ tự trong tài liệu."""
    out = []
    try:
        toc = doc.get_toc(simple=False)
    except Exception:  # noqa: BLE001
        return []
    for item in toc:
        lvl, title, page = int(item[0]), str(item[1] or "").strip(), int(item[2]) - 1
        y = 0.0
        dest = item[3] if len(item) > 3 and isinstance(item[3], dict) else {}
        to = dest.get("to")
        if to is not None and 0 <= page < doc.page_count:
            try:                      # PyMuPDF trả toạ độ gốc trên-trái, như khi ghi bằng set_toc
                y = min(max(0.0, float(to.y)), doc[page].rect.height)
            except Exception:  # noqa: BLE001
                y = 0.0
        out.append(Entry(lvl, title or "(không tên)", page if page < doc.page_count else -1, y))
    return out


def build_tree(flat: list[Entry]) -> list[Entry]:
    """Gắn các mục phẳng (có level) thành cây."""
    roots: list[Entry] = []
    stack: list[Entry] = []
    for e in flat:
        e.children = []
        while stack and stack[-1].level >= e.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(e)
        stack.append(e)
    return roots


def current_index(flat: list[Entry], page: int, y: float | None = None) -> int:
    """Mục đang đọc: mục cuối cùng bắt đầu trước (hoặc tại) vị trí page/y. -1 nếu chưa tới mục nào.

    y=None: chỉ biết trang đang xem → tính cả các mục nằm trên trang đó (như Navigation của Word)."""
    best = -1
    for i, e in enumerate(flat):
        if e.page < 0:
            continue
        if e.page < page or (e.page == page and (y is None or e.y <= y + 1)):
            best = i
    return best


# ------------------------------------------------------------------ dò tiêu đề
_KEYWORD = re.compile(
    r"^(PHẦN|CHƯƠNG|Phần|Chương|MỤC|PHỤ LỤC|Phụ lục|PART|CHAPTER|Chapter)\s+[\dIVXLCivxlc]+\b"
    r"|^(MỞ ĐẦU|KẾT LUẬN|KẾT LUẬN VÀ KIẾN NGHỊ|TÀI LIỆU THAM KHẢO|LỜI MỞ ĐẦU|LỜI NÓI ĐẦU|"
    r"LỜI CAM ĐOAN|LỜI CẢM ƠN|TÓM TẮT|DANH MỤC\b.*|MỤC LỤC|PHỤ LỤC)\s*$")
_NUMBERED = re.compile(r"^((?:\d{1,2}\.)+\d{0,2})\.?\s+\S")       # 1. / 1.1. / 2.2.1 / 2.2.1.
_ROMAN = re.compile(r"^([IVX]{1,4})\.\s+\S")
_TOC_LINE = re.compile(r"(\.{3,}|…{2,}|\s{3,})\s*\d{1,4}\s*$")       # dòng mục lục: "… 12"


def _numbering_depth(text: str) -> int:
    m = _NUMBERED.match(text)
    if not m:
        return 0
    return len([p for p in m.group(1).split(".") if p])


def _page_lines(page: fitz.Page) -> list[tuple[str, float, bool, float]]:
    """[(chữ, cỡ, đậm, y)] cho từng dòng ngang của trang."""
    out = []
    d = page.get_text("dict", sort=True)
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            dx, dy = line.get("dir", (1, 0))
            if abs(dy) > 0.01:
                continue
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = re.sub(r"\s+", " ", "".join(s["text"] for s in spans)).strip()
            n = sum(len(s["text"].strip()) for s in spans) or 1
            size = sum(s.get("size", 0) * len(s["text"].strip()) for s in spans) / n
            bold_chars = sum(len(s["text"].strip()) for s in spans
                             if s.get("flags", 0) & 16 or "bold" in s.get("font", "").lower())
            out.append((text, round(size, 1), bold_chars / n > 0.6, line["bbox"][1]))
    return out


def detect_headings(doc: fitz.Document, max_pages: int = 600,
                    progress: Progress | None = None,
                    cancelled: Cancelled | None = None) -> list[Entry]:
    """Đoán mục lục từ tiêu đề: dòng ngắn, chữ đậm hoặc to hơn chữ thân bài, có đánh số
    (1., 1.1., 2.2.1.), từ khoá (PHẦN, CHƯƠNG, MỞ ĐẦU…) hoặc viết hoa toàn bộ.

    Bỏ trang mục lục (dòng kết thúc bằng số trang), tiêu đề chạy lặp ở đầu/chân trang.
    """
    n = min(doc.page_count, max_pages)
    pages: list[list[tuple[str, float, bool, float]]] = []
    sizes: Counter = Counter()
    texts: Counter = Counter()
    for i in range(n):
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")
        if progress and i % 10 == 0:
            progress(i, n, f"Đang dò tiêu đề: trang {i + 1}/{n}")
        lines = _page_lines(doc[i])
        pages.append(lines)
        for text, size, _b, _y in lines:
            sizes[size] += len(text)
            texts[text] += 1
    if not sizes:
        return []
    body = sizes.most_common(1)[0][0]
    repeated = {t for t, c in texts.items() if c >= max(3, n // 4)}

    cands: list[tuple[int, str, int, float]] = []      # (kiểu, chữ, trang, y)
    for pno, lines in enumerate(pages):
        toc_like = sum(1 for t, *_ in lines if _TOC_LINE.search(t))
        if toc_like >= 5:                               # trang mục lục
            continue
        for text, size, bold, y in lines:
            if text in repeated or len(text) < 2 or len(text) > 160 or _TOC_LINE.search(text):
                continue
            if re.fullmatch(r"[\d\s.\-–/]+", text):      # số trang, ngày tháng
                continue
            big = size >= body * 1.12
            emph = bold or big
            letters = [c for c in text if c.isalpha()]
            caps = len(letters) >= 4 and all(c.isupper() for c in letters)
            if _KEYWORD.match(text) and (emph or caps):
                kind = 1
            elif _NUMBERED.match(text) and emph and not text.endswith((";", ",")):
                kind = 10 + _numbering_depth(text)
            elif _ROMAN.match(text) and emph:
                kind = 2
            elif caps and emph and size >= body and len(text) <= 120:
                kind = 1
            else:
                continue
            cands.append((kind, text, pno, max(0.0, y - 2)))

    has_top = any(k == 1 for k, *_ in cands)
    flat: list[Entry] = []
    for kind, text, pno, y in cands:
        if kind == 1:
            lvl = 1
        elif kind == 2:
            lvl = 2 if has_top else 1
        else:
            depth = kind - 10
            lvl = max(depth, 2) if has_top else depth
        flat.append(Entry(lvl, text, pno, y))
    return normalize_levels(flat)


def normalize_levels(flat: list[Entry]) -> list[Entry]:
    """Bậc của mục đầu là 1, mỗi mục sau không sâu hơn mục trước quá 1 bậc (yêu cầu của PDF)."""
    prev = 0
    for e in flat:
        e.level = max(1, min(e.level, prev + 1))
        prev = e.level
    return flat


def to_toc(flat: list[Entry], doc: fitz.Document) -> list[list]:
    """Định dạng cho doc.set_toc: [bậc, tên, trang (từ 1), {to: điểm}]."""
    toc = []
    for e in normalize_levels(list(flat)):
        if e.page < 0:
            continue
        dest = {"kind": fitz.LINK_GOTO, "page": e.page, "to": fitz.Point(0, e.y), "zoom": 0}
        toc.append([e.level, e.title, e.page + 1, dest])
    return toc


def save_as_bookmarks(doc: fitz.Document, flat: list[Entry]) -> int:
    toc = to_toc(flat, doc)
    try:
        doc.set_toc(toc)
    except Exception:  # noqa: BLE001 – bản PyMuPDF cũ không nhận dict đích → chỉ lưu trang
        doc.set_toc([t[:3] for t in toc])
    return len(toc)


def detect_headings_file(path: str, max_pages: int = 600, progress: Progress | None = None,
                         cancelled: Cancelled | None = None) -> list[Entry]:
    """Như detect_headings nhưng tự mở file – dùng được ở luồng nền."""
    with open(path, "rb") as fh:
        data = fh.read()
    with fitz.open(stream=data, filetype="pdf") as doc:
        return detect_headings(doc, max_pages, progress, cancelled)


# ------------------------------------------------------------------ mục lục từ trang MỤC LỤC
_LEADER_TAIL = re.compile(r"[\s.…·_\-]*\d{1,4}\s*$")


def _clean_toc_title(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"(\s*[.…·_]{2,}\s*)+\d{0,4}\s*$", "", t)     # "Sự cần thiết ........ 1"
    if re.search(r"\s\d{1,4}$", t) and not _NUMBERED.match(t[-6:]):
        t = _LEADER_TAIL.sub("", t)                         # "Kết luận    22"
    return t.strip(" .…·_")


def _heading_y(page: fitz.Page, title: str, hint_ys: list[float]) -> float:
    """Toạ độ đỉnh dòng tiêu đề trên trang đích: tìm chữ của tiêu đề, chọn chỗ gần điểm đích nhất."""
    for probe in (title[:40], title[:20]):
        probe = probe.strip()
        if len(probe) < 3:
            continue
        try:
            hits = page.search_for(probe)
        except Exception:  # noqa: BLE001
            hits = []
        if hits:
            if hint_ys:
                best = min(hits, key=lambda r: min(abs(r.y0 - h) for h in hint_ys))
            else:
                best = hits[0]
            return max(0.0, best.y0 - 2)
    plausible = [h for h in hint_ys if 0 <= h <= page.rect.height]
    return plausible[0] if plausible else 0.0


def toc_from_links(doc: fitz.Document, scan_pages: int = 30,
                   cancelled: Cancelled | None = None) -> list[Entry]:
    """Dựng mục lục từ trang MỤC LỤC có liên kết (Word, LibreOffice… xuất PDF luôn tạo liên kết
    từ mỗi dòng mục lục tới tiêu đề). Bậc của mục suy từ độ thụt đầu dòng."""
    rows: list[tuple[float, str, int, list[float]]] = []
    for pno in range(min(doc.page_count, scan_pages)):
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")
        page = doc[pno]
        links = [lk for lk in page.get_links()
                 if lk.get("kind") in (fitz.LINK_GOTO, fitz.LINK_NAMED)
                 and isinstance(lk.get("page"), int) and 0 <= lk["page"] < doc.page_count
                 and lk["page"] != pno]
        if len(links) < 4:
            continue
        page_rows = []
        for lk in sorted(links, key=lambda k: (k["from"].y0, k["from"].x0)):
            r = lk["from"]
            title = _clean_toc_title(page.get_textbox(r))
            if len(title) < 2:
                continue
            to = lk.get("to")
            hint: list[float] = []
            if to is not None:
                h = doc[lk["page"]].rect.height
                hint = [float(to.y), h - float(to.y)]
            words = page.get_text("words", clip=r)
            x0 = min((w[0] for w in words), default=r.x0)
            page_rows.append((x0, title, lk["page"], hint))
        if len(page_rows) >= 4:
            rows.extend(page_rows)
    if not rows:
        return []
    xs: list[float] = []
    for x in sorted({round(r[0], 1) for r in rows}):
        if not xs or x - xs[-1] > 4:
            xs.append(x)
    flat = []
    for x0, title, page, hint in rows:
        lvl = 1 + max(i for i, x in enumerate(xs) if x <= x0 + 4)
        y = _heading_y(doc[page], title, hint)
        flat.append(Entry(lvl, title, page, y))
    return normalize_levels(flat)


def auto_outline_file(path: str, progress: Progress | None = None,
                      cancelled: Cancelled | None = None) -> tuple[list[Entry], str]:
    """Mục lục cho tài liệu chưa có dấu trang: ưu tiên trang MỤC LỤC có liên kết ('links'),
    nếu không có thì dò tiêu đề ('headings')."""
    with open(path, "rb") as fh:                       # không giữ file mở (để Lưu ghi đè được)
        data = fh.read()
    with fitz.open(stream=data, filetype="pdf") as doc:
        flat = toc_from_links(doc, cancelled=cancelled)
        if flat:
            return flat, "links"
        return detect_headings(doc, progress=progress, cancelled=cancelled), "headings"
