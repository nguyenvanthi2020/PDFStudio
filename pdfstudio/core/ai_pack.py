"""Gói OCR-AI (PaddleOCR + VietOCR): tìm bản phát hành, tải, cài, gỡ và khởi chạy.

Gói là một thư mục độc lập (Python nhúng + thư viện AI + mô hình) đặt ở
%LOCALAPPDATA%\\PDFStudio\\ai\\PDFStudioAI, có manifest.json mô tả cách chạy. PDF Studio chạy nó
như một tiến trình riêng và trao đổi JSON từng dòng (ai_pack/pdfstudio_ai/server.py) – thư viện AI
không bao giờ được nạp vào tiến trình PDF Studio. Không phụ thuộc Qt.
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import updater

API_RELEASES = f"https://api.github.com/repos/{updater.REPO}/releases?per_page=40"
ASSET_RE = re.compile(r"^PDFStudio_AI_Pack_(cpu|gpu)_(\d+(?:\.\d+)*)\.zip(?:\.(\d{3}))?$", re.I)
PROTOCOL = 1
ROOT_NAME = "PDFStudioAI"
APPROX_MB = {"cpu": 650, "gpu": 3000}         # dung lượng tải về (ước lượng, để báo trước)

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]


class AiPackError(RuntimeError):
    pass


# ------------------------------------------------------------------ vị trí, trạng thái
def base_dir() -> Path:
    env = os.environ.get("PDFSTUDIO_AI_DIR")
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(local) / "PDFStudio" / "ai"


def pack_root() -> Path:
    return base_dir() / ROOT_NAME


def installed() -> dict | None:
    """manifest.json của gói đã cài (kèm 'root'), hoặc None."""
    f = pack_root() / "manifest.json"
    try:
        m = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    m["root"] = str(pack_root())
    return m


def has_nvidia() -> bool:
    """Máy có card NVIDIA (đã cài driver) – gợi ý tải gói GPU."""
    if shutil.which("nvidia-smi"):
        return True
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    return Path(sysroot, "System32", "nvidia-smi.exe").is_file()


def size_on_disk(root: Path | None = None) -> int:
    root = root or pack_root()
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) if root.is_dir() else 0


# ------------------------------------------------------------------ bản phát hành trên GitHub
@dataclass
class AiRelease:
    flavor: str
    version: str
    page_url: str
    parts: list[updater.Release] = field(default_factory=list)

    @property
    def size(self) -> int:
        return sum(p.size for p in self.parts)


def releases_from_json(data: list) -> list[AiRelease]:
    found: dict[tuple[str, str], AiRelease] = {}
    for rel in data if isinstance(data, list) else []:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        for a in rel.get("assets") or []:
            m = ASSET_RE.match(str(a.get("name", "")))
            if not m:
                continue
            flavor, ver = m.group(1).lower(), m.group(2)
            key = (flavor, ver)
            r = found.setdefault(key, AiRelease(flavor, ver, str(rel.get("html_url") or "")))
            part = updater.Release(version=ver, tag=str(rel.get("tag_name") or ""), name=a["name"],
                                   notes="", page_url=r.page_url, asset_name=str(a["name"]),
                                   asset_url=str(a.get("browser_download_url") or ""),
                                   size=int(a.get("size") or 0))
            digest = str(a.get("digest") or "")
            if digest.lower().startswith("sha256:"):
                part.sha256 = digest.split(":", 1)[1].lower()
            r.parts.append(part)
    for r in found.values():
        r.parts.sort(key=lambda p: p.asset_name)
    return sorted(found.values(), key=lambda r: updater.parse_version(r.version), reverse=True)


def latest(flavor: str, url: str = API_RELEASES, timeout: float = 15) -> AiRelease | None:
    try:
        with updater._open(url, timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise AiPackError("Không kết nối được tới GitHub để tìm gói OCR-AI. "
                          "Kiểm tra mạng, hoặc dùng “Cài từ tệp…”.") from e
    for r in releases_from_json(data):
        if r.flavor == flavor:
            return r
    return None


def update_available(url: str = API_RELEASES) -> AiRelease | None:
    m = installed()
    if not m:
        return None
    r = latest(m.get("flavor", "cpu"), url)
    if r and updater.parse_version(r.version) > updater.parse_version(m.get("version", "0")):
        return r
    return None


# ------------------------------------------------------------------ tải, cài, gỡ
def download(rel: AiRelease, dest: str | os.PathLike, progress: Progress | None = None,
             cancelled: Cancelled | None = None) -> list[str]:
    files = []
    total = rel.size or 1
    done = 0
    for part in rel.parts:
        def p(i: int, n: int, msg: str, base=done) -> None:
            if progress:
                progress(min(base // 1024 + i, total // 1024), max(total // 1024, 1),
                         f"Đang tải gói OCR-AI ({rel.flavor.upper()} {rel.version}): "
                         f"{(base + i * 1024) / 1048576:.0f} / {total / 1048576:.0f} MB")
        files.append(updater.download(part, dest, progress=p, cancelled=cancelled, timeout=60))
        done += part.size
    return files


def join_parts(parts: list[str], dst: str) -> str:
    """Ghép các phần .001, .002… thành tệp zip."""
    with open(dst, "wb") as out:
        for p in sorted(parts):
            with open(p, "rb") as f:
                shutil.copyfileobj(f, out, 1 << 22)
    return dst


def install_files(files: list[str], progress: Progress | None = None,
                  cancelled: Cancelled | None = None) -> dict:
    """Cài từ tệp zip (hoặc các phần .zip.001…). Giải nén vào thư mục tạm rồi mới thay gói cũ."""
    files = sorted(str(f) for f in files)
    if not files:
        raise AiPackError("Chưa chọn tệp gói OCR-AI.")
    base = base_dir()
    base.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="install_", dir=base))
    try:
        if len(files) > 1 or re.search(r"\.\d{3}$", files[0]):
            if progress:
                progress(0, 1, "Đang ghép các phần của gói…")
            z = join_parts(files, str(tmpdir / "pack.zip"))
        else:
            z = files[0]
        try:
            zf = zipfile.ZipFile(z)
        except zipfile.BadZipFile as e:
            raise AiPackError("Tệp gói OCR-AI bị hỏng hoặc thiếu phần (cần đủ .001, .002…).") from e
        with zf:
            names = zf.namelist()
            if f"{ROOT_NAME}/manifest.json" not in names:
                raise AiPackError("Đây không phải gói OCR-AI của PDF Studio (thiếu manifest.json).")
            man = json.loads(zf.read(f"{ROOT_NAME}/manifest.json").decode("utf-8"))
            if int(man.get("protocol", 0)) != PROTOCOL:
                raise AiPackError("Gói OCR-AI này dành cho phiên bản PDF Studio khác. "
                                  "Hãy cập nhật PDF Studio hoặc tải gói phù hợp.")
            infos = zf.infolist()
            total = sum(i.file_size for i in infos) or 1
            done = 0
            out = tmpdir / "x"
            for n, info in enumerate(infos):
                if cancelled and cancelled():
                    raise InterruptedError("Đã huỷ")
                target = (out / info.filename).resolve()
                if not str(target).startswith(str(out.resolve())):
                    raise AiPackError("Tệp gói có đường dẫn không hợp lệ.")
                zf.extract(info, out)
                done += info.file_size
                if progress and n % 50 == 0:
                    progress(done // 1048576, total // 1048576,
                             f"Đang giải nén gói OCR-AI: {done / 1048576:.0f} / {total / 1048576:.0f} MB")
        new_root = out / ROOT_NAME
        old = pack_root()
        if old.exists():
            trash = base / f"_old_{int(time.time())}"
            old.rename(trash)
            shutil.rmtree(trash, ignore_errors=True)
        new_root.rename(old)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    m = installed()
    if not m:
        raise AiPackError("Cài gói OCR-AI không thành công.")
    return m


def install_release(rel: AiRelease, progress: Progress | None = None,
                    cancelled: Cancelled | None = None) -> dict:
    dl = base_dir() / "_download"
    dl.mkdir(parents=True, exist_ok=True)
    try:
        files = download(rel, dl, progress, cancelled)
        return install_files(files, progress, cancelled)
    finally:
        shutil.rmtree(dl, ignore_errors=True)


def uninstall() -> None:
    root = pack_root()
    if root.exists():
        shutil.rmtree(root)


# ------------------------------------------------------------------ chạy máy chủ OCR-AI
class AiClient:
    """Tiến trình máy chủ OCR-AI. Dùng: c = AiClient.start(); c.page(png); c.close()."""

    START_TIMEOUT = 600          # lần đầu nạp mô hình (đĩa chậm) có thể mất vài phút
    PAGE_TIMEOUT = 900

    def __init__(self, proc: subprocess.Popen, info: dict, log_path: str) -> None:
        self.proc = proc
        self.info = info
        self.device = info.get("device", "cpu")
        self.log_path = log_path
        self._q: queue.Queue = queue.Queue()
        self._id = 0
        threading.Thread(target=self._reader, daemon=True).start()

    @classmethod
    def command(cls, manifest: dict, device: str = "auto") -> tuple[list[str], str]:
        root = manifest["root"]
        py = str(Path(root) / manifest.get("python", "python/python.exe"))
        if not Path(py).is_file():
            raise AiPackError("Gói OCR-AI bị thiếu tệp – hãy cài lại gói.")
        args = list(manifest.get("args", ["-m", "pdfstudio_ai.server", "--models", "models"]))
        return [py, *args, "--device", device], root

    @classmethod
    def start(cls, device: str = "auto", manifest: dict | None = None,
              cancelled: Cancelled | None = None) -> AiClient:
        manifest = manifest or installed()
        if not manifest:
            raise AiPackError("Chưa cài gói OCR-AI.")
        cmd, cwd = cls.command(manifest, device)
        env = {k: v for k, v in os.environ.items()
               if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP")}
        env.update(PYTHONIOENCODING="utf-8", PYTHONNOUSERSITE="1", PYTHONUTF8="1")
        log_path = str(base_dir() / "ocr_ai.log")
        log = open(log_path, "w", encoding="utf-8", errors="replace")   # noqa: SIM115
        flags = 0x08000000 if sys.platform.startswith("win") else 0          # không mở cửa sổ đen
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE,  # noqa: S603
                                stdout=subprocess.PIPE, stderr=log, creationflags=flags,
                                text=True, encoding="utf-8", bufsize=1)
        first: queue.Queue = queue.Queue()
        threading.Thread(target=lambda: first.put(proc.stdout.readline()), daemon=True).start()
        t0 = time.monotonic()
        line = None
        while time.monotonic() - t0 < cls.START_TIMEOUT:
            if cancelled and cancelled():
                proc.kill()
                raise InterruptedError("Đã huỷ")
            try:
                line = first.get(timeout=0.3)
                break
            except queue.Empty:
                if proc.poll() is not None:
                    break
        try:
            info = json.loads(line) if line else {}
        except ValueError:
            info = {}
        if not info.get("ready"):
            proc.kill()
            msg = info.get("error") or _tail(log_path)
            raise AiPackError(f"Không khởi động được bộ máy OCR-AI.\n{msg}\n(Nhật ký: {log_path})")
        if int(info.get("protocol", 0)) != PROTOCOL:
            proc.kill()
            raise AiPackError("Gói OCR-AI không khớp phiên bản PDF Studio – hãy tải gói mới.")
        return cls(proc, info, log_path)

    def _reader(self) -> None:
        for line in self.proc.stdout:
            line = line.strip()
            if line:
                try:
                    self._q.put(json.loads(line))
                except ValueError:
                    pass
        self._q.put(None)

    def request(self, cmd: str, timeout: float | None = None, **kw) -> dict:
        self._id += 1
        rid = self._id
        try:
            self.proc.stdin.write(json.dumps({"id": rid, "cmd": cmd, **kw}, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise AiPackError(f"Bộ máy OCR-AI đã dừng.\n{_tail(self.log_path)}") from e
        deadline = time.monotonic() + (timeout or self.PAGE_TIMEOUT)
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AiPackError("Bộ máy OCR-AI không phản hồi (quá thời gian).")
            try:
                msg = self._q.get(timeout=min(left, 1.0))
            except queue.Empty:
                if self.proc.poll() is not None:
                    raise AiPackError(f"Bộ máy OCR-AI đã dừng.\n{_tail(self.log_path)}") from None
                continue
            if msg is None:
                raise AiPackError(f"Bộ máy OCR-AI đã dừng.\n{_tail(self.log_path)}")
            if msg.get("id") != rid:
                continue
            if "error" in msg:
                raise AiPackError(f"Lỗi OCR-AI: {msg['error']}")
            return msg

    def page(self, image_path: str, layout: bool = True, cells: list | None = None) -> dict:
        kw = {"cells": cells} if cells else {}
        return self.request("page", image=str(image_path), layout=layout, **kw)

    def close(self) -> None:
        try:
            if self.proc.poll() is None:
                self.proc.stdin.write(json.dumps({"id": 0, "cmd": "quit"}) + "\n")
                self.proc.stdin.flush()
                self.proc.wait(5)
        except Exception:  # noqa: BLE001
            pass
        if self.proc.poll() is None:
            self.proc.kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _tail(path: str, n: int = 12) -> str:
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return ""
