"""PDF Studio – đọc, chỉnh sửa, ký, bảo mật, OCR, so sánh và chuyển đổi PDF sang Word/Excel."""

__version__ = "1.5.1"
APP_NAME = "PDF Studio"

AUTHOR_NAME = "Nguyễn Văn Thị"
AUTHOR_ORG = "Công ty Cổ phần thương mại công nghệ Xuân Mai Green"
AUTHOR_EMAIL = "thinguyen.xmg@xuanmaijsc.vn"
SOURCE_URL = "https://github.com/nguyenvanthi2020/PDFStudio"
LICENSE_NAME = "GNU Affero General Public License v3.0 (AGPL-3.0)"
LICENSE_URL = "https://www.gnu.org/licenses/agpl-3.0.html"
# Thư viện mã nguồn mở chính được dùng (tên, giấy phép)
THIRD_PARTY = [
    ("PyMuPDF", "AGPL-3.0"), ("Qt for Python – PySide6", "LGPL-3.0"),
    ("pdf2docx", "GPL-3.0"), ("pyHanko", "MIT"), ("cryptography", "Apache-2.0 / BSD"),
    ("Pillow", "MIT-CMU"), ("openpyxl", "MIT"), ("python-docx", "MIT"),
    ("pytesseract", "Apache-2.0"), ("Tesseract OCR (kèm trong bộ cài)", "Apache-2.0"),
    ("OpenCV", "Apache-2.0"),
    ("PaddleOCR, PaddlePaddle (gói OCR-AI cài riêng)", "Apache-2.0"),
    ("VietOCR, PyTorch (gói OCR-AI cài riêng)", "Apache-2.0 / BSD"),
]

AUTHOR_TEXT = (
    f"Ứng dụng được phát triển bởi {AUTHOR_NAME} ({AUTHOR_ORG}) và Trợ lý AI Claude. "
    "Mọi ý kiến đóng góp xin vui lòng liên hệ với tác giả theo địa chỉ Email: "
    f"{AUTHOR_EMAIL}"
)

FEATURES = [
    "Đọc, in, quản lý trang PDF; mở mượt file nặng, bản đồ nhiều lớp",
    "Sửa chữ trực tiếp như Word: font, cỡ, kiểu, màu, canh lề, giãn dòng",
    "Căn thẳng trang scan, xén trang, đổi khổ giấy",
    "OCR tiếng Việt giữ bảng, hình, định dạng; OCR-AI (CPU/GPU) tuỳ chọn",
    "Chuyển đổi PDF ⇄ Word, Excel, PowerPoint, ảnh",
    "Chữ ký hình ảnh, chữ ký số; bảo mật và che thông tin",
    "So sánh hai phiên bản; tự cập nhật từ GitHub",
]
