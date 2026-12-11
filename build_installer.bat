@echo off
REM Tao bo cai dat PDFStudio_Setup_x.y.z.exe
REM Can: Python venv da cai requirements-dev.txt, va Inno Setup 6 (https://jrsoftware.org/isdl.php)
cd /d "%~dp0"

echo [1/2] Dong goi PDFStudio.exe ...
call build_exe.bat nopause || goto :error

set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist %ISCC% for /f "delims=" %%i in ('where ISCC.exe 2^>nul') do set ISCC="%%i"
if not exist %ISCC% (
  echo.
  echo Ban PDFStudio.exe da dong goi xong: dist\PDFStudio\PDFStudio.exe
  echo Chua cai Inno Setup 6 nen chua tao duoc bo cai dat. Cai bang lenh:
  echo     winget install --id JRSoftware.InnoSetup -e
  echo hoac tai tai https://jrsoftware.org/isdl.php , roi chay lai build_installer.bat
  goto :error
)

echo [2/2] Tao bo cai dat ...
%ISCC% installer\PDFStudio.iss || goto :error

echo.
echo Xong. Bo cai dat nam trong thu muc dist_installer\
pause
exit /b 0

:error
echo Co loi, xem thong bao phia tren.
pause
exit /b 1
