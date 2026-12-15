# Gói OCR-AI cho PDF Studio

Bộ máy nhận dạng chữ bằng AI, **tải và cài riêng** khi người dùng cần (không nằm trong bộ cài
PDF Studio):

| Thành phần | Vai trò | Chạy trên |
|---|---|---|
| PaddleOCR `PP-OCRv5_server_det` | Dò các dòng chữ trên trang | CPU |
| PaddleOCR `PP-DocLayout-M` | Bố cục trang: văn bản, tiêu đề, bảng, hình, con dấu, đầu/chân trang | CPU |
| VietOCR `vgg_transformer` | Đọc từng dòng chữ tiếng Việt (đúng dấu hơn hẳn Tesseract) | GPU NVIDIA (gói GPU) hoặc CPU |

Phần dựng Word / Excel / PowerPoint / PDF có lớp chữ vẫn do PDF Studio đảm nhận (như OCR thường),
gói AI chỉ thay phần *nhận dạng*.

## Đóng gói (máy Windows 64-bit có Internet)

```
cd ai_pack
build_ai_pack.bat cpu
build_ai_pack.bat gpu
```

Mỗi lệnh tạo Python nhúng riêng trong `build_ai\<cpu|gpu>\PDFStudioAI`, cài thư viện, tải mô hình,
chạy thử ngoại tuyến rồi nén vào `dist_ai\`:

- `PDFStudio_AI_Pack_cpu_1.0.0.zip` (một tệp)
- `PDFStudio_AI_Pack_gpu_1.0.0.zip.001`, `.002`… (tệp lớn được chia phần ≤ 1,9 GB vì GitHub giới hạn 2 GB/tệp)
- `*.sha256.txt` (mã kiểm tra)

## Phát hành

Tạo **GitHub Release riêng**, tag `ai-v1.0.0`, tên `Gói OCR-AI 1.0.0`, **tích *Set as a
pre-release*** (để không bị coi là bản cập nhật PDF Studio), đính kèm mọi tệp trong `dist_ai\`.
PDF Studio tự tìm Release có tệp `PDFStudio_AI_Pack_<cpu|gpu>_*.zip*` mới nhất, tải, đối chiếu
SHA-256 do GitHub tính, ghép các phần, giải nén vào `%LOCALAPPDATA%\PDFStudio\ai`.

Máy không có Internet: chép tệp zip (hoặc các phần) sang, rồi trong PDF Studio chọn
*Công cụ ▸ Gói OCR-AI… ▸ Cài từ tệp…*.

## Giao tiếp

PDF Studio chạy `python\python.exe -m pdfstudio_ai.server --models models` trong thư mục gói và
trao đổi JSON từng dòng qua stdin/stdout (xem `pdfstudio_ai/server.py`). Thư viện AI không bao giờ
được nạp vào tiến trình PDF Studio.
