"""Danh mục font cài trên máy, dùng khi chèn / sửa chữ và xuất kết quả OCR.

PyMuPDF cần ĐƯỜNG DẪN tệp font (.ttf/.otf/.ttc) để nhúng; Qt chỉ biết tên họ font. Mô-đun này
quét thư mục font của hệ điều hành một lần (đọc bảng 'name', 'OS/2', 'cmap' bằng fontTools,
không nạp cả font), ghi đệm ra JSON, rồi cho phép:
  • families()                 – các họ font có đủ chữ tiếng Việt
  • resolve(họ, đậm, nghiêng)  – tệp font gần đúng nhất (thiếu kiểu nghiêng/đậm → kiểu thường)
  • match_pdf_font(tên)        – đoán họ font cài trên máy từ tên font trong PDF
                                 ("ABCDEF+TimesNewRomanPS-BoldMT" → "Times New Roman")
  • default_family() / set_default_family() – font mặc định của ứng dụng
Không phụ thuộc Qt.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

# Một vài ký tự tiếng Việt đặc trưng: font thiếu chúng sẽ hiện ô vuông
VIET_PROBE = "ạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹđĐơƠưƯ"
PREFERRED = ["Times New Roman", "Arial", "Tahoma", "Segoe UI", "Calibri", "Cambria",
             "Liberation Serif", "Liberation Sans", "DejaVu Sans", "Noto Sans"]
CACHE_VERSION = 3

_faces: list[Face] | None = None
_default: str | None = None


@dataclass
class Face:
    family: str
    style: str
    path: str
    index: int
    bold: bool
    italic: bool
    vietnamese: bool


def font_dirs() -> list[Path]:
    if sys.platform.startswith("win"):
        win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"
        return [win, local]
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".fonts",
            Path.home() / ".local/share/fonts"]


def _cache_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "PDFStudio" / "fonts.json"


def _read_face(path: Path, index: int = 0) -> Face | None:
    from fontTools.ttLib import TTFont
    try:
        f = TTFont(str(path), lazy=True, fontNumber=index)
        name = f["name"]
        fam = (name.getDebugName(16) or name.getDebugName(1) or "").strip()
        sub = (name.getDebugName(17) or name.getDebugName(2) or "Regular").strip()
        if not fam:
            return None
        sel = f["OS/2"].fsSelection if "OS/2" in f else 0
        low = sub.lower()
        bold = bool(sel & 0x20) or "bold" in low
        italic = bool(sel & 0x01) or "italic" in low or "oblique" in low
        cmap = f.getBestCmap() or {}
        viet = all(ord(ch) in cmap for ch in VIET_PROBE)
        f.close()
        return Face(fam, sub, str(path), index, bold, italic, viet)
    except Exception:  # noqa: BLE001 – font hỏng / không đọc được thì bỏ qua
        return None


def scan(dirs: list[Path] | None = None) -> list[Face]:
    """Quét font (có đệm theo thời điểm sửa tệp). Vài trăm font: vài giây ở lần đầu."""
    dirs = dirs if dirs is not None else font_dirs()
    cache_file = _cache_path()
    cache: dict = {}
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        if data.get("version") == CACHE_VERSION:
            cache = data.get("files", {})
    except (OSError, ValueError):
        pass
    files: dict = {}
    out: list[Face] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            try:
                key = f"{p}|{int(p.stat().st_mtime)}"
            except OSError:
                continue
            if key in cache:
                faces = [Face(**x) for x in cache[key]]
            else:
                # .ttc: PyMuPDF chỉ nhúng được font ĐẦU TIÊN của bộ sưu tập (vd Cambria trong
                # cambria.ttc) nên chỉ đọc font số 0
                fc = _read_face(p, 0)
                faces = [fc] if fc else []
            files[key] = [asdict(f) for f in faces]
            out.extend(faces)
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"version": CACHE_VERSION, "files": files},
                                         ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return out


def faces(refresh: bool = False) -> list[Face]:
    global _faces
    if _faces is None or refresh:
        _faces = scan()
    return _faces


def set_faces(items: list[Face]) -> None:
    """Đặt danh mục sẵn (dùng trong kiểm thử)."""
    global _faces
    _faces = list(items)


def families(vietnamese_only: bool = True) -> list[str]:
    fams = {f.family for f in faces() if f.vietnamese or not vietnamese_only}
    return sorted(fams, key=str.lower)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def find_family(name: str) -> str | None:
    """Tên họ font đúng như đã cài (không phân biệt hoa/thường, dấu cách)."""
    n = _norm(name)
    for fam in {f.family for f in faces()}:
        if _norm(fam) == n:
            return fam
    return None


def resolve(family: str | None, bold: bool = False, italic: bool = False
            ) -> tuple[str, int] | None:
    """(đường dẫn, chỉ số trong .ttc) của kiểu font gần nhất; None nếu không có họ này."""
    fam = find_family(family) if family else None
    if fam is None:
        return None
    cands = [f for f in faces() if f.family == fam]
    if not cands:
        return None

    def score(f: Face) -> tuple:
        plain = f.style.lower() in ("regular", "normal", "roman", "book", "bold", "italic",
                                    "bold italic", "oblique", "bold oblique")
        return (f.bold == bold) + (f.italic == italic) * 2, plain, f.vietnamese
    best = max(cands, key=score)
    return best.path, best.index


def has_style(family: str, bold: bool, italic: bool) -> bool:
    fam = find_family(family)
    return any(f.family == fam and f.bold == bold and f.italic == italic for f in faces())


# Tên font trong PDF: "ABCDEF+Arial-BoldItalicMT", "TimesNewRomanPSMT", "Calibri,Bold"…
_STYLE_TAIL = re.compile(
    r"([-,_ ]?(bold|italic|oblique|regular|semibold|light|medium|black|condensed|narrow|"
    r"boldmt|italicmt|bolditalic|bolditalicmt|mt|ps|psmt|ps-boldmt))+$", re.I)


def match_pdf_font(pdf_name: str) -> str | None:
    """Đoán họ font đã cài từ tên font ghi trong PDF; None nếu máy không có."""
    if not pdf_name:
        return None
    name = pdf_name.split("+", 1)[-1]
    base = re.split(r"[-,]", name, maxsplit=1)[0]
    for cand in (name, base, _STYLE_TAIL.sub("", base), _STYLE_TAIL.sub("", name)):
        if not cand:
            continue
        fam = find_family(cand)
        if fam:
            return fam
        # "TimesNewRoman" ↔ "Times New Roman": so sánh không dấu cách
        n = _norm(cand)
        for f in {x.family for x in faces()}:
            if _norm(f) == n or _norm(f).replace("ps", "") == n.replace("ps", ""):
                return f
    return None


def default_family() -> str:
    """Font mặc định khi chèn chữ: do người dùng chọn, nếu không thì font tiếng Việt phổ biến."""
    if _default and find_family(_default):
        return find_family(_default)
    fams = set(families())
    for p in PREFERRED:
        if p in fams:
            return p
    return next(iter(sorted(fams)), "")


def set_default_family(name: str | None) -> None:
    """Đặt font mặc định của ứng dụng. Mọi chỗ chèn chữ (config.vietnamese_font) dùng theo."""
    global _default
    _default = name or None
    for bold, env in ((False, "PDFSTUDIO_FONT"), (True, "PDFSTUDIO_FONT_BOLD")):
        r = resolve(name, bold=bold) if name else None
        if r and r[1] == 0:
            os.environ[env] = r[0]
        else:
            os.environ.pop(env, None)
