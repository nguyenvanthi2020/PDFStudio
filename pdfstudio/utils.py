"""Hàm tiện ích thuần Python (không phụ thuộc PyMuPDF/Qt) – dễ kiểm thử."""

from __future__ import annotations

import math
import re
import unicodedata


def parse_page_ranges(text: str, page_count: int) -> list[int]:
    """Chuyển chuỗi kiểu "1-3, 5, 8-" thành danh sách chỉ số trang (bắt đầu từ 0).

    - Chuỗi rỗng hoặc "all"/"tất cả" → mọi trang.
    - "8-" → từ trang 8 đến hết; "-3" → trang 1 đến 3.
    - Giữ nguyên thứ tự người dùng nhập, bỏ trùng lặp.
    """
    text = (text or "").strip().lower()
    if text in ("", "all", "tất cả", "tat ca"):
        return list(range(page_count))

    result: list[int] = []
    seen: set[int] = set()
    for part in re.split(r"[,;\s]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            start = int(m.group(1)) if m.group(1) else 1
            end = int(m.group(2)) if m.group(2) else page_count
        elif part.isdigit():
            start = end = int(part)
        else:
            raise ValueError(f"Không hiểu phạm vi trang: '{part}'")
        if start < 1 or end > page_count or start > end:
            raise ValueError(
                f"Phạm vi '{part}' nằm ngoài tài liệu (1–{page_count})"
            )
        for p in range(start - 1, end):
            if p not in seen:
                seen.add(p)
                result.append(p)
    if not result:
        raise ValueError("Chưa chọn trang nào")
    return result


def parse_split_groups(text: str, page_count: int) -> list[list[int]]:
    """Mỗi nhóm cách nhau bởi dấu ';' sẽ thành một file khi tách.

    Ví dụ "1-3; 4-6; 7-" → 3 file.
    """
    groups = [g for g in (text or "").split(";") if g.strip()]
    if not groups:
        raise ValueError("Chưa nhập nhóm trang")
    return [parse_page_ranges(g, page_count) for g in groups]


def chunk_pages(page_count: int, every: int) -> list[list[int]]:
    """Chia tài liệu thành các nhóm, mỗi nhóm `every` trang."""
    if every < 1:
        raise ValueError("Số trang mỗi phần phải ≥ 1")
    return [list(range(i, min(i + every, page_count)))
            for i in range(0, page_count, every)]


def space_variants(q: str) -> list[str]:
    """Biến thể của chuỗi tìm kiếm: dấu cách thường và dấu cách không ngắt (U+00A0).

    Nhiều font (vd Arial) ánh xạ ký tự cách thành U+00A0 khi trích chữ,
    nên cần tìm cả hai dạng.
    """
    out = [q]
    if " " in q:
        out.append(q.replace(" ", "\u00a0"))
    return out


def normalize_text(s: str) -> str:
    """Chuẩn hoá Unicode NFC (tiếng Việt dựng sẵn vs tổ hợp) và khoảng trắng."""
    s = unicodedata.normalize("NFC", s)
    return re.sub(r"\s+", " ", s).strip()


_VI_THOUSANDS = re.compile(r"^-?\d{1,3}(\.\d{3})+(,\d+)?$")   # 1.234.567,89
_EN_THOUSANDS = re.compile(r"^-?\d{1,3}(,\d{3})+\.\d+$")       # 1,234.56
_VI_DECIMAL = re.compile(r"^-?\d+,\d{1,2}$|^-?\d+,\d{4,}$")    # 12,5 / 0,12345
_PLAIN = re.compile(r"^-?\d+(\.\d+)?$")                         # 1234 / 12.5


def smart_number(value: str):
    """Thử chuyển chuỗi sang số theo cả định dạng Việt Nam và quốc tế.

    Các trường hợp mơ hồ (vd "1,234" có thể là 1234 hoặc 1,234) giữ nguyên chuỗi.
    Trả về int/float nếu chuyển được, ngược lại trả về chuỗi gốc.
    """
    if value is None:
        return None
    s = str(value).strip().replace(" ", "").replace(" ", "")
    if not s:
        return value
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    num: float | None = None
    if _PLAIN.match(s):
        num = float(s)
    elif _VI_THOUSANDS.match(s):
        num = float(s.replace(".", "").replace(",", "."))
    elif _EN_THOUSANDS.match(s):
        num = float(s.replace(",", ""))
    elif _VI_DECIMAL.match(s):
        num = float(s.replace(",", "."))
    if num is None:
        return value
    if pct:
        return num / 100
    if num.is_integer() and "." not in s and "," not in s:
        # Giữ chuỗi nếu có số 0 đứng đầu (mã số, số điện thoại…)
        if len(s.lstrip("-")) > 1 and s.lstrip("-").startswith("0"):
            return value
        return int(num)
    return num


def safe_sheet_title(title: str, existing: set[str]) -> str:
    """Tên sheet Excel: ≤31 ký tự, không chứa []:*?/\\ và không trùng."""
    title = re.sub(r"[\[\]:*?/\\]", "_", title)[:31] or "Sheet"
    base, n = title, 2
    while title in existing:
        suffix = f"_{n}"
        title = base[: 31 - len(suffix)] + suffix
        n += 1
    existing.add(title)
    return title


# ------------------------------------------------------------------ in ấn
def fit_rect(src_w: float, src_h: float, box_w: float, box_h: float,
             upscale: bool = True) -> tuple[float, float, float, float]:
    """Đặt khung src vừa trong box, giữ tỉ lệ, căn giữa → (x, y, w, h)."""
    if src_w <= 0 or src_h <= 0:
        return 0.0, 0.0, 0.0, 0.0
    k = min(box_w / src_w, box_h / src_h)
    if not upscale:
        k = min(k, 1.0)
    w, h = src_w * k, src_h * k
    return (box_w - w) / 2, (box_h - h) / 2, w, h


def should_rotate(page_w: float, page_h: float, paper_w: float, paper_h: float) -> bool:
    """Trang ngang in trên giấy dọc (hoặc ngược lại) thì xoay 90° để to nhất có thể."""
    return (page_w > page_h) != (paper_w > paper_h) and abs(page_w - page_h) > 1


def place_on_paper(page_w: float, page_h: float, box_w: float, box_h: float,
                   auto_rotate: bool = True, fit: bool = True, unit: float = 1.0
                   ) -> tuple[bool, float, float, float, float]:
    """Vị trí trang PDF trên vùng in của tờ giấy → (xoay_90, x, y, w, h).

    Dùng chung cho xem trước và bản in thật để hai bên luôn giống nhau.
    fit=False: kích thước thật (1 pt PDF = `unit` đơn vị của vùng in), căn giữa.
    """
    rotate = auto_rotate and should_rotate(page_w, page_h, box_w, box_h)
    if rotate:
        page_w, page_h = page_h, page_w
    if fit:
        x, y, w, h = fit_rect(page_w, page_h, box_w, box_h)
    else:
        w, h = page_w * unit, page_h * unit
        x, y = max(0.0, (box_w - w) / 2), max(0.0, (box_h - h) / 2)
    return rotate, x, y, w, h


def expand_copies(pages: list[int], copies: int, collate: bool = True) -> list[int]:
    """Thứ tự trang khi tự in nhiều bản: sắp bộ 1,2,3,1,2,3 hoặc không sắp bộ 1,1,2,2,3,3."""
    copies = max(1, int(copies))
    if collate:
        return list(pages) * copies
    return [p for p in pages for _ in range(copies)]


def same_paper(page_w: float, page_h: float, paper_w: float, paper_h: float,
               tol: float = 4.0) -> bool:
    """Trang PDF có cùng khổ giấy (bất kể dọc/ngang) không, sai số `tol` pt."""
    a, b = sorted((page_w, page_h)), sorted((paper_w, paper_h))
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def pages_for_print(mode: str, page_count: int, current: int = 0,
                    from_page: int = 0, to_page: int = 0, ranges: str = "") -> list[int]:
    """Danh sách trang (0-based) cần in.

    mode: "all" | "current" | "range" (from_page/to_page 1-based, 0 = không giới hạn)
          | "custom" (chuỗi kiểu "1-3, 7").
    """
    if page_count <= 0:
        return []
    if mode == "current":
        return [min(max(current, 0), page_count - 1)]
    if mode == "range":
        a = max(1, from_page or 1)
        b = min(page_count, to_page or page_count)
        if a > b:
            raise ValueError("Phạm vi trang in không hợp lệ")
        return list(range(a - 1, b))
    if mode == "custom":
        return parse_page_ranges(ranges, page_count)
    return list(range(page_count))


# ------------------------------------------------------------------ thu phóng
ZOOM_PRESETS = (25, 50, 75, 100, 125, 150, 200, 300, 400, 600)
FIT_PAGE, FIT_WIDTH = "fit_page", "fit_width"


def parse_zoom(text: str, lo: float = 20, hi: float = 600):
    """Đọc tỉ lệ thu phóng người dùng gõ → hệ số (1.0 = 100%), FIT_PAGE, FIT_WIDTH hoặc None.

    Nhận "150", "150%", "150 %", "87,5", "87.5%"; "trang"/"vừa trang" → FIT_PAGE,
    "rộng"/"vừa chiều rộng" → FIT_WIDTH. Giá trị ngoài [lo, hi]% được đưa về giới hạn.
    """
    if text is None:
        return None
    s = str(text).strip().lower()
    if not s:
        return None
    if "rộng" in s or "width" in s:
        return FIT_WIDTH
    if "trang" in s or "page" in s:
        return FIT_PAGE
    s = s.replace("%", "").replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    if v != v or v <= 0:          # NaN hoặc ≤ 0
        return None
    return max(lo, min(hi, v)) / 100.0


def zoom_label(z: float) -> str:
    p = z * 100
    return f"{p:.0f}%" if abs(p - round(p)) < 0.05 else f"{p:.1f}%".replace(".", ",")


# ------------------------------------------------------------------ vẽ theo ô (file nặng)
def tile_grid(dev_w: float, dev_h: float, x0: float, y0: float, x1: float, y1: float,
              tile: int = 1024) -> list[tuple[int, int]]:
    """Các ô (tx, ty) phủ vùng [x0,x1)×[y0,y1) (điểm ảnh) của một trang dev_w×dev_h."""
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(dev_w, x1), min(dev_h, y1)
    if x1 <= x0 or y1 <= y0:
        return []
    return [(tx, ty)
            for ty in range(int(y0 // tile), int(math.ceil(y1 / tile)))
            for tx in range(int(x0 // tile), int(math.ceil(x1 / tile)))]


def tile_clip(tx: int, ty: int, scale: float, dev_w: float, dev_h: float,
              tile: int = 1024) -> tuple[float, float, float, float]:
    """Vùng (toạ độ trang, pt) của ô (tx, ty) ở tỉ lệ `scale` điểm ảnh/pt."""
    return (tx * tile / scale, ty * tile / scale,
            min((tx + 1) * tile, dev_w) / scale, min((ty + 1) * tile, dev_h) / scale)


# ------------------------------------------------------------------ chế độ lật trang
def book_spreads(n: int, double: bool, cover_alone: bool = True) -> list[tuple[int | None, int | None]]:
    """Các cặp trang (trái, phải) khi đọc kiểu sách.

    double=False: mỗi lần một trang (trang nằm ở ô 'phải', ô trái None).
    double=True, cover_alone: trang bìa đứng riêng bên phải gáy, sau đó (2,3), (4,5)…
    (đánh số từ 1) – giống quyển sách mở; trang cuối có thể đứng riêng bên trái.
    """
    if n <= 0:
        return []
    if not double:
        return [(None, i) for i in range(n)]
    out: list[tuple[int | None, int | None]] = []
    i = 0
    if cover_alone:
        out.append((None, 0))
        i = 1
    while i < n:
        out.append((i, i + 1 if i + 1 < n else None))
        i += 2
    return out


def spread_index(spreads: list[tuple[int | None, int | None]], page: int) -> int:
    for k, (a, b) in enumerate(spreads):
        if page in (a, b):
            return k
    return 0


def spread_geometry(left: tuple[float, float] | None, right: tuple[float, float] | None,
                    area_w: float, area_h: float, double: bool, margin: float = 24.0
                    ) -> tuple[float, tuple[float, float, float, float] | None,
                               tuple[float, float, float, float] | None, float]:
    """Vị trí hai trang trong khung (đơn vị px). Trả (tỉ lệ pt→px, ô trái, ô phải, x gáy).

    Ô = (x, y, w, h). Chế độ hai trang: gáy sách luôn ở giữa khung, hai trang cùng tỉ lệ.
    Một trang: trang nằm giữa khung (gáy = mép trái trang).
    """
    w_av, h_av = max(area_w - 2 * margin, 10), max(area_h - 2 * margin, 10)
    sizes = [s for s in (left, right) if s]
    if not sizes:
        return 1.0, None, None, area_w / 2
    h_max = max(h for _w, h in sizes)
    if double:
        half = max(left[0] if left else 0, right[0] if right else 0)   # mỗi nửa rộng bằng trang rộng nhất
        s = min(h_av / h_max, w_av / (2 * half))
        spine = area_w / 2
    else:
        w = right[0] if right else left[0]
        s = min(h_av / h_max, w_av / w)
        spine = (area_w - w * s) / 2
    top = (area_h - h_max * s) / 2

    def box(size, at_left: bool):
        if not size:
            return None
        w, h = size[0] * s, size[1] * s
        y = top + (h_max * s - h) / 2
        return (spine - w, y, w, h) if at_left else (spine, y, w, h)
    return s, box(left, True), box(right, False), spine
