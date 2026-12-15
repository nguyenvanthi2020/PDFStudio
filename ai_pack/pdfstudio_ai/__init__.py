"""Gói OCR-AI của PDF Studio: PaddleOCR (dò dòng chữ, bố cục trang) + VietOCR (đọc chữ tiếng Việt).

Chạy như một tiến trình riêng, nói chuyện với PDF Studio qua stdin/stdout (mỗi dòng một JSON) –
xem server.py. Thư viện AI không bao giờ được nạp vào tiến trình PDF Studio.
"""

VERSION = "1.0.0"
PROTOCOL = 1
