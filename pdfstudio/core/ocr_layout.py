"""Phân tích bố cục trang scan để OCR giữ cấu trúc (bảng, hình, đoạn văn, định dạng).

Đầu vào: ảnh một trang (PIL, RGB) và độ phân giải. Đầu ra: PageLayout gồm các phần tử theo thứ tự
đọc – Para (đoạn văn), Table (bảng có ô gộp), Figure (hình, con dấu, chữ ký).

Các bước:
  1. Xoay đúng chiều (Tesseract OSD, kiểm tra lại bằng độ tin cậy OCR) và chỉnh nghiêng nhỏ.
  2. Tách dấu đỏ / chữ ký màu thành hình, xoá khỏi ảnh dùng để nhận dạng chữ.
  3. Tìm bảng kẻ ô bằng hình thái học (đường ngang, dọc), dựng lưới và ô gộp.
  4. OCR phần chữ ngoài bảng một lần; chữ trong các ô được ghép thành một dải ảnh để OCR một lần.
  5. Ước lượng cỡ chữ, chữ đậm (độ dày nét), căn lề, thụt đầu dòng, tiêu đề.
Không phụ thuộc Qt hay PyMuPDF (dùng numpy, OpenCV, pytesseract, Pillow).
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

# ------------------------------------------------------------------ cấu trúc dữ liệu
Box = tuple[int, int, int, int]          # x0, y0, x1, y1 (px)


@dataclass
class Word:
    text: str
    box: Box
    conf: float
    bold: bool = False


@dataclass
class Line:
    words: list[Word]

    @property
    def box(self) -> Box:
        return _union([w.box for w in self.words])

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass
class Para:
    lines: list[Line]
    size_pt: float = 12.0
    bold: bool = False
    align: str = "left"                 # left | center | right | justify
    indent_px: int = 0                  # thụt dòng đầu
    left_px: int = 0                    # lề trái của cả đoạn (so với lề nội dung)
    heading: bool = False

    @property
    def box(self) -> Box:
        return _union([ln.box for ln in self.lines])

    @property
    def text(self) -> str:
        return join_lines([ln.text for ln in self.lines])

    @property
    def words(self) -> list[Word]:
        return [w for ln in self.lines for w in ln.words]


@dataclass
class Cell:
    row: int
    col: int
    rowspan: int
    colspan: int
    box: Box
    lines: list[Line] = field(default_factory=list)
    bold: bool = False
    align: str = "left"

    @property
    def text(self) -> str:
        return join_lines([ln.text for ln in self.lines])


@dataclass
class Table:
    box: Box
    xs: list[int]                       # toạ độ các đường dọc (cột)
    ys: list[int]                       # toạ độ các đường ngang (hàng)
    cells: list[Cell]

    @property
    def n_rows(self) -> int:
        return len(self.ys) - 1

    @property
    def n_cols(self) -> int:
        return len(self.xs) - 1

    def grid(self) -> list[list[str]]:
        g = [["" for _ in range(self.n_cols)] for _ in range(self.n_rows)]
        for c in self.cells:
            g[c.row][c.col] = c.text
        return g


@dataclass
class Figure:
    box: Box
    image: Image.Image
    kind: str = "image"                 # image | stamp (dấu, chữ ký màu)


@dataclass
class PageLayout:
    width: int
    height: int
    dpi: int
    rotation: int                       # đã xoay ảnh gốc bao nhiêu độ (ngược chiều kim đồng hồ)
    skew: float
    items: list = field(default_factory=list)       # Para | Table | Figure theo thứ tự đọc
    body_size: float = 12.0
    blank: bool = False
    image: Image.Image | None = None     # ảnh trang đã xoay/chỉnh nghiêng (RGB)
    margins: Box = (0, 0, 0, 0)          # lề nội dung trái, trên, phải, dưới (px)

    @property
    def paragraphs(self) -> list[Para]:
        return [i for i in self.items if isinstance(i, Para)]

    @property
    def tables(self) -> list[Table]:
        return [i for i in self.items if isinstance(i, Table)]

    @property
    def figures(self) -> list[Figure]:
        return [i for i in self.items if isinstance(i, Figure)]

    def px_to_pt(self, v: float) -> float:
        return v * 72.0 / self.dpi


# ------------------------------------------------------------------ tiện ích
def _union(boxes: list[Box]) -> Box:
    if not boxes:
        return (0, 0, 0, 0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _center(b: Box) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _inside(pt: tuple[float, float], b: Box, pad: int = 0) -> bool:
    return b[0] - pad <= pt[0] <= b[2] + pad and b[1] - pad <= pt[1] <= b[3] + pad


def _overlap_ratio(a: Box, b: Box) -> float:
    """Diện tích phần chung / diện tích hộp nhỏ hơn."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1
    return w * h / small


def join_lines(lines: list[str]) -> str:
    out = ""
    for ln in (x.strip() for x in lines):
        if not ln:
            continue
        if not out:
            out = ln
        elif re.search(r"[A-Za-z]{2,}-$", out) and ln[:1].islower() and ln.isascii():
            out = out[:-1] + ln
        else:
            out += " " + ln
    return out


def _cluster(values: list[float], tol: float) -> list[int]:
    """Gộp các giá trị gần nhau (trong tol) → trung bình từng cụm."""
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [int(round(sum(c) / len(c))) for c in out]


def _tess():
    from .tess import tess
    return tess()


# ------------------------------------------------------------------ 1. hướng trang, độ nghiêng
def detect_rotation(img: Image.Image) -> int:
    """Góc cần xoay (ngược chiều kim đồng hồ, độ) để chữ nằm ngang đúng chiều: 0/90/180/270."""
    t = _tess()
    small = img.convert("L")
    if max(small.size) > 3600:
        small.thumbnail((3600, 3600))
    cand = []
    try:
        osd = t.image_to_osd(small, config="--psm 0 -c min_characters_to_try=5")
        m = re.search(r"Rotate:\s*(\d+)", osd)
        c = re.search(r"Orientation confidence:\s*([\d.]+)", osd)
        if m:
            rot = (360 - int(m.group(1)) % 360) % 360
            conf = float(c.group(1)) if c else 0.0
            if conf >= 1.0 or rot == 0:
                return rot
            cand.append(rot)
    except Exception:  # noqa: BLE001 – OSD hỏng (ít chữ, thiếu osd.traineddata)
        pass
    # Độ tin cậy thấp → thử OCR nhanh vùng giữa với các góc ứng viên, chọn góc chữ "đọc được" nhất
    for a in (0, 90, 270, 180):
        if a not in cand:
            cand.append(a)
    w, h = small.size
    crop = small.crop((w // 6, h // 6, w * 5 // 6, h * 5 // 6))
    best, best_score = 0, -1.0
    for a in cand[:3]:
        im = crop.rotate(a, expand=True)
        try:
            d = t.image_to_data(im, lang="eng", config="--psm 3", output_type=t.Output.DICT)
        except Exception:  # noqa: BLE001
            continue
        score = sum(1 for c, tx in zip(d["conf"], d["text"])
                    if float(c) > 70 and sum(ch.isalpha() for ch in tx) >= 3)
        if score > best_score:
            best, best_score = a, score
    return best


def detect_skew(gray: np.ndarray, max_deg: float = 4.0) -> float:
    """Góc nghiêng nhỏ (độ) theo phương pháp chiếu ngang: góc làm các dòng chữ 'sắc' nhất."""
    import cv2
    h, w = gray.shape
    scale = 1000.0 / max(h, w)
    sm = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    bw = cv2.threshold(sm, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    if bw.mean() < 1.0:
        return 0.0
    center = (bw.shape[1] / 2, bw.shape[0] / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        r = cv2.warpAffine(bw, m, (bw.shape[1], bw.shape[0]), flags=cv2.INTER_NEAREST)
        prof = r.sum(axis=1, dtype=np.float64)
        return float(np.var(prof))

    best = max(np.arange(-max_deg, max_deg + 0.01, 0.5), key=score)
    fine = max(np.arange(best - 0.5, best + 0.51, 0.1), key=score)
    return round(float(fine), 2)


# ------------------------------------------------------------------ 2. dấu / chữ ký màu
def color_marks(rgb: np.ndarray) -> tuple[np.ndarray, list[Box]]:
    """Mặt nạ mực màu (đỏ, xanh) và các vùng lớn là con dấu / chữ ký."""
    import cv2
    # Độ "màu" = max(R,G,B) − min(R,G,B): mực đỏ/xanh cao, chữ đen (kể cả ám màu do máy scan) thấp
    mx = rgb.max(axis=2).astype(np.int16)
    mn = rgb.min(axis=2).astype(np.int16)
    mask = ((mx - mn) >= 60).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    h, w = mask.shape
    k = max(3, w // 300)
    blob = cv2.dilate(mask, np.ones((k * 3, k * 3), np.uint8))
    n, _lab, st, _ = cv2.connectedComponentsWithStats(blob)
    boxes = []
    for x, y, bw_, bh, _area in st[1:]:
        ink = int((mask[y:y + bh, x:x + bw_] > 0).sum())
        if ink < (w * h) * 0.0002:
            continue
        big = bw_ >= w * 0.05 and bh >= h * 0.035
        sparse_long = bw_ >= w * 0.08 and ink / max(bw_ * bh, 1) < 0.12
        if big or sparse_long:
            boxes.append((int(x), int(y), int(x + bw_), int(y + bh)))
    keep = np.zeros_like(mask)
    for x0, y0, x1, y1 in boxes:
        keep[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
    return keep, _merge_boxes(boxes, pad=w // 100)


def _merge_boxes(boxes: list[Box], pad: int = 0) -> list[Box]:
    boxes = list(boxes)
    changed = True
    while changed:
        changed = False
        out: list[Box] = []
        for b in boxes:
            for i, o in enumerate(out):
                if not (b[2] + pad < o[0] or o[2] + pad < b[0] or b[3] + pad < o[1] or o[3] + pad < b[1]):
                    out[i] = _union([b, o])
                    changed = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


# ------------------------------------------------------------------ 3. bảng kẻ ô
def char_height(bw: np.ndarray) -> float:
    """Chiều cao điển hình của ký tự (px) – phân vị 90 các thành phần liên thông cỡ chữ."""
    import cv2
    _n, _l, st, _ = cv2.connectedComponentsWithStats(bw)
    hs = [s[3] for s in st[1:] if 6 < s[3] < bw.shape[0] / 15 and s[2] < bw.shape[1] / 15]
    return float(np.percentile(hs, 90)) if len(hs) > 20 else bw.shape[0] / 60.0


def _line_masks(bw: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    import cv2
    h, w = bw.shape
    ch = char_height(bw)
    # Đường kẻ phải dài hơn hẳn nét chữ (b, d, h, l…) để không xoá mất chân chữ
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, int(ch * 4), w // 45), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, int(ch * 3))))
    hl = cv2.morphologyEx(bw, cv2.MORPH_OPEN, hk)
    vl = cv2.morphologyEx(bw, cv2.MORPH_OPEN, vk)
    # nối các đoạn đứt (đường kẻ mờ, scan nhạt)
    hl = cv2.morphologyEx(hl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 60, 3)))
    vl = cv2.morphologyEx(vl, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, h // 80)))
    return hl, vl


def find_tables(bw: np.ndarray) -> tuple[list[Table], np.ndarray]:
    """Các bảng kẻ ô và mặt nạ đường kẻ (để xoá khỏi ảnh trước khi OCR)."""
    import cv2
    h, w = bw.shape
    hl, vl = _line_masks(bw)
    lines = cv2.bitwise_or(hl, vl)
    grid = cv2.dilate(lines, np.ones((7, 7), np.uint8))
    n, _lab, st, _ = cv2.connectedComponentsWithStats(grid)
    tables = []
    for x, y, bw_, bh, _area in st[1:]:
        if bw_ < w * 0.15 or bh < h * 0.03:
            continue
        x0, y0, x1, y1 = int(x), int(y), int(x + bw_), int(y + bh)
        inner = bw[y0:y1, x0:x1].copy()
        inner[lines[y0:y1, x0:x1] > 0] = 0
        if (inner > 0).mean() > 0.22:
            continue                      # khung ảnh / ảnh có đường viền, không phải bảng
        t = _build_table(hl[y0:y1, x0:x1], vl[y0:y1, x0:x1], (x0, y0))
        if t is not None:
            tables.append(t)
    return tables, lines


def _positions(mask: np.ndarray, axis: int, min_cov: float, tol: int) -> list[int]:
    """Vị trí các đường kẻ: hàng (axis=1) / cột (axis=0) có tỉ lệ điểm mực ≥ min_cov."""
    cov = (mask > 0).mean(axis=axis)
    idx = np.where(cov >= min_cov)[0]
    return _cluster(idx.tolist(), tol)


def _coverage(mask: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    sub = mask[max(0, y0):max(y1, y0 + 1), max(0, x0):max(x1, x0 + 1)]
    if sub.size == 0:
        return 0.0
    return float((sub > 0).any(axis=1 if x1 - x0 < y1 - y0 else 0).mean())


def _build_table(hl: np.ndarray, vl: np.ndarray, origin: tuple[int, int]) -> Table | None:
    h, w = hl.shape
    ys = _positions(hl, 1, 0.25, 6)
    xs = _positions(vl, 0, 0.15, 6)
    if not ys or ys[0] > 12:
        ys = [0] + ys
    if ys[-1] < h - 12:
        ys.append(h - 1)
    if not xs or xs[0] > 12:
        xs = [0] + xs
    if xs[-1] < w - 12:
        xs.append(w - 1)
    # bỏ các khoảng quá hẹp (đường kẻ đôi)
    ys = [v for i, v in enumerate(ys) if i == 0 or v - ys[i - 1] > 14]
    xs = [v for i, v in enumerate(xs) if i == 0 or v - xs[i - 1] > 14]
    nr, nc = len(ys) - 1, len(xs) - 1
    if nr < 1 or nc < 1 or nr * nc < 2:
        return None
    # Hợp nhất ô khi thiếu đường kẻ ngăn cách
    parent = list(range(nr * nc))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        parent[find(a)] = find(b)
    band = 4
    for r in range(nr):
        for c in range(nc - 1):          # đường dọc giữa (r,c) và (r,c+1)
            x = xs[c + 1]
            ya, yb = ys[r] + 3, ys[r + 1] - 3
            sub = vl[ya:yb, max(0, x - band):x + band + 1]
            if sub.size == 0 or (sub > 0).any(axis=1).mean() < 0.5:
                union(r * nc + c, r * nc + c + 1)
    for r in range(nr - 1):
        for c in range(nc):              # đường ngang giữa (r,c) và (r+1,c)
            y = ys[r + 1]
            xa, xb = xs[c] + 3, xs[c + 1] - 3
            sub = hl[max(0, y - band):y + band + 1, xa:xb]
            if sub.size == 0 or (sub > 0).any(axis=0).mean() < 0.5:
                union(r * nc + c, (r + 1) * nc + c)
    groups: dict[int, list[tuple[int, int]]] = {}
    for r in range(nr):
        for c in range(nc):
            groups.setdefault(find(r * nc + c), []).append((r, c))
    if len(groups) < 2:
        return None
    ox, oy = origin
    cells = []
    taken: set[tuple[int, int]] = set()
    for members in sorted(groups.values(), key=lambda m: min(m)):
        r0, c0 = min(r for r, _ in members), min(c for _, c in members)
        r1, c1 = max(r for r, _ in members), max(c for _, c in members)
        if any((r, c) in taken for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)):
            continue                     # nhóm không chữ nhật chồng nhau – bỏ qua phần thừa
        for r in range(r0, r1 + 1):
            for c in range(c0, c1 + 1):
                taken.add((r, c))
        cells.append(Cell(r0, c0, r1 - r0 + 1, c1 - c0 + 1,
                          (ox + xs[c0], oy + ys[r0], ox + xs[c1 + 1], oy + ys[r1 + 1])))
    return Table((ox, oy, ox + w, oy + h), [ox + x for x in xs], [oy + y for y in ys], cells)


# ------------------------------------------------------------------ 4. OCR
def _ocr_words(img: Image.Image, lang: str, psm: int) -> list[tuple[Word, tuple[int, int, int]]]:
    """[(Word, (khối, đoạn, dòng))] từ Tesseract."""
    t = _tess()
    d = t.image_to_data(img, lang=lang, config=f"--psm {psm} -c preserve_interword_spaces=0",
                        output_type=t.Output.DICT)
    out = []
    for i, text in enumerate(d["text"]):
        text = (text or "").strip()
        conf = float(d["conf"][i])
        if not text or conf < 0:
            continue
        x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
        if conf < 30 and not re.search(r"\w", text):
            continue                       # rác nhỏ (chấm, gạch) độ tin cậy thấp
        key = (d["block_num"][i], d["par_num"][i], d["line_num"][i])
        out.append((Word(text, (x, y, x + w, y + h), conf), key))
    return out


def _ocr_cells(gray: Image.Image, cells: list[Cell], lang: str) -> None:
    """Ghép mọi ô thành một dải ảnh dọc, OCR một lần, rồi trả chữ về từng ô."""
    pad, gap = 6, 40
    crops = []
    for c in cells:
        x0, y0, x1, y1 = c.box
        if x1 - x0 < 12 or y1 - y0 < 12:
            crops.append(None)
            continue
        crops.append(gray.crop((x0 + pad, y0 + pad, x1 - pad, y1 - pad)))
    width = max((im.width for im in crops if im), default=0)
    if width == 0:
        return
    height = sum(im.height + gap for im in crops if im) + gap
    strip = Image.new("L", (width + 2 * gap, height), 255)
    spans = []
    y = gap
    for c, im in zip(cells, crops):
        if im is None:
            continue
        strip.paste(im, (gap, y))
        spans.append((y, y + im.height, c, im))
        y += im.height + gap
    words = _ocr_words(strip, lang, psm=6)
    per_cell: dict[int, list[Word]] = {}
    for w, _key in words:
        cy = (w.box[1] + w.box[3]) / 2
        for y0, y1, c, _im in spans:
            if y0 - gap / 2 <= cy <= y1 + gap / 2:
                ox = c.box[0] + pad - gap
                oy = c.box[1] + pad - y0
                b = w.box
                per_cell.setdefault(id(c), []).append(
                    Word(w.text, (b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy), w.conf))
                break
    for c in cells:
        ws = per_cell.get(id(c), [])
        c.lines = _group_lines(ws)


def _noise(words: list[Word]) -> bool:
    """Dòng rác: vài ký tự lẻ độ tin cậy thấp (vết bẩn, dấu chấm, mép dấu đỏ còn sót)."""
    alnum = sum(ch.isalnum() for w in words for ch in w.text)
    conf = statistics.mean(w.conf for w in words)
    return alnum < 2 or (alnum <= 3 and conf < 60) or conf < 35


def _group_lines(words: list[Word]) -> list[Line]:
    """Xếp các từ thành dòng theo toạ độ y (dùng cho ô bảng)."""
    if not words:
        return []
    words = sorted(words, key=lambda w: (w.box[1] + w.box[3]) / 2)
    lines: list[list[Word]] = []
    for w in words:
        cy = (w.box[1] + w.box[3]) / 2
        hgt = w.box[3] - w.box[1]
        if lines:
            last = lines[-1]
            ly = statistics.median((x.box[1] + x.box[3]) / 2 for x in last)
            lh = statistics.median(x.box[3] - x.box[1] for x in last)
            if abs(cy - ly) < max(lh, hgt) * 0.55:
                last.append(w)
                continue
        lines.append([w])
    return [Line(sorted(ln, key=lambda w: w.box[0])) for ln in lines]


# ------------------------------------------------------------------ đoạn văn, cụm trên một dòng
def split_paragraphs(lines: list[Line], content: Box) -> list[list[Line]]:
    """Tách một khối Tesseract thành các đoạn: xuống đoạn khi khoảng cách dòng lớn, khi dòng trước
    là dòng ngắn (dòng cuối đoạn) hoặc khi lề trái đổi hẳn (không phải thụt đầu dòng)."""
    if len(lines) <= 1:
        return [lines]
    cl, _ct, cr, _cb = content
    cw = max(cr - cl, 1)
    lh = statistics.median(ln.box[3] - ln.box[1] for ln in lines)
    out = [[lines[0]]]
    for prev, cur in zip(lines, lines[1:]):
        gap = cur.box[1] - prev.box[3]
        short_prev = cr - prev.box[2] > cw * 0.12
        shift = abs(cur.box[0] - prev.box[0]) > cw * 0.08
        first_indent = len(out[-1]) == 1 and 0 < prev.box[0] - cur.box[0] < cw * 0.12
        if gap > lh * 0.9 or short_prev or (shift and not first_indent):
            out.append([cur])
        else:
            out[-1].append(cur)
    return out


def segments(line: Line, gap_factor: float = 2.2) -> list[list[Word]]:
    """Các cụm chữ cách nhau xa trên cùng một dòng (vd 'CÔNG TY…        MST: …') → dùng tab."""
    if not line.words:
        return []
    h = statistics.median(w.box[3] - w.box[1] for w in line.words)
    out = [[line.words[0]]]
    for a, b in zip(line.words, line.words[1:]):
        if b.box[0] - a.box[2] > h * gap_factor:
            out.append([b])
        else:
            out[-1].append(b)
    return out


# ------------------------------------------------------------------ 5. định dạng
def _stroke_width(bw: np.ndarray, b: Box) -> float | None:
    """Độ dày nét chữ trung bình (px) của một từ: 2 × khoảng cách tới nền tại sống nét."""
    import cv2
    x0, y0, x1, y1 = b
    sub = bw[max(0, y0):y1, max(0, x0):x1]
    if sub.size == 0 or y1 - y0 < 8 or int((sub > 0).sum()) < 20:
        return None
    dt = cv2.distanceTransform(sub, cv2.DIST_L2, 3)
    ridge = (dt >= cv2.dilate(dt, np.ones((3, 3), np.uint8)) - 1e-6) & (dt > 0.5)
    if not ridge.any():
        return None
    return 2.0 * float(dt[ridge].mean())


def _text_em(lines: list[Line]) -> float | None:
    """Chiều cao dòng đại diện cho cỡ chữ của một nhóm dòng: lấy các dòng có chữ thường
    (có dấu, chân chữ) – dòng toàn số/chữ hoa thấp hơn dù cùng cỡ."""
    def h(ln: Line) -> float:
        # phân vị 75 chiều cao các từ: bỏ qua vài từ cao bất thường (dấu chồng, gạch chéo)
        ws = sorted(w.box[3] - w.box[1] for w in ln.words)
        return float(ws[min(len(ws) - 1, int(len(ws) * 0.75))]) if ws else 0.0
    hs = [h(ln) for ln in lines if any(ch.islower() for ch in ln.text)]
    if not hs:
        hs = [h(ln) for ln in lines]
    return float(statistics.median(hs)) if hs else None


def mark_bold(groups: list[list[Line]], bw: np.ndarray) -> None:
    """Chữ đậm: nét dày hơn hẳn chữ thường cùng cỡ."""
    data = []
    for lines in groups:
        group_em = _text_em(lines)
        for ln in lines:
            em = group_em or (ln.box[3] - ln.box[1])     # dòng chữ hoa có dấu chồng cao hơn hẳn
            data += [(w, em) for w in ln.words]
    data2 = []
    for w, em in data:
        if True:
            if len(w.text) >= 2 and any(ch.isalnum() for ch in w.text):
                sw = _stroke_width(bw, w.box)
                if sw is not None and np.isfinite(sw):
                    data2.append((w, em, sw))
    data = data2
    if len(data) < 6:
        return
    # Nét chữ thường ≈ hằng số nhoè (≈1 px ở 300 dpi) + tỉ lệ cố định với cỡ chữ → so tỉ lệ
    # (độ dày − nhoè) / cỡ chữ của từng từ với trung vị toàn trang (phần lớn chữ là chữ thường).
    blur = 1.0
    ratios = [(sw - blur) / max(em, 1.0) for _w, em, sw in data]
    base = float(np.median(ratios))
    keep = [r for r in ratios if r < base * 1.15]       # trung vị lại, bỏ hẳn chữ đậm
    if len(keep) >= 4:
        base = float(np.median(keep))
    em_med = float(np.median([em for _w, em, _sw in data]))
    for (w, em, _sw), r in zip(data, ratios):
        # chữ lớn (tiêu đề) ít bị nhoè hơn → ngưỡng thấp hơn
        w.bold = r > base * (1.18 if em > em_med * 1.4 else 1.32)


# Chữ Việt có dấu làm hộp chữ cao hơn cỡ chữ; hệ số này hiệu chỉnh trên Times New Roman/Arial
EM_PER_LINE_HEIGHT = 1.1          # em ≈ 1,1 × chiều cao dòng (từ đỉnh dấu tới chân chữ g, p, y)


def _px_to_size(em_px: float, dpi: int) -> float:
    pt = em_px * 72.0 / dpi
    return max(6.0, min(48.0, round(pt * 2) / 2))


def _cell_align(c: Cell) -> str:
    if not c.lines:
        return "left"
    x0, _y0, x1, _y1 = c.box
    w = max(x1 - x0, 1)
    lefts = [ln.box[0] - x0 for ln in c.lines]
    rights = [x1 - ln.box[2] for ln in c.lines]
    lg, rg = statistics.median(lefts) / w, statistics.median(rights) / w
    text = c.text.replace(" ", "")
    numeric = bool(text) and sum(ch.isdigit() for ch in text) >= len(text) * 0.6
    if numeric:                       # số: căn phải, trừ khi nằm giữa ô rõ ràng
        return "center" if abs(lg - rg) < 0.04 and lg > 0.1 else "right"
    if abs(lg - rg) < 0.12 and lg > 0.08:
        return "center"
    if rg < 0.08 and lg > 0.2:
        return "right"
    return "left"


def primary_lang(lang: str) -> str:
    """'vie+eng' → 'vie': mô hình tiếng Việt đọc được cả chữ Anh, còn ghép thêm 'eng' làm mất dấu
    ở chữ in hoa (TƯ VẤN → TU VAN)."""
    parts = [x for x in lang.split("+") if x]
    return "vie" if "vie" in parts and set(parts) <= {"vie", "eng"} else lang


def _para_format(p: Para, content: Box, dpi: int, body: float) -> None:
    cl, _ct, cr, _cb = content
    cw = max(cr - cl, 1)
    ls = [ln.box[0] for ln in p.lines]
    rs = [ln.box[2] for ln in p.lines]
    x0, _y0, x1, _y1 = p.box
    lg, rg = (x0 - cl) / cw, (cr - x1) / cw
    if len(p.lines) >= 2:
        body_l = statistics.median(ls[1:])
        full = [r for r in rs[:-1]]
        if abs(ls[0] - body_l) > dpi * 0.15:
            p.indent_px = int(ls[0] - body_l)
        p.left_px = int(max(0, body_l - cl))
        if full and all(cr - r < cw * 0.06 for r in full):
            p.align = "justify"
        elif abs(lg - rg) < 0.06 and lg > 0.05:
            p.align = "center"
        elif rg < 0.04 and lg > 0.25:
            p.align = "right"
        else:
            p.align = "left"
    else:
        p.left_px = int(max(0, x0 - cl))
        if abs(lg - rg) < 0.06 and lg > 0.08:
            p.align, p.left_px = "center", 0
        elif rg < 0.05 and lg > 0.3:
            p.align, p.left_px = "right", 0
    ws = p.words
    n = sum(len(w.text) for w in ws) or 1
    p.bold = sum(len(w.text) for w in ws if w.bold) / n >= 0.5
    letters = [c for c in p.text if c.isalpha()]
    caps = len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.85
    p.heading = len(p.text) < 160 and (p.size_pt >= body * 1.2 or (p.bold and caps))
    if caps and p.size_pt >= body * 1.3 and len(p.text) < 120 and \
            sum(len(w.text) for w in ws if w.bold) / n > 0.2:
        p.bold = True                    # tiêu đề lớn in hoa: hầu như luôn in đậm
        for w in ws:
            w.bold = True


# ------------------------------------------------------------------ 6. hình ảnh
def find_figures(bw: np.ndarray, occupied: list[Box], rgb: np.ndarray) -> list[Figure]:
    """Vùng mực lớn không phải chữ/bảng (ảnh, sơ đồ, logo)."""
    import cv2
    h, w = bw.shape
    m = bw.copy()
    for x0, y0, x1, y1 in occupied:
        m[max(0, y0 - 2):y1 + 2, max(0, x0 - 2):x1 + 2] = 0
    m = cv2.dilate(m, np.ones((15, 15), np.uint8))
    n, _lab, st, _ = cv2.connectedComponentsWithStats(m)
    figs = []
    edge = int(min(w, h) * 0.015)
    for x, y, bw_, bh, _area in st[1:]:
        if bw_ < w * 0.06 or bh < h * 0.04:
            continue
        if (x <= edge or y <= edge or x + bw_ >= w - edge or y + bh >= h - edge) and \
                (bw_ < w * 0.02 or bh < h * 0.02 or bw_ > w * 0.9 or bh > h * 0.9):
            continue                   # viền đen mép giấy scan
        ink = float((bw[y:y + bh, x:x + bw_] > 0).mean())
        if ink < 0.02:
            continue
        b = (int(x), int(y), int(x + bw_), int(y + bh))
        figs.append(Figure(b, Image.fromarray(rgb[b[1]:b[3], b[0]:b[2]])))
    return figs


# ------------------------------------------------------------------ phân tích một trang
def analyze_image(img: Image.Image, dpi: int, lang: str = "vie+eng", auto_rotate: bool = True,
                  deskew: bool = True, engine=None) -> PageLayout:
    """engine=None: nhận dạng bằng Tesseract. engine = máy chủ OCR-AI (core/ai_pack.AiClient):
    dò dòng chữ + đọc bằng PaddleOCR/VietOCR, kèm bố cục trang (vùng bảng không kẻ ô, hình, con dấu)."""
    import cv2
    img = img.convert("RGB")
    lang = primary_lang(lang)
    rotation = detect_rotation(img) if auto_rotate else 0
    if rotation:
        img = img.rotate(rotation, expand=True, fillcolor=(255, 255, 255))
    gray0 = np.array(img.convert("L"))
    skew = detect_skew(gray0) if deskew else 0.0
    if abs(skew) >= 0.15:
        img = img.rotate(skew, expand=False, fillcolor=(255, 255, 255),
                         resample=Image.BICUBIC)
    rgb = np.array(img)
    h, w = rgb.shape[:2]
    lay = PageLayout(w, h, dpi, rotation, skew, image=img)

    # dấu / chữ ký màu → hình; xoá khỏi ảnh nhận dạng
    cmask, stamps = color_marks(rgb)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray[cmask > 0] = 255
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 35, 15)
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))   # bỏ hạt nhiễu
    if (bw > 0).mean() < 0.002 and not stamps:
        lay.blank = True
        return lay

    tables, line_mask = find_tables(bw)
    no_lines = gray.copy()
    no_lines[cv2.dilate(line_mask, np.ones((5, 5), np.uint8)) > 0] = 255   # xoá đường kẻ
    ai_figs: list[Box] = []
    if engine is None:
        blocks, tables = _tesseract_text(no_lines, tables, lang)
    else:
        blocks, tables, ai_figs = _ai_text(engine, no_lines, tables, stamps)
        # con dấu AI nhận ra trùng dấu màu đã tách → giữ một
        ai_figs = [b for b in ai_figs if not any(_overlap_ratio(b, s) > 0.3 for s in stamps)]
    for t in tables:
        split_overmerged(t)
    all_cells = [c for t in tables for c in t.cells]
    all_words = [wd for bl in blocks for ln in bl for wd in ln.words] + \
        [wd for c in all_cells for ln in c.lines for wd in ln.words]
    bw_text = bw.copy()
    bw_text[line_mask > 0] = 0

    all_lines = [ln for bl in blocks for ln in bl] + [ln for c in all_cells for ln in c.lines]
    body_em = _text_em(all_lines)
    body = _px_to_size(body_em * EM_PER_LINE_HEIGHT, dpi) if body_em else 12.0
    content0 = (_union([ln.box for ln in all_lines] + [t.box for t in tables])
                if all_lines else (0, 0, w, h))
    paras = []
    for lines in blocks:
        for part in split_paragraphs(lines, content0):
            p = Para(part)
            em = _text_em(part)
            p.size_pt = _px_to_size(em * EM_PER_LINE_HEIGHT, dpi) if em else body
            paras.append(p)
    mark_bold([p.lines for p in paras]
              + [[ln for c in t.cells for ln in c.lines] for t in tables], bw_text)
    lay.body_size = body
    for p in paras:                                    # cỡ gần cỡ thân bài → lấy đúng cỡ thân bài
        if abs(p.size_pt - body) <= 1.0:
            p.size_pt = body
    for c in all_cells:
        ws = [wd for ln in c.lines for wd in ln.words]
        n = sum(len(wd.text) for wd in ws) or 1
        c.bold = sum(len(wd.text) for wd in ws if wd.bold) / n > 0.6
        c.align = _cell_align(c)

    occupied = [t.box for t in tables] + [wd.box for wd in all_words] + stamps + ai_figs
    figures = find_figures(bw, occupied, rgb)
    figures += [Figure(b, Image.fromarray(rgb[b[1]:b[3], b[0]:b[2]])) for b in ai_figs]
    figures += [Figure(b, Image.fromarray(rgb[b[1]:b[3], b[0]:b[2]]), "stamp") for b in stamps]

    boxes = [p.box for p in paras] + [t.box for t in tables]
    content = _union(boxes) if boxes else (0, 0, w, h)
    lay.margins = (content[0], content[1], max(0, w - content[2]), max(0, h - content[3]))
    for p in paras:
        _para_format(p, content, dpi, body)

    # thứ tự đọc: đoạn theo thứ tự đã xếp; bảng/hình chen vào trước đoạn đầu tiên nằm dưới nó
    items: list = list(paras)
    for obj in sorted(tables + figures, key=lambda o: o.box[1]):
        top = obj.box[1]
        idx = next((i for i, it in enumerate(items) if isinstance(it, Para) and it.box[1] >= top),
                   len(items))
        items.insert(idx, obj)
    lay.items = items
    return lay


def split_overmerged(t: Table) -> None:
    """Ô bị gộp nhầm nhiều hàng (đường kẻ ngang mờ, đứt) nhưng mỗi hàng có đúng một dòng chữ nằm
    giữa hàng đó → tách lại thành từng ô. Ô gộp thật (chữ căn giữa cả khối) được giữ nguyên."""
    out = []
    for c in t.cells:
        if c.rowspan < 2 or len(c.lines) < 2:
            out.append(c)
            continue
        bands: dict[int, list[Line]] = {}
        ok = True
        for ln in c.lines:
            cy = (ln.box[1] + ln.box[3]) / 2
            r = next((r for r in range(c.row, c.row + c.rowspan) if t.ys[r] <= cy < t.ys[r + 1]), None)
            if r is None:
                ok = False
                break
            bands.setdefault(r, []).append(ln)
        if ok:
            for r, lns in bands.items():
                bh = t.ys[r + 1] - t.ys[r]
                cy = (lns[0].box[1] + lns[0].box[3]) / 2
                if len(lns) != 1 or abs(cy - (t.ys[r] + t.ys[r + 1]) / 2) > bh * 0.2:
                    ok = False
                    break
        if not ok or len(bands) < 2:
            out.append(c)
            continue
        for r in range(c.row, c.row + c.rowspan):
            out.append(Cell(r, c.col, 1, c.colspan, (c.box[0], t.ys[r], c.box[2], t.ys[r + 1]),
                            list(bands.get(r, []))))
    t.cells = sorted(out, key=lambda c: (c.row, c.col))


# ------------------------------------------------------------------ chữ bằng Tesseract
def _tesseract_text(no_lines: np.ndarray, tables: list[Table], lang: str
                    ) -> tuple[list[list[Line]], list[Table]]:
    ocr_gray = no_lines.copy()
    for t in tables:                                                       # chữ ngoài bảng
        x0, y0, x1, y1 = t.box
        ocr_gray[y0:y1, x0:x1] = 255
    words = _ocr_words(Image.fromarray(ocr_gray), lang, psm=3)
    all_cells = [c for t in tables for c in t.cells]
    if all_cells:
        _ocr_cells(Image.fromarray(no_lines), all_cells, lang)
        tables = _drop_garbage_tables(tables)
    groups: dict[tuple[int, int], dict[int, list[Word]]] = {}
    order: list[tuple[int, int]] = []
    for wd, (b, p, ln) in words:
        k = (b, p)
        if k not in groups:
            groups[k] = {}
            order.append(k)
        groups[k].setdefault(ln, []).append(wd)
    blocks = []
    for k in order:
        lines = [Line(sorted(v, key=lambda x: x.box[0])) for _ln, v in sorted(groups[k].items())]
        lines = [ln for ln in lines if ln.text.strip() and not _noise(ln.words)]
        if lines:
            blocks.append(lines)
    return blocks, tables


def _drop_garbage_tables(tables: list[Table]) -> list[Table]:
    good = []
    for t in tables:                  # "bảng" mà chữ trong ô toàn rác → thực ra là hình
        ws = [w for c in t.cells for ln in c.lines for w in ln.words]
        if ws and statistics.mean(w.conf for w in ws) < 55:
            for c in t.cells:
                c.lines = []
            continue
        good.append(t)
    return good


# ------------------------------------------------------------------ chữ bằng OCR-AI
FIGURE_LABELS = {"image", "figure", "chart", "seal"}
TABLE_LABELS = {"table"}


def split_words(text: str, box: Box, conf: float) -> list[Word]:
    """Một dòng (hộp + chữ) → các từ, chia bề rộng theo số ký tự (bộ đọc AI trả theo dòng)."""
    parts = text.split()
    if not parts:
        return []
    x0, y0, x1, y1 = box
    total = sum(len(p) for p in parts) + (len(parts) - 1)
    unit = (x1 - x0) / max(total, 1)
    out, pos = [], 0
    for p in parts:
        a = x0 + pos * unit
        b = a + len(p) * unit
        out.append(Word(p, (int(a), y0, int(b), y1), conf))
        pos += len(p) + 1
    return out


EMAIL_FIX = re.compile(r"(\w)\s?(?:\(0|\(D|\(@|0|D)\s?(gmail|yahoo|outlook|hotmail|icloud)\s?[.,]\s?(com|vn)\b",
                       re.I)


def fix_text(t: str) -> str:
    """Sửa lỗi hay gặp của bộ đọc AI: '@' trong địa chỉ email bị đọc thành '(0', '(D'…"""
    return EMAIL_FIX.sub(lambda m: f"{m.group(1)}@{m.group(2).lower()}.{m.group(3).lower()}", t)


def ink_box(gray: np.ndarray, box: Box, thr: int = 160, grow: bool = False) -> Box | None:
    """Đưa hộp dòng của bộ dò AI về sát nét mực – để cỡ chữ, chữ đậm, vị trí tính như với hộp
    từ của Tesseract. grow=True: hộp của bộ dò thường chỉ ôm thân chữ, cắt mất dấu thanh và
    phần nhô trên/dưới (Ạ, g, y) → nới lên/xuống theo các hàng mực liền kề (cho phép khe nhỏ
    giữa dấu và chữ), dừng ở khoảng trắng giữa hai dòng."""
    x0, y0, x1, y1 = (int(v) for v in box)
    h, w = gray.shape[:2]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    if grow:
        bh = y1 - y0
        gy0, gy1 = max(0, y0 - int(bh * 0.45)), min(h, y1 + int(bh * 0.35))
        prof = (gray[gy0:gy1, x0:x1] < thr).sum(axis=1)
        core = np.where(prof[y0 - gy0:y1 - gy0] >= 1)[0]
        if len(core) >= 2:
            top, bot = y0 - gy0 + int(core[0]), y0 - gy0 + int(core[-1])
            gap_max = max(2, int(bh * 0.15))
            i, gap = top - 1, 0
            while i >= 0 and gap <= gap_max:
                if prof[i]:
                    top, gap = i, 0
                else:
                    gap += 1
                i -= 1
            i, gap = bot + 1, 0
            while i < len(prof) and gap <= gap_max:
                if prof[i]:
                    bot, gap = i, 0
                else:
                    gap += 1
                i += 1
            y0, y1 = gy0 + top, gy0 + bot + 1
    ink = gray[y0:y1, x0:x1] < thr
    rows = np.where(ink.sum(axis=1) >= 1)[0]
    cols = np.where(ink.sum(axis=0) >= 1)[0]
    if len(rows) < 2 or len(cols) < 2:
        return None
    return (x0 + int(cols[0]), y0 + int(rows[0]), x0 + int(cols[-1]) + 1, y0 + int(rows[-1]) + 1)


def _no_overlap(box: Box, raw: Box, others: list[Box]) -> Box:
    """Phần nới thêm của một dòng không được lấn vào hộp gốc của dòng khác ngay trên/dưới."""
    x0, y0, x1, y1 = box
    for o in others:
        if o is raw or min(x1, o[2]) - max(x0, o[0]) <= 0:
            continue
        oc = (o[1] + o[3]) / 2
        if oc < raw[1]:                           # dòng phía trên: không nới quá đáy của nó
            y0 = max(y0, min(o[3], raw[1]))
        elif oc > raw[3]:                         # dòng phía dưới: không nới quá đỉnh của nó
            y1 = min(y1, max(o[1], raw[3]))
    return (x0, y0, x1, y1) if y1 - y0 >= 4 else box


def _ai_lines(res: dict, gray: np.ndarray | None = None) -> list[tuple[Line, int | None]]:
    out = []
    raws = [tuple(int(v) for v in d["box"]) for d in res.get("lines", [])]
    for d, raw in zip(res.get("lines", []), raws):
        box = raw
        if gray is not None:
            grown = ink_box(gray, raw, grow=True)
            if grown:
                box = _no_overlap(grown, raw, raws)
                # nới quá nhiều = dính nét con dấu, chữ ký, gạch chân… → chỉ thu gọn trong hộp gốc
                if box[3] - box[1] > (raw[3] - raw[1]) * 1.6:
                    box = ink_box(gray, raw) or raw
        ws = split_words(fix_text(str(d.get("text", ""))), box, float(d.get("conf", 90)))
        if ws:
            cell = d.get("cell")
            out.append((Line(ws), int(cell) if isinstance(cell, int) else None))
    return out


def _assign_to_cells(lines: list[Line], tables: list[Table]) -> list[Line]:
    """Dòng nằm trong ô bảng → vào ô đó (dòng vắt qua nhiều ô được cắt theo ô); trả các dòng còn lại."""
    rest = []
    for ln in lines:
        cx, cy = _center(ln.box)
        t = next((t for t in tables if _inside((cx, cy), t.box)), None)
        if t is None:
            rest.append(ln)
            continue
        by_cell: dict[int, list[Word]] = {}
        for wd in ln.words:
            c = next((c for c in t.cells if _inside(_center(wd.box), c.box)), None)
            if c is not None:
                by_cell.setdefault(id(c), []).append(wd)
        for c in t.cells:
            if id(c) in by_cell:
                c.lines.append(Line(by_cell[id(c)]))
    for t in tables:
        for c in t.cells:
            c.lines = _group_lines([wd for ln in c.lines for wd in ln.words])
    return rest


def table_from_lines(lines: list[Line], region: Box) -> Table | None:
    """Bảng không kẻ ô (vùng 'table' của bố cục AI): cột theo khoảng trống dọc chung của mọi
    dòng, hàng theo các dòng chữ."""
    if len(lines) < 2:
        return None
    x0, y0, x1, y1 = region
    occ = np.zeros(max(1, x1 - x0), bool)
    segs = [seg for ln in lines for seg in segments(ln, 1.6)]
    for seg in segs:
        a = max(0, seg[0].box[0] - x0)
        b = min(len(occ), seg[-1].box[2] - x0)
        occ[a:b] = True
    gaps, i = [], 0
    while i < len(occ):
        if not occ[i]:
            j = i
            while j < len(occ) and not occ[j]:
                j += 1
            if i > 0 and j < len(occ) and j - i >= 12:
                gaps.append(x0 + (i + j) // 2)
            i = j
        else:
            i += 1
    xs = [x0] + gaps + [x1]
    if len(xs) < 3:
        return None
    rows = sorted(lines, key=lambda ln: ln.box[1])
    ys_mid = _cluster([(ln.box[1] + ln.box[3]) / 2 for ln in rows],
                      statistics.median(ln.box[3] - ln.box[1] for ln in rows) * 0.6)
    ys = [y0] + [int((a + b) / 2) for a, b in zip(ys_mid, ys_mid[1:])] + [y1]
    cells = [Cell(r, c, 1, 1, (xs[c], ys[r], xs[c + 1], ys[r + 1]))
             for r in range(len(ys) - 1) for c in range(len(xs) - 1)]
    t = Table(region, xs, ys, cells)
    _assign_to_cells(lines, [t])
    return t


def order_blocks(blocks: list[list[Line]]) -> list[list[Line]]:
    """Thứ tự đọc kiểu cắt X–Y: tách nhóm theo khoảng trống ngang (cột) hoặc dọc (hàng), đệ quy."""
    if len(blocks) <= 1:
        return blocks
    boxes = [_union([ln.box for ln in b]) for b in blocks]
    # cắt dọc theo hàng: khoảng trống y không khối nào phủ
    order = sorted(range(len(blocks)), key=lambda i: boxes[i][1])
    groups, cur, bottom = [], [order[0]], boxes[order[0]][3]
    for i in order[1:]:
        if boxes[i][1] > bottom:
            groups.append(cur)
            cur = [i]
        else:
            cur.append(i)
        bottom = max(bottom, boxes[i][3])
    groups.append(cur)
    if len(groups) > 1:
        return [b for g in groups for b in order_blocks([blocks[i] for i in g])]
    # cắt ngang theo cột
    order = sorted(range(len(blocks)), key=lambda i: boxes[i][0])
    groups, cur, right = [], [order[0]], boxes[order[0]][2]
    for i in order[1:]:
        if boxes[i][0] > right:
            groups.append(cur)
            cur = [i]
        else:
            cur.append(i)
        right = max(right, boxes[i][2])
    groups.append(cur)
    if len(groups) > 1:
        return [b for g in groups for b in order_blocks([blocks[i] for i in g])]
    return sorted(blocks, key=lambda b: _union([ln.box for ln in b])[1])


def group_blocks(lines: list[Line], regions: list[Box]) -> list[list[Line]]:
    """Gom dòng thành khối: theo vùng văn bản của bố cục AI; dòng ngoài vùng gom theo khoảng cách."""
    by_region: dict[int, list[Line]] = {}
    loose = []
    for ln in lines:
        c = _center(ln.box)
        k = next((i for i, r in enumerate(regions) if _inside(c, r, 4)), None)
        if k is None:
            loose.append(ln)
        else:
            by_region.setdefault(k, []).append(ln)
    blocks = [sorted(v, key=lambda ln: (ln.box[1], ln.box[0])) for v in by_region.values()]
    loose.sort(key=lambda ln: (ln.box[1], ln.box[0]))
    cur: list[Line] = []
    for ln in loose:
        if cur:
            prev = _union([x.box for x in cur])
            lh = statistics.median(x.box[3] - x.box[1] for x in cur)
            near = ln.box[1] - prev[3] < lh * 1.2
            overlap = min(prev[2], ln.box[2]) - max(prev[0], ln.box[0]) > 0
            if near and overlap:
                cur.append(ln)
                continue
            blocks.append(cur)
        cur = [ln]
    if cur:
        blocks.append(cur)
    # cùng một hàng ngang trong khối → gộp thành một dòng (AI tách các cụm xa nhau thành dòng riêng)
    merged = []
    for b in blocks:
        rows: list[list[Line]] = []
        for ln in sorted(b, key=lambda x: (x.box[1] + x.box[3]) / 2):
            cy = (ln.box[1] + ln.box[3]) / 2
            if rows:
                r = rows[-1]
                ry = statistics.median((x.box[1] + x.box[3]) / 2 for x in r)
                rh = statistics.median(x.box[3] - x.box[1] for x in r)
                if abs(cy - ry) < rh * 0.5:
                    r.append(ln)
                    continue
            rows.append([ln])
        merged.append([Line(sorted([w for x in r for w in x.words], key=lambda w: w.box[0]))
                       for r in rows])
    return order_blocks(merged)


def merge_rows(lines: list[Line]) -> list[Line]:
    """Giữ nguyên từng dòng bộ máy AI trả về (không xếp lại từ theo toạ độ – các dòng chữ sát nhau
    dễ bị trộn từ); chỉ gộp các mẩu cùng một hàng (chồng nhau ≥ 60% chiều cao)."""
    rows: list[Line] = []
    for ln in sorted(lines, key=lambda x: (x.box[1] + x.box[3]) / 2):
        if rows:
            last = rows[-1]
            ov = min(last.box[3], ln.box[3]) - max(last.box[1], ln.box[1])
            if ov >= 0.6 * min(last.box[3] - last.box[1], ln.box[3] - ln.box[1]):
                rows[-1] = Line(sorted(last.words + ln.words, key=lambda w: w.box[0]))
                continue
        rows.append(ln)
    return rows


def _ai_text(engine, no_lines: np.ndarray, tables: list[Table], stamps: list[Box]
             ) -> tuple[list[list[Line]], list[Table], list[Box]]:
    import os
    import tempfile
    cells = [c for t in tables for c in t.cells]
    fd, path = tempfile.mkstemp(suffix=".png", prefix="pdfstudio_ai_")
    os.close(fd)
    try:
        Image.fromarray(no_lines).save(path)
        res = engine.page(path, layout=True, cells=[list(c.box) for c in cells])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    pairs = _ai_lines(res, no_lines)
    regions = res.get("regions", [])
    fig_boxes = [tuple(r["box"]) for r in regions
                 if r.get("label") in FIGURE_LABELS and r.get("score", 1) >= 0.5]
    # chữ nằm trong hình (nhãn bản đồ, chữ trên ảnh) thuộc về hình; chữ trong dấu/chữ ký màu là rác
    skip = fig_boxes + stamps
    pairs = [(ln, k) for ln, k in pairs if not any(_inside(_center(ln.box), b) for b in skip)]
    # dòng máy chủ đã cắt theo ô bảng → vào thẳng ô đó; ô chỉ cần có chữ/số (giữ "1", "I", "x")
    loose: list[Line] = []
    by_cell: dict[int, list[Line]] = {}
    for ln, k in pairs:
        if k is not None and 0 <= k < len(cells):
            if any(ch.isalnum() or ch in "-–—+×" for ch in ln.text):   # giữ cả "-" ở cột STT
                by_cell.setdefault(k, []).append(ln)
        else:
            loose.append(ln)
    for k, lns in by_cell.items():
        cells[k].lines = merge_rows(lns)
    loose = [ln for ln in loose if not _noise(ln.words)]
    # gói cũ không cắt theo ô: xếp dòng vào ô theo vị trí
    rest = _assign_to_cells(loose, tables) if tables and not by_cell else \
        [ln for ln in loose if not any(_inside(_center(ln.box), t.box) for t in tables)]
    # bảng không kẻ ô do AI nhận ra (không trùng bảng kẻ ô đã có)
    for r in regions:
        if r.get("label") not in TABLE_LABELS or r.get("score", 1) < 0.5:
            continue
        rb = tuple(r["box"])
        if any(_inside(_center(t.box), rb) or _inside(_center(rb), t.box) for t in tables):
            continue
        inside = [ln for ln in rest if _inside(_center(ln.box), rb)]
        t = table_from_lines(inside, rb)
        if t is not None:
            tables.append(t)
            rest = [ln for ln in rest if ln not in inside]
    text_regions = [tuple(r["box"]) for r in regions
                    if r.get("label") not in FIGURE_LABELS | TABLE_LABELS]
    blocks = group_blocks(rest, text_regions)
    return blocks, tables, fig_boxes
