"""PDF Studio – đọc, chỉnh sửa, ký, bảo mật, OCR, so sánh và chuyển đổi PDF sang Word/Excel."""

__version__ = "1.4.0"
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
    "Đọc PDF: cuộn liên tục, thu phóng, hình thu nhỏ, tìm kiếm",
    "Đọc kiểu lật trang như quyển sách (một hoặc hai trang)",
    "Khung Mục lục (dấu trang) để điều hướng; dò tiêu đề khi tài liệu chưa có mục lục",
    "Mở mượt file nặng (bản đồ khổ lớn): vẽ trang ở tiến trình riêng, không treo máy",
    "Lớp nội dung (OCG): xem và bật/tắt từng lớp của bản đồ PDF",
    "Tự kiểm tra và cập nhật phiên bản mới từ GitHub",
    "Quản lý trang: xoay, xoá, chèn, sắp xếp, trích, gộp, tách",
    "Chú thích: tô sáng, gạch chân, ghi chú, chèn chữ, vẽ tay",
    "Sửa chữ có sẵn; tìm và thay thế",
    "Chữ ký hình ảnh và chữ ký số PAdES (file .pfx hoặc USB token)",
    "Bảo mật: mật khẩu AES-256; chống in, sao chép, chỉnh sửa; dấu bản quyền; che thông tin",
    "In và xem trước khi in; máy in ảo PDF Studio Printer",
    "Nhiều tài liệu trong một cửa sổ (thẻ); mở file PDF bằng nhấp đúp; tệp mở gần đây",
    "OCR tiếng Việt giữ cấu trúc: bảng (ô gộp), hình, dấu, chữ ký, cỡ chữ, chữ đậm → Word, Excel, PowerPoint",
    "OCR-AI (PaddleOCR + VietOCR) chính xác hơn, chạy CPU hoặc GPU NVIDIA – gói tải và cài riêng khi cần",
    "So sánh hai phiên bản",
    "Chuyển PDF sang Word, Excel, PowerPoint, ảnh, văn bản",
    "Tạo PDF từ Word, Excel, PowerPoint, ảnh, văn bản",
]
