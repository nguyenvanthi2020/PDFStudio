"""Bộ icon SVG (nét mảnh 24×24) tự vẽ cho PDF Studio – không phụ thuộc thư viện ngoài.

Mỗi icon là phần thân SVG; `svg(name)` ghép thành tài liệu SVG hoàn chỉnh.
Màu `{c}` là màu nét chính (thay theo giao diện sáng/tối), các màu nhấn cố định.
"""

from __future__ import annotations

INK = "#334155"       # màu nét mặc định
BLUE = "#2563eb"
GREEN = "#16a34a"
RED = "#dc2626"
AMBER = "#f59e0b"
YELLOW = "#facc15"
PURPLE = "#7c3aed"

_PAGE = "M6 3h9l4 4v14H6z M15 3v4h4"

ICONS: dict[str, str] = {
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
            f'<path d="M3 10h18" stroke="{AMBER}"/>',
    "save": '<path d="M5 4h11l4 4v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z"/>'
            '<path d="M8 4v5h7V4"/><rect x="7" y="13" width="10" height="7" rx="1"/>',
    "save_as": '<path d="M5 4h11l4 4v4 M12 20H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1"/>'
               '<path d="M8 4v5h7V4"/>'
               f'<path d="M14 21v-2.5l5-5 2.5 2.5-5 5z" stroke="{BLUE}"/>',
    "save_dirty": f'<g stroke="{BLUE}"><path d="M5 4h11l4 4v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z" '
                  f'fill="{BLUE}" fill-opacity=".14"/>'
                  '<path d="M8 4v5h7V4"/><rect x="7" y="13" width="10" height="7" rx="1"/></g>'
                  f'<circle cx="19.5" cy="4.5" r="3" fill="{AMBER}" stroke="none"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/>',
    "zoom_in": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21 M8 10.5h5 M10.5 8v5"/>',
    "zoom_out": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21 M8 10.5h5"/>',
    "fit_width": '<rect x="3" y="5" width="18" height="14" rx="2"/>'
                 '<path d="M7 12h10 M9 10l-2 2 2 2 M15 10l2 2-2 2"/>',
    "fit_page": '<rect x="5" y="3" width="14" height="18" rx="2"/>'
                '<path d="M12 7v10 M10 9l2-2 2 2 M10 15l2 2 2-2"/>',
    "select_page": f'<path d="M5 3l12 6.5-5.2 1.3L9.6 16z" fill="{BLUE}" fill-opacity=".15"/>'
                   f'<rect x="12.5" y="13.5" width="7" height="8" rx="1" stroke="{BLUE}"/>',
    "hand": '<path d="M12 3v18 M3 12h18 M9 6l3-3 3 3 M9 18l3 3 3-3 M6 9l-3 3 3 3 M18 9l3 3-3 3"/>',
    "highlight": f'<path d="M3 19.5h18" stroke="{YELLOW}" stroke-width="3"/>'
                 '<path d="M14 4l5 5-7.5 7.5H7v-4.5z M12.5 5.5l5 5"/>',
    "underline": '<path d="M7 4v6a5 5 0 0 0 10 0V4"/>'
                 f'<path d="M5 20.5h14" stroke="{RED}"/>',
    "strike": '<path d="M16.5 7.5C16 5.5 14.3 4.5 12 4.5c-2.7 0-4.5 1.3-4.5 3.3 0 1.4.9 2.4 2.5 3.2'
              'M14 13c1.6.8 2.5 1.8 2.5 3.2 0 2-1.8 3.3-4.5 3.3-2.3 0-4-1-4.5-3"/>'
              f'<path d="M4 12h16" stroke="{RED}"/>',
    "note": '<path d="M4 5h16v11H10l-6 4z" fill="#fef3c7"/><path d="M8 9h8 M8 12h5"/>',
    "text": '<path d="M5 7V4h14v3 M12 4v16 M9 20h6"/>',
    "rect": f'<rect x="4" y="6" width="16" height="12" rx="1" stroke="{RED}"/>',
    "ink": f'<path d="M3 17c3-7 5-7 6-2.5s3 4.5 5-.5 4-6 7-3" stroke="{BLUE}"/>',
    "edit_text": '<path d="M4 20h16"/>'
                 f'<path d="M6 16.5V13l9-9 3.5 3.5-9 9z M13 6l3.5 3.5" stroke="{BLUE}"/>',
    "erase": '<path d="M4 15l9-9 7 7-6 6H8z M9.5 9.5l7 7"/><path d="M14 19h7"/>',
    "align_left": '<path d="M4 6h16M4 10h10M4 14h16M4 18h10"/>',
    "align_center": '<path d="M4 6h16M7 10h10M4 14h16M7 18h10"/>',
    "align_right": '<path d="M4 6h16M10 10h10M4 14h16M10 18h10"/>',
    "align_justify": '<path d="M4 6h16M4 10h16M4 14h16M4 18h16"/>',
    "line_spacing": '<path d="M11 6h10M11 10h10M11 14h10M11 18h10"/>'
                    f'<path d="M5 4v16M3 6.5L5 4l2 2.5M3 17.5L5 20l2-2.5" stroke="{BLUE}"/>',
    "select_text": '<path d="M9 4h2.5M12.5 4H15M12 4v16M9 20h2.5M12.5 20H15"/>'
                   f'<rect x="3" y="9" width="18" height="6" rx="1" fill="{BLUE}" fill-opacity=".25" stroke="{BLUE}"/>',
    "deskew": '<path d="M7 4.5l11 2-2.5 14-11-2z" stroke-dasharray="2 1.6"/>'
              f'<rect x="5" y="4" width="13" height="16" rx="1" stroke="{BLUE}"/>'
              f'<path d="M20 10a8 8 0 0 0-2-4.5 M20 10l-2.3-.6 M20 10l.7-2.2" stroke="{GREEN}"/>',
    "crop": '<path d="M6 2v16h16 M2 6h16v16"/>'
            f'<rect x="9" y="9" width="6" height="6" stroke="{BLUE}"/>',
    "auto_crop": '<path d="M6 2v16h16 M2 6h16v16"/>'
                 f'<path d="M10 13l2-4 2 4 M10.7 11.8h2.6" stroke="{BLUE}"/>',
    "paper_size": f'<path d="{_PAGE}"/>'
                  f'<path d="M9 13h7 M9 13l2-2 M9 13l2 2 M16 13l-2-2 M16 13l-2 2" stroke="{BLUE}"/>',
    "font": '<path d="M4 20l6-16h1l6 16 M6.5 14h8"/>'
            f'<path d="M17 20h4 M19 9v11 M17 9h4" stroke="{BLUE}"/>',
    "rotate_left": '<path d="M4 4v5h5"/><path d="M4.6 9a8 8 0 1 1 1.6 8"/>',
    "rotate_right": '<path d="M20 4v5h-5"/><path d="M19.4 9a8 8 0 1 0-1.6 8"/>',
    "delete": f'<g stroke="{RED}"><path d="M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 11v6 M14 11v6"/></g>',
    "page_add": f'<path d="{_PAGE}"/><path d="M12.5 11v6 M9.5 14h6" stroke="{GREEN}"/>',
    "duplicate": '<rect x="8" y="8" width="12" height="13" rx="1.5"/>'
                 '<path d="M16 8V4.5A1.5 1.5 0 0 0 14.5 3h-9A1.5 1.5 0 0 0 4 4.5v11A1.5 1.5 0 0 0 5.5 17H8"/>',
    "extract": f'<path d="M14 21H6V3h9l4 4v5 M15 3v4h4"/><path d="M15 17h6 M18 14l3 3-3 3" stroke="{BLUE}"/>',
    "insert_pdf": f'<path d="M10 21H6V3h9l4 4v6 M15 3v4h4"/><path d="M21 17h-7 M17 14l-3 3 3 3" stroke="{GREEN}"/>',
    "merge": '<path d="M6 3v5a6 6 0 0 0 6 6 6 6 0 0 0 6-6V3 M12 14v7 M9 18l3 3 3-3"/>',
    "split": '<path d="M12 3v6 M12 9a6 6 0 0 0-6 6v6 M12 9a6 6 0 0 1 6 6v6 M3 18l3 3 3-3 M15 18l3 3 3-3"/>',
    "word": f'<g stroke="{BLUE}"><path d="{_PAGE}"/><path d="M8.5 11l1.5 6 2-4.5 2 4.5 1.5-6"/></g>',
    "excel": f'<g stroke="{GREEN}"><path d="{_PAGE}"/><path d="M9.5 11l6 6 M15.5 11l-6 6"/></g>',
    "powerpoint": f'<g stroke="#c2410c"><path d="{_PAGE}"/>'
                  '<path d="M10 18v-7h3a2 2 0 0 1 0 4h-3"/></g>',
    "update": f'<path d="M20 11a8 8 0 0 0-14.6-4.5 M4 5v4h4"/>'
              f'<path d="M4 13a8 8 0 0 0 14.6 4.5 M20 19v-4h-4"/>'
              f'<path d="M12 8v5 M10 11l2 2 2-2" stroke="{GREEN}"/>',
    "outline": '<path d="M4 5h2 M9 5h11 M6 10h2 M11 10h9 M6 15h2 M11 15h9 M4 20h2 M9 20h11"/>',
    "flip": '<path d="M12 6c-2-1.5-5-2-8-1.5V19c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V4.5c-3-.5-6 0-8 1.5z"/>'
            f'<path d="M12 6v14.5"/><path d="M15 9.5c1.2-.4 2.4-.5 3.5-.4" stroke="{BLUE}"/>',
    "printer_pdf": '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/>'
                   f'<path d="M7 14h10v7H7z" stroke="{RED}"/><path d="M9.5 17.5h5" stroke="{RED}"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/>'
             f'<circle cx="8.5" cy="9.5" r="1.8" stroke="{AMBER}"/>'
             '<path d="M21 16l-5-5-9 9"/>',
    "text_file": f'<path d="{_PAGE}"/><path d="M9 11h7 M9 14h7 M9 17h4"/>',
    "ocr": f'<path d="M4 8V5a1 1 0 0 1 1-1h3 M16 4h3a1 1 0 0 1 1 1v3 M20 16v3a1 1 0 0 1-1 1h-3 '
           f'M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M8 9h8 M8 12h8 M8 15h5" stroke="{PURPLE}"/>',
    "compare": '<rect x="3" y="4" width="8" height="16" rx="1"/><rect x="13" y="4" width="8" height="16" rx="1"/>'
               f'<path d="M5 9h4" stroke="{RED}"/><path d="M15 9h4" stroke="{GREEN}"/>'
               '<path d="M5 13h4 M15 13h4"/>',
    "signature": f'<path d="M3 16c2-3 3.5-8 5.5-8s-.5 8 1.5 8 3-5 5-5 .5 4 2.5 4c1 0 2-1 3.5-1" stroke="{BLUE}"/>'
                 '<path d="M3 20.5h18"/>',
    "signature_add": f'<path d="M3 15c2-3 3-7 4.5-7s-.5 7 1 7 2.5-4 4-4" stroke="{BLUE}"/>'
                     '<path d="M3 20.5h11"/>'
                     f'<path d="M18 12v8 M14 16h8" stroke="{GREEN}"/>',
    "signature_delete": f'<path d="M3 15c2-3 3-7 4.5-7s-.5 7 1 7 2.5-4 4-4" stroke="{BLUE}"/>'
                        '<path d="M3 20.5h11"/>'
                        f'<path d="M15 13l6 6 M21 13l-6 6" stroke="{RED}"/>',
    "signature_manage": f'<path d="M3 13c2-3 3-6 4.5-6s-.5 6 1 6 2.5-3 4-3" stroke="{BLUE}"/>'
                        '<path d="M3 18h9"/><circle cx="17.5" cy="16.5" r="2.5"/>'
                        '<path d="M17.5 12v1.5 M17.5 19.5V21 M13 16.5h1.5 M20.5 16.5H22"/>',
    "digital_sign": '<path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6z"/>'
                    f'<path d="M8.5 14c1.2-1.6 2-4 3-4s-.3 4 .8 4 1.6-2.2 3.2-2.2" stroke="{BLUE}"/>',
    "verify": '<path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6z"/>'
              f'<path d="M8.5 12l2.5 2.5 4.5-5" stroke="{GREEN}"/>',
    "certificate": '<rect x="3" y="4" width="18" height="13" rx="1.5"/><path d="M7 8h10 M7 11h6"/>'
                   f'<circle cx="16" cy="15" r="2.5" stroke="{AMBER}"/>'
                   f'<path d="M14.8 17.3L14 21l2-1 2 1-.8-3.7" stroke="{AMBER}"/>',
    "token": '<rect x="6" y="9" width="12" height="12" rx="2"/><path d="M9 9V4h6v5 M10.5 6h.5 M13 6h.5"/>'
             f'<circle cx="12" cy="15" r="1.8" stroke="{GREEN}"/>',
    "print": '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/>'
             '<rect x="7" y="14" width="10" height="7" rx="1"/>'
             f'<path d="M17.5 12h.5" stroke="{GREEN}"/>',
    "print_preview": '<path d="M7 9V3h10v6 M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v1"/>'
                     f'<circle cx="15" cy="17" r="3" stroke="{BLUE}"/><path d="M17.2 19.2L20 22" stroke="{BLUE}"/>',
    "watermark": f'<path d="{_PAGE}"/>'
                 f'<path d="M8.5 17.5l8-8" stroke="{BLUE}" stroke-opacity="0.55" stroke-width="2.4"/>',
    "help": '<path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5z M20 5.5A1.5 1.5 0 0 0 18.5 4H13v16h5.5a1.5 1.5 0 0 0 1.5-1.5z"/>'
            f'<path d="M6.5 8h2.5 M6.5 11h2.5 M15.5 8h2 M15.5 11h2" stroke="{BLUE}"/>',
    "settings_app": f'<path d="{_PAGE}"/>'
                    f'<path d="M9 14.5l2.2 2.2 4.3-4.7" stroke="{GREEN}"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>'
            f'<path d="M12 14.5v2.5" stroke="{AMBER}"/>',
    "unlock": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 7.5-2"/>'
              f'<path d="M12 14.5v2.5" stroke="{GREEN}"/>',
    "redact": f'<path d="{_PAGE}"/><rect x="8.5" y="10.5" width="8" height="3" fill="{INK}"/>'
              '<path d="M8.5 17h5"/>',
    "redact_find": f'<path d="M14 21H6V3h9l4 4v3 M15 3v4h4"/><rect x="8.5" y="10.5" width="6" height="2.6" fill="{INK}"/>'
                   f'<circle cx="17" cy="16.5" r="2.8" stroke="{BLUE}"/><path d="M19 18.5l2.5 2.5" stroke="{BLUE}"/>',
    "redact_clear": f'<path d="{_PAGE}"/><rect x="8.5" y="10.5" width="8" height="3" fill="{INK}" fill-opacity=".35"/>'
                    f'<path d="M15.5 15.5l5 5M20.5 15.5l-5 5" stroke="{RED}"/>',
    "redact_apply": f'<path d="{_PAGE}"/><rect x="8.5" y="10.5" width="8" height="3" fill="{INK}"/>'
                    f'<path d="M9 17l2 2 4-4" stroke="{GREEN}"/>',
    "scrub": '<path d="M14.5 3.5l6 6 M17.5 6.5L11 13"/>'
             f'<path d="M11 13l-6.5 2.5L3 21l5.5-1.5L11 13z" stroke="{AMBER}"/>'
             '<path d="M6 17.5l2.5-2.5"/>',
    "shield_info": '<path d="M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6z"/>'
                   f'<path d="M12 11v5 M12 8v.5" stroke="{BLUE}"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
    "close": '<path d="M6 6l12 12 M18 6L6 18"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6 M12 7.5v.5"/>',
    "draw": f'<path d="M4 20l1-4L16 5l3 3L8 19z" stroke="{BLUE}"/><path d="M14 7l3 3"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="2"/>'
                '<path d="M6 10h.5 M9.5 10h.5 M13 10h.5 M16.5 10h1 M6 14h.5 M8.5 14h7 M17.5 14h.5"/>',
    "layers": f'<path d="M12 4 3 8.5l9 4.5 9-4.5z" stroke="{BLUE}"/>'
              '<path d="m3 12.5 9 4.5 9-4.5"/><path d="m3 16.5 9 4.5 9-4.5"/>',
    "recent": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>'
              f'<path d="M3 5v4h4" stroke="{BLUE}"/>',
    "to_pdf": f'<path d="{_PAGE}"/>'
              f'<path d="M2 12h7 M6.5 9.5 9 12l-2.5 2.5" stroke="{BLUE}"/>'
              f'<path d="M11 17h6" stroke="{RED}"/>',
    "reopen": f'<path d="{_PAGE}"/><path d="M9 15a3.5 3.5 0 1 0 1-3" stroke="{BLUE}"/>'
              f'<path d="M9 10.5V12.5h2" stroke="{BLUE}"/>',
    "rename": '<path d="M4 7h10 M4 12h7 M4 17h5"/>'
              f'<path d="M13 20v-3l6-6 3 3-6 6z" stroke="{BLUE}"/>',
}

# ---------------------------------------------------------------- biểu tượng ứng dụng
# Thiết kế: nền vuông bo góc xanh chuyển sắc (kiểu Windows 11), trang giấy trắng có góc gấp,
# dải ruy-băng đỏ "PDF" vắt ngang. Chữ PDF vẽ bằng nét hình học (không phụ thuộc phông).
# Hai bản: chi tiết (≥ 48 px) và giản lược (≤ 32 px) để luôn sắc nét ở mọi cỡ.
_BRAND_DEFS = (
    '<defs>'
    '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#3b82f6"/><stop offset="0.55" stop-color="#1d4ed8"/>'
    '<stop offset="1" stop-color="#1e3a8a"/></linearGradient>'
    '<linearGradient id="hl" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#ffffff" stop-opacity="0.22"/>'
    '<stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient>'
    '<linearGradient id="rb" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#ef4444"/><stop offset="1" stop-color="#b91c1c"/></linearGradient>'
    '<linearGradient id="pg" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#eef2f7"/></linearGradient>'
    '</defs>'
)
# Chữ P, D, F nét tròn – toạ độ cho dải đỏ cao 50 đặt ở (x, y)
def _pdf_letters(x: float, y: float, w: float = 9) -> str:
    t, b, m = y + 11, y + 39, y + 25
    return (f'<path d="M{x} {b}V{t}h11a8 8 0 0 1 0 16h-11 '
            f'M{x + 32} {b}V{t}h7a14 14 0 0 1 0 28z '
            f'M{x + 67} {b}V{t}h19 M{x + 67} {m - 1}h15" fill="none" stroke="#ffffff" '
            f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/>')


# Chữ "XMG" (Xuân Mai Green) nét tròn xanh lá tối, cao h, góc trên trái (x, y)
XMG_GREEN = "#166534"


def _xmg_letters(x: float, y: float, h: float = 20, w: float = 6) -> str:
    k = h / 20
    b = y + h
    cx, cy, r = x + 60 * k, y + 10 * k, 10 * k     # G cách M đúng bằng khoảng X–M (9)
    return (f'<path d="M{x} {y}L{x + 14 * k} {b}M{x + 14 * k} {y}L{x} {b} '
            f'M{x + 23 * k} {b}V{y}L{x + 32 * k} {y + 12 * k}L{x + 41 * k} {y}V{b} '
            f'M{cx + r * 0.707:.2f} {cy - r * 0.707:.2f}'
            f'A{r} {r} 0 1 0 {cx + r * 0.985:.2f} {cy + r * 0.17:.2f}H{cx + 1 * k:.2f}" '
            f'fill="none" stroke="{XMG_GREEN}" stroke-width="{w}" stroke-linecap="round" '
            f'stroke-linejoin="round"/>')


APP_ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">' + _BRAND_DEFS +
    '<rect x="8" y="8" width="240" height="240" rx="54" fill="url(#bg)"/>'
    '<path d="M8 128V62a54 54 0 0 1 54-54h132a54 54 0 0 1 54 54v66z" fill="url(#hl)"/>'
    # bóng trang giấy
    '<path d="M76 50h88l40 40v124a12 12 0 0 1-12 12H76a12 12 0 0 1-12-12V62a12 12 0 0 1 12-12z" '
    'fill="#0b1b4d" opacity="0.28"/>'
    # trang giấy + góc gấp
    '<path d="M70 40h90l40 40v128a12 12 0 0 1-12 12H70a12 12 0 0 1-12-12V52a12 12 0 0 1 12-12z" '
    'fill="url(#pg)"/>'
    '<path d="M160 40v28a12 12 0 0 0 12 12h28z" fill="#bfdbfe"/>'
    # dòng chữ
    '<rect x="80" y="92" width="84" height="9" rx="4.5" fill="#cbd5e1"/>'
    '<rect x="80" y="108" width="100" height="9" rx="4.5" fill="#cbd5e1"/>' +
    _xmg_letters(83, 127) +
    # ruy-băng PDF (vắt ra ngoài mép trái trang)
    '<path d="M58 206v14l-18-14z" fill="#7f1d1d"/>'
    '<rect x="40" y="156" width="134" height="50" rx="10" fill="url(#rb)"/>' +
    _pdf_letters(58, 156) +
    '</svg>'
)

APP_ICON_SMALL = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
    '<stop offset="0" stop-color="#3b82f6"/><stop offset="1" stop-color="#1e40af"/></linearGradient></defs>'
    '<rect x="1" y="1" width="30" height="30" rx="7" fill="url(#bg)"/>'
    '<path d="M8.5 4.5h10l5 5v16a1.5 1.5 0 0 1-1.5 1.5h-13.5a1.5 1.5 0 0 1-1.5-1.5v-19.5a1.5 1.5 0 0 1 1.5-1.5z" fill="#ffffff"/>'
    '<path d="M18.5 4.5v5h5z" fill="#bfdbfe"/>'
    '<rect x="10" y="11" width="8" height="1.8" rx="0.9" fill="#94a3b8"/>'
    '<rect x="10" y="14.5" width="7" height="1.8" rx="0.9" fill="#166534"/>'
    '<rect x="4.5" y="18.5" width="17" height="6.5" rx="1.5" fill="#dc2626"/>'
    '<path d="M7.5 23V20.5h1.6a1 1 0 0 1 0 2H7.5 M11.5 23v-2.5h0.9a1.25 1.25 0 0 1 0 2.5z '
    'M15.8 23v-2.5h2.4 M15.8 21.8h1.8" fill="none" stroke="#ffffff" stroke-width="1.1" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '</svg>'
)

# Biểu tượng cho tệp .pdf khi PDF Studio là ứng dụng mặc định: trang giấy + huy hiệu ứng dụng
DOC_ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">' + _BRAND_DEFS +
    '<path d="M52 10h110l58 58v166a14 14 0 0 1-14 14H52a14 14 0 0 1-14-14V24a14 14 0 0 1 14-14z" '
    'fill="#ffffff" stroke="#94a3b8" stroke-width="5"/>'
    '<path d="M162 10v44a14 14 0 0 0 14 14h44" fill="#e2e8f0" stroke="#94a3b8" stroke-width="5" '
    'stroke-linejoin="round"/>'
    '<rect x="64" y="66" width="80" height="10" rx="5" fill="#cbd5e1"/>'
    '<rect x="64" y="86" width="120" height="10" rx="5" fill="#cbd5e1"/>' +
    _xmg_letters(67, 108, 22, 6.5) +
    '<rect x="20" y="140" width="134" height="50" rx="10" fill="url(#rb)"/>' +
    _pdf_letters(38, 140) +
    # huy hiệu ứng dụng góc dưới phải
    '<rect x="166" y="166" width="82" height="82" rx="20" fill="url(#bg)" stroke="#ffffff" stroke-width="6"/>'
    '<path d="M190 184h24l10 10v34a4 4 0 0 1-4 4h-30a4 4 0 0 1-4-4v-40a4 4 0 0 1 4-4z" fill="#ffffff"/>'
    '<rect x="182" y="212" width="34" height="11" rx="3" fill="#dc2626"/>'
    '</svg>'
)

DOC_ICON_SMALL = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<path d="M6.5 1.5h13l7 7v20.5a1.5 1.5 0 0 1-1.5 1.5h-18.5a1.5 1.5 0 0 1-1.5-1.5v-26a1.5 1.5 0 0 1 1.5-1.5z" '
    'fill="#ffffff" stroke="#64748b" stroke-width="1"/>'
    '<path d="M19.5 1.5v7h7" fill="#e2e8f0" stroke="#64748b" stroke-width="1" stroke-linejoin="round"/>'
    '<rect x="8" y="10" width="9" height="1.8" rx="0.9" fill="#94a3b8"/>'
    '<rect x="2" y="15" width="19" height="7" rx="1.5" fill="#dc2626"/>'
    '<path d="M5 20.5V17h1.8a1.15 1.15 0 0 1 0 2.3H5 M9.6 20.5V17h1a1.75 1.75 0 0 1 0 3.5z '
    'M14.6 20.5V17h2.8 M14.6 18.7h2.2" fill="none" stroke="#ffffff" stroke-width="1.2" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
    '<rect x="19" y="21" width="11" height="10" rx="2.5" fill="#1d4ed8" stroke="#ffffff" stroke-width="1"/>'
    '<path d="M22 23.2h3.2l1.6 1.6v4h-4.8z" fill="#ffffff"/>'
    '</svg>'
)


def svg(name: str, color: str = INK) -> str:
    body = ICONS[name]
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round">{body}</svg>')
