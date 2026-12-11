"""Chuyển đổi PDF → Word (.docx), Excel (.xlsx), ảnh (PNG/JPG), văn bản (.txt)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pymupdf as fitz  # PyMuPDF

from ..utils import safe_sheet_title, smart_number

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]


def scanned_ratio(path: str, sample: int = 10) -> float:
    """Tỉ lệ trang không có lớp chữ (≈ trang scan) trong `sample` trang đầu."""
    with fitz.open(path) as doc:
        n = min(sample, doc.page_count)
        if n == 0:
            return 0.0
        empty = sum(1 for i in range(n) if len(doc[i].get_text().strip()) < 20)
        return empty / n


# =========================================================================== Word
def to_word(src: str, dst: str, pages: list[int] | None = None,
            progress: Progress | None = None,
            cancelled: Cancelled | None = None) -> str:
    """PDF → DOCX bằng pdf2docx (giữ bố cục, bảng, ảnh, font, đoạn văn).

    PDF scan cần OCR trước, nếu không file Word chỉ chứa ảnh.
    """
    from pdf2docx import Converter

    if progress:
        progress(0, 1, "Đang phân tích bố cục…")
    cv = Converter(src)
    try:
        kwargs = {"multi_processing": False}
        if pages is not None:
            cv.convert(dst, pages=pages, **kwargs)
        else:
            cv.convert(dst, **kwargs)
    finally:
        cv.close()
    if progress:
        progress(1, 1, "Xong")
    return dst


# ========================================================================== Excel
def _style_sheet(ws, header_row: bool) -> None:
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    widths: dict[int, int] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is None:
                continue
            c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="top")
            longest = max((len(x) for x in str(c.value).splitlines()), default=0)
            widths[c.column] = max(widths.get(c.column, 0), longest)
    if header_row and ws.max_row >= 1:
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="DDEBF7")
        ws.freeze_panes = "A2"
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = min(max(8, w + 2), 60)


def _clean_cell(v, numbers: bool):
    if v is None:
        return None
    s = str(v).replace("\r", "").replace("\u00a0", " ").strip()
    if not s:
        return None
    return smart_number(s) if numbers else s


def _text_rows(page: fitz.Page, gap_factor: float = 1.8) -> list[list[str]]:
    """Khi trang không có bảng kẻ ô: mỗi dòng chữ → một hàng, tách cột theo khoảng trống lớn."""
    rows: list[list[str]] = []
    data = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT, sort=True)
    for block in data["blocks"]:
        for line in block.get("lines", []):
            cells: list[str] = []
            last_x1 = None
            for s in line["spans"]:
                txt = s["text"].replace("\u00a0", " ")
                if not txt.strip():
                    continue
                x0, x1 = s["bbox"][0], s["bbox"][2]
                avg = (x1 - x0) / max(len(txt), 1)
                if last_x1 is not None and x0 - last_x1 <= gap_factor * avg and cells:
                    cells[-1] += txt
                else:
                    cells.append(txt)
                last_x1 = x1
            if cells:
                rows.append([c.strip() for c in cells])
    return rows


def to_excel(src: str, dst: str, pages: list[int] | None = None,
             mode: str = "auto", one_sheet: bool = False,
             convert_numbers: bool = True,
             progress: Progress | None = None,
             cancelled: Cancelled | None = None) -> dict:
    """PDF → XLSX.

    mode:
      - "tables": chỉ lấy bảng (PyMuPDF find_tables, nhận bảng có đường kẻ
        và bảng căn cột bằng chữ).
      - "text":   mỗi dòng chữ thành một hàng.
      - "auto":   trang có bảng lấy bảng, trang không có bảng lấy chữ.
    one_sheet: gộp mọi bảng vào một sheet (cách nhau một hàng trống).
    """
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    names: set[str] = set()
    stats = {"tables": 0, "text_pages": 0}
    combined = wb.create_sheet(safe_sheet_title("Tong_hop", names)) if one_sheet else None

    with fitz.open(src) as doc:
        idx = pages if pages is not None else list(range(doc.page_count))
        for n, pno in enumerate(idx):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(n, len(idx), f"Trang {pno + 1}")
            page = doc[pno]
            tables = []
            if mode in ("tables", "auto"):
                try:
                    tables = page.find_tables().tables
                except Exception:
                    tables = []
            blocks: list[tuple[str, list[list], bool]] = []
            for t_i, tab in enumerate(tables, 1):
                rows = [[_clean_cell(c, convert_numbers) for c in r] for r in tab.extract()]
                rows = [r for r in rows if any(v is not None for v in r)]
                if rows:
                    blocks.append((f"Trang{pno + 1}_Bang{t_i}", rows, True))
                    stats["tables"] += 1
            if not blocks and mode in ("text", "auto"):
                rows = [[_clean_cell(c, convert_numbers) for c in r] for r in _text_rows(page)]
                if rows:
                    blocks.append((f"Trang{pno + 1}", rows, False))
                    stats["text_pages"] += 1

            for title, rows, is_table in blocks:
                if combined is not None:
                    ws = combined
                    if ws.max_row > 1 or ws.cell(1, 1).value is not None:
                        ws.append([])
                    ws.append([f"— {title} —"])
                    for r in rows:
                        ws.append(r)
                else:
                    ws = wb.create_sheet(safe_sheet_title(title, names))
                    for r in rows:
                        ws.append(r)
                    _style_sheet(ws, header_row=is_table)

    if combined is not None:
        _style_sheet(combined, header_row=False)
    if not wb.sheetnames:
        wb.create_sheet("Trong").append(["Không tìm thấy bảng hoặc chữ. PDF scan cần OCR trước."])
    if progress:
        progress(1, 1, "Đang lưu…")
    wb.save(dst)
    return stats


# ===================================================================== Ảnh / Text
def to_images(src: str, out_dir: str, dpi: int = 150, fmt: str = "png",
              pages: list[int] | None = None,
              progress: Progress | None = None,
              cancelled: Cancelled | None = None) -> list[str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = []
    stem = Path(src).stem
    with fitz.open(src) as doc:
        idx = pages if pages is not None else list(range(doc.page_count))
        width = len(str(doc.page_count))
        for n, pno in enumerate(idx):
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            if progress:
                progress(n, len(idx), f"Trang {pno + 1}")
            pix = doc[pno].get_pixmap(dpi=dpi, alpha=False)
            f = out / f"{stem}_trang{str(pno + 1).zfill(width)}.{fmt}"
            if fmt.lower() in ("jpg", "jpeg"):
                pix.save(str(f), jpg_quality=90)
            else:
                pix.save(str(f))
            files.append(str(f))
    return files


def to_text(src: str, dst: str, pages: list[int] | None = None,
            progress: Progress | None = None,
            cancelled: Cancelled | None = None) -> str:
    with fitz.open(src) as doc, open(dst, "w", encoding="utf-8") as f:
        idx = pages if pages is not None else list(range(doc.page_count))
        for n, pno in enumerate(idx):
            if progress:
                progress(n, len(idx), f"Trang {pno + 1}")
            f.write(f"===== Trang {pno + 1} =====\n")
            f.write(doc[pno].get_text("text", sort=True).replace("\u00a0", " "))
            f.write("\n")
    return dst
