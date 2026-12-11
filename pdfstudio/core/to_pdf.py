"""Tạo PDF từ tệp khác: Word, Excel, PowerPoint, ảnh, văn bản (.txt).

Cách chuyển (bộ chuyển – "engine"):
  • msoffice    – Microsoft Office cài trên máy (Word/Excel/PowerPoint, qua COM): giống hệt bản in.
  • libreoffice – LibreOffice (miễn phí) chạy ẩn: bố cục rất sát bản gốc.
  • basic       – Có sẵn trong PDF Studio, không cần cài gì: chỉ lấy chữ và bảng của
                  .docx/.xlsx/.csv (mất định dạng, hình ảnh). Dùng khi máy không có hai cách trên.
  • auto        – Lần lượt thử msoffice → libreoffice → basic.
Ảnh và .txt luôn do PDF Studio tự chuyển, không cần phần mềm ngoài.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Callable, Iterable

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".bmp", ".gif", ".tif", ".tiff",
             ".webp", ".jp2", ".j2k", ".jpx", ".ppm", ".pgm", ".pbm", ".pnm", ".ico"}
WORD_EXT = {".doc", ".docx", ".docm", ".dot", ".dotx", ".dotm", ".rtf", ".odt"}
EXCEL_EXT = {".xls", ".xlsx", ".xlsm", ".xlsb", ".ods", ".csv"}
POWERPOINT_EXT = {".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".odp"}
TEXT_EXT = {".txt", ".log", ".md"}
PDF_EXT = {".pdf"}
SUPPORTED_EXT = IMAGE_EXT | WORD_EXT | EXCEL_EXT | POWERPOINT_EXT | TEXT_EXT | PDF_EXT

BASIC_EXT = {".docx", ".docm", ".xlsx", ".xlsm", ".csv"}   # engine "basic" đọc được

KIND_LABEL = {"image": "Ảnh", "word": "Word", "excel": "Excel",
              "powerpoint": "PowerPoint", "text": "Văn bản", "pdf": "PDF"}

ENGINE_LABEL = {"auto": "Tự động (tốt nhất hiện có)", "msoffice": "Microsoft Office",
                "libreoffice": "LibreOffice", "basic": "Đơn giản (có sẵn, chỉ chữ và bảng)"}

PAGE_SIZES = {"A4": (595.28, 841.89), "A3": (841.89, 1190.55), "A5": (419.53, 595.28),
              "Letter": (612.0, 792.0), "Legal": (612.0, 1008.0)}

MM = 72 / 25.4


class ConvertError(Exception):
    """Lỗi chuyển đổi có thông báo tiếng Việt cho người dùng."""


def file_filter() -> str:
    def pats(exts: Iterable[str]) -> str:
        return " ".join(f"*{e}" for e in sorted(exts))
    return ";;".join([
        f"Tất cả tệp hỗ trợ ({pats(SUPPORTED_EXT)})",
        f"Word ({pats(WORD_EXT)})", f"Excel ({pats(EXCEL_EXT)})",
        f"PowerPoint ({pats(POWERPOINT_EXT)})", f"Ảnh ({pats(IMAGE_EXT)})",
        f"Văn bản ({pats(TEXT_EXT)})", "PDF (*.pdf)", "Mọi tệp (*.*)"])


def classify(path: str | os.PathLike) -> str | None:
    ext = Path(path).suffix.lower()
    for kind, exts in (("image", IMAGE_EXT), ("word", WORD_EXT), ("excel", EXCEL_EXT),
                       ("powerpoint", POWERPOINT_EXT), ("text", TEXT_EXT), ("pdf", PDF_EXT)):
        if ext in exts:
            return kind
    return None


# ================================================================ tuỳ chọn
@dataclass
class ImageOptions:
    page: str = "A4"               # "image" (theo kích thước ảnh) hoặc khoá của PAGE_SIZES
    orientation: str = "auto"      # auto | portrait | landscape
    margin_mm: float = 10.0
    upscale: bool = False          # phóng ảnh nhỏ cho đầy trang
    default_dpi: int = 150         # khi page="image" mà ảnh không ghi DPI hợp lệ


@dataclass
class ConvertOptions:
    engine: str = "auto"
    merge: bool = False                  # True: gộp mọi tệp thành out_path
    out_path: str | None = None          # dùng khi merge
    out_dir: str | None = None           # None: cạnh tệp gốc
    excel_scope: str = "workbook"        # workbook | sheet (trang tính đang chọn)
    image: ImageOptions = field(default_factory=ImageOptions)
    bookmarks: bool = True               # gộp: tạo dấu trang cho từng tệp


@dataclass
class ConvertResult:
    outputs: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)   # (tệp, lỗi)
    engines_used: dict[str, str] = field(default_factory=dict)    # tệp → engine


# ================================================================ tiện ích thuần
def unique_path(path: str | os.PathLike, taken: set[str] | None = None) -> str:
    """'a.pdf' đã có → 'a (1).pdf', 'a (2).pdf'…"""
    p = Path(path)
    taken = taken if taken is not None else set()
    cand, n = p, 1
    while cand.exists() or os.path.normcase(str(cand)) in taken:
        cand = p.with_name(f"{p.stem} ({n}){p.suffix}")
        n += 1
    taken.add(os.path.normcase(str(cand)))
    return str(cand)


def page_size_for(img_w: float, img_h: float, opts: ImageOptions,
                  dpi: tuple[float, float] | None = None) -> tuple[float, float]:
    """Kích thước trang (pt) cho một ảnh img_w×img_h pixel."""
    if opts.page == "image":
        dx, dy = dpi or (0, 0)
        dx = dx if 100 <= (dx or 0) <= 2400 else opts.default_dpi   # 72/96 = không ghi DPI thật
        dy = dy if 100 <= (dy or 0) <= 2400 else dx
        w, h = img_w * 72 / dx + 2 * opts.margin_mm * MM, img_h * 72 / dy + 2 * opts.margin_mm * MM
        return w, h
    w, h = PAGE_SIZES.get(opts.page, PAGE_SIZES["A4"])
    landscape = (opts.orientation == "landscape"
                 or (opts.orientation == "auto" and img_w > img_h * 1.05))
    return (max(w, h), min(w, h)) if landscape else (min(w, h), max(w, h))


def image_box(page_w: float, page_h: float, img_w: float, img_h: float,
              opts: ImageOptions, dpi: tuple[float, float] | None = None
              ) -> tuple[float, float, float, float]:
    """Khung (x0, y0, x1, y1) đặt ảnh trên trang: giữ tỉ lệ, căn giữa trong lề.

    Không phóng to (upscale=False): ảnh nhỏ giữ kích thước in theo DPI của ảnh (mặc định 96).
    """
    m = opts.margin_mm * MM
    bw, bh = max(1.0, page_w - 2 * m), max(1.0, page_h - 2 * m)
    k = min(bw / img_w, bh / img_h)
    if not opts.upscale and opts.page != "image":
        d = dpi[0] if dpi and 100 <= (dpi[0] or 0) <= 2400 else 96
        k = min(k, 72 / d)
    w, h = img_w * k, img_h * k
    x0, y0 = m + (bw - w) / 2, m + (bh - h) / 2
    return x0, y0, x0 + w, y0 + h


def wrap_text(text: str, max_width: float, measure: Callable[[str], float]) -> list[str]:
    """Ngắt dòng theo độ rộng (đo bằng `measure`). Giữ dòng trống; từ quá dài bị cắt."""
    out: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.expandtabs(4).rstrip()
        if not line:
            out.append("")
            continue
        indent = len(line) - len(line.lstrip(" "))
        words = line.split(" ")
        cur = ""
        for w in words:
            cand = w if not cur else f"{cur} {w}"
            if measure(cand) <= max_width or not cur.strip():
                cur = cand
            else:
                out.append(cur)
                cur = " " * min(indent, 8) + w if indent else w
            while measure(cur) > max_width and len(cur) > 1:      # từ dài hơn cả dòng
                cut = len(cur)
                while cut > 1 and measure(cur[:cut]) > max_width:
                    cut -= 1
                out.append(cur[:cut])
                cur = cur[cut:]
        out.append(cur)
    while out and out[-1] == "":
        out.pop()
    return out


def read_text_file(path: str) -> str:
    raw = Path(path).read_bytes()
    encs = ["utf-16"] if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else []
    for enc in encs + ["utf-8-sig", "cp1258", "cp1252"]:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M") if (v.hour or v.minute) else v.strftime("%d/%m/%Y")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, time):
        return v.strftime("%H:%M")
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e15:
            v = int(v)
        else:
            s = f"{v:,.4f}".rstrip("0").rstrip(".")
            return s.replace(",", "\0").replace(".", ",").replace("\0", ".")
    if isinstance(v, int):
        return f"{v:,}".replace(",", ".")
    return str(v)


# ================================================================ ảnh
@dataclass
class ImageFrame:
    data: bytes
    width: int
    height: int
    dpi: tuple[float, float] | None


def image_frames(path: str) -> list[ImageFrame]:
    """Đọc ảnh (cả TIFF nhiều trang), xoay theo EXIF, trả về dữ liệu nhúng được vào PDF.

    JPEG không cần xoay được giữ nguyên byte gốc (không nén lại, không giảm chất lượng).
    """
    from PIL import Image, ImageOps, ImageSequence

    frames: list[ImageFrame] = []
    try:
        im = Image.open(path)
    except Exception as e:  # noqa: BLE001
        raise ConvertError(f"Không đọc được ảnh: {e}") from e
    with im:
        fmt = (im.format or "").upper()
        dpi = im.info.get("dpi")
        dpi = (float(dpi[0]), float(dpi[1])) if dpi and len(dpi) == 2 else None
        multi = fmt in ("TIFF", "MPO") and getattr(im, "n_frames", 1) > 1
        seq = list(ImageSequence.Iterator(im)) if multi else [im]
        for fr in seq:
            orient = 1
            try:
                orient = int(fr.getexif().get(0x0112, 1))
            except Exception:  # noqa: BLE001
                pass
            if fmt == "JPEG" and not multi and orient in (0, 1) and fr.mode in ("RGB", "L", "CMYK"):
                frames.append(ImageFrame(Path(path).read_bytes(), fr.width, fr.height, dpi))
                continue
            img = ImageOps.exif_transpose(fr.copy()) if orient not in (0, 1) else fr.copy()
            buf = io.BytesIO()
            if fmt == "JPEG" and img.mode in ("RGB", "L"):
                img.save(buf, "JPEG", quality=95, subsampling=0)
            else:
                if img.mode in ("P", "PA"):
                    img = img.convert("RGBA" if "transparency" in img.info or img.mode == "PA"
                                      else "RGB")
                elif img.mode not in ("RGB", "RGBA", "L", "LA", "1"):
                    img = img.convert("RGBA" if "A" in img.mode else "RGB")
                img.save(buf, "PNG")
            frames.append(ImageFrame(buf.getvalue(), img.width, img.height, dpi))
    if not frames:
        raise ConvertError("Ảnh không có khung hình nào.")
    return frames


def add_images(doc, path: str, opts: ImageOptions) -> int:
    """Thêm mỗi khung hình của ảnh thành một trang PDF; trả về số trang thêm."""
    import pymupdf as fitz

    n = 0
    for fr in image_frames(path):
        pw, ph = page_size_for(fr.width, fr.height, opts, fr.dpi)
        page = doc.new_page(width=pw, height=ph)
        page.insert_image(fitz.Rect(*image_box(pw, ph, fr.width, fr.height, opts, fr.dpi)),
                          stream=fr.data, keep_proportion=True)
        n += 1
    return n


# ================================================================ dựng trang chữ/bảng
@dataclass
class TextBlock:
    text: str
    size: float = 10.5
    bold: bool = False
    space_before: float = 0.0


@dataclass
class TableBlock:
    rows: list[list[str]]
    title: str = ""
    header: bool = True


class _Writer:
    """Đặt chữ/bảng lên các trang A4 với font tiếng Việt, tự sang trang."""

    def __init__(self, doc, landscape: bool = False, margin_mm: float = 18) -> None:
        import pymupdf as fitz

        from ..config import vietnamese_font

        self.fitz = fitz
        self.doc = doc
        w, h = PAGE_SIZES["A4"]
        self.pw, self.ph = (h, w) if landscape else (w, h)
        self.m = margin_mm * MM
        ff, ffb = vietnamese_font(), vietnamese_font(bold=True)
        self.fonts = {False: ("vnr", ff, fitz.Font(fontfile=ff) if ff else fitz.Font("helv")),
                      True: ("vnb", ffb, fitz.Font(fontfile=ffb) if ffb else fitz.Font("hebo"))}
        self.page = None
        self.y = 0.0
        self.pages = 0

    @property
    def width(self) -> float:
        return self.pw - 2 * self.m

    def measure(self, s: str, size: float, bold: bool = False) -> float:
        return self.fonts[bold][2].text_length(s, fontsize=size)

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=self.pw, height=self.ph)
        self.y = self.m
        self.pages += 1

    def _room(self, h: float) -> None:
        if self.page is None or self.y + h > self.ph - self.m:
            self.new_page()

    def put(self, x: float, baseline: float, s: str, size: float, bold: bool = False) -> None:
        if not s:
            return
        name, ff, _f = self.fonts[bold]
        kw = {"fontname": name, "fontfile": ff} if ff else {"fontname": "hebo" if bold else "helv"}
        self.page.insert_text((x, baseline), s, fontsize=size, **kw)

    def text(self, b: TextBlock) -> None:
        lead = b.size * 1.35
        lines = wrap_text(b.text, self.width, lambda s: self.measure(s, b.size, b.bold)) or [""]
        if self.page is not None and b.space_before:
            self.y += b.space_before
        for ln in lines:
            self._room(lead)
            self.put(self.m, self.y + b.size, ln, b.size, b.bold)
            self.y += lead

    def table(self, t: TableBlock, size: float = 9.0) -> None:
        rows = [r for r in t.rows if any(c.strip() for c in r)]
        if not rows:
            return
        ncol = max(len(r) for r in rows)
        rows = [r + [""] * (ncol - len(r)) for r in rows]
        pad = 3.0
        natural = [max(min(self.measure(r[c], size), 260) for r in rows) + 2 * pad + 1
                   for c in range(ncol)]
        avail = self.width
        if sum(natural) > avail:                       # co cột theo tỉ lệ nhưng không < 28pt
            k = avail / sum(natural)
            natural = [max(28.0, w * k) for w in natural]
            if sum(natural) > avail:                   # quá nhiều cột: thu nhỏ chữ
                f = avail / sum(natural)
                natural = [w * f for w in natural]
                size = max(5.0, size * f)
        widths = natural
        lead = size * 1.3
        if t.title:
            self.text(TextBlock(t.title, 12, True, space_before=8))
            self.y += 2
        header = rows[0] if t.header else None
        for ri, row in enumerate(rows):
            bold = t.header and ri == 0
            cells = [wrap_text(v, max(4.0, widths[c] - 2 * pad),
                               lambda s, b=bold: self.measure(s, size, b)) or [""]
                     for c, v in enumerate(row)]
            h = max(len(c) for c in cells) * lead + 2 * pad
            if self.page is None or self.y + h > self.ph - self.m:
                self.new_page()
                if header is not None and ri > 0:          # lặp tiêu đề bảng ở trang mới
                    self._row(header, widths, size, lead, pad, True)
            self._row_cells(cells, widths, size, lead, pad, bold, h)

    def _row(self, row, widths, size, lead, pad, bold) -> None:
        cells = [wrap_text(v, max(4.0, widths[c] - 2 * pad),
                           lambda s: self.measure(s, size, bold)) or [""]
                 for c, v in enumerate(row)]
        self._row_cells(cells, widths, size, lead, pad, bold,
                        max(len(c) for c in cells) * lead + 2 * pad)

    def _row_cells(self, cells, widths, size, lead, pad, bold, h) -> None:
        fitz = self.fitz
        x = self.m
        if bold:
            self.page.draw_rect(fitz.Rect(self.m, self.y, self.m + sum(widths), self.y + h),
                                color=None, fill=(0.93, 0.95, 0.98))
        for c, lines in enumerate(cells):
            r = fitz.Rect(x, self.y, x + widths[c], self.y + h)
            self.page.draw_rect(r, color=(0.6, 0.6, 0.6), width=0.4)
            for i, ln in enumerate(lines):
                self.put(x + pad, self.y + pad + size + i * lead, ln, size, bold)
            x += widths[c]
        self.y += h


def render_blocks(doc, blocks: list, landscape: bool = False) -> int:
    w = _Writer(doc, landscape=landscape)
    for b in blocks:
        if isinstance(b, TableBlock):
            w.table(b)
        else:
            w.text(b)
    if w.pages == 0:
        w.new_page()
    return w.pages


# ================================================================ đọc nội dung (engine basic)
def text_blocks(path: str) -> list:
    return [TextBlock(read_text_file(path), 10.5)]


def docx_blocks(path: str) -> list:
    """Đoạn văn và bảng của .docx theo đúng thứ tự (bỏ định dạng, hình ảnh)."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(path)
    blocks: list = []
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, d)
            style = (p.style.name if p.style is not None else "") or ""
            txt = p.text
            if style.lower().startswith(("heading", "title")) or style.startswith("Tiêu đề"):
                lvl = "".join(ch for ch in style if ch.isdigit())
                size = {"1": 16, "2": 14, "3": 12.5}.get(lvl, 18 if "title" in style.lower() else 12)
                blocks.append(TextBlock(txt, size, True, space_before=8))
            else:
                bold = bool(p.runs) and all(r.bold for r in p.runs if r.text.strip())
                blocks.append(TextBlock(txt, 10.5, bold, space_before=3))
        elif tag == "tbl":
            t = Table(el, d)
            rows = []
            for r in t.rows:
                seen, row = set(), []
                for c in r.cells:                # ô gộp lặp lại cùng một đối tượng
                    row.append("" if id(c._tc) in seen else c.text)
                    seen.add(id(c._tc))
                rows.append(row)
            blocks.append(TableBlock(rows))
    return blocks


def xlsx_blocks(path: str, active_only: bool = False) -> list:
    from openpyxl import load_workbook

    wb = load_workbook(path, data_only=True, read_only=True)
    try:
        sheets = [wb.active] if active_only else wb.worksheets
        blocks: list = []
        for ws in sheets:
            if getattr(ws, "sheet_state", "visible") != "visible":
                continue
            rows = [[cell_text(v) for v in r] for r in ws.iter_rows(values_only=True)]
            while rows and not any(c.strip() for c in rows[-1]):
                rows.pop()
            ncol = 0
            for r in rows:
                for i in range(len(r) - 1, -1, -1):
                    if r[i].strip():
                        ncol = max(ncol, i + 1)
                        break
            rows = [r[:ncol] for r in rows]
            if rows:
                blocks.append(TableBlock(rows, title=ws.title if len(sheets) > 1 else ""))
        return blocks
    finally:
        wb.close()


def csv_blocks(path: str) -> list:
    import csv

    text = read_text_file(path)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [list(r) for r in csv.reader(io.StringIO(text), dialect)]
    return [TableBlock(rows)] if rows else []


def basic_blocks(path: str, excel_scope: str = "workbook") -> tuple[list, bool]:
    """(các khối, nên_xoay_ngang) cho engine basic."""
    ext = Path(path).suffix.lower()
    if ext in (".docx", ".docm"):
        return docx_blocks(path), False
    if ext in (".xlsx", ".xlsm"):
        blocks = xlsx_blocks(path, active_only=excel_scope == "sheet")
    elif ext == ".csv":
        blocks = csv_blocks(path)
    elif ext in TEXT_EXT:
        return text_blocks(path), False
    else:
        raise ConvertError(f"Cách chuyển đơn giản không đọc được tệp {ext}. "
                           "Hãy cài Microsoft Office hoặc LibreOffice.")
    wide = any(isinstance(b, TableBlock) and b.rows and max(len(r) for r in b.rows) > 6
               for b in blocks)
    return blocks, wide


# ================================================================ Microsoft Office (COM)
_PROGID = {"word": "Word.Application", "excel": "Excel.Application",
           "powerpoint": "PowerPoint.Application"}


def msoffice_available(kind: str) -> bool:
    if not sys.platform.startswith("win") or kind not in _PROGID:
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, _PROGID[kind] + r"\CLSID"):
            pass
        import win32com.client  # noqa: F401
        return True
    except (OSError, ImportError):
        return False


def _com_error(e: Exception, app: str) -> ConvertError:
    msg = str(e)
    try:
        exc = e.args[2] if len(e.args) > 2 and e.args[2] else None
        if exc and exc[2]:
            msg = str(exc[2])
    except Exception:  # noqa: BLE001
        pass
    return ConvertError(f"{app} báo lỗi: {msg}")


# Mật khẩu giả: tệp không có mật khẩu bỏ qua nó; tệp có mật khẩu báo lỗi ngay
# thay vì chờ mãi ở hộp thoại hỏi mật khẩu (bị ẩn).
_NO_PW = "pdfstudio-no-password"


def msoffice_convert(src: str, dst: str, kind: str, excel_scope: str = "workbook") -> None:
    try:
        _msoffice_convert(src, dst, kind, excel_scope)
    except ConvertError:
        raise
    except Exception as e:  # noqa: BLE001 – lỗi COM khi khởi động Office…
        raise _com_error(e, "Microsoft Office") from e


def _msoffice_convert(src: str, dst: str, kind: str, excel_scope: str) -> None:
    import pythoncom
    import win32com.client as wc

    src = str(Path(src).resolve())
    dst = str(Path(dst).resolve())
    pythoncom.CoInitialize()
    try:
        if kind == "word":
            app = wc.DispatchEx("Word.Application")
            try:
                app.Visible = False
                app.DisplayAlerts = 0
                # Mật khẩu giả: tệp có mật khẩu sẽ báo lỗi thay vì treo ở hộp thoại ẩn
                doc = app.Documents.Open(FileName=src, ConfirmConversions=False, ReadOnly=True,
                                         AddToRecentFiles=False, PasswordDocument=_NO_PW,
                                         Visible=False, NoEncodingDialog=True)
                try:
                    doc.ExportAsFixedFormat(OutputFileName=dst, ExportFormat=17,
                                            OpenAfterExport=False, OptimizeFor=0,
                                            CreateBookmarks=1, DocStructureTags=True)
                finally:
                    doc.Close(0)
            except Exception as e:  # noqa: BLE001
                raise _com_error(e, "Microsoft Word") from e
            finally:
                app.Quit(0)
        elif kind == "excel":
            app = wc.DispatchEx("Excel.Application")
            try:
                app.Visible = False
                app.DisplayAlerts = False
                app.AskToUpdateLinks = False
                if Path(src).suffix.lower() == ".csv":
                    wb = app.Workbooks.Open(Filename=src, UpdateLinks=0, ReadOnly=True, Local=True)
                else:
                    wb = app.Workbooks.Open(Filename=src, UpdateLinks=0, ReadOnly=True,
                                            Password=_NO_PW, IgnoreReadOnlyRecommended=True,
                                            Notify=False, AddToMru=False)
                try:
                    target = wb.ActiveSheet if excel_scope == "sheet" else wb
                    target.ExportAsFixedFormat(Type=0, Filename=dst, Quality=0,
                                               IncludeDocProperties=True, IgnorePrintAreas=False,
                                               OpenAfterPublish=False)
                finally:
                    wb.Close(False)
            except Exception as e:  # noqa: BLE001
                err = _com_error(e, "Microsoft Excel")
                if "nothing to print" in str(err).lower() or "không có gì" in str(err).lower():
                    err = ConvertError("Sổ tính trống, không có gì để in ra PDF.")
                raise err from e
            finally:
                app.Quit()
        elif kind == "powerpoint":
            app = wc.DispatchEx("PowerPoint.Application")
            try:
                pres = app.Presentations.Open(FileName=src, ReadOnly=True, Untitled=False,
                                              WithWindow=False)
                try:
                    pres.SaveAs(dst, 32)
                finally:
                    pres.Close()
            except Exception as e:  # noqa: BLE001
                raise _com_error(e, "Microsoft PowerPoint") from e
            finally:
                # PowerPoint chỉ có một tiến trình: không đóng nếu người dùng đang mở bài khác
                try:
                    if app.Presentations.Count == 0:
                        app.Quit()
                except Exception:  # noqa: BLE001
                    pass
        else:
            raise ConvertError("Microsoft Office không chuyển được loại tệp này.")
    finally:
        pythoncom.CoUninitialize()
    if not Path(dst).is_file():
        raise ConvertError("Microsoft Office không tạo ra tệp PDF.")


# ================================================================ LibreOffice
def find_libreoffice() -> str | None:
    env = os.environ.get("PDFSTUDIO_SOFFICE")
    if env and Path(env).is_file():
        return env
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    cands = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA") and os.path.join(os.environ["LOCALAPPDATA"],
                                                                  "Programs")):
        if base:
            cands.append(Path(base) / "LibreOffice" / "program" / "soffice.exe")
    cands += [Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
              Path("/usr/bin/soffice"), Path("/usr/lib/libreoffice/program/soffice")]
    for c in cands:
        if c.is_file():
            return str(c)
    return None


def libreoffice_command(soffice: str, src: str, outdir: str, profile_dir: str) -> list[str]:
    return [soffice, f"-env:UserInstallation={Path(profile_dir).resolve().as_uri()}",
            "--headless", "--invisible", "--norestore", "--nolockcheck", "--nodefault",
            "--convert-to", "pdf", "--outdir", outdir, src]


def libreoffice_convert(src: str, dst: str, timeout: int = 300) -> None:
    soffice = find_libreoffice()
    if not soffice:
        raise ConvertError("Không tìm thấy LibreOffice.")
    with tempfile.TemporaryDirectory(prefix="pdfstudio_lo_") as tmp:
        outdir, profile = os.path.join(tmp, "out"), os.path.join(tmp, "profile")
        os.makedirs(outdir)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            r = subprocess.run(libreoffice_command(soffice, str(Path(src).resolve()), outdir, profile),
                               capture_output=True, text=True, timeout=timeout,
                               creationflags=flags)
        except subprocess.TimeoutExpired as e:
            raise ConvertError("LibreOffice chạy quá lâu, đã dừng.") from e
        pdfs = list(Path(outdir).glob("*.pdf"))
        if not pdfs:
            detail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
            raise ConvertError("LibreOffice không chuyển được tệp. " + detail[0])
        shutil.move(str(pdfs[0]), dst)


# ================================================================ chọn engine
def engines_status() -> dict[str, bool]:
    return {"word": msoffice_available("word"), "excel": msoffice_available("excel"),
            "powerpoint": msoffice_available("powerpoint"),
            "libreoffice": find_libreoffice() is not None}


def engine_order(kind: str, engine: str, ext: str) -> list[str]:
    """Các engine sẽ thử cho một tệp văn phòng, theo thứ tự."""
    if engine == "auto":
        order = ["msoffice", "libreoffice", "basic"]
    else:
        order = [engine]
    if ext not in BASIC_EXT:
        order = [e for e in order if e != "basic"]
    return order


def office_to_pdf(src: str, dst: str, kind: str, opts: ConvertOptions,
                  status: dict[str, bool] | None = None) -> str:
    """Chuyển tệp Word/Excel/PowerPoint sang dst; trả về tên engine đã dùng."""
    import pymupdf as fitz

    ext = Path(src).suffix.lower()
    status = status if status is not None else engines_status()
    errors: list[str] = []
    for eng in engine_order(kind, opts.engine, ext):
        try:
            if eng == "msoffice":
                if not status.get(kind):
                    errors.append(f"Máy chưa cài Microsoft {KIND_LABEL[kind]}.")
                    continue
                msoffice_convert(src, dst, kind, opts.excel_scope)
            elif eng == "libreoffice":
                if not status.get("libreoffice"):
                    errors.append("Máy chưa cài LibreOffice.")
                    continue
                libreoffice_convert(src, dst)
            else:
                blocks, wide = basic_blocks(src, opts.excel_scope)
                doc = fitz.open()
                try:
                    render_blocks(doc, blocks, landscape=wide)
                    _finish_save(doc, dst)
                finally:
                    doc.close()
            return eng
        except ConvertError as e:
            errors.append(str(e))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{ENGINE_LABEL.get(eng, eng)}: {type(e).__name__}: {e}")
    if not errors:
        errors.append(f"Không có cách nào chuyển được tệp {ext}.")
    if ext not in BASIC_EXT and opts.engine in ("auto", "basic"):
        errors.append(f"Tệp {ext} cần Microsoft Office hoặc LibreOffice (miễn phí, libreoffice.org).")
    raise ConvertError(" ".join(dict.fromkeys(errors)))


def _finish_save(doc, dst: str, subset: bool = True) -> None:
    """Lưu an toàn (tệp tạm → đổi tên). subset: chỉ giữ các ký tự đã dùng của font
    PDF Studio nhúng (Arial…) cho tệp nhỏ gọn; không áp dụng cho PDF có sẵn."""
    if subset:
        try:
            doc.subset_fonts()
        except Exception:  # noqa: BLE001 – bản PyMuPDF cũ thiếu fontTools: giữ font đầy đủ
            pass
    tmp = dst + ".tmp"
    doc.save(tmp, garbage=3, deflate=True)
    os.replace(tmp, dst)


# ================================================================ chuyển một/nhiều tệp
def _one_to_doc(path: str, opts: ConvertOptions, status: dict[str, bool], tmpdir: str):
    """Trả về (fitz.Document, engine) cho một tệp nguồn."""
    import pymupdf as fitz

    kind = classify(path)
    if kind is None:
        raise ConvertError(f"Không hỗ trợ loại tệp {Path(path).suffix or '(không đuôi)'}.")
    if kind == "pdf":
        return fitz.open(path), "pdf"
    if kind == "image":
        doc = fitz.open()
        add_images(doc, path, opts.image)
        return doc, "image"
    if kind == "text":
        doc = fitz.open()
        render_blocks(doc, text_blocks(path))
        return doc, "text"
    out = os.path.join(tmpdir, f"{len(os.listdir(tmpdir))}.pdf")
    eng = office_to_pdf(path, out, kind, opts, status)
    return fitz.open(out), eng


def convert_to_pdf(files: list[str], options: ConvertOptions,
                   progress: Progress | None = None,
                   cancelled: Cancelled | None = None) -> ConvertResult:
    import pymupdf as fitz

    res = ConvertResult()
    n = len(files)
    kinds = {classify(f) for f in files}
    status = (engines_status() if kinds & {"word", "excel", "powerpoint"}
              else {"word": False, "excel": False, "powerpoint": False, "libreoffice": False})
    taken: set[str] = set()
    with tempfile.TemporaryDirectory(prefix="pdfstudio_conv_") as tmpdir:
        merged = fitz.open() if options.merge else None
        toc: list[list] = []
        try:
            for i, f in enumerate(files):
                if cancelled and cancelled():
                    raise InterruptedError
                if progress:
                    progress(i, n, f"Đang chuyển {Path(f).name} ({i + 1}/{n})…")
                try:
                    doc, eng = _one_to_doc(f, options, status, tmpdir)
                except ConvertError as e:
                    res.errors.append((f, str(e)))
                    continue
                except Exception as e:  # noqa: BLE001
                    res.errors.append((f, f"{type(e).__name__}: {e}"))
                    continue
                res.engines_used[f] = eng
                try:
                    if merged is not None:
                        start = merged.page_count
                        merged.insert_pdf(doc)
                        if options.bookmarks:
                            toc.append([1, Path(f).stem, start + 1])
                            if n == 1:     # một tệp: giữ dấu trang gốc (vd tiêu đề Word)
                                toc = [list(t[:3]) for t in (doc.get_toc() or [])] or toc
                    else:
                        base = Path(options.out_dir) if options.out_dir else Path(f).parent
                        dst = unique_path(base / (Path(f).stem + ".pdf"), taken)
                        if classify(f) == "pdf" and os.path.normcase(dst) == os.path.normcase(f):
                            continue
                        _finish_save(doc, dst, subset=eng == "text")
                        res.outputs.append(dst)
                finally:
                    doc.close()
            if merged is not None:
                if merged.page_count == 0:
                    return res
                if progress:
                    progress(n, n, "Đang lưu tệp PDF…")
                if toc:
                    try:
                        merged.set_toc(toc)
                    except Exception:  # noqa: BLE001
                        pass
                dst = options.out_path or str(Path(files[0]).with_suffix(".pdf"))
                _finish_save(merged, dst, subset="text" in res.engines_used.values())
                res.outputs.append(dst)
        finally:
            if merged is not None:
                merged.close()
    if progress:
        progress(n, n, "Xong")
    return res
