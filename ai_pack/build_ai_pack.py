"""Đóng gói "Gói OCR-AI" cho PDF Studio (chạy trên Windows 64-bit, cần Internet).

    python build_ai_pack.py cpu        → dist_ai\\PDFStudio_AI_Pack_cpu_<phiên bản>.zip
    python build_ai_pack.py gpu        → dist_ai\\PDFStudio_AI_Pack_gpu_<phiên bản>.zip(.001, .002…)

Gói gồm một Python nhúng (python.org "embeddable") riêng, thư viện AI (PaddleOCR, PyTorch,
VietOCR), mã pdfstudio_ai và mô hình đã tải sẵn – PDF Studio chỉ việc giải nén và chạy,
không cần Internet lúc dùng. Tệp lớn hơn 1,9 GB được chia phần (GitHub giới hạn 2 GB/tệp).
Đăng các tệp trong dist_ai lên một GitHub Release riêng, ĐÁNH DẤU Pre-release (để không lẫn với
bản cập nhật ứng dụng), tag dạng ai-v<phiên bản>.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pdfstudio_ai import PROTOCOL, VERSION  # noqa: E402
from pdfstudio_ai.engine import DET_MODEL, LAYOUT_MODEL, VIETOCR_MODEL  # noqa: E402

PY_VERSION = "3.11.9"
PART_SIZE = 1_900_000_000


def log(msg: str) -> None:
    print(f"[gói AI] {msg}", flush=True)


def download(url: str, dst: Path) -> Path:
    if dst.exists() and dst.stat().st_size > 0:
        return dst
    log(f"tải {url}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as r, open(tmp, "wb") as f:  # noqa: S310
        shutil.copyfileobj(r, f, 1 << 20)
    tmp.replace(dst)
    return dst


def run(cmd: list[str], **kw) -> None:
    log(" ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def setup_python(root: Path, cache: Path) -> Path:
    """Python nhúng + pip; đường dẫn ..\\app (mã pdfstudio_ai) được thêm vào sys.path."""
    pydir = root / "python"
    tag = "".join(PY_VERSION.split(".")[:2])                       # 311
    z = download(f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip",
                 cache / f"python-{PY_VERSION}-embed-amd64.zip")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(pydir)
    pth = pydir / f"python{tag}._pth"
    pth.write_text(f"python{tag}.zip\n.\nLib\\site-packages\n..\\app\nimport site\n", encoding="ascii")
    gp = download("https://bootstrap.pypa.io/get-pip.py", cache / "get-pip.py")
    py = pydir / "python.exe"
    run([str(py), str(gp), "--no-warn-script-location"])
    return py


# Kho PyTorch bản CUDA, thử lần lượt: CUDA cũ hơn chạy được với nhiều driver NVIDIA hơn
# (cu126 cần driver ≥ 560, cu128 ≥ 570, cu130 ≥ 580).
CUDA_INDEXES = ["cu126", "cu128", "cu129", "cu130"]


def install_torch_cuda(py: Path) -> str:
    for tag in CUDA_INDEXES:
        idx = f"https://download.pytorch.org/whl/{tag}"
        log(f"thử PyTorch bản CUDA từ {idx}")
        r = subprocess.run([str(py), "-m", "pip", "install", "--no-warn-script-location",
                            "torch", "torchvision", "numpy<2.1", "--index-url", idx])
        if r.returncode != 0:
            continue
        ver = subprocess.run([str(py), "-c", "import torch;print(torch.__version__, torch.version.cuda)"],
                             capture_output=True, text=True).stdout.strip()
        log(f"PyTorch: {ver}")
        if "+cu" in ver:
            return ver
    raise SystemExit("Không cài được PyTorch bản CUDA từ download.pytorch.org.")


def install_libs(py: Path, flavor: str) -> None:
    req = HERE / f"requirements-{flavor}.txt"
    if flavor == "gpu":          # trước tiên: để các thư viện sau không kéo bản CPU từ PyPI về
        install_torch_cuda(py)
    run([str(py), "-m", "pip", "install", "--no-warn-script-location", "-r", str(req)])
    if flavor == "gpu":
        ver = subprocess.run([str(py), "-c", "import torch;print(torch.__version__)"],
                             capture_output=True, text=True).stdout.strip()
        if "+cu" not in ver:
            raise SystemExit(f"PyTorch bị thay bằng bản không có CUDA ({ver}).")
    # VietOCR: chỉ phần nhận dạng; bỏ phụ thuộc huấn luyện (imgaug, albumentations…) ghim phiên
    # bản cũ, dễ xung đột
    run([str(py), "-m", "pip", "install", "--no-warn-script-location", "--no-deps", "vietocr==0.3.13"])


def fetch_models(py: Path, root: Path, cache: Path) -> None:
    models = root / "models"
    pdx = cache / "paddlex"
    env = dict(os.environ, PADDLE_PDX_CACHE_HOME=str(pdx), PYTHONIOENCODING="utf-8")
    # 1. Lần chạy đầu: PaddleOCR/VietOCR tự tải mô hình về thư mục đệm
    run([str(py), "-m", "pdfstudio_ai.server", "--models", str(models), "--device", "cpu",
         "--warmup"], cwd=str(root), env=env)
    for name in (DET_MODEL, LAYOUT_MODEL):
        cands = [pdx / "official_models" / name, Path.home() / ".paddlex" / "official_models" / name]
        src = next((c for c in cands if c.is_dir()), None)
        if src is None:
            raise SystemExit(f"Không tìm thấy mô hình {name} sau khi tải (đã tìm {cands}).")
        shutil.copytree(src, models / "paddle" / name, dirs_exist_ok=True)
    url = subprocess.run(
        [str(py), "-c", "from vietocr.tool.config import Cfg;"
         f"print(Cfg.load_config_from_name('{VIETOCR_MODEL}')['weights'])"],
        check=True, capture_output=True, text=True, cwd=str(root)).stdout.strip().splitlines()[-1]
    download(url, models / "vietocr" / f"{VIETOCR_MODEL}.pth")
    # 2. Chạy lại chỉ với mô hình trong gói (kiểm tra gói tự chạy được, không cần Internet)
    run([str(py), "-m", "pdfstudio_ai.server", "--models", str(models), "--device", "cpu",
         "--warmup"], cwd=str(root), env=dict(os.environ, PYTHONIOENCODING="utf-8"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def zip_and_split(root: Path, out: Path, flavor: str) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    name = f"PDFStudio_AI_Pack_{flavor}_{VERSION}.zip"
    z = out / name
    log(f"nén {z}")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zf:
        for p in sorted(root.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                zf.write(p, p.relative_to(root.parent))
    files = [z]
    if z.stat().st_size > PART_SIZE:
        files = split(z, PART_SIZE)
        z.unlink()
    (out / f"{name}.sha256.txt").write_text(
        "\n".join(f"{sha256(f)}  {f.name}" for f in files) + "\n", encoding="utf-8")
    return files


def split(path: Path, size: int) -> list[Path]:
    parts = []
    with open(path, "rb") as f:
        i = 1
        while True:
            chunk = f.read(size)
            if not chunk:
                break
            p = path.with_name(f"{path.name}.{i:03d}")
            p.write_bytes(chunk)
            parts.append(p)
            i += 1
    return parts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("flavor", choices=["cpu", "gpu"])
    ap.add_argument("--work", default=str(HERE / "build_ai"))
    ap.add_argument("--out", default=str(HERE / "dist_ai"))
    a = ap.parse_args(argv)
    if not sys.platform.startswith("win"):
        log("Lưu ý: gói AI dành cho Windows; đang chạy trên hệ khác chỉ để thử.")
    work = Path(a.work) / a.flavor
    root = work / "PDFStudioAI"
    if root.exists():
        shutil.rmtree(root)
    cache = Path(a.work) / "_cache"
    py = setup_python(root, cache)
    install_libs(py, a.flavor)
    shutil.copytree(HERE / "pdfstudio_ai", root / "app" / "pdfstudio_ai",
                    ignore=shutil.ignore_patterns("__pycache__"))
    fetch_models(py, root, cache)
    if a.flavor == "gpu":        # thông tin: máy đóng gói có card NVIDIA thì chạy thử trên GPU
        r = subprocess.run([str(py), "-c", "import torch;print(torch.__version__, torch.version.cuda,"
                            " torch.cuda.is_available() and torch.cuda.get_device_name(0))"],
                           capture_output=True, text=True, cwd=str(root))
        log(f"PyTorch / CUDA / GPU: {r.stdout.strip() or r.stderr.strip()[-300:]}")
    manifest = {
        "name": "PDF Studio OCR-AI", "version": VERSION, "protocol": PROTOCOL, "flavor": a.flavor,
        "engine": f"PaddleOCR ({DET_MODEL}, {LAYOUT_MODEL}) + VietOCR ({VIETOCR_MODEL})",
        "python": "python/python.exe",
        "args": ["-m", "pdfstudio_ai.server", "--models", "models"],
    }
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    files = zip_and_split(root, Path(a.out), a.flavor)
    log("xong:")
    for f in files:
        log(f"  {f}  ({f.stat().st_size / 1048576:.0f} MB)")
    log("Đăng các tệp trên lên GitHub Release tag ai-v" + VERSION + " (đánh dấu Pre-release).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
