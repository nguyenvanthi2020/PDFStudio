"""Máy in ảo "PDF Studio Printer" (Windows 10/11).

Cách hoạt động:
  • Máy in dùng trình điều khiển có sẵn của Windows "Microsoft Print To PDF", nhưng thay vì hỏi
    nơi lưu, nó ghi thẳng vào một tệp cố định trong thư mục chờ (Public\\Documents\\PDF Studio\\Spool).
  • Tiến trình theo dõi nhỏ (PDFStudio.exe --printer-watch, tự chạy khi đăng nhập Windows) thấy
    tệp mới thì chuyển sang Documents\\PDF Studio\\Bản in\\Bản in <ngày giờ>.pdf và mở bằng
    PDF Studio (nếu PDF Studio đang mở, tài liệu mở thành thẻ mới).
Cài/gỡ máy in cần quyền quản trị (Windows hỏi một lần). Mô-đun này không dùng Qt.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

PRINTER_NAME = "PDF Studio Printer"
DRIVER = "Microsoft Print To PDF"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "PDF Studio Printer"
MUTEX = "Local\\PDFStudioPrinterWatch"
NO_WINDOW = 0x08000000
IS_WIN = sys.platform.startswith("win")


# ------------------------------------------------------------------ đường dẫn
def spool_dir() -> Path:
    return Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Documents" / "PDF Studio" / "Spool"


def port_name() -> str:
    return str(spool_dir() / "PDFStudio_print.pdf")


def documents_dir() -> Path:
    if IS_WIN:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:   # CSIDL_PERSONAL
            return Path(buf.value)
    return Path.home() / "Documents"


def output_dir() -> Path:
    return documents_dir() / "PDF Studio" / "Bản in"


def unique_output(now: datetime | None = None, folder: Path | None = None) -> Path:
    folder = folder or output_dir()
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H-%M-%S")
    f = folder / f"Bản in {stamp}.pdf"
    n = 2
    while f.exists():
        f = folder / f"Bản in {stamp} ({n}).pdf"
        n += 1
    return f


def app_command() -> list[str]:
    """Lệnh chạy PDF Studio (bản cài: PDFStudio.exe; mã nguồn: python main.py)."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = sys.executable
    if IS_WIN and exe.lower().endswith("python.exe"):
        w = Path(exe).with_name("pythonw.exe")
        exe = str(w) if w.is_file() else exe
    return [exe, str(Path(__file__).resolve().parents[1] / "main.py")]


# ------------------------------------------------------------------ trạng thái
def is_installed() -> bool:
    if not IS_WIN:
        return False
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            rf"SYSTEM\CurrentControlSet\Control\Print\Printers\{PRINTER_NAME}"))
        return True
    except OSError:
        return False


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def install_script(log: str) -> str:
    return f"""$ErrorActionPreference = 'Stop'
try {{
  $dir = {_q(str(spool_dir()))}
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  & icacls $dir /grant '*S-1-5-32-545:(OI)(CI)M' | Out-Null
  $drv = Get-PrinterDriver -Name {_q(DRIVER)} -ErrorAction SilentlyContinue
  if (-not $drv) {{
    try {{ Enable-WindowsOptionalFeature -Online -FeatureName 'Printing-PrintToPDFServices-Features' -NoRestart -All | Out-Null }} catch {{}}
    $drv = Get-PrinterDriver -Name {_q(DRIVER)} -ErrorAction SilentlyContinue
  }}
  if (-not $drv) {{ 'Thieu trinh dieu khien Microsoft Print To PDF' | Out-File {_q(log)}; exit 3 }}
  $port = {_q(port_name())}
  if (-not (Get-PrinterPort -Name $port -ErrorAction SilentlyContinue)) {{ Add-PrinterPort -Name $port }}
  if (-not (Get-Printer -Name {_q(PRINTER_NAME)} -ErrorAction SilentlyContinue)) {{
    Add-Printer -Name {_q(PRINTER_NAME)} -DriverName {_q(DRIVER)} -PortName $port
  }}
  exit 0
}} catch {{ $_ | Out-File {_q(log)}; exit 2 }}
"""


def uninstall_script(log: str) -> str:
    return f"""$ErrorActionPreference = 'Stop'
try {{
  if (Get-Printer -Name {_q(PRINTER_NAME)} -ErrorAction SilentlyContinue) {{ Remove-Printer -Name {_q(PRINTER_NAME)} }}
  $port = {_q(port_name())}
  if (Get-PrinterPort -Name $port -ErrorAction SilentlyContinue) {{ Remove-PrinterPort -Name $port }}
  exit 0
}} catch {{ $_ | Out-File {_q(log)}; exit 2 }}
"""


def _run_ps(script: str, elevate: bool) -> tuple[int, str]:
    """Chạy PowerShell; elevate=True → hỏi quyền quản trị (UAC). Trả (mã thoát, thông báo lỗi)."""
    tmp = Path(tempfile.mkdtemp(prefix="pdfstudio_printer_"))
    ps1, log = tmp / "run.ps1", tmp / "log.txt"
    ps1.write_text(script.replace("__LOG__", str(log)), encoding="utf-8-sig")
    if not elevate:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",  # noqa: S603
                            "-WindowStyle", "Hidden", "-File", str(ps1)],
                           capture_output=True, creationflags=NO_WINDOW, check=False)
        code = r.returncode
    else:
        code = _shell_runas("powershell.exe",
                            f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps1}"')
    msg = log.read_text(encoding="utf-8", errors="replace").strip() if log.exists() else ""
    return code, msg


def _shell_runas(exe: str, params: str) -> int:
    """ShellExecuteEx 'runas' và chờ xong. -1 = người dùng từ chối UAC."""
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR),
                    ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
    sei = SEI()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x00000040                       # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb, sei.lpFile, sei.lpParameters, sei.nShow = "runas", exe, params, 0
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        return -1
    k32 = ctypes.windll.kernel32
    k32.WaitForSingleObject(sei.hProcess, 120_000)
    code = wintypes.DWORD()
    k32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
    k32.CloseHandle(sei.hProcess)
    return int(code.value)


_ERRORS = {
    -1: "Bạn đã không cho phép quyền quản trị nên chưa cài được máy in.",
    3: "Windows thiếu trình điều khiển “Microsoft Print to PDF”. Bật nó trong "
       "Settings ▸ Apps ▸ Optional features (hoặc Windows Features ▸ Microsoft Print to PDF) "
       "rồi thử lại.",
}


# ------------------------------------------------------------------ cài / gỡ
def set_autostart(on: bool) -> None:
    if not IS_WIN:
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            cmd = " ".join(f'"{c}"' for c in app_command()) + " --printer-watch"
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except OSError:
                pass


def start_watcher() -> None:
    """Chạy tiến trình theo dõi (thoát ngay nếu đã có một tiến trình đang chạy)."""
    if not IS_WIN:
        return
    flags = 0x00000008 | 0x00000200          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([*app_command(), "--printer-watch"], creationflags=flags,  # noqa: S603
                     close_fds=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install() -> tuple[bool, str]:
    if not IS_WIN:
        return False, "Máy in PDF Studio Printer chỉ có trên Windows."
    if not is_installed():
        code, log = _run_ps(install_script("__LOG__"), elevate=not is_admin())
        if code != 0 or not is_installed():
            return False, _ERRORS.get(code, f"Không cài được máy in (mã {code}). {log}".strip())
    output_dir().mkdir(parents=True, exist_ok=True)
    set_autostart(True)
    start_watcher()
    return True, f"Đã cài máy in “{PRINTER_NAME}”."


def uninstall() -> tuple[bool, str]:
    if not IS_WIN:
        return False, ""
    set_autostart(False)
    stop_watcher()
    time.sleep(1.5)                       # chờ tiến trình theo dõi thấy cờ và thoát
    if is_installed():
        code, log = _run_ps(uninstall_script("__LOG__"), elevate=not is_admin())
        if code != 0 or is_installed():
            return False, _ERRORS.get(code, f"Không gỡ được máy in (mã {code}). {log}".strip())
    return True, f"Đã gỡ máy in “{PRINTER_NAME}”."


def stop_watcher() -> None:
    """Báo tiến trình theo dõi thoát (qua tệp cờ trong thư mục chờ)."""
    try:
        spool_dir().mkdir(parents=True, exist_ok=True)
        (spool_dir() / f"stop_{os.environ.get('USERNAME', 'user')}.flag").write_text("1")
    except OSError:
        pass


def cli(argv: list[str]) -> int:
    """PDFStudio.exe --install-printer | --uninstall-printer (bộ cài gọi)."""
    ok, _msg = install() if "--install-printer" in argv else uninstall()
    return 0 if ok else 1


# ------------------------------------------------------------------ theo dõi thư mục chờ
class SpoolWatcher:
    """Chuyển tệp in xong sang thư mục Bản in và mở bằng PDF Studio."""

    def __init__(self, spool: Path, out_dir: Path, opener=None, settle_s: float = 1.5) -> None:
        self.spool, self.out_dir, self.settle_s = spool, out_dir, settle_s
        self.opener = opener or open_in_app
        self._seen: tuple[int, float] | None = None
        self._since = 0.0

    @property
    def target(self) -> Path:
        return self.spool / Path(port_name()).name

    def poll(self, now: float | None = None) -> Path | None:
        now = time.monotonic() if now is None else now
        f = self.target
        try:
            st = f.stat()
        except OSError:
            self._seen = None
            return None
        sig = (st.st_size, st.st_mtime)
        if sig != self._seen:                     # tệp còn đang được ghi
            self._seen, self._since = sig, now
            return None
        if st.st_size == 0 or now - self._since < self.settle_s:
            return None
        try:
            with open(f, "rb") as fh:
                if fh.read(5) != b"%PDF-":
                    return None
        except OSError:
            return None
        self.out_dir.mkdir(parents=True, exist_ok=True)
        dest = unique_output(folder=self.out_dir)
        try:
            os.replace(f, dest)                    # máy in còn giữ tệp → lỗi, thử lại lần sau
        except OSError:
            try:
                import shutil
                shutil.move(str(f), str(dest))
            except OSError:
                return None
        self._seen = None
        self.opener(dest)
        return dest


def open_in_app(path: Path) -> None:
    flags = 0x00000008 if IS_WIN else 0
    subprocess.Popen([*app_command(), str(path)], creationflags=flags, close_fds=True)  # noqa: S603


def _single_watcher() -> object | None:
    if not IS_WIN:
        return object()
    h = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX)
    if ctypes.windll.kernel32.GetLastError() == 183:           # ERROR_ALREADY_EXISTS
        return None
    return h


def watch_forever(interval: float = 1.0) -> int:
    lock = _single_watcher()
    if lock is None:
        return 0                                   # đã có tiến trình theo dõi
    w = SpoolWatcher(spool_dir(), output_dir())
    flag = spool_dir() / f"stop_{os.environ.get('USERNAME', 'user')}.flag"
    try:
        flag.unlink()
    except OSError:
        pass
    while True:
        if flag.exists():
            try:
                flag.unlink()
            except OSError:
                pass
            return 0
        try:
            w.poll()
        except Exception:  # noqa: BLE001 – không để tiến trình theo dõi chết vì một lỗi lẻ
            pass
        time.sleep(interval)
