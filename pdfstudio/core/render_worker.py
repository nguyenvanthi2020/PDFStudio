"""Tiến trình vẽ trang chạy riêng (không dùng Qt).

Mọi việc nặng – phân tích nội dung trang bản đồ hàng triệu nét vẽ, vẽ ảnh độ phân giải cao,
hình thu nhỏ – chạy ở tiến trình này nên cửa sổ PDF Studio không bao giờ bị treo, kể cả khi một
trang mất vài giây mới vẽ xong. PyMuPDF không hỗ trợ đa luồng, vì vậy dùng một tiến trình riêng
(multiprocessing) thay vì luồng.

Giao thức (tuple qua hai Pipe một chiều):

  chính → tiến trình vẽ
    ("open", client, key, source, password, layers)   source = ("path", str) | ("bytes", b)
    ("close", client)
    ("layers", client, key, [(number, on), ...])
    ("jobs", chan, gen, [job, ...])    job = (job_id, page, scale, clip|None, prio)
    ("quit",)
  tiến trình vẽ → chính
    ("opened", client, key, page_count) | ("openfail", client, key, lỗi)
    ("img", client, key, job_id, x, y, w, h, stride, n, samples)
    ("dropped", client, [job_id, ...])                  việc bị huỷ vì đã cũ
    ("err", client, key, job_id, lỗi)

chan = (client, kênh) – mỗi kênh ("view", "thumb") có số thế hệ `gen`; khi nhận lô việc mới của
một kênh, các việc cũ hơn còn trong hàng đợi bị bỏ (người dùng đã cuộn đi chỗ khác).
"""

from __future__ import annotations

import heapq
import itertools
from collections import OrderedDict

DL_CACHE = 2            # số trang giữ sẵn "display list"

# Vì sao dùng "display list": một trang bản đồ MapInfo/ArcGIS có thể gồm hàng chục nghìn luồng
# nội dung và ảnh nhỏ (vd 76.000 ảnh mẫu tô). Đọc và giải mã chúng mới là phần tốn thời gian
# (vài giây), còn vẽ lại từ display list đã dựng sẵn nhanh hơn nhiều. Vì vậy MỌI việc của một
# trang – ảnh xem trước, cả trang, từng ô, hình thu nhỏ – đều vẽ từ cùng một display list:
# nội dung trang chỉ phải đọc MỘT lần.


def apply_layers(doc, layers) -> None:
    for number, on in layers or ():
        try:
            doc.set_layer_ui_config(number, 0 if on else 2)
        except Exception:  # noqa: BLE001
            pass


def serve(req_conn, resp_conn) -> None:
    """Vòng lặp của tiến trình vẽ. Thoát khi tiến trình chính đóng kết nối."""
    import pymupdf as fitz

    try:
        fitz.TOOLS.mupdf_display_errors(False)
        fitz.TOOLS.mupdf_display_warnings(False)
    except Exception:  # noqa: BLE001
        pass

    docs: dict = {}            # client -> [key, doc, OrderedDict(page -> DisplayList)]
    # Ảnh cả trang đã vẽ gần nhất: (client, page) -> (scale, Pixmap). Trang bản đồ nặng mất vài
    # giây cho mỗi lần vẽ cả trang (phải vẽ hàng chục nghìn đối tượng) → hình thu nhỏ hay ảnh
    # nhỏ hơn được thu nhỏ từ ảnh này thay vì vẽ lại.
    fulls: OrderedDict = OrderedDict()
    gens: dict = {}            # chan -> thế hệ mới nhất
    queue: list = []           # heap (prio, seq, chan, gen, client, key, job)
    seq = itertools.count()

    def send(msg) -> None:
        resp_conn.send(msg)

    def drop_fulls(client) -> None:
        for k in [k for k in fulls if k[0] == client]:
            del fulls[k]

    def close_client(client) -> None:
        drop_fulls(client)
        old = docs.pop(client, None)
        if old is not None:
            old[2].clear()
            try:
                old[1].close()
            except Exception:  # noqa: BLE001
                pass

    def handle(msg) -> bool:
        op = msg[0]
        if op == "quit":
            return False
        if op == "open":
            _, client, key, source, password, layers = msg
            close_client(client)
            try:
                kind, value = source
                if kind == "path":
                    # Đọc hết vào bộ nhớ rồi đóng file ngay: giữ file mở trên Windows sẽ làm
                    # cửa sổ chính không ghi đè được khi Lưu (WinError 5 Access is denied).
                    with open(value, "rb") as fh:
                        value = fh.read()
                doc = fitz.open(stream=value, filetype="pdf")
                if doc.needs_pass and not (password and doc.authenticate(password)):
                    doc.close()
                    raise RuntimeError("Tài liệu cần mật khẩu")
                apply_layers(doc, layers)
                docs[client] = [key, doc, OrderedDict()]
                send(("opened", client, key, doc.page_count))
            except Exception as e:  # noqa: BLE001
                send(("openfail", client, key, f"{type(e).__name__}: {e}"))
        elif op == "close":
            close_client(msg[1])
            dropped = [it for it in queue if it[4] == msg[1]]
            if dropped:
                queue[:] = [it for it in queue if it[4] != msg[1]]
                heapq.heapify(queue)
        elif op == "layers":
            _, client, key, layers = msg
            entry = docs.get(client)
            if entry is not None and entry[0] == key:
                apply_layers(entry[1], layers)
                entry[2].clear()           # display list ghi nhận trạng thái lớp lúc tạo
                drop_fulls(client)
        elif op == "jobs":
            _, chan, gen, jobs = msg
            gens[chan] = gen
            stale = [it for it in queue if it[2] == chan and it[3] < gen]
            if stale:
                queue[:] = [it for it in queue if not (it[2] == chan and it[3] < gen)]
                heapq.heapify(queue)
                send(("dropped", chan[0], [it[6][0] for it in stale]))
            entry = docs.get(chan[0])
            key = entry[0] if entry is not None else None
            for job in jobs:
                heapq.heappush(queue, (job[4], next(seq), chan, gen, chan[0], key, job))
        return True

    def render(client, key, job) -> None:
        job_id, pno, scale, clip, _prio = job
        entry = docs.get(client)
        if entry is None or entry[0] != key:
            send(("dropped", client, [job_id]))
            return
        doc, cache = entry[1], entry[2]
        try:
            if clip is None:
                prev = fulls.get((client, pno))
                if prev is not None and prev[0] >= scale:
                    src = prev[1]
                    k = scale / prev[0]
                    pix = fitz.Pixmap(src, max(1, round(src.width * k)), max(1, round(src.height * k)))
                    send(("img", client, key, job_id, 0, 0, pix.width, pix.height,
                          pix.stride, pix.n, bytes(pix.samples)))
                    return
            mat = fitz.Matrix(scale, scale)
            dl = cache.get(pno)
            if dl is None:
                dl = doc[pno].get_displaylist(annots=True)
                cache[pno] = dl
                while len(cache) > DL_CACHE:
                    cache.popitem(last=False)
            else:
                cache.move_to_end(pno)
            pix = dl.get_pixmap(matrix=mat, alpha=False,
                                clip=fitz.Rect(clip) if clip is not None else None)
            if clip is None and pix.width * pix.height <= 6_000_000:
                fulls[(client, pno)] = (scale, pix)
                fulls.move_to_end((client, pno))
                while len(fulls) > 4:
                    fulls.popitem(last=False)
            send(("img", client, key, job_id, pix.x, pix.y, pix.width, pix.height,
                  pix.stride, pix.n, bytes(pix.samples)))
        except MemoryError:
            cache.clear()
            send(("err", client, key, job_id, "Không đủ bộ nhớ để vẽ trang"))
        except Exception as e:  # noqa: BLE001
            send(("err", client, key, job_id, f"{type(e).__name__}: {e}"))

    try:
        while True:
            # Đọc hết tin nhắn đang chờ trước khi vẽ (để bỏ kịp việc đã cũ)
            if not queue:
                if not handle(req_conn.recv()):
                    return
            while req_conn.poll():
                if not handle(req_conn.recv()):
                    return
            if not queue:
                continue
            _prio, _s, chan, gen, client, key, job = heapq.heappop(queue)
            if gens.get(chan, gen) != gen:
                send(("dropped", client, [job[0]]))
                continue
            render(client, key, job)
    except (EOFError, OSError, BrokenPipeError):
        return                                   # tiến trình chính đã đóng
    finally:
        for c in list(docs):
            close_client(c)
