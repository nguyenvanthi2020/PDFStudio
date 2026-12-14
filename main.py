"""Khởi chạy PDF Studio.

    python main.py                     # mở giao diện
    python main.py a.pdf b.pdf         # mở sẵn các file, mỗi file một thẻ

Nếu PDF Studio đang chạy, các file được chuyển sang cửa sổ đang mở (mỗi file một
thẻ) thay vì bật thêm cửa sổ mới – đúng hành vi khi nhấp đúp file PDF trong Windows.
Thêm --new-window để luôn mở cửa sổ riêng.
"""

import multiprocessing
import sys


def main() -> int:
    # Nhập Qt bên trong hàm: tiến trình vẽ trang (multiprocessing) cũng nạp file này
    # nhưng không cần Qt.
    if "--printer-watch" in sys.argv or "--install-printer" in sys.argv \
            or "--uninstall-printer" in sys.argv:
        from pdfstudio import printer
        return printer.watch_forever() if "--printer-watch" in sys.argv else printer.cli(sys.argv)
    from PySide6.QtWidgets import QApplication

    from pdfstudio import APP_NAME
    from pdfstudio.ipc import pdf_args

    if "--update" in sys.argv:          # tiến trình cập nhật (sau khi cửa sổ chính đã đóng)
        from pdfstudio.ui.update_runner import run_update_mode
        return run_update_mode(sys.argv)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PDFStudio")
    app.setStyle("Fusion")
    files = pdf_args(sys.argv[1:])

    from pdfstudio.ui.single_instance import InstanceServer, send_to_running
    if "--new-window" not in sys.argv and send_to_running(files):
        return 0      # cửa sổ đang chạy đã nhận file

    from pdfstudio.ui.main_window import MainWindow
    win = MainWindow()
    server = InstanceServer(win.open_files, app)   # noqa: F841 – giữ tham chiếu
    win.show()
    if files:
        win.open_files(files)
    return app.exec()


if __name__ == "__main__":
    # Bắt buộc với bản đóng gói .exe: tiến trình vẽ trang khởi động lại chính file .exe này
    multiprocessing.freeze_support()
    sys.exit(main())
