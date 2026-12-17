"""Sửa chữ có sẵn trong PDF.

PDF không lưu "đoạn văn" như Word mà lưu từng mảnh chữ đặt ở toạ độ cố định.
Cách sửa: xoá mảnh chữ cũ bằng redaction (không tô nền, giữ ảnh và đường kẻ),
sau đó ghi chữ mới tại đúng gốc toạ độ, cùng cỡ chữ và màu.

Giới hạn: font gốc thường chỉ nhúng một phần ký tự nên chữ mới dùng font
Unicode của hệ thống (Arial/Times…) – hình dáng có thể hơi khác bản gốc.
"""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf as fitz  # PyMuPDF

from ..config import vietnamese_font
from ..utils import normalize_text, space_variants

_FONT_ALIAS = "vnedit"


@dataclass
class TextSpan:
    page: int
    text: str
    bbox: fitz.Rect
    origin: fitz.Point
    size: float
    color: tuple[float, float, float]
    font: str
    bold: bool
    italic: bool


def _int_to_rgb(c: int) -> tuple[float, float, float]:
    return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


def _span_from_dict(page_no: int, s: dict) -> TextSpan:
    flags = s.get("flags", 0)
    return TextSpan(
        page=page_no,
        text=s["text"].replace("\u00a0", " "),
        bbox=fitz.Rect(s["bbox"]),
        origin=fitz.Point(s["origin"]),
        size=s["size"],
        color=_int_to_rgb(s.get("color", 0)),
        font=s.get("font", ""),
        bold=bool(flags & 16) or "bold" in s.get("font", "").lower(),
        italic=bool(flags & 2) or "italic" in s.get("font", "").lower(),
    )


def span_at(page: fitz.Page, point: fitz.Point) -> TextSpan | None:
    """Tìm mảnh chữ (span) tại điểm click; nếu không trúng, lấy span gần nhất ≤ 6pt."""
    best, best_d = None, 6.0
    data = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    for block in data["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                if not s["text"].strip():
                    continue
                r = fitz.Rect(s["bbox"])
                if r.contains(point):
                    return _span_from_dict(page.number, s)
                d = _distance(r, point)
                if d < best_d:
                    best, best_d = s, d
    return _span_from_dict(page.number, best) if best else None


def _distance(r: fitz.Rect, p: fitz.Point) -> float:
    dx = max(r.x0 - p.x, 0, p.x - r.x1)
    dy = max(r.y0 - p.y, 0, p.y - r.y1)
    return (dx * dx + dy * dy) ** 0.5


def _shrink(r: fitz.Rect, dx: float = 0.3, dy_ratio: float = 0.15) -> fitz.Rect:
    """Thu nhỏ vùng xoá một chút để không ăn vào chữ của dòng trên/dưới."""
    dy = r.height * dy_ratio
    return fitz.Rect(r.x0 + dx, r.y0 + dy, r.x1 - dx, r.y1 - dy)


@dataclass
class TextStyle:
    """Kiểu chữ khi ghi chữ mới. family=None → font mặc định của ứng dụng."""
    family: str | None = None
    size: float = 11.0
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    align: str | None = None          # None: giữ vị trí cũ | left | center | right | justify
    script: str | None = None         # None | "sub" (chỉ số dưới) | "sup" (chỉ số trên)
    line_spacing: float | None = None  # None: giữ khoảng cách dòng cũ | 1.0, 1.15, 1.5, 2…


SINGLE_PITCH = 1.2                    # giãn dòng 1,0 = 1,2 × cỡ chữ (như "Single" của Word)
LINE_SPACINGS = (1.0, 1.15, 1.5, 2.0, 2.5, 3.0)


Run = tuple[str, "str | None"]        # (chữ, None | "sub" | "sup")
SCRIPT_SCALE = 0.65                   # cỡ chữ chỉ số trên/dưới so với chữ thường
SCRIPT_SHIFT = {"sub": 0.15, "sup": -0.35}   # dịch đường chân chữ (× cỡ chữ, y hướng xuống)


def _font_file(bold: bool, italic: bool = False, family: str | None = None) -> str | None:
    if family:
        from . import fonts
        r = fonts.resolve(family, bold, italic)
        if r:
            return r[0]
    return vietnamese_font(bold=bold)


def _alias(path: str) -> str:
    import hashlib
    return _FONT_ALIAS + hashlib.md5(path.encode("utf-8")).hexdigest()[:8]


def _font_kwargs(bold: bool, italic: bool = False, family: str | None = None) -> dict:
    ff = _font_file(bold, italic, family)
    if ff:
        return {"fontname": _alias(ff), "fontfile": ff}
    return {"fontname": "hebo" if bold else "helv"}


def _text_width(text: str, size: float, bold: bool, italic: bool = False,
                family: str | None = None) -> float:
    ff = _font_file(bold, italic, family)
    font = fitz.Font(fontfile=ff) if ff else fitz.Font("helv")
    return font.text_length(text, fontsize=size)


def _erase(page: fitz.Page, rects: list[fitz.Rect]) -> None:
    # Tạm gỡ các vùng "sẽ che" người dùng đã đánh dấu (menu Bảo mật) để không bị
    # áp dụng nhầm khi sửa chữ; đánh dấu lại sau khi sửa xong.
    pending = [fitz.Rect(a.rect) for a in page.annots(types=[fitz.PDF_ANNOT_REDACT])]
    for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
        page.delete_annot(a)
    _erase_now(page, rects)
    if pending:
        from .security import mark_redaction
        for r in pending:
            mark_redaction(page, r)


def _erase_now(page: fitz.Page, rects: list[fitz.Rect]) -> None:
    for r in rects:
        page.add_redact_annot(_shrink(r), fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,          # giữ nguyên ảnh
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,     # giữ nguyên đường kẻ, bảng
    )


def _erase_decorations(page: fitz.Page, rects: list[fitz.Rect]) -> None:
    """Xoá gạch chân / gạch ngang nằm gọn trong vùng dòng chữ vừa xoá (đường kẻ bảng dài hơn
    dòng chữ nên không bị đụng tới). Bỏ qua nếu bản PyMuPDF không hỗ trợ giữ chữ khi che."""
    keep_text = getattr(fitz, "PDF_REDACT_TEXT_NONE", None)
    covered = getattr(fitz, "PDF_REDACT_LINE_ART_REMOVE_IF_COVERED", None)
    if keep_text is None or covered is None or not rects:
        return
    pending = [fitz.Rect(a.rect) for a in page.annots(types=[fitz.PDF_ANNOT_REDACT])]
    for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
        page.delete_annot(a)
    for r in rects:
        page.add_redact_annot(fitz.Rect(r.x0 - 1, r.y0, r.x1 + 1, r.y1 + r.height * 0.2), fill=False)
    try:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=covered, text=keep_text)
    except TypeError:
        for a in list(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
            page.delete_annot(a)
    if pending:
        from .security import mark_redaction
        for r in pending:
            mark_redaction(page, r)


def _write(page: fitz.Page, origin: fitz.Point, text: str, size: float,
           color, bold: bool, max_width: float | None = None, italic: bool = False,
           family: str | None = None, underline: bool = False, strike: bool = False) -> None:
    if max_width:
        w = _text_width(text, size, bold, italic, family)
        # Nếu chữ mới dài hơn đáng kể, thu nhỏ để không đè lên chữ bên cạnh
        if w > max_width * 1.15:
            size = max(4.0, size * max_width * 1.15 / w)
    kw = _font_kwargs(bold, italic, family)
    morph = None
    if italic and not _has_italic(family, bold):
        # font không có kiểu nghiêng → nghiêng giả bằng phép biến đổi
        morph = (fitz.Point(origin), fitz.Matrix(1, 0, -0.2, 1, 0, 0))
    page.insert_text(origin, text, fontsize=size, color=color, morph=morph, **kw)
    if underline or strike:
        w = _text_width(text.rstrip(), size, bold, italic, family)
        lw = max(0.5, size * 0.06)
        for on, dy in ((underline, size * 0.13), (strike, -size * 0.27)):
            if on:
                y = origin.y + dy
                page.draw_line(fitz.Point(origin.x, y), fitz.Point(origin.x + w, y),
                               color=color, width=lw)


def _write_style(page: fitz.Page, origin: fitz.Point, text: str, st: TextStyle) -> None:
    size, y = st.size, origin.y
    if st.script in SCRIPT_SHIFT:
        y += st.size * SCRIPT_SHIFT[st.script]
        size = st.size * SCRIPT_SCALE
    _write(page, fitz.Point(origin.x, y), text, size, st.color, st.bold, italic=st.italic,
           family=st.family, underline=st.underline, strike=st.strike)


def _runs_width(runs: list[Run], st: TextStyle) -> float:
    return sum(_text_width(t, st.size * (SCRIPT_SCALE if sc else 1), st.bold, st.italic, st.family)
               for t, sc in runs)


def _write_runs(page: fitz.Page, origin: fitz.Point, runs: list[Run], st: TextStyle) -> None:
    """Một dòng gồm nhiều mẩu, có mẩu là chỉ số dưới / trên (H₂O, m², x²…)."""
    x = origin.x
    for txt, sc in runs:
        if not txt:
            continue
        piece = TextStyle(st.family, st.size, st.color, st.bold, st.italic, st.underline,
                          st.strike, None, sc)
        if txt.strip():
            _write_style(page, fitz.Point(x, origin.y), txt, piece)
        x += _text_width(txt, st.size * (SCRIPT_SCALE if sc else 1), st.bold, st.italic, st.family)


def line_runs(line: TextLine, main_size: float | None = None) -> list[Run]:
    """Chia dòng chữ gốc thành các mẩu thường / chỉ số dưới / chỉ số trên (theo cỡ và độ cao
    đường chân chữ của từng mảnh so với mảnh chính của dòng)."""
    if not line.spans:
        return [(line.text, None)]
    main = max(line.spans, key=lambda sp: len(sp.text.strip()) * sp.size)
    size = main_size or main.size
    out: list[Run] = []
    for sp in line.spans:
        sc = None
        if sp.size < size * 0.85:
            dy = sp.origin.y - main.origin.y
            if dy < -size * 0.12:
                sc = "sup"
            elif dy > size * 0.05:
                sc = "sub"
        if out and out[-1][1] == sc:
            out[-1] = (out[-1][0] + sp.text, sc)
        else:
            out.append((sp.text, sc))
    # bỏ khoảng trắng cuối dòng (giống line.text)
    if out:
        out[-1] = (out[-1][0].rstrip(), out[-1][1])
    return [r for r in out if r[0]] or [("", None)]


def _has_italic(family: str | None, bold: bool) -> bool:
    from . import fonts
    try:
        fam = family or fonts.default_family()
        return bool(fam) and fonts.has_style(fam, bold, True)
    except Exception:  # noqa: BLE001
        return False


def replace_span(page: fitz.Page, span: TextSpan, new_text: str,
                 fit_width: bool = True) -> None:
    """Thay toàn bộ nội dung một span bằng new_text."""
    _erase(page, [span.bbox])
    if new_text:
        _write(page, span.origin, new_text, span.size, span.color, span.bold,
               span.bbox.width if fit_width else None)


def _span_for_rect(page: fitz.Page, rect: fitz.Rect) -> TextSpan | None:
    """Span chứa phần lớn hình chữ nhật (dùng để lấy cỡ chữ, màu, gốc toạ độ)."""
    best, best_area = None, 0.0
    for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                r = fitz.Rect(s["bbox"])
                a = (r & rect).get_area()
                if a > best_area:
                    best, best_area = s, a
    return _span_from_dict(page.number, best) if best else None


def _search_page(page: fitz.Page, q: str) -> list[fitz.Rect]:
    """search_for cho cả dấu cách thường và dấu cách không ngắt, bỏ kết quả trùng."""
    hits: list[fitz.Rect] = []
    for variant in space_variants(q):
        for r in page.search_for(variant):
            if not any(abs(r.x0 - h.x0) < 1 and abs(r.y0 - h.y0) < 1 for h in hits):
                hits.append(r)
    return hits


def find_and_replace(doc: fitz.Document, old: str, new: str,
                     pages: list[int] | None = None,
                     match_case: bool = True) -> int:
    """Tìm và thay thế trên toàn tài liệu. Trả về số chỗ đã thay.

    Chỉ thay được khi cụm từ nằm trên một dòng. PyMuPDF search_for không phân
    biệt hoa thường, nên khi match_case=True sẽ kiểm tra lại chữ thực tế.
    """
    if not old:
        return 0
    old_n = normalize_text(old)
    count = 0
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        hits = _search_page(page, old_n)
        if not hits:
            continue
        jobs = []
        for r in hits:
            actual = normalize_text(page.get_textbox(r))
            if match_case and old_n not in actual and actual != old_n:
                continue
            span = _span_for_rect(page, r)
            if span is None:
                continue
            # Gốc toạ độ: x của vùng tìm thấy, y theo đường chân chữ của span
            jobs.append((r, fitz.Point(r.x0, span.origin.y), span))
        if not jobs:
            continue
        _erase(page, [j[0] for j in jobs])
        for r, origin, span in jobs:
            if new:
                _write(page, origin, new, span.size, span.color, span.bold, r.width)
            count += 1
    return count


def search(doc: fitz.Document, text: str, progress=None) -> list[tuple[int, fitz.Rect]] | None:
    """Tìm kiếm thông thường – trả về (trang, vùng) để giao diện tô sáng.

    progress(i, tổng) → False để huỷ (khi đó trả về None)."""
    q = normalize_text(text)
    out = []
    if not q:
        return out
    n = doc.page_count
    for i in range(n):
        if progress is not None and not progress(i, n):
            return None
        page = doc[i]
        for r in _search_page(page, q):
            out.append((page.number, r))
    return out



# =========================================================== sửa chữ trực tiếp trên trang
@dataclass
class TextLine:
    text: str
    bbox: fitz.Rect
    origin: fitz.Point
    spans: list[TextSpan]


@dataclass
class TextBlock:
    page: int
    bbox: fitz.Rect
    lines: list[TextLine]
    style: TextStyle

    @property
    def text(self) -> str:
        return "\n".join(ln.text for ln in self.lines)

    @property
    def align(self) -> str:
        """Canh lề hiện có của đoạn: left / center / right (đoán theo mép các dòng)."""
        if len(self.lines) < 2:
            return "left"
        tol = max(2.0, self.style.size * 0.3)
        x0 = [ln.bbox.x0 for ln in self.lines]
        x1 = [ln.bbox.x1 for ln in self.lines]
        cx = [(a + b) / 2 for a, b in zip(x0, x1)]
        if max(x0) - min(x0) <= tol:
            return "left"
        if max(x1) - min(x1) <= tol:
            return "right"
        if max(cx) - min(cx) <= tol:
            return "center"
        if len(self.lines) >= 3 and max(x0[:-1]) - min(x0[:-1]) <= tol \
                and max(x1[:-1]) - min(x1[:-1]) <= tol:
            return "justify"            # mọi dòng (trừ dòng cuối) chạm cả hai mép
        return "left"

    @property
    def line_spacing(self) -> float:
        """Giãn dòng hiện có, làm tròn về mức gần nhất trong LINE_SPACINGS."""
        if len(self.lines) < 2:
            return 1.0
        v = self.pitch / (self.style.size * SINGLE_PITCH)
        return min(LINE_SPACINGS, key=lambda x: abs(x - v))

    def runs(self) -> list[list[Run]]:
        return [line_runs(ln, self.style.size) for ln in self.lines]

    @property
    def pitch(self) -> float:
        """Khoảng cách giữa các dòng (pt)."""
        if len(self.lines) >= 2:
            return (self.lines[-1].origin.y - self.lines[0].origin.y) / (len(self.lines) - 1)
        return self.style.size * 1.2


def style_of(span: TextSpan) -> TextStyle:
    """Kiểu chữ tương ứng trên máy với một mảnh chữ trong PDF."""
    from . import fonts
    fam = None
    try:
        fam = fonts.match_pdf_font(span.font)
    except Exception:  # noqa: BLE001
        fam = None
    return TextStyle(fam, round(span.size * 2) / 2, span.color, span.bold, span.italic)


def _line_from_dict(page_no: int, ln: dict) -> TextLine | None:
    spans = [_span_from_dict(page_no, s) for s in ln["spans"] if s["text"]]
    if not spans or not "".join(sp.text for sp in spans).strip():
        return None
    text = "".join(sp.text for sp in spans).rstrip()
    bbox = fitz.Rect(ln["bbox"])
    return TextLine(text, bbox, fitz.Point(spans[0].origin.x, spans[0].origin.y), spans)


def block_at(page: fitz.Page, point: fitz.Point, slack: float = 3.0) -> TextBlock | None:
    """Khối chữ (đoạn) tại điểm bấm; None nếu bấm vào chỗ trống.
    Chỉ chữ nằm ngang; khối có cỡ chữ quá khác nhau được tách theo dòng."""
    data = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)
    for block in data["blocks"]:
        if block.get("type", 0) != 0:
            continue
        lines = []
        for ln in block.get("lines", []):
            if abs(ln.get("dir", (1, 0))[1]) > 0.05:
                continue
            tl = _line_from_dict(page.number, ln)
            if tl:
                lines.append(tl)
        if not lines:
            continue
        dist = [(_distance(ln.bbox, point), k) for k, ln in enumerate(lines)]
        d, k = min(dist)
        if d > slack:
            continue
        hit = lines[k]
        # chỉ giữ các dòng cùng cỡ chữ với dòng được bấm (tiêu đề ≠ thân bài)
        size = max(hit.spans, key=lambda s: len(s.text)).size
        lines = [ln for ln in lines
                 if abs(max(ln.spans, key=lambda s: len(s.text)).size - size) <= max(1.0, size * 0.15)]
        if hit not in lines:
            lines = [hit]
        main = max((sp for ln in lines for sp in ln.spans), key=lambda s: len(s.text))
        bbox = fitz.Rect(lines[0].bbox)
        for ln in lines[1:]:
            bbox |= ln.bbox
        return TextBlock(page.number, bbox, lines, style_of(main))
    return None


def _write_justified(page: fitz.Page, origin: fitz.Point, words: list[str], width: float,
                     st: TextStyle) -> None:
    """Một dòng canh đều hai bên: dàn khoảng cách giữa các từ cho vừa bề rộng đoạn."""
    ws = [_text_width(w, st.size, st.bold, st.italic, st.family) for w in words]
    space = _text_width(" ", st.size, st.bold, st.italic, st.family)
    gap = (width - sum(ws)) / (len(words) - 1)
    if gap < space * 0.3:                             # dòng dài hơn bề rộng đoạn → để canh trái
        _write_style(page, origin, " ".join(words), st)
        return
    x = origin.x
    for w, wd in zip(words, ws):
        _write_style(page, fitz.Point(x, origin.y), w, st)
        x += wd + gap
    if st.underline or st.strike:                     # gạch nối liền cả dòng như Word
        lw = max(0.5, st.size * 0.06)
        for on, dy in ((st.underline, st.size * 0.13), (st.strike, -st.size * 0.27)):
            if on:
                y = origin.y + dy
                page.draw_line(fitz.Point(origin.x, y), fitz.Point(origin.x + width, y),
                               color=st.color, width=lw)


def wrap_runs(runs: list[Run], width: float, st: TextStyle) -> list[list[Run]]:
    """Ngắt một đoạn (các mẩu chữ, có thể có chỉ số dưới/trên) thành các dòng vừa bề rộng
    `width` (pt) theo đúng số đo của font sẽ ghi vào PDF – dùng cho canh đều."""
    words: list[list[Run]] = []
    cur: list[Run] = []
    for txt, sc in runs:
        for k, part in enumerate(txt.split(" ")):
            if k and cur:
                words.append(cur)
                cur = []
            if part:
                cur.append((part, sc))
    if cur:
        words.append(cur)
    space = _text_width(" ", st.size, st.bold, st.italic, st.family)
    # bề rộng đoạn đo từ khung chữ trong PDF hơi khác bề rộng tính theo font → chừa sai số nhỏ
    width = width * 1.02 + st.size * 0.3
    lines: list[list[Run]] = []
    line: list[Run] = []
    used = 0.0
    for w in words:
        ww = _runs_width(w, st)
        if line and used + space + ww > width:
            lines.append(line)
            line, used = [], 0.0
        if line:
            line.append((" ", None))
            used += space
        line.extend(w)
        used += ww
    if line:
        lines.append(line)
    return [_norm_runs(ln) or [("", None)] for ln in lines] or [[("", None)]]


def _has_script(runs: list[Run] | None) -> bool:
    return bool(runs) and any(sc for _t, sc in runs)


def _write_lines(page: fitz.Page, origins: list[fitz.Point], lines: list[str],
                 style: TextStyle, box: tuple[float, float] | None = None,
                 runs: list[list[Run] | None] | None = None) -> None:
    """box = (mép trái, mép phải) của đoạn: dùng khi canh lề (style.align).
    runs: các mẩu của từng dòng (khi dòng có chỉ số dưới / trên)."""
    last = max((i for i, t in enumerate(lines) if t.strip()), default=-1)
    for i, (org, txt) in enumerate(zip(origins, lines)):
        if not txt.strip():
            continue
        rr = runs[i] if runs and i < len(runs) else None
        rich = _has_script(rr)
        # canh đều: mọi dòng trừ dòng cuối đoạn (hoặc dòng ngay trước dòng trống) dàn đủ bề rộng
        end_of_par = i == last or (i + 1 < len(lines) and not lines[i + 1].strip())
        if style.align == "justify" and box is not None and not rich and not end_of_par \
                and len(txt.split()) > 1:
            _write_justified(page, fitz.Point(box[0], org.y), txt.split(), box[1] - box[0], style)
            continue
        x = org.x
        if style.align in ("center", "right") and box is not None:
            w = (_runs_width(rr, style) if rich else
                 _text_width(txt.rstrip(), style.size, style.bold, style.italic, style.family))
            x = (box[0] + box[1]) / 2 - w / 2 if style.align == "center" else box[1] - w
        elif style.align in ("left", "justify") and box is not None:
            x = box[0]
        if rich:
            _write_runs(page, fitz.Point(x, org.y), rr, style)
        else:
            _write_style(page, fitz.Point(x, org.y), txt, style)


def rewrite_block(page: fitz.Page, block: TextBlock, new_text: str,
                  style: TextStyle | None = None,
                  runs: list[list[Run]] | None = None) -> bool:
    """Ghi lại khối chữ sau khi sửa. Dòng không đổi (và kiểu chữ không đổi) được giữ nguyên;
    dòng thêm mới đặt tiếp bên dưới cùng khoảng cách dòng. Trả False nếu không có gì đổi.
    runs: các mẩu thường / chỉ số dưới / trên của từng dòng mới (từ khung soạn)."""
    style = style or block.style
    respace = style.line_spacing is not None
    restyle = style != block.style or style.align is not None or respace
    new_lines = new_text.split("\n")
    old = block.lines
    old_runs = block.runs()
    pitch = block.pitch if len(old) >= 2 else style.size * 1.25
    if respace:
        pitch = style.size * SINGLE_PITCH * style.line_spacing
    erase: list[fitz.Rect] = []
    writes: list[tuple[fitz.Point, str, list[Run] | None]] = []
    for i, txt in enumerate(new_lines):
        rr = runs[i] if runs and i < len(runs) else None
        if i < len(old):
            same_runs = rr is None or _norm_runs(rr) == _norm_runs(old_runs[i])
            if txt == old[i].text and same_runs and not restyle:
                continue
            erase.append(old[i].bbox)
            org = old[i].origin
            if respace:                     # giãn dòng mới: giữ dòng đầu, dời các dòng sau
                org = fitz.Point(org.x, old[0].origin.y + pitch * i)
            writes.append((org, txt, rr))
        else:
            base = old[0].origin.y + pitch * i if respace else \
                old[-1].origin.y + pitch * (i - len(old) + 1)
            writes.append((fitz.Point(old[0].origin.x, base), txt, rr))
    for ln in old[len(new_lines):]:
        erase.append(ln.bbox)
    if not erase and not any(t.strip() for _o, t, _r in writes):
        return False
    if erase:
        _erase(page, erase)
        _erase_decorations(page, erase)
    box = (block.bbox.x0, block.bbox.x1)
    _write_lines(page, [w[0] for w in writes], [w[1] for w in writes], style, box,
                 [w[2] for w in writes])
    return True


def _norm_runs(runs: list[Run]) -> list[Run]:
    out: list[Run] = []
    for t, sc in runs:
        if not t:
            continue
        if out and out[-1][1] == sc:
            out[-1] = (out[-1][0] + t, sc)
        else:
            out.append((t, sc))
    if out:
        out[-1] = (out[-1][0].rstrip(), out[-1][1])
    return [r for r in out if r[0]]


def insert_lines(page: fitz.Page, top_left: fitz.Point, text: str, style: TextStyle,
                 runs: list[list[Run]] | None = None) -> None:
    """Thêm chữ mới tại điểm bấm (góc trên trái dòng đầu); Enter = xuống dòng."""
    lines = text.split("\n")
    asc = style.size * 0.88
    pitch = style.size * (SINGLE_PITCH * style.line_spacing if style.line_spacing else 1.25)
    origins = [fitz.Point(top_left.x, top_left.y + asc + pitch * i) for i in range(len(lines))]
    box = None
    if style.align in ("center", "right"):
        # chữ mới: canh giữa quanh điểm bấm / canh phải kết thúc tại điểm bấm
        widest = max(((_runs_width(runs[i], style) if runs and i < len(runs)
                       and _has_script(runs[i]) else
                       _text_width(t.rstrip(), style.size, style.bold, style.italic, style.family))
                      for i, t in enumerate(lines) if t.strip()), default=0.0)
        box = ((top_left.x - widest / 2, top_left.x + widest / 2) if style.align == "center"
               else (top_left.x - widest, top_left.x))
    _write_lines(page, origins, lines, style, box, runs)


# ------------------------------------------------------------------ chọn chữ bằng kéo chuột
@dataclass
class Word:
    text: str
    rect: fitz.Rect
    block: int
    line: int


def page_words(page: fitz.Page) -> list[Word]:
    """Các từ trên trang theo thứ tự đọc (khối → dòng → từ)."""
    out = [Word(w[4].replace("\u00a0", " "), fitz.Rect(w[:4]), w[5], w[6])
           for w in page.get_text("words", sort=False)]
    return out


def _nearest(words: list[Word], pt: fitz.Point) -> int:
    best, best_d = 0, float("inf")
    for i, w in enumerate(words):
        if w.rect.contains(pt):
            return i
        d = _distance(w.rect, pt)
        # cùng hàng ngang được ưu tiên hơn hàng khác
        if not (w.rect.y0 <= pt.y <= w.rect.y1):
            d += 1000
        if d < best_d:
            best, best_d = i, d
    return best


def words_between(page: fitz.Page | None, a: fitz.Point, b: fitz.Point,
                  words: list[Word] | None = None) -> list[Word]:
    """Các từ từ điểm a tới điểm b theo thứ tự đọc (như bôi đen trong Word).
    words: danh sách từ đã đọc sẵn của trang (tránh đọc lại khi đang kéo chuột)."""
    words = words if words is not None else page_words(page)
    if not words:
        return []
    i, j = _nearest(words, a), _nearest(words, b)
    if i > j:
        i, j = j, i
    return words[i:j + 1]


def words_text(words: list[Word]) -> str:
    out = ""
    prev = None
    for w in words:
        if prev is not None:
            out += " " if (w.block, w.line) == (prev.block, prev.line) else "\n"
        out += w.text
        prev = w
    return out


def _group_by_line(words: list[Word]) -> list[list[Word]]:
    groups: list[list[Word]] = []
    for w in words:
        if groups and (groups[-1][-1].block, groups[-1][-1].line) == (w.block, w.line):
            groups[-1].append(w)
        else:
            groups.append([w])
    return groups


def delete_words(page: fitz.Page, words: list[Word]) -> int:
    """Xoá các từ đã chọn (xoá luôn khoảng trống giữa các từ cùng dòng)."""
    rects = []
    for g in _group_by_line(words):
        r = fitz.Rect(g[0].rect)
        for w in g[1:]:
            r |= w.rect
        rects.append(r)
    if rects:
        _erase(page, rects)
        _erase_decorations(page, rects)
    return len(words)


def restyle_words(page: fitz.Page, words: list[Word], style: TextStyle) -> None:
    """Đổi font / cỡ / màu / đậm / nghiêng cho đoạn chữ đã chọn (ghi lại từng dòng)."""
    jobs = []
    for g in _group_by_line(words):
        r = fitz.Rect(g[0].rect)
        for w in g[1:]:
            r |= w.rect
        span = _span_for_rect(page, r)
        y = span.origin.y if span else r.y1 - r.height * 0.2
        jobs.append((r, fitz.Point(r.x0, y), " ".join(w.text for w in g)))
    if not jobs:
        return
    _erase(page, [j[0] for j in jobs])
    _erase_decorations(page, [j[0] for j in jobs])
    for _r, org, txt in jobs:
        _write_style(page, org, txt, style)


def style_at_words(page: fitz.Page, words: list[Word]) -> TextStyle:
    if not words:
        return TextStyle()
    span = _span_for_rect(page, words[0].rect)
    return style_of(span) if span else TextStyle()
