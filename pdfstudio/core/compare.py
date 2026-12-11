"""So sánh nội dung hai file PDF: tô màu chỗ khác nhau và xuất báo cáo HTML."""

from __future__ import annotations

import html
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import pymupdf as fitz  # PyMuPDF

from ..utils import normalize_text
from .diffing import Change, Line, Word, diff_lines, similarity

DEL_COLOR = (1.0, 0.55, 0.55)   # đỏ nhạt – bị xoá/sửa ở A
INS_COLOR = (0.55, 0.9, 0.55)   # xanh nhạt – thêm/sửa ở B


@dataclass
class CompareResult:
    path_a: str
    path_b: str
    changes: list[Change]
    similarity: float
    doc_a: fitz.Document   # bản sao A đã tô màu (trong RAM)
    doc_b: fitz.Document

    @property
    def counts(self) -> dict[str, int]:
        c = defaultdict(int)
        for ch in self.changes:
            c[ch.kind] += 1
        return dict(c)


def _split_word(text: str, page: int, rect: fitz.Rect) -> list[Word]:
    """Tách "từ" chứa dấu cách không ngắt (MuPDF không tách) thành các từ riêng,
    chia hình chữ nhật theo tỉ lệ số ký tự."""
    parts = [p for p in text.split(" ") if p]
    if len(parts) <= 1:
        return [Word(text, page, rect)] if text else []
    total = len(text)
    out, pos = [], 0
    for part in parts:
        start = text.index(part, pos)
        end = start + len(part)
        x0 = rect.x0 + rect.width * start / total
        x1 = rect.x0 + rect.width * end / total
        out.append(Word(part, page, fitz.Rect(x0, rect.y0, x1, rect.y1)))
        pos = end
    return out


def extract_lines(doc: fitz.Document, ignore_headers: bool = False) -> list[Line]:
    """Lấy các dòng chữ kèm vị trí từng từ, theo thứ tự đọc."""
    lines: list[Line] = []
    for page in doc:
        h = page.rect.height
        groups: dict[tuple[int, int], list] = defaultdict(list)
        for x0, y0, x1, y1, w, b, ln, _n in page.get_text("words", sort=True):
            if ignore_headers and (y1 < h * 0.06 or y0 > h * 0.94):
                continue  # bỏ đầu trang/chân trang (số trang…)
            groups[(b, ln)].extend(_split_word(normalize_text(w), page.number,
                                               fitz.Rect(x0, y0, x1, y1)))
        for words in groups.values():
            lines.append(Line(" ".join(w.text for w in words), page.number, words))
    return lines


def _mark(doc: fitz.Document, words: list[Word], color, label: str) -> None:
    by_page: dict[int, list[fitz.Rect]] = defaultdict(list)
    for w in words:
        if w.rect is not None:
            by_page[w.page].append(w.rect)
    for pno, rects in by_page.items():
        page = doc[pno]   # giữ tham chiếu trang, nếu không annot bị tách khỏi trang
        annot = page.add_highlight_annot(rects)
        annot.set_colors(stroke=color)
        annot.set_info(title="PDF Studio", content=label)
        annot.update()


def compare_pdfs(path_a: str, path_b: str, ignore_case: bool = False,
                 ignore_headers: bool = False,
                 progress: Callable[[int, int, str], None] | None = None,
                 cancelled: Callable[[], bool] | None = None) -> CompareResult:
    if progress:
        progress(0, 4, "Đọc tài liệu A…")
    doc_a = fitz.open(stream=Path(path_a).read_bytes(), filetype="pdf")
    doc_b = fitz.open(stream=Path(path_b).read_bytes(), filetype="pdf")
    la = extract_lines(doc_a, ignore_headers)
    if progress:
        progress(1, 4, "Đọc tài liệu B…")
    lb = extract_lines(doc_b, ignore_headers)
    if cancelled and cancelled():
        raise InterruptedError("Đã huỷ")
    if progress:
        progress(2, 4, "So sánh…")
    changes = diff_lines(la, lb, ignore_case=ignore_case)
    sim = similarity(la, lb)
    if progress:
        progress(3, 4, "Tô màu khác biệt…")
    for ch in changes:
        if ch.a_words:
            _mark(doc_a, ch.a_words, DEL_COLOR,
                  "Đã xoá" if ch.kind == "delete" else f"Sửa thành: {ch.b_text}")
        if ch.b_words:
            _mark(doc_b, ch.b_words, INS_COLOR,
                  "Thêm mới" if ch.kind == "insert" else f"Trước đây: {ch.a_text}")
    if progress:
        progress(4, 4, "Xong")
    return CompareResult(path_a, path_b, changes, sim, doc_a, doc_b)


_KIND_VI = {"insert": "Thêm", "delete": "Xoá", "replace": "Sửa"}


def html_report(res: CompareResult) -> str:
    rows = []
    for n, ch in enumerate(res.changes, 1):
        pa = "" if ch.a_page is None else ch.a_page + 1
        pb = "" if ch.b_page is None else ch.b_page + 1
        rows.append(
            f"<tr class='{ch.kind}'><td>{n}</td><td>{_KIND_VI[ch.kind]}</td>"
            f"<td>{pa}</td><td class='a'>{html.escape(ch.a_text)}</td>"
            f"<td>{pb}</td><td class='b'>{html.escape(ch.b_text)}</td></tr>"
        )
    c = res.counts
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><title>Báo cáo so sánh PDF</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{border:1px solid #ccc;padding:6px 8px;vertical-align:top;white-space:pre-wrap}}
th{{background:#f0f4f8;position:sticky;top:0}}
td.a{{background:#fde8e8}} td.b{{background:#e6f6e6}}
tr.insert td.a, tr.delete td.b{{background:#fafafa}}
.sum span{{display:inline-block;margin-right:18px}}
</style></head><body>
<h2>Báo cáo so sánh PDF</h2>
<p><b>A:</b> {html.escape(res.path_a)}<br><b>B:</b> {html.escape(res.path_b)}<br>
Thời gian: {datetime.now():%d/%m/%Y %H:%M}</p>
<p class="sum"><span>Độ giống: <b>{res.similarity:.1%}</b></span>
<span>Sửa: <b>{c.get('replace', 0)}</b></span>
<span>Thêm: <b>{c.get('insert', 0)}</b></span>
<span>Xoá: <b>{c.get('delete', 0)}</b></span></p>
<table><tr><th>#</th><th>Loại</th><th>Trang A</th><th>Nội dung A</th>
<th>Trang B</th><th>Nội dung B</th></tr>
{''.join(rows) or '<tr><td colspan=6>Hai tài liệu giống nhau về nội dung chữ.</td></tr>'}
</table></body></html>"""
