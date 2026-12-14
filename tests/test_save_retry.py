"""Lưu ghi đè khi file đích tạm thời bị khoá (Windows)."""
import pytest

pytest.importorskip("pymupdf")
from pdfstudio.core import document as d  # noqa: E402


def test_replace_retries_then_succeeds(tmp_path, monkeypatch):
    src, dst = tmp_path / "a.tmp", tmp_path / "b.pdf"
    src.write_bytes(b"new")
    dst.write_bytes(b"old")
    real, calls = d.os.replace, []

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real(a, b)
    monkeypatch.setattr(d.os, "replace", flaky)
    d._replace_with_retry(str(src), dst, delay=0)
    assert dst.read_bytes() == b"new" and len(calls) == 3


def test_replace_gives_clear_message(tmp_path, monkeypatch):
    def locked(a, b):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(d.os, "replace", locked)
    with pytest.raises(d.FileLockedError, match="Lưu thành"):
        d._replace_with_retry("x", tmp_path / "b.pdf", tries=2, delay=0)


def test_worker_source_does_not_keep_file_open(tmp_path):
    """Tiến trình vẽ mở tài liệu theo đường dẫn nhưng đọc hết vào bộ nhớ (không giữ file)."""
    import inspect
    from pdfstudio.core import render_worker
    src = inspect.getsource(render_worker)
    assert 'fitz.open(value)' not in src and 'fh.read()' in src
