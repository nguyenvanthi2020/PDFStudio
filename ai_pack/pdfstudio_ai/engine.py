"""Bộ máy nhận dạng: PaddleOCR (dò dòng chữ + bố cục trang) và VietOCR (đọc từng dòng).

- Dò dòng chữ: PaddleOCR TextDetection (PP-OCRv5_server_det) – luôn chạy CPU (nhanh, ổn định).
- Bố cục trang: PaddleOCR LayoutDetection (PP-DocLayout) – vùng văn bản, tiêu đề, bảng, hình,
  con dấu (seal), đầu/chân trang. Dùng làm gợi ý cho PDF Studio.
- Đọc chữ: VietOCR (vgg_transformer, PyTorch) – chạy GPU NVIDIA nếu có (gói GPU), không thì CPU.

Mô hình được đóng gói sẵn trong thư mục models (không tải gì lúc chạy):
  models/paddle/<tên mô hình>/   (thư mục mô hình PaddleX)
  models/vietocr/vgg_transformer.pth
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Windows: PaddlePaddle và PyTorch đều kèm libiomp5md.dll (OpenMP của Intel) nhưng khác phiên bản.
# DLL nào nạp trước sẽ được cả tiến trình dùng chung: nạp paddle trước thì torch báo
# "WinError 127 … shm.dll". Vì vậy nạp torch (bản mới hơn) TRƯỚC mọi thứ của Paddle.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
try:
    import torch  # noqa: F401,E402
except ImportError:          # chạy thử không có torch (kiểm thử) – lỗi thật sẽ báo khi nạp VietOCR
    pass

DET_MODEL = "PP-OCRv5_server_det"
LAYOUT_MODEL = "PP-DocLayout-M"
VIETOCR_MODEL = "vgg_transformer"


@dataclass
class TextLine:
    box: tuple[int, int, int, int]          # hộp dòng chữ đúng như bộ dò trả (chưa nới)
    text: str
    conf: float
    cell: int | None = None                 # chỉ số ô bảng chứa dòng (khi PDF Studio gửi ô bảng)

    def to_json(self) -> dict:
        d = {"box": list(self.box), "text": self.text, "conf": round(self.conf * 100, 1)}
        if self.cell is not None:
            d["cell"] = self.cell
        return d


def pick_device(want: str = "auto") -> str:
    """'cuda' nếu có PyTorch bản CUDA và card NVIDIA, ngược lại 'cpu'."""
    if want == "cpu":
        return "cpu"
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
    except Exception:  # noqa: BLE001
        pass
    if want == "cuda":
        raise RuntimeError("Không dùng được GPU: máy không có card NVIDIA, chưa cài driver, "
                           "hoặc đây là gói AI bản CPU.")
    return "cpu"


def _paddle_dir(models: Path, name: str) -> str | None:
    d = models / "paddle" / name
    return str(d) if d.is_dir() else None


class Engine:
    def __init__(self, models_dir: str | os.PathLike, device: str = "auto",
                 layout: bool = True) -> None:
        self.models = Path(models_dir)
        self.device = pick_device(device)
        self._det = None
        self._layout = None
        self._rec = None
        self.use_layout = layout

    # ------------------------------------------------------------ nạp mô hình (lười)
    def _load_det(self):
        if self._det is None:
            from paddleocr import TextDetection
            kw = {"model_name": DET_MODEL, "device": "cpu"}
            md = _paddle_dir(self.models, DET_MODEL)
            if md:
                kw["model_dir"] = md
            self._det = TextDetection(**kw)
        return self._det

    def _load_layout(self):
        if self._layout is None:
            from paddleocr import LayoutDetection
            kw = {"model_name": LAYOUT_MODEL, "device": "cpu"}
            md = _paddle_dir(self.models, LAYOUT_MODEL)
            if md:
                kw["model_dir"] = md
            self._layout = LayoutDetection(**kw)
        return self._layout

    def _load_rec(self):
        if self._rec is None:
            from vietocr.tool.config import Cfg
            from vietocr.tool.predictor import Predictor
            cfg = Cfg.load_config_from_name(VIETOCR_MODEL)
            w = self.models / "vietocr" / f"{VIETOCR_MODEL}.pth"
            if w.is_file():
                cfg["weights"] = str(w)
            cfg["cnn"]["pretrained"] = False          # không tải trọng số ImageNet
            cfg["device"] = "cuda:0" if self.device == "cuda" else "cpu"
            cfg["predictor"]["beamsearch"] = False
            self._rec = Predictor(cfg)
        return self._rec

    def warmup(self) -> dict:
        """Nạp mọi mô hình (và tải về nếu chưa có – chỉ dùng khi đóng gói)."""
        import numpy as np
        from PIL import Image
        img = np.full((200, 600, 3), 255, np.uint8)
        self._load_det().predict(img, batch_size=1)
        if self.use_layout:
            self._load_layout().predict(img, batch_size=1)
        self._load_rec().predict(Image.fromarray(img))
        return {"device": self.device}

    # ------------------------------------------------------------ nhận dạng
    def detect_lines(self, img) -> list[tuple[int, int, int, int]]:
        """Hộp các dòng chữ (x0, y0, x1, y1) đúng như bộ dò trả về."""
        import numpy as np
        det = self._load_det()
        h, w = img.shape[:2]
        kw = {"batch_size": 1, "limit_side_len": min(4000, max(h, w)), "limit_type": "max"}
        try:
            out = det.predict(img, **kw)
        except TypeError:                     # bản PaddleOCR không nhận tham số giới hạn cạnh
            out = det.predict(img, batch_size=1)
        boxes = []
        for res in out:
            polys = res["dt_polys"] if "dt_polys" in res else []
            for poly in polys:
                p = np.asarray(poly).reshape(-1, 2)
                x0, y0 = (int(v) for v in p.min(axis=0))
                x1, y1 = (int(v) for v in p.max(axis=0))
                if y1 - y0 < 6 or x1 - x0 < 4:
                    continue
                boxes.append((max(0, x0), max(0, y0), min(w, x1), min(h, y1)))
        return boxes

    @staticmethod
    def pad(box, limit) -> tuple[int, int, int, int]:
        """Nới hộp cho VietOCR: phía trên rộng hơn để không mất dấu tiếng Việt."""
        x0, y0, x1, y1 = box
        lx0, ly0, lx1, ly1 = limit
        lh = y1 - y0
        return (max(lx0, int(x0 - lh * 0.08)), max(ly0, int(y0 - lh * 0.28)),
                min(lx1, int(x1 + lh * 0.08)), min(ly1, int(y1 + lh * 0.12)))

    @staticmethod
    def clip_to_cells(boxes, cells):
        """Cắt mỗi dòng theo các ô bảng nó đi qua (dòng vắt qua nhiều cột → mỗi ô một mẩu).
        Trả [(hộp, giới hạn nới, chỉ số ô hoặc None)]."""
        out = []
        for b in boxes:
            x0, y0, x1, y1 = b
            h = y1 - y0
            parts = []
            for k, (cx0, cy0, cx1, cy1) in enumerate(cells):
                ix0, iy0, ix1, iy1 = max(x0, cx0), max(y0, cy0), min(x1, cx1), min(y1, cy1)
                if ix1 - ix0 >= 4 and iy1 - iy0 >= h * 0.45:
                    parts.append(((ix0, iy0, ix1, iy1), (cx0, cy0, cx1, cy1), k))
            out.extend(parts or [(b, None, None)])
        return out

    def recognize(self, img, items) -> list[TextLine]:
        """items: [(hộp, giới hạn nới hoặc None, ô hoặc None)]."""
        from PIL import Image
        rec = self._load_rec()
        h, w = img.shape[:2]
        crops = []
        for box, limit, _cell in items:
            x0, y0, x1, y1 = self.pad(box, limit or (0, 0, w, h))
            crops.append(Image.fromarray(img[y0:y1, x0:x1]))
        out: list[TextLine] = []
        bs = 32 if self.device == "cuda" else 8
        for i in range(0, len(crops), bs):
            batch = crops[i:i + bs]
            try:
                texts, probs = rec.predict_batch(batch, return_prob=True)
            except TypeError:
                texts = rec.predict_batch(batch)
                probs = [0.9] * len(texts)
            for (box, _limit, cell), t, p in zip(items[i:i + bs], texts, probs):
                t = (t or "").strip()
                if t:
                    out.append(TextLine(box, t, float(p), cell))
        return out

    def layout(self, img) -> list[dict]:
        if not self.use_layout:
            return []
        out = []
        try:
            res_list = self._load_layout().predict(img, batch_size=1, layout_nms=True)
        except TypeError:
            res_list = self._load_layout().predict(img, batch_size=1)
        for res in res_list:
            for b in res["boxes"] if "boxes" in res else []:
                x0, y0, x1, y1 = (int(v) for v in b["coordinate"])
                out.append({"label": str(b["label"]), "score": round(float(b["score"]), 3),
                            "box": [x0, y0, x1, y1]})
        return out

    def page(self, image_path: str, want_layout: bool = True, cells=None) -> dict:
        """cells: hộp các ô bảng kẻ ô PDF Studio đã nhận ra – dòng chữ được cắt theo ô trước khi
        đọc, để chữ của các cột khác nhau không bị đọc dính thành một dòng."""
        import numpy as np
        from PIL import Image
        img = np.array(Image.open(image_path).convert("RGB"))
        boxes = self.detect_lines(img)
        cells = [tuple(int(v) for v in c) for c in (cells or [])]
        items = self.clip_to_cells(boxes, cells) if cells else [(b, None, None) for b in boxes]
        lines = self.recognize(img, items)
        regions = self.layout(img) if want_layout else []
        return {"lines": [ln.to_json() for ln in lines], "regions": regions,
                "size": [int(img.shape[1]), int(img.shape[0])]}
