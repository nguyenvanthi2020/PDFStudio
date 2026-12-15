@echo off
REM Dong goi Goi OCR-AI cho PDF Studio. Can Internet. Vi du:
REM   build_ai_pack.bat cpu     (khoang 1,5 GB sau giai nen)
REM   build_ai_pack.bat gpu     (khoang 4-5 GB, VietOCR chay tren card NVIDIA)
cd /d "%~dp0"
if "%1"=="" (
  echo Cach dung: build_ai_pack.bat cpu^|gpu
  exit /b 1
)
python build_ai_pack.py %1 || exit /b 1
echo.
echo Xong. Cac tep nam trong thu muc dist_ai
if /i not "%2"=="nopause" pause
