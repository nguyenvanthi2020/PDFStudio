"""Lớp PdfDocument: mở/lưu, hiển thị, quản lý trang, hoàn tác/làm lại."""

from __future__ import annotations

import itertools
import os
import tempfile
import time
from pathlib import Path
from typing import Callable

import pymupdf as fitz  # PyMuPDF

from ..config import MAX_UNDO, UNDO_BUDGET_MB


class PasswordRequired(Exception):
    """Tài liệu có mật khẩu – cần gọi lại open() kèm password."""


_uids = itertools.count(1)


class FileLockedError(PermissionError):
    pass


def _replace_with_retry(tmp: str, target: Path, tries: int = 15, delay: float = 0.2) -> None:
    """os.replace, thử lại vài lần: trên Windows file đích có thể đang bị tiến trình khác
    (trình diệt virus, OneDrive, bản xem trước của Explorer…) giữ trong chốc lát."""
    for i in range(tries):
        try:
            os.replace(tmp, target)
            return
        except PermissionError as e:
            if i == tries - 1:
                raise FileLockedError(
                    f"File “{target.name}” đang được một chương trình khác mở (trình xem PDF, "
                    "trình duyệt, Word, khung xem trước của File Explorer…) nên không ghi đè "
                    "được. Đóng chương trình đó rồi Lưu lại, hoặc dùng Tệp ▸ Lưu thành… để lưu "
                    f"tên khác.\n\n({e})") from e
            time.sleep(delay)


class PdfDocument:
    """Bao bọc fitz.Document, thêm hoàn tác và lưu an toàn.

    File được đọc vào RAM nên không bị khoá trên Windows; nhờ vậy có thể
    lưu đè lên chính file đang mở.
    """

    def __init__(self) -> None:
        self.doc: fitz.Document | None = None
        self.path: Path | None = None
        self.modified = False
        self._modified_before_checkpoint = False
        self._password: str | None = None
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self._orig_bytes: bytes | None = None   # nội dung gốc – để lưu nguyên vẹn
        self.signed = False                     # tài liệu có chữ ký số
        # Gọi một lần ở lần sửa đầu tiên của tài liệu đã ký số (cảnh báo người dùng)
        self.on_first_signed_edit: Callable[[], None] | None = None
        self._signed_warned = False
        self.owner_access = True   # có toàn quyền (không mã hoá, hoặc đã nhập mật khẩu chủ)
        self.uid = next(_uids)     # đổi mỗi khi đối tượng tài liệu được thay (mở, hoàn tác…)
        self._view_only_dirty = False   # chỉ bật/tắt lớp → không coi là đã sửa

    # ------------------------------------------------------------------ mở/lưu
    def open(self, path: str | os.PathLike, password: str | None = None) -> None:
        data = Path(path).read_bytes()
        doc = fitz.open(stream=data, filetype="pdf")
        rc = 0
        if doc.needs_pass:
            rc = doc.authenticate(password) if password else 0
            if not rc:
                doc.close()
                raise PasswordRequired(str(path))
        self.close()
        # rc: 2 = mật khẩu người dùng, 4/6 = mật khẩu chủ (xem PyMuPDF authenticate)
        enc = bool((doc.metadata or {}).get("encryption")) or bool(doc.is_encrypted)
        self.owner_access = (not enc) or bool(rc & 4)
        self.doc = doc
        self.path = Path(path)
        self._password = password
        self._orig_bytes = data
        self.uid = next(_uids)
        self._view_only_dirty = False
        self.signed = _has_digital_signature(doc)
        self._signed_warned = False
        self.modified = False
        self._undo.clear()
        self._redo.clear()

    def new_from_doc(self, doc: fitz.Document, path: Path | None = None) -> None:
        self.close()
        self.doc = doc
        self.path = path
        self.uid = next(_uids)
        self.modified = path is None

    def close(self) -> None:
        if self.doc is not None:
            self.doc.close()
        self.doc = None
        self.path = None
        self.uid = next(_uids)
        self.modified = False
        self._view_only_dirty = False
        self._orig_bytes = None
        self.signed = False
        self.owner_access = True
        self._undo.clear()
        self._redo.clear()

    @property
    def is_open(self) -> bool:
        return self.doc is not None

    @property
    def page_count(self) -> int:
        return self.doc.page_count if self.doc else 0

    def save(self, path: str | os.PathLike | None = None) -> Path:
        """Lưu ra file tạm rồi thay thế – không làm hỏng file gốc nếu lỗi giữa chừng."""
        assert self.doc is not None
        target = Path(path) if path else self.path
        if target is None:
            raise ValueError("Chưa có đường dẫn lưu")
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(target.parent))
        os.close(fd)
        try:
            if not self.has_changes() and self._orig_bytes is not None:
                # Chưa sửa gì → ghi đúng từng byte gốc (giữ chữ ký số còn hiệu lực)
                Path(tmp).write_bytes(self._orig_bytes)
            else:
                self.doc.save(tmp, garbage=3, deflate=True, clean=False,
                              encryption=self._keep_encryption())
            _replace_with_retry(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        changed = self.has_changes()
        self.path = target
        if changed:
            self._orig_bytes = target.read_bytes()
            self.signed = _has_digital_signature(self.doc)
        self.modified = False
        self._view_only_dirty = False
        return target

    @property
    def encrypted(self) -> bool:
        if self.doc is None:
            return False
        return bool((self.doc.metadata or {}).get("encryption")) or bool(self.doc.is_encrypted)

    def _keep_encryption(self) -> int:
        """Lưu file đang mã hoá thì giữ nguyên mã hoá (không âm thầm gỡ mật khẩu)."""
        return fitz.PDF_ENCRYPT_KEEP if self.encrypted else fitz.PDF_ENCRYPT_NONE

    def _snapshot(self) -> bytes:
        return self.doc.tobytes(garbage=0, encryption=self._keep_encryption())

    def serialize(self) -> bytes:
        """Nội dung hiện tại (kể cả thay đổi chưa lưu), giữ nguyên mã hoá."""
        return self._snapshot()

    @property
    def password(self) -> str | None:
        return self._password

    @property
    def original_size(self) -> int | None:
        return len(self._orig_bytes) if self._orig_bytes is not None else None

    # ------------------------------------------------------------------ lớp (OCG)
    def set_layer_visible(self, number: int, on: bool) -> None:
        """Hiện/ẩn một lớp. Chỉ là thay đổi cách xem: không đánh dấu tài liệu đã sửa."""
        from .layers import set_visible

        was_changed = self.has_changes()
        set_visible(self.doc, number, on)
        if not was_changed:
            self._view_only_dirty = True

    def permitted(self, perm: int) -> bool:
        """Quyền theo cài đặt bảo mật của tác giả (in, sao chép, sửa, chú thích…)."""
        if self.doc is None:
            return False
        if self.owner_access:
            return True
        return bool(self.doc.permissions & perm)

    def unlock_owner(self, owner_password: str) -> bool:
        """Nhập mật khẩu chủ để có toàn quyền (gỡ giới hạn, gỡ bảo mật)."""
        if self.doc is None:
            return False
        rc = self.doc.authenticate(owner_password)
        if rc & 4:
            self.owner_access = True
            self._password = owner_password
            return True
        return False

    def has_changes(self) -> bool:
        """Có thay đổi so với nội dung đã mở/lưu – theo cờ của ứng dụng HOẶC của
        PyMuPDF (bắt cả những thay đổi không đi qua checkpoint)."""
        if self.modified:
            return True
        return bool(getattr(self.doc, "is_dirty", True)) and not self._view_only_dirty

    def export_temp_copy(self) -> str:
        """Ghi bản hiện tại (kể cả thay đổi chưa lưu) ra file tạm để chuyển đổi."""
        assert self.doc is not None
        fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix="pdfstudio_")
        os.close(fd)
        self.doc.save(tmp, garbage=1, deflate=True)
        return tmp

    def source_path_for_processing(self) -> tuple[str, bool]:
        """Trả về (đường dẫn, là_file_tạm). Dùng file gốc nếu chưa sửa gì."""
        if self.path and not self.has_changes() and self.path.exists() and not self.encrypted:
            return str(self.path), False
        return self.export_temp_copy(), True

    # --------------------------------------------------------------- hoàn tác
    def checkpoint(self) -> None:
        """Gọi trước mỗi thao tác làm thay đổi tài liệu."""
        assert self.doc is not None
        if self.signed and not self._signed_warned:
            self._signed_warned = True
            if self.on_first_signed_edit:
                self.on_first_signed_edit()
        self._modified_before_checkpoint = self.modified
        self._undo.append(self._snapshot())
        self._redo.clear()
        self._trim_history()
        self.modified = True
        self._view_only_dirty = False

    def _trim_history(self) -> None:
        """Giới hạn số bước và tổng bộ nhớ hoàn tác (file rất nặng chỉ giữ ít bước hơn)."""
        budget = UNDO_BUDGET_MB * 1024 * 1024
        while len(self._undo) > MAX_UNDO:
            self._undo.pop(0)
        while self._redo and sum(map(len, self._undo)) + sum(map(len, self._redo)) > budget:
            self._redo.pop(0)
        while len(self._undo) > 1 and sum(map(len, self._undo)) > budget:
            self._undo.pop(0)

    def discard_checkpoint(self) -> None:
        """Bỏ bản chụp vừa tạo khi thao tác không thay đổi gì (vd thay 0 chỗ)."""
        if self._undo:
            self._undo.pop()
        if not self._undo:
            self.modified = self._modified_before_checkpoint

    def _restore(self, data: bytes) -> None:
        old = self.doc
        self.doc = fitz.open(stream=data, filetype="pdf")
        if self.doc.needs_pass and self._password:
            self.doc.authenticate(self._password)
        if old is not None:
            old.close()
        self.uid = next(_uids)
        self.modified = True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo or self.doc is None:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        self._trim_history()
        return True

    def redo(self) -> bool:
        if not self._redo or self.doc is None:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        return True

    # ---------------------------------------------------------------- hiển thị
    def page(self, index: int) -> fitz.Page:
        assert self.doc is not None
        return self.doc[index]

    def page_size(self, index: int) -> tuple[float, float]:
        r = self.page(index).rect  # đã tính xoay trang
        return r.width, r.height

    def render(self, index: int, zoom: float, annots: bool = True) -> fitz.Pixmap:
        page = self.page(index)
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), annots=annots, alpha=False)

    # ------------------------------------------------------------ thao tác trang
    def rotate_pages(self, pages: list[int], degrees: int) -> None:
        self.checkpoint()
        for i in pages:
            p = self.page(i)
            p.set_rotation((p.rotation + degrees) % 360)

    def delete_pages(self, pages: list[int]) -> None:
        if len(set(pages)) >= self.page_count:
            raise ValueError("Không thể xoá toàn bộ trang của tài liệu")
        self.checkpoint()
        self.doc.delete_pages(sorted(set(pages)))

    def move_page(self, src: int, dst: int) -> None:
        """Di chuyển trang src tới vị trí dst (chỉ số sau khi di chuyển)."""
        if src == dst:
            return
        self.checkpoint()
        # fitz.move_page(pno, to): chèn TRƯỚC trang `to`; -1 = cuối tài liệu
        if dst >= self.page_count - 1:
            self.doc.move_page(src, -1)
        elif dst > src:
            self.doc.move_page(src, dst + 1)
        else:
            self.doc.move_page(src, dst)

    def move_pages(self, pages: list[int], target: int) -> list[int]:
        """Chuyển các trang `pages` (giữ thứ tự) tới chỗ chèn `target` (0…số trang, tính theo
        thứ tự cũ: chèn trước trang `target`). Trả về vị trí mới của các trang đã chuyển."""
        n = self.page_count
        sel = sorted({p for p in pages if 0 <= p < n})
        if not sel:
            return []
        rest = [p for p in range(n) if p not in sel]
        at = sum(1 for p in rest if p < target)          # chỗ chèn trong danh sách còn lại
        order = rest[:at] + sel + rest[at:]
        if order == list(range(n)):
            return sel
        self.checkpoint()
        self.doc.select(order)
        return list(range(at, at + len(sel)))

    def insert_blank_page(self, after: int) -> int:
        self.checkpoint()
        w, h = self.page_size(after) if self.page_count else fitz.paper_size("a4")
        self.doc.new_page(pno=after + 1, width=w, height=h)
        return after + 1

    def duplicate_page(self, index: int) -> None:
        self.checkpoint()
        self.doc.fullcopy_page(index, index + 1)

    def insert_pdf(self, path: str, at: int | None = None) -> int:
        """Chèn toàn bộ một file PDF khác vào sau trang `at` (mặc định: cuối)."""
        self.checkpoint()
        with fitz.open(path) as other:
            start = self.page_count if at is None else at + 1
            self.doc.insert_pdf(other, start_at=start)
            return other.page_count

    def extract_pages(self, pages: list[int], out_path: str) -> None:
        out = fitz.open()
        for i in pages:
            out.insert_pdf(self.doc, from_page=i, to_page=i)
        out.save(out_path, garbage=3, deflate=True)
        out.close()

    def split(self, groups: list[list[int]], out_dir: str, stem: str,
              progress: Callable[[int, int, str], None] | None = None) -> list[str]:
        out_dir_p = Path(out_dir)
        out_dir_p.mkdir(parents=True, exist_ok=True)
        files = []
        width = len(str(len(groups)))
        for n, grp in enumerate(groups, 1):
            name = out_dir_p / f"{stem}_phan{str(n).zfill(width)}.pdf"
            self.extract_pages(grp, str(name))
            files.append(str(name))
            if progress:
                progress(n, len(groups), name.name)
        return files


def _has_digital_signature(doc: fitz.Document) -> bool:
    """Có trường chữ ký số ĐÃ KÝ (có giá trị /V) trong tài liệu hay không."""
    try:
        if doc.get_sigflags() < 1:
            return False
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    if doc.xref_get_key(w.xref, "V")[0] != "null":
                        return True
    except Exception:  # noqa: BLE001
        return False
    return False


def merge_pdfs(paths: list[str], out_path: str,
               progress: Callable[[int, int, str], None] | None = None) -> None:
    """Gộp nhiều file PDF thành một, giữ mục lục (bookmark) của từng file."""
    out = fitz.open()
    toc: list[list] = []
    for n, p in enumerate(paths, 1):
        with fitz.open(p) as src:
            offset = out.page_count
            out.insert_pdf(src)
            toc.append([1, Path(p).stem, offset + 1])
            for lvl, title, page, *_ in src.get_toc(simple=False):
                toc.append([lvl + 1, title, page + offset if page > 0 else offset + 1])
        if progress:
            progress(n, len(paths), Path(p).name)
    try:
        out.set_toc(toc)
    except Exception:  # mục lục lỗi không được làm hỏng việc gộp
        pass
    out.save(out_path, garbage=3, deflate=True)
    out.close()
