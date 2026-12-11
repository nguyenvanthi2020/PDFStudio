"""Thư viện chữ ký (ảnh PNG nền trong suốt) lưu trên máy – thuần Python + Pillow.

Cấu trúc thư mục:
    <thư mục chữ ký>/
        index.json          {"<id>": {"name": "...", "created": "..."}}
        <id>.png

Đây là chữ ký dạng HÌNH ẢNH (chữ ký tay), không phải chữ ký số có chứng thư.
"""

from __future__ import annotations

import io
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

MAX_SIDE = 1200   # cạnh dài tối đa của ảnh chữ ký lưu trữ (px)


@dataclass
class Signature:
    id: str
    name: str
    path: Path
    created: str = ""

    def png_bytes(self) -> bytes:
        return self.path.read_bytes()

    def size(self) -> tuple[int, int]:
        with Image.open(self.path) as im:
            return im.size

    @property
    def aspect(self) -> float:
        """Chiều cao / chiều rộng."""
        w, h = self.size()
        return h / w if w else 0.4


# ------------------------------------------------------------------ xử lý ảnh
def clean_signature_image(img: Image.Image, threshold: int = 200,
                          ink: tuple[int, int, int] | None = None,
                          margin: int = 6) -> Image.Image:
    """Tách nét chữ ký khỏi nền giấy (ảnh chụp/scan) → PNG nền trong suốt.

    - Điểm sáng hơn `threshold` thành trong suốt; vùng chuyển tiếp mờ dần
      để nét không bị răng cưa.
    - `ink`: tô lại màu mực (vd (0, 0, 160) xanh), None = giữ màu gốc.
    - Cắt sát nét chữ, chừa lề `margin` px; thu nhỏ nếu quá lớn.
    """
    img = ImageOps.exif_transpose(img).convert("RGBA")
    gray = ImageOps.grayscale(img)
    # độ đậm 0..255: nền trắng → 0, mực đen → 255
    lo = max(0, threshold - 60)

    def alpha_of(v: int) -> int:
        if v >= threshold:
            return 0
        if v <= lo:
            return 255
        return int(255 * (threshold - v) / (threshold - lo))

    alpha = gray.point(alpha_of)
    # giữ độ trong suốt sẵn có của ảnh PNG gốc
    orig_a = img.getchannel("A")
    alpha = Image.composite(alpha, Image.new("L", img.size, 0), orig_a)

    if ink is not None:
        rgb = Image.new("RGB", img.size, ink)
    else:
        rgb = img.convert("RGB")
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    return crop_to_content(out, margin)


def crop_to_content(img: Image.Image, margin: int = 6) -> Image.Image:
    """Cắt ảnh RGBA sát vùng có nét (alpha > 8)."""
    img = img.convert("RGBA")
    bbox = img.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox()
    if bbox is None:
        raise ValueError("Ảnh không có nét chữ ký (toàn nền trắng/trong suốt)")
    x0, y0, x1, y1 = bbox
    x0, y0 = max(0, x0 - margin), max(0, y0 - margin)
    x1, y1 = min(img.width, x1 + margin), min(img.height, y1 + margin)
    img = img.crop((x0, y0, x1, y1))
    if max(img.size) > MAX_SIDE:
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return img


def to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ----------------------------------------------------------------- thư viện
class SignatureStore:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._index_path = self.folder / "index.json"

    def _load(self) -> dict:
        try:
            return json.loads(self._index_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _save(self, idx: dict) -> None:
        tmp = self._index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._index_path)

    def list(self) -> list[Signature]:
        idx = self._load()
        out = []
        for sid, meta in idx.items():
            p = self.folder / f"{sid}.png"
            if p.is_file():
                out.append(Signature(sid, meta.get("name", sid), p, meta.get("created", "")))
        out.sort(key=lambda s: s.created)
        return out

    def get(self, sid: str) -> Signature | None:
        return next((s for s in self.list() if s.id == sid), None)

    def add_image(self, img: Image.Image, name: str) -> Signature:
        """Thêm ảnh đã có nền trong suốt (vd vẽ tay, gõ tên)."""
        img = crop_to_content(img)
        sid = uuid.uuid4().hex[:12]
        path = self.folder / f"{sid}.png"
        img.save(path, format="PNG")
        idx = self._load()
        idx[sid] = {"name": name.strip() or "Chữ ký",
                    "created": datetime.now().isoformat(timespec="seconds")}
        self._save(idx)
        return Signature(sid, idx[sid]["name"], path, idx[sid]["created"])

    def add_png_bytes(self, data: bytes, name: str) -> Signature:
        return self.add_image(Image.open(io.BytesIO(data)), name)

    def add_from_photo(self, path: str | Path, name: str, threshold: int = 200,
                       ink: tuple[int, int, int] | None = None) -> Signature:
        """Thêm từ ảnh chụp/scan chữ ký trên giấy trắng (tự xoá nền)."""
        with Image.open(path) as im:
            cleaned = clean_signature_image(im, threshold=threshold, ink=ink)
        return self.add_image(cleaned, name)

    def rename(self, sid: str, name: str) -> None:
        idx = self._load()
        if sid in idx:
            idx[sid]["name"] = name.strip() or idx[sid]["name"]
            self._save(idx)

    def delete(self, sid: str) -> None:
        idx = self._load()
        idx.pop(sid, None)
        self._save(idx)
        (self.folder / f"{sid}.png").unlink(missing_ok=True)
