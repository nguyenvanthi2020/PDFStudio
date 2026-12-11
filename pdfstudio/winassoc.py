"""Đăng ký PDF Studio là chương trình mở file PDF trên Windows.

Windows 10/11 không cho phần mềm tự đặt mình làm mặc định: ở đây chỉ ĐĂNG KÝ
(PDF Studio xuất hiện trong "Mở bằng" và trong Settings ▸ Default apps), rồi mở
đúng trang cài đặt để người dùng bấm chọn. Chỉ ghi vào HKEY_CURRENT_USER, không
cần quyền quản trị.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

PROG_ID = "PDFStudio.Document"
APP_REG_NAME = "PDF Studio"
CAPABILITIES_KEY = r"Software\PDFStudio\Capabilities"
EXE_NAME = "PDFStudio.exe"


class AssocError(RuntimeError):
    pass


@dataclass
class LaunchTarget:
    command: str          # dòng lệnh mở một file, có "%1"
    icon: str             # "đường_dẫn,chỉ_số" cho biểu tượng file PDF
    frozen: bool


def launch_target(frozen: bool | None = None, executable: str | None = None,
                  script: str | None = None) -> LaunchTarget:
    """Dòng lệnh Windows dùng để mở file PDF bằng PDF Studio.

    - Bản đóng gói (.exe): "C:\\…\\PDFStudio.exe" "%1"
    - Chạy từ mã nguồn:    "C:\\…\\pythonw.exe" "C:\\…\\main.py" "%1"
    """
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    executable = executable or sys.executable
    if frozen:
        doc_ico = Path(executable).with_name("pdf_document.ico")
        icon = f"{doc_ico},0" if doc_ico.is_file() else f"{executable},0"
        return LaunchTarget(f'"{executable}" "%1"', icon, True)
    exe = Path(executable)
    pyw = exe.with_name("pythonw.exe") if exe.name.lower() == "python.exe" else exe
    script = script or str(Path(__file__).resolve().parent.parent / "main.py")
    icon = str(Path(__file__).resolve().parent.parent / "assets" / "pdf_document.ico")
    return LaunchTarget(f'"{pyw}" "{script}" "%1"', f"{icon},0", False)


def registry_entries(target: LaunchTarget) -> list[tuple[str, str | None, str]]:
    """Danh sách (khoá con dưới HKCU, tên giá trị hoặc None = mặc định, dữ liệu)."""
    cls = r"Software\Classes"
    return [
        (rf"{cls}\{PROG_ID}", None, "Tài liệu PDF (PDF Studio)"),
        (rf"{cls}\{PROG_ID}", "FriendlyTypeName", "Tài liệu PDF"),
        (rf"{cls}\{PROG_ID}\DefaultIcon", None, target.icon),
        (rf"{cls}\{PROG_ID}\shell\open", "FriendlyAppName", APP_REG_NAME),
        (rf"{cls}\{PROG_ID}\shell\open\command", None, target.command),
        (rf"{cls}\.pdf\OpenWithProgids", PROG_ID, ""),
        (rf"{cls}\Applications\{EXE_NAME}", "FriendlyAppName", APP_REG_NAME),
        (rf"{cls}\Applications\{EXE_NAME}\SupportedTypes", ".pdf", ""),
        (rf"{cls}\Applications\{EXE_NAME}\shell\open\command", None, target.command),
        (CAPABILITIES_KEY, "ApplicationName", APP_REG_NAME),
        (CAPABILITIES_KEY, "ApplicationDescription",
         "Đọc, in, chỉnh sửa, ký số, bảo mật và chuyển đổi PDF"),
        (rf"{CAPABILITIES_KEY}\FileAssociations", ".pdf", PROG_ID),
        (r"Software\RegisteredApplications", APP_REG_NAME, CAPABILITIES_KEY),
    ]


def _require_windows() -> None:
    if not sys.platform.startswith("win"):
        raise AssocError("Chức năng này chỉ có trên Windows.")


def _notify_shell() -> None:
    try:
        import ctypes
        SHCNE_ASSOCCHANGED, SHCNF_IDLIST = 0x08000000, 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
    except Exception:  # noqa: BLE001
        pass


def register(target: LaunchTarget | None = None) -> LaunchTarget:
    """Ghi đăng ký vào HKCU. Gọi lại an toàn (ghi đè đường dẫn mới nếu đã chuyển thư mục)."""
    _require_windows()
    import winreg
    target = target or launch_target()
    for sub, name, value in registry_entries(target):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, sub, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    _notify_shell()
    return target


def _delete_tree(root, sub: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(root, sub, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    child = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(root, rf"{sub}\{child}")
        winreg.DeleteKey(root, sub)
    except FileNotFoundError:
        pass


def unregister() -> None:
    """Gỡ đăng ký (không động tới lựa chọn mặc định của các phần mềm khác)."""
    _require_windows()
    import winreg
    hk = winreg.HKEY_CURRENT_USER
    _delete_tree(hk, rf"Software\Classes\{PROG_ID}")
    _delete_tree(hk, rf"Software\Classes\Applications\{EXE_NAME}")
    _delete_tree(hk, r"Software\PDFStudio\Capabilities")
    for sub, name in ((r"Software\Classes\.pdf\OpenWithProgids", PROG_ID),
                      (r"Software\RegisteredApplications", APP_REG_NAME)):
        try:
            with winreg.OpenKey(hk, sub, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except FileNotFoundError:
            pass
    _notify_shell()


def is_registered() -> bool:
    if not sys.platform.startswith("win"):
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            rf"Software\Classes\{PROG_ID}\shell\open\command") as k:
            value, _t = winreg.QueryValueEx(k, None)
        return value == launch_target().command
    except OSError:
        return False


def current_default() -> str | None:
    """ProgId đang được Windows dùng để mở .pdf (lựa chọn của người dùng)."""
    if not sys.platform.startswith("win"):
        return None
    import winreg
    sub = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as k:
            value, _t = winreg.QueryValueEx(k, "ProgId")
            return value
    except OSError:
        return None


def is_default() -> bool:
    return current_default() == PROG_ID


def open_default_apps_settings() -> None:
    """Mở Settings ▸ Default apps ▸ PDF Studio (Windows 11), hoặc trang Default apps chung."""
    _require_windows()
    from urllib.parse import quote
    try:
        os.startfile(f"ms-settings:defaultapps?registeredAppUser={quote(APP_REG_NAME)}")
    except OSError:
        os.startfile("ms-settings:defaultapps")
