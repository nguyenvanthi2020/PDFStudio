"""Chữ ký số PDF chuẩn PAdES (pyHanko): ký bằng file .pfx/.p12 hoặc USB token (PKCS#11),
hình chữ ký hiển thị trên trang, dấu thời gian (TSA), và kiểm tra chữ ký trong tài liệu.

Khác với chữ ký hình ảnh (signatures.py), chữ ký số gắn mật mã với nội dung file:
mọi chỉnh sửa sau khi ký đều bị phát hiện khi kiểm tra.

pyHanko, PyMuPDF và python-pkcs11 được import khi cần, nên phần tạo hình
chữ ký và đọc chứng thư vẫn dùng/kiểm thử được độc lập.
"""

from __future__ import annotations

import os
import sys
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from PIL import Image, ImageDraw, ImageFont

from ..config import vietnamese_font

Progress = Callable[[int, int, str], None]
Cancelled = Callable[[], bool]

DEFAULT_TSA = "http://timestamp.digicert.com"
DEFAULT_BOX = (200.0, 75.0)     # cỡ khung chữ ký số mặc định (pt) khi chỉ bấm


class SigningError(RuntimeError):
    pass


# =============================================================== chứng thư
@dataclass
class CertInfo:
    subject_cn: str
    subject: str
    issuer_cn: str
    serial: str
    not_before: datetime
    not_after: datetime
    der: bytes = field(repr=False, default=b"")

    @property
    def valid_now(self) -> bool:
        now = datetime.now(timezone.utc)
        return self.not_before <= now <= self.not_after

    def summary(self) -> str:
        fmt = "%d/%m/%Y"
        state = "còn hiệu lực" if self.valid_now else "HẾT HIỆU LỰC / chưa có hiệu lực"
        return (f"Chủ thể: {self.subject_cn}\n"
                f"Đầy đủ: {self.subject}\n"
                f"Cấp bởi: {self.issuer_cn}\n"
                f"Số sê-ri: {self.serial}\n"
                f"Hiệu lực: {self.not_before.strftime(fmt)} – {self.not_after.strftime(fmt)} ({state})")


def _cn(name: x509.Name) -> str:
    attrs = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(attrs[0].value) if attrs else name.rfc4514_string()


def cert_info(cert: x509.Certificate) -> CertInfo:
    nb = getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before.replace(tzinfo=timezone.utc)
    na = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(tzinfo=timezone.utc)
    return CertInfo(
        subject_cn=_cn(cert.subject),
        subject=cert.subject.rfc4514_string(),
        issuer_cn=_cn(cert.issuer),
        serial=format(cert.serial_number, "X"),
        not_before=nb,
        not_after=na,
        der=cert.public_bytes(serialization.Encoding.DER),
    )


def cert_info_from_der(der: bytes) -> CertInfo:
    return cert_info(x509.load_der_x509_certificate(der))


def load_pfx_info(path: str | os.PathLike, password: str) -> CertInfo:
    """Đọc thông tin chứng thư trong file .pfx/.p12 (kiểm tra luôn mật khẩu)."""
    data = Path(path).read_bytes()
    try:
        key, cert, _extra = pkcs12.load_key_and_certificates(
            data, password.encode("utf-8") if password else None)
    except ValueError as e:
        raise SigningError("Sai mật khẩu hoặc file chứng thư không hợp lệ") from e
    if cert is None or key is None:
        raise SigningError("File không chứa cặp chứng thư + khoá bí mật")
    return cert_info(cert)


def make_test_certificate(out_pfx: str | os.PathLike, password: str, common_name: str,
                          organization: str = "", days: int = 365) -> CertInfo:
    """Tạo chứng thư TỰ KÝ để thử nghiệm (không có giá trị pháp lý)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, common_name),
             x509.NameAttribute(NameOID.COUNTRY_NAME, "VN")]
    if organization:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization))
    name = x509.Name(attrs)
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True,
                                     key_encipherment=False, data_encipherment=False,
                                     key_agreement=False, key_cert_sign=False, crl_sign=False,
                                     encipher_only=False, decipher_only=False), critical=True)
        .sign(key, hashes.SHA256())
    )
    data = pkcs12.serialize_key_and_certificates(
        common_name.encode("utf-8"), key, cert, None,
        serialization.BestAvailableEncryption(password.encode("utf-8")) if password
        else serialization.NoEncryption())
    Path(out_pfx).write_bytes(data)
    return cert_info(cert)


# ================================================================ USB token
_TOKEN_HINTS = ("vnpt", "viettel", "bkav", "fpt", "newca", "misa", "easyca", "safe-ca",
                "safeca", "cmc", "vina", "smartsign", "ca2", "nacencomm", "efy", "trustca",
                "etpkcs11", "eps2003", "shuttle", "pkcs11", "ngca", "ftca")


def find_pkcs11_libraries() -> list[str]:
    """Gợi ý các thư viện PKCS#11 (.dll) của USB token đã cài trên máy.

    Chỉ dò theo tên file thường gặp; nếu không thấy, người dùng tự chọn file
    .dll trong thư mục cài đặt phần mềm token.
    """
    if not sys.platform.startswith("win"):
        cands = [Path("/usr/lib"), Path("/usr/local/lib"), Path("/usr/lib/x86_64-linux-gnu")]
        exts = (".so",)
    else:
        win = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        cands = [win / "System32", win / "SysWOW64"]
        exts = (".dll",)
    found: list[str] = []
    for folder in cands:
        try:
            for f in folder.iterdir():
                n = f.name.lower()
                if n.endswith(exts) and any(h in n for h in _TOKEN_HINTS) and f.is_file():
                    found.append(str(f))
        except OSError:
            continue
    # SysWOW64 chứa bản 32-bit – Python 64-bit không nạp được, xếp xuống cuối
    return sorted(set(found), key=lambda p: ("syswow64" in p.lower(), p.lower()))


@dataclass
class TokenCert:
    slot_no: int
    token_label: str
    cert_id: bytes
    cert_label: str
    info: CertInfo


def list_token_certificates(lib_path: str, pin: str | None = None) -> list[TokenCert]:
    """Liệt kê chứng thư trên các token đang cắm (không cần PIN với đa số token)."""
    try:
        import pkcs11
        from pkcs11 import Attribute, ObjectClass
    except ImportError as e:
        raise SigningError("Chưa cài python-pkcs11: pip install python-pkcs11") from e
    try:
        lib = pkcs11.lib(lib_path)
    except Exception as e:  # noqa: BLE001
        raise SigningError(f"Không nạp được thư viện token:\n{lib_path}\n{e}\n\n"
                           "Lưu ý: cần bản .dll 64-bit (thường nằm trong System32).") from e
    out: list[TokenCert] = []
    slots = lib.get_slots(token_present=True)
    if not slots:
        raise SigningError("Không thấy USB token nào đang cắm vào máy.")
    for slot_no, slot in enumerate(lib.get_slots(token_present=True)):
        token = slot.get_token()
        try:
            session = token.open(user_pin=pin) if pin else token.open()
        except Exception as e:  # noqa: BLE001
            raise SigningError(f"Không đọc được token \"{token.label.strip()}\": {e}\n"
                               "Một số token cần nhập PIN để xem chứng thư.") from e
        with session:
            for obj in session.get_objects({Attribute.CLASS: ObjectClass.CERTIFICATE}):
                try:
                    der = bytes(obj[Attribute.VALUE])
                    info = cert_info_from_der(der)
                except Exception:  # noqa: BLE001
                    continue
                try:
                    cid = bytes(obj[Attribute.ID])
                except Exception:  # noqa: BLE001
                    cid = b""
                try:
                    label = str(obj[Attribute.LABEL])
                except Exception:  # noqa: BLE001
                    label = info.subject_cn
                out.append(TokenCert(slot_no, token.label.strip(), cid, label, info))
    # chứng thư người dùng (không phải CA) và còn hiệu lực lên đầu
    out.sort(key=lambda t: (not t.info.valid_now, t.info.subject_cn == t.info.issuer_cn))
    return out


# ============================================================ hình hiển thị
@dataclass
class Appearance:
    visible: bool = True
    image_path: str | None = None        # ảnh chữ ký tay (PNG) – có thể bỏ trống
    show_name: bool = True
    show_date: bool = True
    show_reason: bool = True
    show_location: bool = False
    extra_text: str = ""                 # dòng thêm, vd chức vụ
    color: tuple[int, int, int] = (200, 20, 20)


def build_appearance_image(app: Appearance, box_w: float, box_h: float,
                           signer: str, when: datetime, reason: str = "",
                           location: str = "", scale: float = 4.0) -> Image.Image:
    """Dựng ảnh hiển thị của chữ ký số (ảnh chữ ký bên trái, thông tin bên phải)."""
    W, H = max(int(box_w * scale), 40), max(int(box_h * scale), 20)
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)

    lines = []
    if app.show_name and signer:
        lines.append(f"Ký bởi: {signer}")
    if app.show_date:
        lines.append(f"Ngày ký: {when.strftime('%d/%m/%Y %H:%M:%S')}")
    if app.show_reason and reason:
        lines.append(f"Lý do: {reason}")
    if app.show_location and location:
        lines.append(f"Nơi ký: {location}")
    if app.extra_text.strip():
        lines.extend(app.extra_text.strip().splitlines())

    pad = int(2 * scale)
    text_x0 = pad
    if app.image_path and Path(app.image_path).is_file():
        sig = Image.open(app.image_path).convert("RGBA")
        area_w = int(W * (0.45 if lines else 1.0)) - 2 * pad
        area_h = H - 2 * pad
        k = min(max(area_w, 1) / sig.width, max(area_h, 1) / sig.height)
        sig = sig.resize((max(1, int(sig.width * k)), max(1, int(sig.height * k))), Image.LANCZOS)
        img.alpha_composite(sig, (pad + (area_w - sig.width) // 2, (H - sig.height) // 2))
        text_x0 = pad + area_w + pad

    if lines:
        font_path = vietnamese_font()
        bold_path = vietnamese_font(bold=True)
        avail_w, avail_h = W - text_x0 - pad, H - 2 * pad

        def load(path, size):
            if path:
                return ImageFont.truetype(path, size)
            return ImageFont.load_default(size)

        size = int(11 * scale)
        while size > 4:
            fonts = [load(bold_path if i == 0 and app.show_name else font_path, size)
                     for i in range(len(lines))]
            heights = [f.getbbox("ÀẶgy")[3] - f.getbbox("ÀẶgy")[1] for f in fonts]
            widths = [draw.textlength(t, font=f) for t, f in zip(lines, fonts)]
            total_h = sum(heights) + (len(lines) - 1) * size * 0.25
            if max(widths) <= avail_w and total_h <= avail_h:
                break
            size -= 1
        y = pad + (avail_h - total_h) / 2
        for t, f, h in zip(lines, fonts, heights):
            draw.text((text_x0, y - f.getbbox("ÀẶgy")[1]), t, font=f, fill=app.color + (255,))
            y += h + size * 0.25
    return img


# ===================================================================== ký
@dataclass
class SignerSpec:
    kind: str                       # "pfx" | "pkcs11"
    pfx_path: str = ""
    password: str = ""              # mật khẩu .pfx hoặc PIN token (không lưu xuống đĩa)
    lib_path: str = ""
    token_label: str = ""
    cert_id: bytes = b""
    cert_label: str = ""
    signer_name: str = ""           # tên hiển thị (CN chứng thư)


@dataclass
class SignOptions:
    page: int = 0
    rect: tuple[float, float, float, float] | None = None   # toạ độ PyMuPDF (chưa xoay)
    appearance: Appearance = field(default_factory=Appearance)
    reason: str = ""
    location: str = ""
    contact: str = ""
    tsa_url: str = ""
    field_name: str = ""


def fitz_rect_to_pdf_box(page, rect) -> tuple[float, float, float, float]:
    """Toạ độ PyMuPDF (gốc trên-trái) → toạ độ PDF (gốc dưới-trái) cho pyHanko."""
    import pymupdf as fitz
    r = fitz.Rect(rect) * ~page.transformation_matrix
    r.normalize()
    return (round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2))


def existing_signature_fields(path: str) -> list[str]:
    import pymupdf as fitz
    names = []
    with fitz.open(path) as doc:
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                    names.append(w.field_name)
    return names


def is_signed(path: str) -> bool:
    import pymupdf as fitz
    with fitz.open(path) as doc:
        return doc.get_sigflags() >= 1 and bool(existing_signature_fields(path))


def _make_signer(spec: SignerSpec):
    from pyhanko.sign import signers
    if spec.kind == "pfx":
        try:
            load_pfx_info(spec.pfx_path, spec.password)   # báo lỗi mật khẩu rõ ràng
        except SigningError:
            raise
        s = signers.SimpleSigner.load_pkcs12(
            pfx_file=spec.pfx_path,
            passphrase=spec.password.encode("utf-8") if spec.password else None)
        if s is None:
            raise SigningError("Không đọc được chứng thư từ file .pfx/.p12")
        return s, None
    if spec.kind == "pkcs11":
        from pyhanko.sign import pkcs11 as sp11
        pin = spec.password or getattr(sp11, "PROTECTED_AUTH", None)
        try:
            try:
                session = sp11.open_pkcs11_session(
                    lib_location=spec.lib_path, token_label=spec.token_label or None,
                    user_pin=pin)
            except TypeError:   # pyHanko mới dùng token_criteria thay cho token_label
                from pyhanko.config.pkcs11 import TokenCriteria
                session = sp11.open_pkcs11_session(
                    lib_location=spec.lib_path,
                    token_criteria=TokenCriteria(label=spec.token_label or None),
                    user_pin=pin)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "PIN" in msg.upper():
                raise SigningError("Mã PIN không đúng hoặc token đã bị khoá.") from e
            raise SigningError(f"Không mở được phiên làm việc với token: {e}") from e
        kw = {"cert_id": spec.cert_id, "key_id": spec.cert_id} if spec.cert_id else \
             {"cert_label": spec.cert_label, "key_label": spec.cert_label}
        signer = sp11.PKCS11Signer(session, **kw)
        return signer, session
    raise SigningError(f"Loại ký không hỗ trợ: {spec.kind}")


def sign_pdf(src: str, dst: str, spec: SignerSpec, opts: SignOptions,
             progress: Progress | None = None,
             cancelled: Cancelled | None = None) -> str:
    """Ký số file `src`, ghi ra `dst` (ký kiểu gia tăng – giữ nguyên chữ ký có sẵn)."""
    try:
        from pyhanko.pdf_utils.images import PdfImage
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
        from pyhanko.sign import fields, signers
        from pyhanko.sign.timestamps import HTTPTimeStamper
        from pyhanko.stamp import StaticStampStyle
    except ImportError as e:
        raise SigningError("Chưa cài pyHanko: pip install \"pyhanko[pkcs11]\"") from e
    import pymupdf as fitz

    def step(i: int, msg: str) -> None:
        if progress:
            progress(i, 4, msg)
        if cancelled and cancelled():
            raise InterruptedError("Đã huỷ")

    step(0, "Đang mở chứng thư / token…")
    signer, session = _make_signer(spec)
    try:
        signer_name = spec.signer_name
        if not signer_name:
            try:
                signer_name = signer.signing_cert.subject.native.get("common_name", "")
            except Exception:  # noqa: BLE001
                signer_name = ""

        # Tên trường duy nhất (kể cả với chữ ký ẩn không có widget trên trang)
        existing = set(existing_signature_fields(src))
        name = opts.field_name or f"ChuKySo_{datetime.now():%Y%m%d_%H%M%S}_{os.urandom(2).hex()}"
        if name in existing:
            name += "_" + os.urandom(3).hex()

        step(1, "Đang chuẩn bị hình chữ ký…")
        style = None
        if opts.appearance.visible and opts.rect is not None:
            with fitz.open(src) as d:
                page = d[opts.page]
                box = fitz_rect_to_pdf_box(page, opts.rect)
            w, h = box[2] - box[0], box[3] - box[1]
            img = build_appearance_image(opts.appearance, w, h, signer_name,
                                         datetime.now(), opts.reason, opts.location)
            style = StaticStampStyle(background=PdfImage(img), border_width=0,
                                     background_opacity=1.0)
            field_spec = fields.SigFieldSpec(sig_field_name=name, on_page=opts.page, box=box)
        else:
            field_spec = fields.SigFieldSpec(sig_field_name=name)   # chữ ký ẩn

        meta = signers.PdfSignatureMetadata(
            field_name=name,
            reason=opts.reason or None,
            location=opts.location or None,
            contact_info=opts.contact or None,
            md_algorithm="sha256",
            subfilter=fields.SigSeedSubFilter.PADES,
        )
        timestamper = HTTPTimeStamper(opts.tsa_url) if opts.tsa_url else None
        pdf_signer = signers.PdfSigner(meta, signer=signer, timestamper=timestamper,
                                       stamp_style=style, new_field_spec=field_spec)

        step(2, "Đang ký (token có thể yêu cầu nhập PIN)…")
        tmp = dst + ".part"
        try:
            with open(src, "rb") as inf:
                w = IncrementalPdfFileWriter(inf, strict=False)
                with open(tmp, "wb") as outf:
                    pdf_signer.sign_pdf(w, output=outf)
            os.replace(tmp, dst)
        except Exception as e:  # noqa: BLE001
            if os.path.exists(tmp):
                os.remove(tmp)
            msg = str(e)
            if opts.tsa_url and ("timestamp" in msg.lower() or "http" in msg.lower()):
                raise SigningError(f"Không lấy được dấu thời gian từ {opts.tsa_url}.\n"
                                   "Kiểm tra kết nối mạng hoặc bỏ chọn dấu thời gian.\n\n"
                                   f"Chi tiết: {msg}") from e
            raise SigningError(f"Ký số thất bại: {msg}") from e
        step(4, "Xong")
        return dst
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass


# ============================================================= kiểm tra
@dataclass
class SignatureStatus:
    field_name: str
    signer: str
    issuer: str
    signing_time: str
    intact: bool            # nội dung đã ký không bị thay đổi
    valid: bool             # chữ ký mật mã hợp lệ
    trusted: bool           # chuỗi chứng thư tới CA gốc tin cậy
    covers_whole_file: bool
    modified_after: str     # mô tả thay đổi sau khi ký
    timestamped: bool
    details: str
    page: int | None = None
    rect: tuple | None = None

    @property
    def verdict(self) -> str:
        if not (self.intact and self.valid):
            return "KHÔNG HỢP LỆ – nội dung đã bị sửa hoặc chữ ký hỏng"
        if not self.covers_whole_file and self.modified_after:
            return f"Hợp lệ, nhưng tài liệu có thay đổi sau khi ký ({self.modified_after})"
        if not self.trusted:
            return "Hợp lệ về nội dung, nhưng chứng thư CHƯA được xác minh tin cậy"
        return "Hợp lệ và tin cậy"

    @property
    def level(self) -> str:
        """ok | warn | bad – để tô màu."""
        if not (self.intact and self.valid):
            return "bad"
        if not self.trusted or (not self.covers_whole_file and self.modified_after):
            return "warn"
        return "ok"


def _load_roots(folder: str | None) -> list:
    if not folder or not Path(folder).is_dir():
        return []
    from asn1crypto import pem
    from asn1crypto import x509 as ax509
    roots = []
    for f in Path(folder).iterdir():
        if f.suffix.lower() not in (".cer", ".crt", ".pem", ".der"):
            continue
        data = f.read_bytes()
        try:
            if pem.detect(data):
                for _t, _h, der in pem.unarmor(data, multiple=True):
                    roots.append(ax509.Certificate.load(der))
            else:
                roots.append(ax509.Certificate.load(data))
        except Exception:  # noqa: BLE001
            continue
    return roots


def _sig_widget_positions(path: str) -> dict[str, tuple[int, tuple]]:
    import pymupdf as fitz
    pos = {}
    with fitz.open(path) as doc:
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE and not w.rect.is_empty:
                    pos[w.field_name] = (page.number, tuple(w.rect))
    return pos


def verify_pdf(path: str, trust_roots_dir: str | None = None, allow_fetching: bool = True,
               progress: Progress | None = None,
               cancelled: Cancelled | None = None) -> list[SignatureStatus]:
    """Kiểm tra mọi chữ ký số trong file."""
    try:
        from pyhanko.pdf_utils.reader import PdfFileReader
        from pyhanko.sign.validation import validate_pdf_signature
        from pyhanko_certvalidator import ValidationContext
    except ImportError as e:
        raise SigningError("Chưa cài pyHanko: pip install \"pyhanko[pkcs11]\"") from e

    roots = _load_roots(trust_roots_dir)
    positions = _sig_widget_positions(path)
    results: list[SignatureStatus] = []
    with open(path, "rb") as f:
        reader = PdfFileReader(f, strict=False)
        sigs = list(reader.embedded_signatures)
        for i, emb in enumerate(sigs):
            if progress:
                progress(i, len(sigs), f"Kiểm tra chữ ký {i + 1}/{len(sigs)}")
            if cancelled and cancelled():
                raise InterruptedError("Đã huỷ")
            try:
                with warnings.catch_warnings():
                    # pyHanko cảnh báo việc dùng kho chứng thư gốc của Windows – vẫn cần
                    # để nhận các CA đã cài cùng phần mềm token
                    warnings.simplefilter("ignore", DeprecationWarning)
                    vc = ValidationContext(extra_trust_roots=roots, allow_fetching=allow_fetching)
                    st = validate_pdf_signature(emb, signer_validation_context=vc)
            except Exception as e:  # noqa: BLE001
                results.append(SignatureStatus(
                    emb.field_name, "?", "?", "", False, False, False, False, "",
                    False, f"Lỗi khi kiểm tra: {e}"))
                continue
            cert = st.signing_cert
            try:
                signer = cert.subject.native.get("common_name") or cert.subject.human_friendly
                issuer = cert.issuer.native.get("common_name") or cert.issuer.human_friendly
            except Exception:  # noqa: BLE001
                signer = issuer = "?"
            when = st.signer_reported_dt
            ts = getattr(st, "timestamp_validity", None)
            if ts is not None and getattr(ts, "timestamp", None):
                when = ts.timestamp
            when_s = when.astimezone().strftime("%d/%m/%Y %H:%M:%S") if when else "(không rõ)"
            cov = str(getattr(st, "coverage", ""))
            whole = cov.endswith("ENTIRE_FILE")
            mod = getattr(st, "modification_level", None)
            mod_s = ""
            if mod is not None and not mod.name.endswith("NONE"):
                mod_s = {"LTA_UPDATES": "chỉ bổ sung thông tin xác thực",
                         "FORM_FILLING": "điền biểu mẫu / thêm chữ ký",
                         "ANNOTATIONS": "thêm chú thích",
                         "OTHER": "thay đổi nội dung khác"}.get(mod.name, mod.name)
            try:
                details = st.pretty_print_details()
            except Exception:  # noqa: BLE001
                details = str(st)
            page, rect = positions.get(emb.field_name, (None, None))
            results.append(SignatureStatus(
                field_name=emb.field_name, signer=str(signer), issuer=str(issuer),
                signing_time=when_s, intact=bool(st.intact), valid=bool(st.valid),
                trusted=bool(st.trusted), covers_whole_file=whole, modified_after=mod_s,
                timestamped=ts is not None, details=details, page=page, rect=rect))
    return results
