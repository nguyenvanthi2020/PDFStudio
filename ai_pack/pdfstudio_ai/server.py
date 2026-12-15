"""Máy chủ OCR-AI: đọc yêu cầu JSON từ stdin (mỗi dòng một yêu cầu), trả JSON ra stdout.

Khởi động:  python -m pdfstudio_ai.server --models <thư mục mô hình> [--device auto|cpu|cuda]
Dòng đầu tiên gửi ra:  {"ready": true, "version": "...", "protocol": 1, "device": "cpu|cuda"}
Yêu cầu:
  {"id": 1, "cmd": "page", "image": "<đường dẫn PNG>", "layout": true, "cells": [[x0,y0,x1,y1], …]}
      → {"id": 1, "lines": [{"box": [x0,y0,x1,y1], "text": "...", "conf": 97.5, "cell": 3?}, ...],
         "regions": [{"label": "table", "score": 0.93, "box": [...]}, ...], "size": [w, h]}
  {"id": 2, "cmd": "ping"}   → {"id": 2, "ok": true}
  {"id": 3, "cmd": "quit"}   → thoát
Lỗi:  {"id": n, "error": "..."}. Mọi thông báo của thư viện AI bị chuyển sang stderr để stdout
chỉ chứa JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

from . import PROTOCOL, VERSION


def serve(engine, stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin
    out = stdout or sys.stdout

    def send(obj) -> None:
        out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        out.flush()

    send({"ready": True, "version": VERSION, "protocol": PROTOCOL, "device": engine.device})
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            send({"error": "JSON không hợp lệ"})
            continue
        rid, cmd = req.get("id"), req.get("cmd")
        try:
            if cmd == "quit":
                send({"id": rid, "ok": True})
                return 0
            if cmd == "ping":
                send({"id": rid, "ok": True, "device": engine.device})
            elif cmd == "warmup":
                send({"id": rid, **engine.warmup()})
            elif cmd == "page":
                send({"id": rid, **engine.page(req["image"], bool(req.get("layout", True)),
                                              req.get("cells"))})
            else:
                send({"id": rid, "error": f"Lệnh không biết: {cmd}"})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            send({"id": rid, "error": f"{type(e).__name__}: {e}"})
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=os.path.join(os.path.dirname(__file__), "..", "models"))
    ap.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    ap.add_argument("--no-layout", action="store_true")
    ap.add_argument("--warmup", action="store_true", help="nạp/tải mọi mô hình rồi thoát")
    a = ap.parse_args(argv)
    for stream in (sys.stdin, sys.stdout, sys.stderr):     # đường dẫn tiếng Việt
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    # stdout dành riêng cho JSON: chuyển mọi print/log của thư viện sang stderr
    real_out = sys.stdout
    sys.stdout = sys.stderr
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    os.environ.setdefault("FLAGS_logtostderr", "1")
    from .engine import Engine
    try:
        engine = Engine(a.models, a.device, layout=not a.no_layout)
    except Exception as e:  # noqa: BLE001
        real_out.write(json.dumps({"ready": False, "error": f"{type(e).__name__}: {e}"},
                                  ensure_ascii=False) + "\n")
        real_out.flush()
        return 2
    if a.warmup:
        info = engine.warmup()
        real_out.write(json.dumps({"warmup": True, **info}) + "\n")
        return 0
    return serve(engine, stdout=real_out)


if __name__ == "__main__":
    sys.exit(main())
