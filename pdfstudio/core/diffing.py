"""Thuật toán so sánh văn bản thuần Python (không phụ thuộc PyMuPDF).

Hai bước: so sánh theo dòng (nhanh, tìm khối thay đổi), rồi trong mỗi khối
bị sửa thì so sánh theo từ để chỉ ra chính xác từ nào khác.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any


@dataclass
class Word:
    text: str          # đã chuẩn hoá
    page: int
    rect: Any = None   # fitz.Rect hoặc tuple – lớp trên tự xử lý


@dataclass
class Line:
    text: str
    page: int
    words: list[Word] = field(default_factory=list)


@dataclass
class Change:
    kind: str                      # "insert" | "delete" | "replace"
    a_text: str
    b_text: str
    a_page: int | None             # trang (0-based) ở tài liệu A
    b_page: int | None
    a_words: list[Word] = field(default_factory=list)   # từ bị xoá/sửa bên A
    b_words: list[Word] = field(default_factory=list)   # từ được thêm/sửa bên B


def _word_level(a_lines: list[Line], b_lines: list[Line]) -> list[Change]:
    aw = [w for ln in a_lines for w in ln.words]
    bw = [w for ln in b_lines for w in ln.words]
    sm = SequenceMatcher(None, [w.text for w in aw], [w.text for w in bw], autojunk=False)
    out: list[Change] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        a_part, b_part = aw[i1:i2], bw[j1:j2]
        out.append(Change(
            kind=tag,
            a_text=" ".join(w.text for w in a_part),
            b_text=" ".join(w.text for w in b_part),
            a_page=a_part[0].page if a_part else (aw[i1 - 1].page if i1 > 0 and aw else None),
            b_page=b_part[0].page if b_part else (bw[j1 - 1].page if j1 > 0 and bw else None),
            a_words=a_part,
            b_words=b_part,
        ))
    return out


def diff_lines(a: list[Line], b: list[Line], ignore_case: bool = False) -> list[Change]:
    def key(s: str) -> str:
        return s.lower() if ignore_case else s

    sm = SequenceMatcher(None, [key(x.text) for x in a], [key(x.text) for x in b],
                         autojunk=False)
    changes: list[Change] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            changes.extend(_word_level(a[i1:i2], b[j1:j2]))
            continue
        a_part, b_part = a[i1:i2], b[j1:j2]
        changes.append(Change(
            kind=tag,
            a_text="\n".join(x.text for x in a_part),
            b_text="\n".join(x.text for x in b_part),
            a_page=a_part[0].page if a_part else (a[i1 - 1].page if i1 > 0 else (a[0].page if a else None)),
            b_page=b_part[0].page if b_part else (b[j1 - 1].page if j1 > 0 else (b[0].page if b else None)),
            a_words=[w for x in a_part for w in x.words],
            b_words=[w for x in b_part for w in x.words],
        ))
    return changes


def similarity(a: list[Line], b: list[Line]) -> float:
    """Tỉ lệ giống nhau 0..1 theo dòng."""
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, [x.text for x in a], [x.text for x in b],
                           autojunk=False).ratio()


def lines_from_text(text: str, page: int = 0) -> list[Line]:
    """Tạo danh sách Line từ chuỗi (dùng cho kiểm thử)."""
    out = []
    for raw in text.splitlines():
        t = " ".join(raw.split())
        if t:
            out.append(Line(t, page, [Word(w, page) for w in t.split(" ")]))
    return out
