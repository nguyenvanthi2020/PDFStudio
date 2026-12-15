"""Gói OCR-AI: tìm bản phát hành, ghép phần, cài/gỡ, giao tiếp với máy chủ (máy chủ giả lập)."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import pytest

from pdfstudio.core import ai_pack

ROOT = Path(__file__).resolve().parents[1]

FAKE_SERVER = r'''
import sys
sys.path.insert(0, {ai_dir!r})
from pdfstudio_ai.server import serve


class FakeEngine:
    device = "cpu"

    def warmup(self):
        return {{"ok": True}}

    def page(self, image, layout=True, cells=None):
        from PIL import Image
        if "boom" in image:
            raise ValueError("ảnh hỏng")
        w, h = Image.open(image).size
        lines = [{{"box": [100, 100, 900, 160], "text": "Rừng ngập mặn ven biển", "conf": 98.0}}]
        regions = [{{"label": "text", "score": 0.9, "box": [90, 90, 910, 170]}}] if layout else []
        return {{"lines": lines, "regions": regions, "size": [w, h]}}


if "--crash" in sys.argv:
    print("không nạp được mô hình", file=sys.stderr)
    sys.exit(3)
sys.exit(serve(FakeEngine()))
'''


@pytest.fixture
def ai_dir(tmp_path, monkeypatch):
    d = tmp_path / "ai"
    monkeypatch.setenv("PDFSTUDIO_AI_DIR", str(d))
    return d


def _make_pack(tmp_path, protocol=ai_pack.PROTOCOL, args=None) -> Path:
    script = FAKE_SERVER.format(ai_dir=str(ROOT / "ai_pack"))
    man = {"name": "PDF Studio OCR-AI", "version": "1.0.0", "protocol": protocol,
           "flavor": "cpu", "python": sys.executable, "args": args or ["fake_server.py"]}
    z = tmp_path / "PDFStudio_AI_Pack_cpu_1.0.0.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("PDFStudioAI/manifest.json", json.dumps(man))
        zf.writestr("PDFStudioAI/fake_server.py", script)
        zf.writestr("PDFStudioAI/models/README.txt", "mô hình")
    return z


# ------------------------------------------------------------------ phát hành
def test_releases_from_json_groups_parts():
    data = [
        {"tag_name": "ai-v1.1.0", "html_url": "u2", "assets": [
            {"name": "PDFStudio_AI_Pack_gpu_1.1.0.zip.002", "browser_download_url": "b", "size": 5},
            {"name": "PDFStudio_AI_Pack_gpu_1.1.0.zip.001", "browser_download_url": "a", "size": 10,
             "digest": "sha256:ABC"},
            {"name": "PDFStudio_AI_Pack_cpu_1.1.0.zip", "browser_download_url": "c", "size": 7}]},
        {"tag_name": "ai-v1.0.0", "html_url": "u1", "assets": [
            {"name": "PDFStudio_AI_Pack_cpu_1.0.0.zip", "browser_download_url": "d", "size": 3}]},
        {"tag_name": "v1.4.0", "assets": [{"name": "PDFStudio_Setup_1.4.0.exe"}]},
        {"tag_name": "nháp", "draft": True, "assets": [
            {"name": "PDFStudio_AI_Pack_cpu_9.0.0.zip", "browser_download_url": "x", "size": 1}]},
    ]
    rels = ai_pack.releases_from_json(data)
    gpu = next(r for r in rels if r.flavor == "gpu")
    assert gpu.version == "1.1.0" and gpu.size == 15
    assert [p.asset_name[-3:] for p in gpu.parts] == ["001", "002"]
    assert gpu.parts[0].sha256 == "abc"
    cpus = [r.version for r in rels if r.flavor == "cpu"]
    assert cpus == ["1.1.0", "1.0.0"]                    # mới nhất trước, bỏ bản nháp


def test_latest_and_download_from_file_urls(tmp_path, ai_dir):
    z = _make_pack(tmp_path)
    blob = z.read_bytes()
    half = len(blob) // 2
    p1 = tmp_path / "PDFStudio_AI_Pack_cpu_1.0.0.zip.001"
    p2 = tmp_path / "PDFStudio_AI_Pack_cpu_1.0.0.zip.002"
    p1.write_bytes(blob[:half])
    p2.write_bytes(blob[half:])
    assets = [{"name": p.name, "browser_download_url": p.as_uri(), "size": p.stat().st_size,
               "digest": "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()} for p in (p1, p2)]
    api = tmp_path / "releases.json"
    api.write_text(json.dumps([{"tag_name": "ai-v1.0.0", "html_url": "", "assets": assets}]))
    rel = ai_pack.latest("cpu", url=api.as_uri())
    assert rel and len(rel.parts) == 2
    assert ai_pack.latest("gpu", url=api.as_uri()) is None
    seen = []
    m = ai_pack.install_release(rel, progress=lambda *a: seen.append(a))
    assert m["version"] == "1.0.0" and seen
    assert ai_pack.installed()["flavor"] == "cpu"
    assert not (ai_dir / "_download").exists()


def test_download_rejects_bad_checksum(tmp_path, ai_dir):
    z = _make_pack(tmp_path)
    api = tmp_path / "releases.json"
    api.write_text(json.dumps([{"tag_name": "ai-v1.0.0", "assets": [
        {"name": z.name, "browser_download_url": z.as_uri(), "size": z.stat().st_size,
         "digest": "sha256:" + "0" * 64}]}]))
    rel = ai_pack.latest("cpu", url=api.as_uri())
    with pytest.raises(RuntimeError):
        ai_pack.install_release(rel)
    assert ai_pack.installed() is None


def test_latest_offline_raises():
    with pytest.raises(ai_pack.AiPackError):
        ai_pack.latest("cpu", url="file:///khong/co/tep.json")


# ------------------------------------------------------------------ cài, gỡ
def test_install_from_file_and_uninstall(tmp_path, ai_dir):
    assert ai_pack.installed() is None
    m = ai_pack.install_files([str(_make_pack(tmp_path))])
    assert m["root"] == str(ai_dir / "PDFStudioAI")
    assert (ai_dir / "PDFStudioAI" / "models" / "README.txt").is_file()
    assert ai_pack.size_on_disk() > 0
    # cài lại đè lên bản cũ
    ai_pack.install_files([str(_make_pack(tmp_path))])
    assert [p.name for p in ai_dir.iterdir()] == ["PDFStudioAI"]
    ai_pack.uninstall()
    assert ai_pack.installed() is None


def test_install_rejects_wrong_zip(tmp_path, ai_dir):
    bad = tmp_path / "khac.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("readme.txt", "x")
    with pytest.raises(ai_pack.AiPackError, match="manifest"):
        ai_pack.install_files([str(bad)])
    old = _make_pack(tmp_path, protocol=99)
    with pytest.raises(ai_pack.AiPackError, match="phiên bản"):
        ai_pack.install_files([str(old)])
    broken = tmp_path / "PDFStudio_AI_Pack_cpu_1.0.0.zip.001"
    broken.write_bytes(_make_pack(tmp_path).read_bytes()[:100])
    with pytest.raises(ai_pack.AiPackError, match="hỏng"):
        ai_pack.install_files([str(broken)])
    assert ai_pack.installed() is None


def test_join_parts(tmp_path):
    a, b = tmp_path / "x.zip.001", tmp_path / "x.zip.002"
    a.write_bytes(b"abc")
    b.write_bytes(b"def")
    out = ai_pack.join_parts([str(b), str(a)], str(tmp_path / "x.zip"))
    assert Path(out).read_bytes() == b"abcdef"


# ------------------------------------------------------------------ máy chủ
def test_client_protocol(tmp_path, ai_dir):
    from PIL import Image
    ai_pack.install_files([str(_make_pack(tmp_path))])
    img = tmp_path / "trang.png"
    Image.new("L", (1000, 1400), 255).save(img)
    with ai_pack.AiClient.start() as c:
        assert c.device == "cpu"
        res = c.page(str(img))
        assert res["size"] == [1000, 1400]
        assert res["lines"][0]["text"] == "Rừng ngập mặn ven biển"
        assert res["regions"]
        assert c.page(str(img), layout=False)["regions"] == []
        with pytest.raises(ai_pack.AiPackError, match="ảnh hỏng"):
            c.page(str(tmp_path / "boom.png"))
        assert c.request("ping")["ok"]                   # vẫn chạy sau lỗi
    assert c.proc.poll() is not None


def test_client_start_failure_reports_log(tmp_path, ai_dir):
    ai_pack.install_files([str(_make_pack(tmp_path, args=["fake_server.py", "--crash"]))])
    with pytest.raises(ai_pack.AiPackError, match="không nạp được mô hình"):
        ai_pack.AiClient.start()


def test_client_not_installed(ai_dir):
    with pytest.raises(ai_pack.AiPackError, match="Chưa cài"):
        ai_pack.AiClient.start()


# ------------------------------------------------------------------ dựng bố cục từ kết quả AI
def test_layout_from_ai_lines():
    pytest.importorskip("cv2")
    from pdfstudio.core import ocr_layout as L
    ws = L.split_words("Rừng ngập mặn", (0, 0, 130, 20), 90)
    assert [w.text for w in ws] == ["Rừng", "ngập", "mặn"]
    assert ws[0].box[0] == 0 and ws[-1].box[2] <= 130

    def line(t, x0, y0, x1):
        return L.Line(L.split_words(t, (x0, y0, x1, y0 + 30), 95))
    # hai cột: khối trái đọc hết rồi mới tới khối phải
    left = [line("Cột trái một", 100, 100, 500), line("Cột trái hai", 100, 140, 500)]
    right = [line("Cột phải một", 700, 100, 1100), line("Cột phải hai", 700, 140, 1100)]
    blocks = L.group_blocks(right + left, [(90, 90, 510, 180), (690, 90, 1110, 180)])
    assert [b[0].text for b in blocks] == ["Cột trái một", "Cột phải một"]
    # bảng không kẻ ô: 3 dòng × 2 cột
    rows = [line("Loài", 100, 300, 300), line("Sinh khối", 600, 300, 900),
            line("Đước", 100, 340, 300), line("12,5", 600, 340, 900),
            line("Mắm", 100, 380, 300), line("8,1", 600, 380, 900)]
    t = L.table_from_lines(rows, (90, 290, 910, 420))
    assert t is not None and len(t.xs) == 3 and len(t.ys) == 4
    texts = {(c.row, c.col): " ".join(ln.text for ln in c.lines) for c in t.cells}
    assert texts[(0, 0)] == "Loài" and texts[(1, 1)] == "12,5" and texts[(2, 0)] == "Mắm"


def test_analyze_image_with_fake_engine():
    pytest.importorskip("cv2")
    from PIL import Image, ImageDraw

    from pdfstudio.core import ocr_layout as L
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    for y in (200, 260, 320):
        d.rectangle((150, y, 1000, y + 30), fill="black")      # "dòng chữ"
    d.rectangle((150, 700, 700, 1100), fill=(40, 90, 40))      # "ảnh"
    seen = {}

    class Eng:
        def page(self, path, layout=True, cells=None):
            seen["size"] = Image.open(path).size
            return {"lines": [{"box": [150, y, 1000, y + 30], "text": f"Dòng số {i}", "conf": 97}
                              for i, y in enumerate((200, 260, 320))],
                    "regions": [{"label": "text", "score": 0.9, "box": [140, 190, 1010, 360]},
                                {"label": "image", "score": 0.9, "box": [150, 700, 700, 1100]}]}
    lay = L.analyze_image(img, 150, auto_rotate=False, deskew=False, engine=Eng())
    assert seen["size"] == (1240, 1754)
    text = " ".join(p.text for p in lay.items if isinstance(p, L.Para))
    assert "Dòng số 0" in text and "Dòng số 2" in text
    assert any(isinstance(f, L.Figure) and f.box == (150, 700, 700, 1100) for f in lay.items)


def test_fix_text_and_ink_box():
    pytest.importorskip("cv2")
    import numpy as np

    from pdfstudio.core import ocr_layout as L
    assert L.fix_text("Email: rungvang.tuvan(0gmail.com") == "Email: rungvang.tuvan@gmail.com"
    assert L.fix_text("rungvang,tuvan (Dgmail.com") == "rungvang,tuvan@gmail.com"
    assert L.fix_text("Ngày 10/2026") == "Ngày 10/2026"
    g = np.full((100, 200), 255, np.uint8)
    g[40:60, 30:150] = 0
    assert L.ink_box(g, (0, 20, 200, 80)) == (30, 40, 150, 60)
    assert L.ink_box(np.full((50, 50), 255, np.uint8), (0, 0, 50, 50)) is None


def test_engine_clips_lines_to_cells():
    sys.path.insert(0, str(ROOT / "ai_pack"))
    try:
        from pdfstudio_ai.engine import Engine
    finally:
        sys.path.remove(str(ROOT / "ai_pack"))
    cells = [(0, 0, 200, 50), (200, 0, 400, 50), (400, 0, 520, 50)]
    out = Engine.clip_to_cells([(10, 10, 500, 40), (600, 100, 700, 130)], cells)
    assert [(b, k) for b, _lim, k in out] == [((10, 10, 200, 40), 0), ((200, 10, 400, 40), 1),
                                              ((400, 10, 500, 40), 2), ((600, 100, 700, 130), None)]
    assert Engine.pad((100, 100, 200, 120), (95, 0, 300, 300))[0] == 98


def test_ai_cells_and_stamps():
    pytest.importorskip("cv2")
    from PIL import Image, ImageDraw

    from pdfstudio.core import ocr_layout as L
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    for x in (100, 300, 700):                                   # bảng 2 cột × 2 hàng
        d.line((x, 400, x, 560), fill="black", width=3)
    for y in (400, 480, 560):
        d.line((100, y, 700, y), fill="black", width=3)
    for x, y, t in ((140, 430, "1"), (350, 430, "Duoc"), (140, 510, "2"), (350, 510, "Mam")):
        d.text((x, y), t, fill="black")
    d.text((150, 160), "Email: a.b@gmail.com  " * 3, fill="black")   # dòng chữ ngoài bảng
    d.ellipse((800, 900, 1100, 1200), outline=(220, 30, 30), width=12)   # con dấu đỏ
    d.text((900, 1040), "RUNG VANG", fill=(220, 30, 30))

    class Eng:
        def page(self, path, layout=True, cells=None):
            assert cells and len(cells) == 4, cells
            idx = {tuple(c): i for i, c in enumerate(cells)}
            def k(x, y):
                return next(i for c, i in idx.items() if c[0] <= x <= c[2] and c[1] <= y <= c[3])
            return {"lines": [
                {"box": [135, 415, 155, 455], "text": "1", "conf": 99, "cell": k(140, 430)},
                {"box": [340, 415, 610, 455], "text": "Đước", "conf": 99, "cell": k(400, 430)},
                {"box": [135, 495, 155, 535], "text": "2", "conf": 99, "cell": k(140, 510)},
                {"box": [340, 495, 610, 535], "text": "Mắm", "conf": 99, "cell": k(400, 510)},
                {"box": [140, 140, 910, 190], "text": "Email: a.b(0gmail.com", "conf": 95},
                {"box": [880, 1030, 1000, 1060], "text": "TRINKING", "conf": 70}],
                "regions": []}
    lay = L.analyze_image(img, 150, auto_rotate=False, deskew=False, engine=Eng())
    t = next(it for it in lay.items if isinstance(it, L.Table))
    texts = {(c.row, c.col): " ".join(ln.text for ln in c.lines) for c in t.cells}
    assert texts == {(0, 0): "1", (0, 1): "Đước", (1, 0): "2", (1, 1): "Mắm"}
    paras = [p.text for p in lay.items if isinstance(p, L.Para)]
    assert paras == ["Email: a.b@gmail.com"]                     # chữ trong con dấu bị bỏ
    p = next(p for p in lay.items if isinstance(p, L.Para))
    assert p.box[1] >= 155 and p.box[3] <= 180                   # hộp thu về sát nét chữ


def test_ink_box_grow_keeps_diacritics_not_next_line():
    pytest.importorskip("cv2")
    import numpy as np

    from pdfstudio.core import ocr_layout as L
    g = np.full((300, 300), 255, np.uint8)
    g[100:130, 20:280] = 0          # thân chữ (hộp bộ dò)
    g[92:96, 50:60] = 0             # dấu thanh phía trên, cách 4 px
    g[130:138, 80:90] = 0           # chân chữ g, y
    g[40:70, 20:280] = 0            # dòng trên, cách xa
    assert L.ink_box(g, (10, 100, 290, 130)) == (20, 100, 280, 130)
    assert L.ink_box(g, (10, 100, 290, 130), grow=True) == (20, 92, 280, 138)


def test_split_overmerged_cell():
    from pdfstudio.core import ocr_layout as L

    def line(t, y):
        return L.Line([L.Word(t, (510, y, 600, y + 20), 95)])
    cells = [L.Cell(0, 0, 1, 1, (0, 0, 500, 50)), L.Cell(1, 0, 1, 1, (0, 50, 500, 100)),
             L.Cell(0, 1, 2, 1, (500, 0, 700, 100), [line("1.377", 15), line("1.098", 65)])]
    t = L.Table((0, 0, 700, 100), [0, 500, 700], [0, 50, 100], cells)
    L.split_overmerged(t)
    assert {(c.row, c.col, c.rowspan): c.text for c in t.cells if c.col == 1} == \
        {(0, 1, 1): "1.377", (1, 1, 1): "1.098"}
    # ô gộp thật: chữ nằm giữa khối → giữ nguyên
    merged = L.Cell(0, 1, 2, 1, (500, 0, 700, 100), [line("TỔNG", 30), line("CỘNG", 52)])
    t2 = L.Table((0, 0, 700, 100), [0, 500, 700], [0, 50, 100], cells[:2] + [merged])
    L.split_overmerged(t2)
    assert any(c.rowspan == 2 for c in t2.cells)


def test_ai_line_growth_capped_near_stamp():
    pytest.importorskip("cv2")
    import numpy as np

    from pdfstudio.core import ocr_layout as L
    g = np.full((400, 600), 255, np.uint8)
    g[200:230, 20:500] = 0                        # dòng chữ
    for y in range(150, 300, 3):                  # nét chữ ký/dấu dày đặc chạy qua dòng
        g[y, 300:340] = 0
    pairs = L._ai_lines({"lines": [{"box": [10, 200, 510, 230], "text": "Mọi thắc mắc", "conf": 90}]}, g)
    box = pairs[0][0].box
    assert box[3] - box[1] <= 48
