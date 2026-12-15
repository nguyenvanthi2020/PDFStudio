"""Dựng tệp Word / Excel / PowerPoint / văn bản từ kết quả phân tích bố cục (ocr_layout).

Word có hai kiểu:
  • "flow"   – Văn bản sửa được: đoạn văn, bảng, hình nối nhau theo thứ tự đọc; mỗi trang scan
               là một phần (section) cùng khổ, cùng hướng giấy; dễ sửa, gõ thêm.
  • "layout" – Giữ bố cục trang: mỗi đoạn, bảng, hình nằm đúng vị trí như bản scan (khung định
               vị tuyệt đối); giống bản gốc nhất nhưng sửa khó hơn.
Không phụ thuộc Qt hay PyMuPDF.
"""

from __future__ import annotations

import io
from typing import Callable

from ..utils import safe_sheet_title, smart_number
from .ocr_layout import Figure, Line, PageLayout, Para, Table, segments

Progress = Callable[[int, int, str], None]
FONT = "Times New Roman"
EMU_PER_INCH = 914400


def _png(img, transparent_white: bool = False) -> io.BytesIO:
    if transparent_white:
        import numpy as np
        from PIL import Image
        a = np.array(img.convert("RGB")).astype(np.int16)
        light = a.min(axis=2)
        chroma = a.max(axis=2) - light
        alpha = np.where((light > 200) & (chroma < 40), 0, 255).astype(np.uint8)
        img = Image.fromarray(np.dstack([a.astype(np.uint8), alpha]), "RGBA")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    return buf


def _snap(size: float, body: float) -> float:
    """Cỡ chữ gần cỡ thân bài → đúng cỡ thân bài (sai số đo ±2 pt), làm tròn 0,5."""
    if abs(size - body) <= max(2.0, body * 0.2):
        size = body
    return max(6.0, min(40.0, round(size * 2) / 2))


def text_em(text: str, bold: bool = False) -> float:
    """Độ rộng ước lượng của chuỗi theo em (phông Times New Roman)."""
    w = 0.0
    for ch in text:
        if ch.isdigit():
            w += 0.5
        elif ch in ".,:;' ":
            w += 0.25
        elif ch.isupper():
            w += 0.7
        elif ch.isalpha():
            w += 0.47
        else:
            w += 0.4
    return w * (1.04 if bold else 1.0)


def fit_size(text: str, width_pt: float, bold: bool = False) -> float:
    em = text_em(text, bold)
    return width_pt / em if em > 0 else 99.0


def _seg_lines(line) -> list:
    return [Line(seg) for seg in segments(line)]


def para_size(p: Para, lay: PageLayout, body: float) -> float:
    est = measured_size([seg_line for ln in p.lines for seg_line in _seg_lines(ln)], lay, 6)
    size = p.size_pt
    if est:          # bề rộng chỉ được giảm cỡ chữ tối đa 15 % (dòng căn đều, OCR thừa ký tự…)
        size = min(size, max(est * 1.03, size * 0.85))
    return _snap(size, body)


def table_body(t: Table, lay: PageLayout, body: float, scale: float = 1.0) -> float:
    est = measured_size([ln for c in t.cells for ln in c.lines], lay)
    return max(7.0, min(body + 1, round(est * scale * 2) / 2)) if est else body


def measured_size(lines, lay: PageLayout, min_chars: int = 8) -> float | None:
    """Cỡ chữ suy từ độ RỘNG các dòng chữ trên bản scan (chính xác hơn suy từ chiều cao)."""
    est = [fit_size(ln.text, (ln.box[2] - ln.box[0]) * 72.0 / lay.dpi)
           for ln in lines if len(ln.text) >= min_chars]
    if not est:
        return None
    est.sort()
    return est[len(est) // 2]


def cell_font(c, lay: PageLayout, body: float, scale: float = 1.0, pad_pt: float = 4.0) -> float:
    """Cỡ chữ của một ô: không lớn hơn thân bài và đủ nhỏ để chữ một dòng trong ô scan vẫn nằm
    trên một dòng (tránh số tiền bị bẻ dòng)."""
    if len(c.lines) != 1 or not c.text:
        return body
    digits = sum(ch.isdigit() for ch in c.text)
    if digits < len(c.text.replace(" ", "")) * 0.6:
        return body                       # ô chữ: để Word tự xuống dòng, giữ cỡ chữ chung
    w_pt = (c.box[2] - c.box[0]) * scale * 72.0 / lay.dpi - pad_pt
    size = min(body, fit_size(c.text, w_pt, c.bold) * 0.97)
    return max(7.0, round(size * 2) / 2)


def _body(lay: PageLayout) -> float:
    return max(8.0, min(16.0, round(lay.body_size * 2) / 2))


def _line_text_with_tabs(line, lay: PageLayout, left_px: int) -> tuple[str, list[float]]:
    """Chữ của một dòng, các cụm cách xa nhau nối bằng tab; trả kèm vị trí tab (inch)."""
    segs = segments(line)
    if len(segs) <= 1:
        return line.text, []
    stops = [(seg[0].box[0] - left_px) / lay.dpi for seg in segs[1:]]
    return "\t".join(" ".join(w.text for w in seg) for seg in segs), stops


# ================================================================== Word
def build_docx(layouts: list[PageLayout], dst: str, mode: str = "flow",
               progress: Progress | None = None) -> dict:
    from docx import Document
    from docx.enum.section import WD_ORIENT, WD_SECTION
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt

    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = FONT
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    st.paragraph_format.space_after = Pt(0)
    st.paragraph_format.space_before = Pt(0)
    stats = {"paragraphs": 0, "tables": 0, "figures": 0, "pages": 0}
    first = True
    pages = [lay for lay in layouts if not lay.blank]
    for n, lay in enumerate(pages):
        if progress:
            progress(n, len(pages), f"Ghi Word: trang {n + 1}/{len(pages)}")
        sec = doc.sections[0] if first else doc.add_section(WD_SECTION.NEW_PAGE)
        first = False
        w_in, h_in = lay.width / lay.dpi, lay.height / lay.dpi
        sec.orientation = WD_ORIENT.LANDSCAPE if w_in > h_in else WD_ORIENT.PORTRAIT
        sec.page_width, sec.page_height = Inches(w_in), Inches(h_in)
        ml, mt, mr, mb = (v / lay.dpi for v in lay.margins)
        clamp = (lambda v, lo=0.3, hi=1.6: max(lo, min(hi, v)))
        sec.left_margin, sec.right_margin = Inches(clamp(ml)), Inches(clamp(mr))
        sec.top_margin, sec.bottom_margin = Inches(clamp(mt, 0.25)), Inches(clamp(mb, 0.25))
        stats["pages"] += 1
        if mode == "layout":
            _page_layout(doc, lay, stats)
        else:
            _page_flow(doc, lay, sec, stats)
    if not pages:
        doc.add_paragraph("(Không nhận dạng được nội dung)")
    doc.save(dst)
    return stats


def _style_run(run, size: float, bold: bool) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt
    run.font.size = Pt(size)
    run.font.bold = bold or None
    run.font.name = FONT
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)


_ALIGN = {"left": 0, "center": 1, "right": 2, "justify": 3}


def _write_para(doc_or_cell, p: Para, lay: PageLayout, body: float, left_margin_px: int,
                space_before: float = 0.0):
    from docx.shared import Inches, Pt
    para = doc_or_cell.add_paragraph()
    pf = para.paragraph_format
    pf.alignment = _ALIGN.get(p.align, 0)
    size = para_size(p, lay, body)
    if p.align in ("left", "justify") and p.left_px > lay.dpi * 0.05:
        pf.left_indent = Inches(p.left_px / lay.dpi)
    if p.indent_px:
        pf.first_line_indent = Inches(p.indent_px / lay.dpi)
    if space_before > 0:
        pf.space_before = Pt(min(space_before, 30))
    pf.space_after = Pt(2)
    if len(p.lines) == 1:
        _text, stops = _line_text_with_tabs(p.lines[0], lay, left_margin_px)
        for s in stops:
            if s > 0.2:
                pf.tab_stops.add_tab_stop(Inches(s))
    for text, bold in styled_runs(p):
        _style_run(para.add_run(text), size, bold)
    return para


def styled_runs(p: Para) -> list[tuple[str, bool]]:
    """Các đoạn chữ cùng kiểu (đậm/thường). Đo nét chữ từng từ hay nhiễu, nên quyết định theo
    từng CỤM (các cụm cách xa nhau trên một dòng nối bằng tab, vd 'Kính gửi:' ⇥ 'Sở …'):
    cụm có ≥ 50 % số ký tự được đo là đậm thì cả cụm đậm."""
    def bold_of(ws) -> bool:
        n = sum(len(w.text) for w in ws) or 1
        return sum(len(w.text) for w in ws if w.bold) / n >= 0.5

    if len(p.lines) == 1:
        segs = segments(p.lines[0])
        parts = [(" ".join(w.text for w in seg), bold_of(seg)) for seg in segs]
        runs: list[tuple[str, bool]] = []
        for k, (text, b) in enumerate(parts):
            text = ("\t" if k else "") + text
            if runs and runs[-1][1] == b:
                runs[-1] = (runs[-1][0] + text, b)
            else:
                runs.append((text, b))
        return runs
    return [(p.text, bold_of(p.words))]


def _page_flow(doc, lay: PageLayout, sec, stats: dict) -> None:
    from docx.shared import Inches, Pt
    body = _body(lay)
    left_px = lay.margins[0]
    usable_in = (sec.page_width - sec.left_margin - sec.right_margin) / EMU_PER_INCH
    prev_bottom = None
    lh = lay.dpi * body / 72.0
    # gom các hình nằm ngang hàng (chồng nhau theo chiều dọc) để đặt cạnh nhau
    figs = sorted((f for f in lay.items if isinstance(f, Figure) and f.kind != "stamp"),
                  key=lambda f: (f.box[1], f.box[0]))
    row_of: dict[int, list] = {}
    rows: list[list] = []
    for f in figs:
        for row in rows:
            r0, r1 = min(g.box[1] for g in row), max(g.box[3] for g in row)
            if min(r1, f.box[3]) - max(r0, f.box[1]) > 0.5 * (f.box[3] - f.box[1]):
                row.append(f)
                break
        else:
            rows.append([f])
    for row in rows:
        row.sort(key=lambda f: f.box[0])
        row_of[id(min(row, key=lambda f: lay.items.index(f)))] = row
    for it in lay.items:
        gap_pt = 0.0
        if prev_bottom is not None:
            gap_pt = max(0.0, (it.box[1] - prev_bottom - lh * 0.4) * 72.0 / lay.dpi)
        if isinstance(it, Para):
            _write_para(doc, it, lay, body, left_px, gap_pt * 0.6)
            stats["paragraphs"] += 1
        elif isinstance(it, Table):
            _write_table(doc, it, lay, body, usable_in)
            stats["tables"] += 1
        elif isinstance(it, Figure) and it.kind == "stamp":
            # dấu, chữ ký: nổi đúng vị trí trên trang, không đẩy chữ xuống
            para = doc.add_paragraph()
            para.paragraph_format.line_spacing = Pt(1)
            run = para.add_run()
            run.add_picture(_png(it.image, True),
                            width=Inches((it.box[2] - it.box[0]) / lay.dpi))
            _float_picture(run, int(it.box[0] / lay.dpi * EMU_PER_INCH),
                           int(it.box[1] / lay.dpi * EMU_PER_INCH))
            stats["figures"] += 1
            continue
        elif isinstance(it, Figure):
            row = row_of.get(id(it))
            if row is None:
                continue                                   # đã đặt cùng hàng với hình trước
            para = doc.add_paragraph()
            x0 = min(f.box[0] for f in row)
            x1 = max(f.box[2] for f in row)
            cx = (x0 + x1) / 2 / lay.width
            para.paragraph_format.alignment = 1 if 0.35 < cx < 0.65 else (2 if cx >= 0.65 else 0)
            shrink = min(1.0, usable_in * lay.dpi * 0.96 / max(x1 - x0, 1))
            for k, f in enumerate(row):                   # các hình nằm cạnh nhau: cùng một dòng
                if k:
                    gap = (f.box[0] - row[k - 1].box[2]) / lay.dpi * shrink
                    para.add_run(" " * max(1, int(gap * 12)))
                w_in = (f.box[2] - f.box[0]) / lay.dpi * shrink
                para.add_run().add_picture(_png(f.image), width=Inches(w_in))
                stats["figures"] += 1
            it = row[-1]
        prev_bottom = it.box[3]


def _write_table(doc, t: Table, lay: PageLayout, body: float, usable_in: float,
                 exact_rows: bool = False):
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches
    tbl = doc.add_table(rows=t.n_rows, cols=t.n_cols)
    tbl.style = "Table Grid"
    tbl.autofit = False
    total_px = t.xs[-1] - t.xs[0]
    scale = min(1.0, usable_in * lay.dpi / max(total_px, 1))
    widths = [Inches((t.xs[i + 1] - t.xs[i]) * scale / lay.dpi) for i in range(t.n_cols)]
    for i, col in enumerate(tbl.columns):           # lưới cột (tblGrid) – Word/LibreOffice dùng
        col.width = widths[i]
    for row in tbl.rows:
        for i, cell in enumerate(row.cells):
            cell.width = widths[i]
    lay_el = OxmlElement("w:tblLayout")
    lay_el.set(qn("w:type"), "fixed")
    tbl._tbl.tblPr.append(lay_el)
    if exact_rows:
        for i, row in enumerate(tbl.rows):
            row.height = Inches((t.ys[i + 1] - t.ys[i]) / lay.dpi * 0.98)
            row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    mar = OxmlElement("w:tblCellMar")                # lề trong ô hẹp như bảng scan
    for side, val in (("left", 40), ("right", 40), ("top", 0), ("bottom", 0)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tbl._tbl.tblPr.append(mar)
    tbody = table_body(t, lay, body, scale)
    for c in t.cells:
        size = cell_font(c, lay, tbody, scale)
        cell = tbl.cell(c.row, c.col)
        if c.rowspan > 1 or c.colspan > 1:
            cell = cell.merge(tbl.cell(c.row + c.rowspan - 1, c.col + c.colspan - 1))
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        para = cell.paragraphs[0]
        para.paragraph_format.alignment = _ALIGN.get(c.align, 0)
        _style_run(para.add_run(c.text), size, c.bold)
    return tbl


# ------------------------------------------------------------------ Word giữ bố cục
def _page_layout(doc, lay: PageLayout, stats: dict) -> None:
    """Mỗi phần tử ở đúng toạ độ trên trang: đoạn văn trong khung định vị (framePr, không chiếm
    chỗ trong dòng chảy), bảng nằm trong dòng chảy và được đẩy xuống đúng độ cao bằng đoạn đệm,
    hình neo theo trang (wp:anchor)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt
    body = _body(lay)
    sec = doc.sections[-1]
    top_in = sec.top_margin / EMU_PER_INCH
    left_in = sec.left_margin / EMU_PER_INCH
    right_edge_px = lay.width - sec.right_margin / EMU_PER_INCH * lay.dpi
    twip = lambda px: str(int(round(px / lay.dpi * 1440)))   # noqa: E731
    flow_y_in = top_in                       # đáy phần dòng chảy hiện tại (inch từ mép trên)
    anchor_para = None
    # Khung chữ trước (không chiếm chỗ trong dòng chảy), rồi bảng (dòng chảy), cuối cùng là hình:
    # để bảng cao hơn bản scan một chút cũng không đẩy các đoạn phía dưới sang trang sau.
    ordered = ([i for i in lay.items if isinstance(i, Para)]
               + [i for i in lay.items if isinstance(i, Table)]
               + [i for i in lay.items if isinstance(i, Figure)])
    for it in ordered:
        x0, y0, x1, y1 = it.box
        if isinstance(it, Para) and len(it.lines) == 1 and len(segments(it.lines[0])) > 1:
            # một "dòng" gồm các cụm xa nhau (hai cột, tiêu đề trái–phải) → mỗi cụm một khung
            for seg in segments(it.lines[0]):
                sub = Para([Line(seg)], it.size_pt, it.bold, "left")
                _frame_para(doc, sub, lay, body, right_edge_px, twip)
            stats["paragraphs"] += 1
            continue
        if isinstance(it, Para):
            para = _write_para(doc, it, lay, body, x0)
            para.paragraph_format.left_indent = None
            para.paragraph_format.space_before = None
            pPr = para._p.get_or_add_pPr()
            fr = OxmlElement("w:framePr")
            if len(it.lines) == 1 and it.align in ("left", "justify"):
                width = right_edge_px - x0            # một dòng: rộng tới lề phải, không bị xuống dòng
            elif len(it.lines) == 1:
                width = (x1 - x0) * 1.3
                x0 = x0 - (x1 - x0) * (0.3 if it.align == "right" else 0.15)
            else:
                width = (x1 - x0) * 1.04
            fr.set(qn("w:w"), twip(max(width, lay.dpi * 0.3)))
            fr.set(qn("w:x"), twip(max(0, x0)))
            fr.set(qn("w:y"), twip(y0))
            fr.set(qn("w:hAnchor"), "page")
            fr.set(qn("w:vAnchor"), "page")
            fr.set(qn("w:wrap"), "none")
            pPr.insert(0, fr)
            stats["paragraphs"] += 1
        elif isinstance(it, Table):
            want_in = y0 / lay.dpi
            gap_pt = max(0.0, (want_in - flow_y_in) * 72.0)
            spacer = doc.add_paragraph()
            pf = spacer.paragraph_format
            pf.space_before = Pt(0)
            pf.space_after = Pt(0)
            pf.line_spacing = Pt(max(1.0, gap_pt))
            spacer.add_run(" ").font.size = Pt(1)
            tbl = _write_table(doc, it, lay, body, 1e9, exact_rows=True)
            ind = OxmlElement("w:tblInd")
            ind.set(qn("w:w"), twip(x0 - left_in * lay.dpi))
            ind.set(qn("w:type"), "dxa")
            tbl._tbl.tblPr.append(ind)
            flow_y_in = y1 / lay.dpi
            stats["tables"] += 1
        elif isinstance(it, Figure):
            if anchor_para is None:
                anchor_para = doc.add_paragraph()
                anchor_para.paragraph_format.line_spacing = Pt(1)
            run = anchor_para.add_run()
            run.add_picture(_png(it.image, it.kind == "stamp"), width=Inches((x1 - x0) / lay.dpi))
            _float_picture(run, int(x0 / lay.dpi * EMU_PER_INCH), int(y0 / lay.dpi * EMU_PER_INCH))
            stats["figures"] += 1
    if anchor_para is None:
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = Pt(1)


def _frame_para(doc, p: Para, lay: PageLayout, body: float, right_edge_px: float, twip) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    x0, y0, x1, _y1 = p.box
    para = _write_para(doc, p, lay, body, x0)
    para.paragraph_format.left_indent = None
    pPr = para._p.get_or_add_pPr()
    fr = OxmlElement("w:framePr")
    fr.set(qn("w:w"), twip(max((x1 - x0) * 1.15, lay.dpi * 0.3)))
    fr.set(qn("w:x"), twip(max(0, x0)))
    fr.set(qn("w:y"), twip(y0))
    fr.set(qn("w:hAnchor"), "page")
    fr.set(qn("w:vAnchor"), "page")
    fr.set(qn("w:wrap"), "none")
    pPr.insert(0, fr)


def _float_picture(run, x_emu: int, y_emu: int) -> None:
    """Đổi ảnh nằm trong dòng (inline) thành ảnh neo theo trang ở toạ độ (x, y), nằm trên chữ."""
    from docx.oxml import parse_xml
    inline = run._r.xpath(".//wp:inline")[0]
    extent = inline.xpath("wp:extent")[0]
    graphic = inline.xpath("a:graphic")[0]
    docpr = inline.xpath("wp:docPr")[0]
    cx, cy = extent.get("cx"), extent.get("cy")
    anchor = parse_xml(
        '<wp:anchor xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
        'distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="251659264" '
        'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
        '<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="page"><wp:posOffset>{x_emu}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="page"><wp:posOffset>{y_emu}</wp:posOffset></wp:positionV>'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:wrapNone/></wp:anchor>')
    anchor.append(docpr)
    cnv = inline.xpath("wp:cNvGraphicFramePr")
    if cnv:
        anchor.append(cnv[0])
    anchor.append(graphic)
    inline.getparent().replace(inline, anchor)


# ================================================================== Excel
def build_xlsx(layouts: list[PageLayout], dst: str, progress: Progress | None = None) -> dict:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    wb.remove(wb.active)
    names: set[str] = set()
    thin = Side(style="thin", color="808080")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    halign = {"left": "left", "center": "center", "right": "right"}
    n_tables = 0
    text_rows: list[tuple[int, str, bool]] = []
    for pno, lay in enumerate(layouts):
        if progress:
            progress(pno, len(layouts), f"Ghi Excel: trang {pno + 1}")
        k = 0
        for it in lay.items:
            if isinstance(it, Para):
                text_rows.append((pno + 1, it.text, it.bold))
            elif isinstance(it, Table):
                k += 1
                n_tables += 1
                ws = wb.create_sheet(safe_sheet_title(f"Trang {pno + 1} - Bảng {k}", names))
                for c in it.cells:
                    r, col = c.row + 1, c.col + 1
                    val = smart_number(c.text) if c.text else None
                    cell = ws.cell(row=r, column=col, value=val)
                    cell.font = Font(name=FONT, bold=c.bold)
                    num = isinstance(val, (int, float))
                    cell.alignment = Alignment(
                        horizontal="right" if num else halign.get(c.align, "left"),
                        vertical="center", wrap_text=True)
                    if num:
                        cell.number_format = "#,##0" if float(val).is_integer() else "#,##0.##"
                    if c.rowspan > 1 or c.colspan > 1:
                        ws.merge_cells(start_row=r, start_column=col,
                                       end_row=r + c.rowspan - 1, end_column=col + c.colspan - 1)
                    for rr in range(r, r + c.rowspan):
                        for cc in range(col, col + c.colspan):
                            ws.cell(row=rr, column=cc).border = border
                for i in range(it.n_cols):
                    px = it.xs[i + 1] - it.xs[i]
                    ws.column_dimensions[get_column_letter(i + 1)].width = \
                        max(6, min(80, px / lay.dpi * 72 / 6.0))
    if text_rows:
        ws = wb.create_sheet(safe_sheet_title("Văn bản", names), 0 if not n_tables else None)
        ws.append(["Trang", "Nội dung"])
        for c in ws[1]:
            c.font = Font(bold=True)
        for p, text, bold in text_rows:
            ws.append([p, text])
            ws.cell(row=ws.max_row, column=2).font = Font(name=FONT, bold=bold)
        ws.column_dimensions["A"].width = 7
        ws.column_dimensions["B"].width = 110
    if not wb.worksheets:
        wb.create_sheet("Trống")
    wb.save(dst)
    return {"tables": n_tables, "text_rows": len(text_rows)}


# ================================================================== văn bản
def build_txt(layouts: list[PageLayout], dst: str) -> dict:
    out = []
    for pno, lay in enumerate(layouts):
        out.append(f"===== Trang {pno + 1} =====")
        for it in lay.items:
            if isinstance(it, Para):
                if len(it.lines) == 1:
                    out.append("\t".join(" ".join(w.text for w in s) for s in segments(it.lines[0])))
                else:
                    out.append(it.text)
            elif isinstance(it, Table):
                for row in it.grid():
                    out.append("\t".join(x.replace("\t", " ") for x in row))
                out.append("")
        out.append("")
    with open(dst, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    return {"pages": len(layouts)}


# ================================================================== PowerPoint
def build_pptx(layouts: list[PageLayout], dst: str, progress: Progress | None = None) -> dict:
    """Mỗi trang một trang chiếu: nền là ảnh scan đã phủ trắng vùng chữ và bảng; đoạn văn thành
    hộp chữ, bảng thành bảng PowerPoint (sửa được), hình giữ trong nền."""
    from PIL import ImageDraw
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_AUTO_SIZE
    from pptx.util import Emu, Pt

    prs = Presentation()
    blank = prs.slide_layouts[6]
    pages = [lay for lay in layouts if not lay.blank]
    if pages:
        lay0 = pages[0]
        prs.slide_width = Emu(int(lay0.width / lay0.dpi * EMU_PER_INCH))
        prs.slide_height = Emu(int(lay0.height / lay0.dpi * EMU_PER_INCH))
    boxes = 0
    for n, lay in enumerate(pages):
        if progress:
            progress(n, len(pages), f"Ghi PowerPoint: trang {n + 1}")
        k = min(prs.slide_width / (lay.width / lay.dpi * EMU_PER_INCH),
                prs.slide_height / (lay.height / lay.dpi * EMU_PER_INCH))
        e = lambda px, d=lay.dpi, k=k: Emu(int(px / d * EMU_PER_INCH * k))   # noqa: E731
        slide = prs.slides.add_slide(blank)
        bg = lay.image.copy() if lay.image is not None else None
        if bg is not None:
            d = ImageDraw.Draw(bg)
            f = bg.width / lay.width               # ảnh nền có thể đã thu nhỏ
            for it in lay.items:
                if isinstance(it, Para):
                    for ln in it.lines:
                        x0, y0, x1, y1 = ln.box
                        d.rectangle(((x0 - 3) * f, (y0 - 3) * f, (x1 + 3) * f, (y1 + 3) * f),
                                    fill="white")
                elif isinstance(it, Table):
                    d.rectangle(tuple(v * f for v in it.box), fill="white")
            slide.shapes.add_picture(_png(bg), 0, 0, e(lay.width), e(lay.height))
        body = _body(lay)
        for it in lay.items:
            if isinstance(it, Para):
                parts = ([Para([Line(seg)], it.size_pt, it.bold, "left")
                          for seg in segments(it.lines[0])]
                         if len(it.lines) == 1 and len(segments(it.lines[0])) > 1 else [it])
                for part in parts:
                    x0, y0, x1, y1 = part.box
                    tb = slide.shapes.add_textbox(e(x0), e(y0), e((x1 - x0) * 1.08), e(y1 - y0))
                    tf = tb.text_frame
                    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                    tf.word_wrap = len(part.lines) > 1
                    tf.auto_size = MSO_AUTO_SIZE.NONE
                    p = tf.paragraphs[0]
                    p.alignment = {"center": 2, "right": 3, "justify": 4}.get(part.align, 1)
                    r = p.add_run()
                    r.text = part.text
                    r.font.size = Pt(para_size(part, lay, body) * k)
                    r.font.bold = part.bold
                    r.font.name = FONT
                    boxes += 1
            elif isinstance(it, Table):
                x0, y0, x1, y1 = it.box
                shape = slide.shapes.add_table(it.n_rows, it.n_cols, e(x0), e(y0),
                                               e(x1 - x0), e(y1 - y0))
                tbl = shape.table
                style = tbl._tbl.tblPr.find(
                    "{http://schemas.openxmlformats.org/drawingml/2006/main}tableStyleId")
                if style is not None:                 # kiểu "Table Grid": không tô màu, có kẻ ô
                    style.text = "{5940675A-B579-460E-94D1-54222C63F5DA}"
                tbl.first_row = False
                tbl.horz_banding = False
                for i in range(it.n_cols):
                    tbl.columns[i].width = e(it.xs[i + 1] - it.xs[i])
                for i in range(it.n_rows):
                    tbl.rows[i].height = e(it.ys[i + 1] - it.ys[i])
                tbody = table_body(it, lay, body)
                for c in it.cells:
                    cell = tbl.cell(c.row, c.col)
                    if c.rowspan > 1 or c.colspan > 1:
                        cell.merge(tbl.cell(c.row + c.rowspan - 1, c.col + c.colspan - 1))
                    cell.margin_left = cell.margin_right = Emu(25400)
                    cell.margin_top = cell.margin_bottom = 0
                    cell.vertical_anchor = 3                    # giữa
                    cell.text = c.text
                    size = cell_font(c, lay, tbody)
                    for para in cell.text_frame.paragraphs:
                        para.alignment = {"center": 2, "right": 3}.get(c.align, 1)
                        for r in para.runs:
                            r.font.size = Pt(size * k)
                            r.font.bold = c.bold
                            r.font.name = FONT
                            r.font.color.rgb = RGBColor(0, 0, 0)
                boxes += 1
    if not pages:
        prs.slides.add_slide(blank)
    prs.save(dst)
    return {"slides": max(1, len(pages)), "text_boxes": boxes}

