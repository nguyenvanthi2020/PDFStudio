# PDF Studio

Ứng dụng desktop (Python + PySide6) để **đọc, chỉnh sửa, OCR, so sánh** PDF và **chuyển sang Word, Excel**, **tạo PDF từ Word, Excel, PowerPoint, ảnh**, hỗ trợ đầy đủ tiếng Việt.

## Tính năng

| Nhóm | Chức năng |
|---|---|
| Nhiều tài liệu | Mỗi file một thẻ trong cùng cửa sổ; trang bắt đầu và menu *Tệp mở gần đây* (mở lại, bỏ tệp đã mất, xoá danh sách); mở lại thẻ vừa đóng (Ctrl+Shift+T); nhấp đúp file PDF trong Windows mở vào cửa sổ đang chạy; đặt làm ứng dụng mặc định cho PDF |
| File nặng | Vẽ trang ở tiến trình riêng nên cửa sổ không bao giờ treo; trang khổ lớn hiện ngay ảnh xem trước rồi vẽ nét theo từng ô ở vùng đang nhìn; hình thu nhỏ chỉ vẽ trang đang thấy; tìm kiếm tài liệu dài có nút Huỷ; giới hạn bộ nhớ hoàn tác và bộ nhớ in |
| Lớp (OCG) | Bảng *Lớp* liệt kê các lớp nội dung của bản đồ PDF (ArcGIS, QGIS, MapInfo, AutoCAD…) theo đúng nhóm lồng nhau; bật/tắt từng lớp hoặc tất cả; không bị coi là chỉnh sửa tài liệu |
| Đọc | Đọc kiểu lật trang như quyển sách (F5: hai trang có gáy hoặc một trang, hiệu ứng lật, toàn màn hình); khung *Mục lục* điều hướng theo dấu trang (tô mục đang đọc, tìm không dấu; tài liệu chưa có mục lục thì *Dò tiêu đề* rồi *Lưu thành dấu trang*); cuộn liên tục, phóng to/thu nhỏ (Ctrl + lăn chuột, hoặc gõ tỉ lệ % tuỳ ý trên thanh công cụ / thanh trạng thái), vừa chiều rộng/vừa trang, hình thu nhỏ, tìm kiếm, mở file có mật khẩu, kéo thả file vào cửa sổ |
| Quản lý trang | Xoay, xoá, chèn trang trắng, nhân đôi, kéo thả sắp xếp, trích trang, chèn PDF khác, gộp nhiều file (giữ mục lục), tách theo nhóm hoặc theo số trang; **công cụ Chọn trang** (P): chọn nhiều trang ngay trên khung xem, kéo thả để đổi thứ tự (cả nhóm trang); thu nhỏ thì trang tự **xếp lưới**; **kéo thả tệp PDF khác vào khung xem để ghép** đúng chỗ thả (giữa hai trang, hoặc sau trang dưới con trỏ), thả vào khung Trang thì mở ở thẻ mới; **căn thẳng trang scan bị nghiêng** (tự nhận góc từng trang hoặc chỉnh tay có lưới canh, giữ chữ và nét vector); **xén trang** bằng kéo khung, **tự xén lề trắng / viền đen**, bỏ xén; **đổi khổ giấy** (A3/A4/A5/B5/Letter/Legal, đứng/ngang, co giãn vừa khổ) |
| Chú thích | Tô sáng, gạch chân, gạch ngang (bám theo chữ), ghi chú, khung chữ nhật, vẽ tay, chèn chữ tiếng Việt, xoá chú thích |
| Chữ ký | Thư viện chữ ký: vẽ tay, nhập từ ảnh chụp/scan (tự xoá nền) hoặc gõ tên; chèn bằng một cú bấm hoặc kéo khung; xoá chữ ký đã chèn; đổi tên, xoá chữ ký trong thư viện |
| Chữ ký số | Ký số chuẩn PAdES bằng file chứng thư (.pfx/.p12) hoặc USB token (PKCS#11); chữ ký hiển thị (ảnh chữ ký + tên, ngày giờ, lý do) hoặc ẩn; dấu thời gian TSA; ký nhiều người nối tiếp; kiểm tra chữ ký số trong file |
| In | Máy in ảo **PDF Studio Printer**: in từ Word, Excel, trình duyệt, AutoCAD… ra PDF mở ngay trong PDF Studio (*Tệp ▸ Máy in PDF Studio Printer…* hoặc tuỳ chọn trong bộ cài). Hộp thoại In riêng có xem trước trực tiếp: chọn máy in, trang (vd 1-3, 5), số bản, sắp bộ, khổ giấy, hướng, vừa khổ/kích thước thật, màu/đen trắng, in hai mặt; vẫn mở được hộp thoại in của Windows |
| Bảo mật | Mật khẩu mở file và giới hạn quyền (AES-256), mức bảo vệ nhanh: chống in / chống sao chép / chống chỉnh sửa / chỉ xem, dấu bản quyền (watermark), chuyển trang thành ảnh, gỡ bảo mật bằng mật khẩu chủ, che thông tin vĩnh viễn (vùng chọn, cụm từ, mẫu email/điện thoại/CCCD), xoá thông tin ẩn, xem trạng thái bảo mật |
| Sửa chữ | **Sửa trực tiếp trên trang như Word** (Ctrl+E): bấm vào đoạn chữ là gõ sửa ngay tại chỗ, bấm chỗ trống để thêm chữ, Enter xuống dòng; kéo chuột bôi đen để sao chép (Ctrl+C), xoá (Delete) hoặc đổi font/cỡ/đậm/nghiêng/màu; thanh định dạng nổi; tìm và thay thế trên toàn tài liệu |
| Font chữ | Chọn trong các font có đủ dấu tiếng Việt cài trên máy: font mặc định của ứng dụng (*Sửa ▸ Font chữ mặc định…*), font cho chữ thêm/sửa, đổi font chữ có sẵn, font của tệp Word/Excel/PowerPoint do OCR tạo |
| OCR | Tesseract tiếng Việt kèm sẵn. **PDF có lớp chữ**: giữ nguyên trang gốc, chỉ thêm lớp chữ ẩn; trang scan nằm ngang/ngược tự nhận hướng. **Word / Excel / PowerPoint / TXT giữ cấu trúc**: tự xoay, chỉnh nghiêng, nhận bảng kẻ ô (cả ô gộp), hình, con dấu và chữ ký màu, đoạn văn với cỡ chữ, chữ đậm, căn lề, thụt dòng; Word có hai kiểu *văn bản sửa được* và *giữ bố cục trang*; Excel mỗi bảng một sheet, số 1.234.567 thành số |
| OCR-AI | Bộ máy nhận dạng **PaddleOCR + VietOCR** (tuỳ chọn, cạnh Tesseract): đọc tiếng Việt đúng dấu hơn với bản scan mờ, nghiêng, chữ nhỏ; nhận bố cục trang (bảng không kẻ ô, hình, con dấu). Gói AI **tải và cài riêng** khi cần (*Công cụ ▸ Gói OCR-AI…*): bản CPU, hoặc bản GPU cho card NVIDIA nhanh hơn nhiều lần |
| So sánh | So hai bản theo dòng rồi theo từ, hiển thị song song có cuộn đồng bộ, tô đỏ/xanh chỗ khác, xuất báo cáo HTML và PDF đã tô màu |
| Tạo PDF | Từ Word, Excel, PowerPoint (qua Microsoft Office hoặc LibreOffice nếu có; .docx/.xlsx/.csv còn có cách đơn giản có sẵn), ảnh (JPG/PNG/TIFF nhiều trang/WebP…, tự xoay theo EXIF, chọn khổ giấy/lề) và .txt; gộp thành một PDF có dấu trang hoặc mỗi tệp một PDF; kéo thả tệp vào cửa sổ |
| Chuyển đổi | Từ PDF sang PowerPoint (.pptx: sửa được chữ hoặc giữ nguyên hình thức), Word (.docx, giữ bố cục qua pdf2docx), Excel (.xlsx: nhận bảng tự động, tự đổi số kiểu VN `1.234,5`), ảnh PNG/JPG, văn bản .txt |
| An toàn | Hoàn tác/làm lại 20 bước, lưu qua file tạm (không làm hỏng file gốc nếu lỗi), tác vụ nặng chạy nền có nút Huỷ |

## Cài đặt (Windows)

Trong **PowerShell**:

```powershell
cd PDFStudio
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Nếu PowerShell báo *running scripts is disabled*, chạy một lần `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Cần Python 3.10 trở lên.

### Tesseract cho OCR

Người dùng bộ cài **không cần cài gì thêm**: bộ cài đã kèm Tesseract và gói tiếng Việt (thành phần *Cài kèm nhận dạng chữ OCR tiếng Việt*, chọn sẵn). Chỉ cần cài Tesseract khi chạy từ mã nguồn, và trên **máy đóng gói** (để `build_exe.bat` chép vào bộ cài):

1. Tải bộ cài từ https://github.com/UB-Mannheim/tesseract/wiki
2. Khi cài, ở mục *Additional language data*, tích **Vietnamese**.
3. Giữ đường dẫn mặc định `C:\Program Files\Tesseract-OCR\`, ứng dụng sẽ tự tìm thấy. Nếu cài chỗ khác, đặt biến môi trường `TESSERACT_CMD` trỏ tới `tesseract.exe`.

### Gói OCR-AI (tuỳ chọn)

Không nằm trong bộ cài. Người dùng mở *Công cụ ▸ Gói OCR-AI…* để tải gói CPU (~650 MB) hoặc GPU NVIDIA (~3 GB), hoặc *Cài từ tệp…* khi máy không có mạng; gói được cài vào `%LOCALAPPDATA%\PDFStudio\ai`. Sau đó chọn *Bộ máy nhận dạng: OCR-AI* trong hộp thoại OCR. Cách đóng gói và phát hành gói (GitHub Release riêng, tag `ai-v1.0.0`, đánh dấu *Pre-release*): xem [`ai_pack/README.md`](ai_pack/README.md).

### Bộ cài đặt (khuyên dùng để phân phối)

1. Cài [Inno Setup 6](https://jrsoftware.org/isdl.php).
2. Trong PowerShell (venv đã kích hoạt): `.\build_installer.bat`
3. Kết quả: `dist_installer\PDFStudio_Setup_1.5.1.exe` – cài vào Program Files (hoặc riêng người dùng, không cần quyền quản trị), tạo lối tắt Start Menu/Desktop, đăng ký PDF Studio để mở file PDF, có trình gỡ cài đặt.

Sau khi cài: *Tệp ▸ Đặt làm ứng dụng mặc định cho PDF…* (hoặc tuỳ chọn cuối bộ cài) mở trang Settings của Windows để chọn PDF Studio làm mặc định. Windows không cho phần mềm tự đặt mình làm mặc định – bước chọn cuối do người dùng bấm.

### Phát hành bản mới (để người dùng tự cập nhật)

PDF Studio tự kiểm tra Release mới nhất trên GitHub khi khởi động (tối đa 1 lần mỗi giờ; tắt ở *Trợ giúp ▸ Tự động kiểm tra cập nhật khi khởi động*) và bằng tay qua *Trợ giúp ▸ Kiểm tra cập nhật…*. Để bản đã cài tự tải và cài đè:

1. Tăng số phiên bản ở `pdfstudio/__init__.py` và `installer/PDFStudio.iss`.
2. Tạo Release với tag `v<phiên bản>` (ví dụ `v1.2.0`), **không** đánh dấu *Pre-release*.
3. Đính kèm `PDFStudio_Setup_<phiên bản>.exe` vào Release. GitHub tự tính mã SHA-256; ứng dụng đối chiếu mã này trước khi cài.

Người dùng bấm *Cập nhật ngay* → PDF Studio đóng toàn bộ (hỏi lưu tài liệu) → tiến trình cập nhật riêng tải bộ cài, tắt mọi tiến trình PDF Studio còn lại → bộ cài chạy im lặng, giữ nguyên thư mục và tuỳ chọn cũ → tự mở lại. Bản chạy từ mã nguồn chỉ được báo có bản mới (cập nhật bằng `git pull`).

### Đóng gói thành .exe

```powershell
python -m pip install -r requirements-dev.txt
.\build_exe.bat
```

Kết quả nằm ở `dist\PDFStudio\PDFStudio.exe`. Cuối quá trình, `tools\bundle_tesseract.py` chép Tesseract đã cài trên máy (tesseract.exe, DLL, gói `vie`, `eng`, `osd`, cấu hình tạo PDF) vào `dist\PDFStudio\tesseract`; nếu máy chưa cài Tesseract, script báo cảnh báo và bộ cài sẽ không kèm OCR. Thứ tự ứng dụng tìm Tesseract: biến `TESSERACT_CMD` → bản kèm trong thư mục cài → bản cài trên máy.

## Chữ ký

Menu **Chữ ký** hoặc nút **Chữ ký** trên thanh công cụ:

- **Thêm chữ ký mới…** có 3 cách: *Vẽ tay* bằng chuột hoặc bút cảm ứng; *Từ ảnh chụp/scan* (ký trên giấy trắng, chụp lại, ứng dụng tự xoá nền và cắt sát nét, có thể đổi màu mực); *Gõ tên* bằng phông chữ viết tay.
- **Chèn:** chọn chữ ký trong menu, ảnh mờ của chữ ký sẽ đi theo con trỏ. Bấm vào trang để đặt với cỡ mặc định (rộng khoảng 5,3 cm), hoặc kéo khung để chọn kích thước. Nhấn Esc để thôi.
- **Xoá chữ ký trên trang:** dùng công cụ *Xoá chữ ký* (hoặc công cụ *Xoá* chung), bấm vào chữ ký cần xoá. Chỉ xoá được chữ ký do PDF Studio chèn, ảnh khác trong tài liệu không bị ảnh hưởng. Ctrl+Z để hoàn tác.
- **Quản lý chữ ký…:** đổi tên, xoá chữ ký trong thư viện. Xoá trong thư viện không làm mất các chữ ký đã chèn vào tài liệu.

Thư viện lưu tại `%APPDATA%\PDFStudio\PDF Studio\signatures` (ảnh PNG nền trong suốt và `index.json`). Sao chép thư mục này sang máy khác để dùng lại chữ ký.

> Đây là **chữ ký hình ảnh**, tương đương việc dán ảnh chữ ký tay, không có giá trị xác thực điện tử. Muốn ký có giá trị pháp lý, dùng **Ký số** ở mục dưới.

## Chữ ký số

Menu **Chữ ký ▸ Ký số…** (Ctrl+Shift+S) hoặc nút **Ký số**:

1. **Chọn chứng thư:**
   - *File chứng thư (.pfx/.p12)*: chọn file, nhập mật khẩu, bấm *Kiểm tra* để xem chủ thể, nơi cấp, hạn dùng.
   - *USB token*: cắm token, chọn thư viện PKCS#11 (.dll) của nhà cung cấp. Ứng dụng tự gợi ý các file .dll tìm thấy trong `C:\Windows\System32`. Nếu không thấy, chọn file .dll trong thư mục cài phần mềm token (phải là bản **64-bit**). Nhập PIN (hoặc để trống nếu token tự hiện ô nhập PIN), bấm *Đọc token*, chọn chứng thư.
2. **Thông tin ký:** lý do, nơi ký, liên hệ. Tuỳ chọn *Đóng dấu thời gian* (TSA, cần Internet) để thời điểm ký được bên thứ ba xác nhận.
3. **Hình chữ ký:** chọn ảnh từ thư viện chữ ký, các dòng hiển thị (tên, ngày giờ, lý do, nơi ký, chức vụ), màu chữ; có ô xem trước. Bỏ chọn *Hiển thị* để ký ẩn.
4. Bấm **Chọn vị trí và ký…**, rồi bấm hoặc kéo khung trên trang. Chọn nơi lưu file đã ký (mặc định `…_daky.pdf`).

**Kiểm tra chữ ký số:** *Chữ ký ▸ Kiểm tra chữ ký số…* liệt kê từng chữ ký với kết luận:
- ✔ *Hợp lệ và tin cậy*;
- ⚠ *Hợp lệ nhưng chứng thư chưa được xác minh tin cậy* (máy chưa có chứng thư gốc của nhà cung cấp; bấm *Thêm chứng thư gốc tin cậy…* để thêm file `.cer` của Root CA), hoặc *có thay đổi sau khi ký* (vd người sau ký tiếp);
- ✖ *Không hợp lệ*: nội dung đã bị sửa sau khi ký.

Lưu ý quan trọng:
- **Ký là bước cuối cùng.** Mọi chỉnh sửa sau khi ký (chú thích, xoay trang, sửa chữ…) đều làm chữ ký mất hiệu lực. Ứng dụng sẽ cảnh báo khi bạn bắt đầu sửa file đã ký.
- Ký nhiều người: người sau mở file đã ký và ký tiếp. Chữ ký trước vẫn hợp lệ (ký kiểu gia tăng).
- Mật khẩu và PIN **không bao giờ được lưu** xuống đĩa.
- *Tạo chứng thư thử nghiệm…* tạo chứng thư tự ký để thử chức năng. Chứng thư này **không có giá trị pháp lý**.
- Chứng thư gốc tin cậy thêm vào được lưu ở `%APPDATA%\PDFStudio\PDF Studio\trusted_roots`.

## Bảo mật

Menu **Bảo mật**:

- **Đặt mật khẩu và quyền…** (Ctrl+Shift+P): mật khẩu mở file (tuỳ chọn) + mật khẩu chủ (bắt buộc) + các quyền cho người mở (in, sao chép, sửa, chú thích, điền biểu mẫu, sắp xếp trang). Mã hoá AES-256, lưu ra file mới `…_baomat.pdf`.
- **Mức bảo vệ chọn nhanh** trong hộp thoại: *Chống in*, *Chống sao chép*, *Chống chỉnh sửa*, *Chỉ xem*. Các giới hạn này được Adobe Acrobat, Foxit, trình duyệt… tuân thủ.
- **Bảo vệ tăng cường** (không phụ thuộc phần mềm đọc): *Đóng dấu bản quyền* (chữ mờ chéo trang, có dòng phụ ghi người nhận) và *Chuyển mọi trang thành ảnh* (không còn chữ để chép hay sửa). Cũng có lệnh riêng *Bảo mật ▸ Đóng dấu bản quyền…* cho tài liệu đang mở.
- **Gỡ bảo mật…**: cần mật khẩu chủ; lưu bản không mã hoá `…_gobaomat.pdf`.
- **Che thông tin:** công cụ *Đánh dấu vùng cần che* (Ctrl+Shift+R) hoặc *Tìm và đánh dấu thông tin cần che…* (cụm từ, email, điện thoại, CCCD, CMND, mã số thuế, biểu thức chính quy) → xem lại → **Áp dụng che vĩnh viễn…**: chữ, ảnh và nét vẽ bên dưới bị xoá hẳn, thay bằng ô đen.
- **Xoá thông tin ẩn…**: thông tin tác giả/phần mềm, XMP, tệp đính kèm, JavaScript, liên kết, ảnh thu nhỏ, chữ ẩn.
- **Thông tin bảo mật…**: phương thức mã hoá, quyền hiện có, thông tin có thể lộ.

Ứng dụng tôn trọng quyền tác giả: file bị giới hạn quyền thì các chức năng tương ứng bị khoá cho tới khi nhập đúng mật khẩu chủ. Lưu file đang mã hoá vẫn giữ nguyên mã hoá.

## Hướng dẫn sử dụng

File hướng dẫn được đóng gói trong `pdfstudio/assets/huong_dan_su_dung.pdf`. Trong ứng dụng: *Trợ giúp ▸ Hướng dẫn sử dụng* (F1) – mở trong cửa sổ riêng, có mục lục và tìm kiếm.

## Giấy phép

PDF Studio là phần mềm miễn phí, mã nguồn mở theo giấy phép **GNU AGPL-3.0** (xem file `LICENSE`): ai cũng được dùng, sao chép, sửa đổi và phân phối lại, với điều kiện bản phân phối lại cũng công khai mã nguồn theo cùng giấy phép.

Thư viện bên thứ ba chính: PyMuPDF (AGPL-3.0), pdf2docx (GPL-3.0), PySide6/Qt (LGPL-3.0), pyHanko (MIT), openpyxl (MIT), Pillow (MIT-CMU), Tesseract OCR (Apache-2.0, kèm trong bộ cài), OpenCV (Apache-2.0). Gói OCR-AI cài riêng: PaddleOCR/PaddlePaddle (Apache-2.0), VietOCR (Apache-2.0), PyTorch (BSD).

## Tác giả

Ứng dụng được phát triển bởi Nguyễn Văn Thị (Công ty Cổ phần thương mại công nghệ Xuân Mai Green) và Trợ lý AI Claude. Mọi ý kiến đóng góp xin vui lòng liên hệ với tác giả theo địa chỉ Email: thinguyen.xmg@xuanmaijsc.vn

## Kiểm thử

```powershell
python -m pytest -q
```

`tests/test_pure.py` kiểm phần logic thuần Python (phạm vi trang, nhận dạng số, so sánh văn bản). `tests/test_core.py` tự tạo PDF mẫu rồi kiểm mở/lưu/hoàn tác, gộp/tách, chú thích, sửa chữ, chuyển Excel/Word và so sánh. `tests/test_digital_sign.py` tạo chứng thư tự ký tạm rồi kiểm ký hiển thị/ẩn, ký nối tiếp, phát hiện sửa đổi sau khi ký.

## Cấu trúc mã nguồn

```
PDFStudio/
├─ main.py                    # điểm khởi chạy (một cửa sổ duy nhất)
├─ build_installer.bat        # tạo bộ cài đặt (Inno Setup)
├─ installer/PDFStudio.iss    # kịch bản bộ cài đặt
├─ pdfstudio/
│  ├─ icons_svg.py            # bộ icon SVG tự vẽ
│  ├─ config.py               # font tiếng Việt, đường dẫn Tesseract, số bước hoàn tác
│  ├─ ipc.py                 # gói tin chuyển file giữa các lần chạy
│  ├─ winassoc.py            # đăng ký mở file PDF với Windows
│  ├─ recent.py               # danh sách tệp mở gần đây
│  ├─ utils.py                # phạm vi trang, chuẩn hoá Unicode, nhận dạng số (thuần Python)
│  ├─ core/                   # lõi xử lý, không phụ thuộc giao diện, dùng được trong script
│  │  ├─ document.py          # PdfDocument: mở/lưu, hoàn tác, thao tác trang, gộp/tách
│  │  ├─ annotations.py       # tô sáng, ghi chú, khung, vẽ tay, chèn chữ
│  │  ├─ text_edit.py         # sửa chữ có sẵn / tại chỗ, bôi đen, đổi font, tìm và thay
│  │  ├─ page_geometry.py     # căn thẳng trang scan, xén, tự xén lề, đổi khổ giấy
│  │  ├─ fonts.py             # danh mục font có dấu tiếng Việt trên máy
│  │  ├─ ocr.py               # OCR → PDF có lớp chữ (Tesseract hoặc OCR-AI)
│  │  ├─ ocr_layout.py        # phân tích bố cục trang: xoay, nghiêng, bảng, hình, đoạn, cỡ chữ
│  │  ├─ ocr_build.py         # dựng Word / Excel / PowerPoint / TXT từ bố cục
│  │  ├─ ocr_export.py        # luồng OCR → các định dạng, chọn bộ máy nhận dạng
│  │  ├─ ai_pack.py           # gói OCR-AI: tìm, tải, cài, gỡ, chạy máy chủ AI
│  │  ├─ convert.py           # sang Word / Excel / ảnh / txt
│  │  ├─ to_pdf.py            # tạo PDF từ Word/Excel/PowerPoint/ảnh/txt
│  │  ├─ layers.py            # lớp nội dung (OCG)
│  │  ├─ render_worker.py     # tiến trình vẽ trang riêng (file nặng)
│  │  ├─ signature_store.py   # thư viện chữ ký, xử lý ảnh chữ ký (Pillow)
│  │  ├─ signatures.py        # chèn / tìm / xoá chữ ký trên trang
│  │  ├─ security.py          # mật khẩu/quyền, che thông tin, xoá thông tin ẩn
│  │  ├─ digital_sign.py      # ký số PAdES (pyHanko): pfx, USB token, TSA, kiểm tra
│  │  ├─ diffing.py           # thuật toán so sánh dòng → từ (thuần Python)
│  │  └─ compare.py           # so sánh PDF, tô màu, báo cáo HTML
│  └─ ui/
│     ├─ main_window.py       # cửa sổ chính, menu, thanh công cụ
│     ├─ pdf_view.py          # khung xem, render lười, xử lý chuột theo công cụ
│     ├─ thumbnails.py        # hình thu nhỏ, kéo thả sắp xếp trang
│     ├─ dialogs.py           # các hộp thoại
│     ├─ inline_text.py       # sửa chữ tại chỗ, bôi đen, thanh định dạng nổi
│     ├─ page_dialogs.py      # căn thẳng, xén, khổ giấy, chọn font
│     ├─ start_page.py        # trang bắt đầu (tệp gần đây)
│     ├─ zoom_box.py          # ô tỉ lệ thu phóng gõ được
│     ├─ layers_panel.py      # bảng Lớp
│     ├─ render_service.py    # điều phối tiến trình vẽ
│     ├─ to_pdf_dialog.py     # hộp thoại Tạo PDF từ tệp khác
│     ├─ signature_dialogs.py # bảng vẽ chữ ký, tạo và quản lý chữ ký
│     ├─ single_instance.py   # một cửa sổ duy nhất (nhận file từ lần mở sau)
│     ├─ help_window.py       # cửa sổ Hướng dẫn sử dụng (F1)
│     ├─ printing.py          # in, xem trước khi in
│     ├─ security_dialogs.py  # hộp thoại Bảo mật, Giới thiệu
│     ├─ digital_sign_dialogs.py # hộp thoại ký số, kết quả kiểm tra
│     ├─ icons.py             # nạp icon SVG thành QIcon
│     ├─ compare_window.py    # cửa sổ so sánh song song
│     └─ workers.py           # chạy tác vụ ở luồng nền
├─ assets/app.ico            # biểu tượng ứng dụng (.exe, lối tắt); pdf_document.ico cho file .pdf
├─ tools/make_icons.py       # tạo lại các file .ico từ biểu tượng SVG
│  (pdfstudio/assets/huong_dan_su_dung.pdf – hướng dẫn tích hợp, mở bằng F1)
└─ tests/
```

Có thể dùng lõi trong script mà không cần giao diện, ví dụ chuyển hàng loạt sang Excel:

```python
from pathlib import Path
from pdfstudio.core.convert import to_excel

for pdf in Path("bao_cao").glob("*.pdf"):
    to_excel(str(pdf), str(pdf.with_suffix(".xlsx")))
```

## Giới hạn cần biết

- **Sửa chữ có sẵn:** PDF lưu chữ theo từng mảnh ở toạ độ cố định, không có "đoạn văn". Chữ mới dùng font Unicode của hệ thống (Arial/Times) vì font gốc thường chỉ nhúng một phần ký tự, nên hình dáng có thể hơi khác. Chữ không tự xuống dòng, và cụm từ cần thay phải nằm trên một dòng. Muốn sửa nhiều, nên chuyển sang Word, sửa rồi xuất lại PDF.
- **Chèn chữ:** chữ được ghi thẳng vào trang (không phải chú thích FreeText) vì chú thích FreeText của PDF không hiển thị đúng dấu tiếng Việt.
- **PDF scan:** cần chạy OCR trước khi sửa chữ, chuyển Word/Excel hoặc so sánh.
- **Excel:** bảng có đường kẻ được nhận tốt nhất. Bảng không kẻ ô có thể bị gộp hoặc tách cột sai, khi đó thử chế độ *Mỗi dòng chữ một hàng*.
- **Tạo PDF từ Word/Excel/PowerPoint:** giữ đúng bố cục khi máy có Microsoft Office hoặc LibreOffice (miễn phí). Nếu không có, chỉ .docx/.xlsx/.csv chuyển được theo cách đơn giản (chữ và bảng, mất định dạng, hình ảnh); .doc/.xls/.ppt/.pptx thì cần một trong hai phần mềm trên. Tệp Office có mật khẩu mở sẽ báo lỗi, cần gỡ mật khẩu trước.
- **So sánh:** chỉ so phần chữ, không so hình ảnh hay định dạng.
- **Giấy phép:** PyMuPDF dùng AGPL-3.0, pdf2docx dùng GPL-3.0, pyHanko dùng MIT. Dùng nội bộ thì không sao. Nếu phân phối phần mềm dưới dạng đóng mã nguồn, cần mua giấy phép thương mại của PyMuPDF (Artifex).

## Biến môi trường

| Biến | Ý nghĩa |
|---|---|
| `TESSERACT_CMD` | Đường dẫn `tesseract.exe` |
| `PDFSTUDIO_FONT` / `PDFSTUDIO_FONT_BOLD` | Font .ttf dùng khi chèn hoặc sửa chữ (mặc định Arial) |
| `PDFSTUDIO_INPROCESS_RENDER=1` | Tắt tiến trình vẽ riêng, vẽ ngay trong cửa sổ (dùng khi gỡ lỗi) |
| `PDFSTUDIO_UNDO_MB` | Bộ nhớ tối đa cho hoàn tác/làm lại, MB (mặc định 700) |
| `PDFSTUDIO_NO_UPDATE_CHECK=1` | Không tự kiểm tra cập nhật khi khởi động |
| `PDFSTUDIO_SOFFICE` | Đường dẫn `soffice.exe` nếu LibreOffice cài ở chỗ lạ |
| `PDFSTUDIO_AI_DIR` | Thư mục cài gói OCR-AI (mặc định `%LOCALAPPDATA%\PDFStudio\ai`) |

## Support this project

If this project helps you, [☕ buy me a coffee on Ko-fi](https://ko-fi.com/nguyenvanthi). Your support helps me fix bugs, improve documentation, and build new features. Thank you!
