"""Chép Tesseract OCR đã cài trên máy vào bản đóng gói PDF Studio.

Dùng trong build_exe.bat:   python tools\\bundle_tesseract.py dist\\PDFStudio\\tesseract
Chỉ lấy những gì OCR cần: tesseract.exe, các DLL đi kèm, gói ngôn ngữ (mặc định vie, eng, osd),
cấu hình tạo PDF (tessdata\\configs, pdf.ttf) và giấy phép. Tesseract dùng giấy phép Apache-2.0,
được phép phân phối lại kèm phần mềm.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR",
    r"C:\Program Files (x86)\Tesseract-OCR",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR"),
]
EXE = "tesseract.exe" if sys.platform.startswith("win") else "tesseract"


def find_source(explicit: str | None = None) -> Path | None:
    cands = [explicit] if explicit else []
    env = os.environ.get("TESSERACT_CMD")
    if env:
        cands.append(str(Path(env).parent))
    which = shutil.which("tesseract")
    if which:
        cands.append(str(Path(which).parent))
    cands += CANDIDATES
    for c in cands:
        if c and (Path(c) / EXE).is_file():
            return Path(c)
    return None


def bundle(src: Path, dest: Path, langs: list[str]) -> int:
    tess = src / "tessdata"
    missing = [lg for lg in langs if not (tess / f"{lg}.traineddata").is_file()]
    required = [lg for lg in missing if lg != "osd"]
    if required:
        raise SystemExit(f"Tesseract ở {src} thiếu gói ngôn ngữ: {', '.join(required)}. "
                         "Cài lại Tesseract và chọn thêm Vietnamese.")
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "tessdata").mkdir(parents=True)
    shutil.copy2(src / EXE, dest / EXE)
    for f in src.iterdir():                            # DLL đi kèm (libtesseract, leptonica…)
        if f.is_file() and f.suffix.lower() == ".dll":
            shutil.copy2(f, dest / f.name)
    for lg in langs:
        f = tess / f"{lg}.traineddata"
        if f.is_file():
            shutil.copy2(f, dest / "tessdata" / f.name)
    if (tess / "configs").is_dir():                    # cần cho đầu ra PDF
        shutil.copytree(tess / "configs", dest / "tessdata" / "configs")
    if (tess / "pdf.ttf").is_file():
        shutil.copy2(tess / "pdf.ttf", dest / "tessdata" / "pdf.ttf")
    for name in ("LICENSE", "LICENSE.txt", "COPYING", "AUTHORS"):
        if (src / name).is_file():
            shutil.copy2(src / name, dest / name)
    if (src / "doc").is_dir():
        shutil.copytree(src / "doc", dest / "doc")
    (dest / "README_PDFStudio.txt").write_text(
        "Tesseract OCR (https://github.com/tesseract-ocr/tesseract), giấy phép Apache-2.0.\n"
        f"Chép từ: {src}\nGói ngôn ngữ: {', '.join(lg for lg in langs if lg not in missing)}\n",
        encoding="utf-8")
    return sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dest", help="thư mục đích, vd dist\\PDFStudio\\tesseract")
    ap.add_argument("--src", help="thư mục Tesseract đã cài (mặc định tự tìm)")
    ap.add_argument("--langs", default="vie,eng,osd", help="gói ngôn ngữ, cách nhau bởi dấu phẩy")
    a = ap.parse_args(argv)
    src = find_source(a.src)
    if src is None:
        print("CANH BAO: khong tim thay Tesseract tren may dong goi -> ban cai se KHONG kem OCR.")
        return 2
    size = bundle(src, Path(a.dest), [x.strip() for x in a.langs.split(",") if x.strip()])
    print(f"Da chep Tesseract ({size / 1048576:.0f} MB) tu {src} vao {a.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
