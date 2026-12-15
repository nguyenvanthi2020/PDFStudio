@echo off
REM Dong goi PDF Studio thanh thu muc chay duoc (dist\PDFStudio\PDFStudio.exe)
REM Chay trong moi truong ao da cai requirements-dev.txt
cd /d "%~dp0"

pyinstaller --noconfirm --clean --windowed ^
  --name PDFStudio ^
  --icon assets\app.ico ^
  --add-data "pdfstudio\assets;pdfstudio\assets" ^
  --add-data "LICENSE;." ^
  --collect-all pdf2docx ^
  --collect-all fitz ^
  --collect-all pymupdf ^
  --collect-all pyhanko ^
  --collect-all pyhanko_certvalidator ^
  --collect-all pkcs11 ^
  --collect-data pptx ^
  --hidden-import requests ^
  --hidden-import cv2 ^
  --hidden-import pythoncom ^
  --hidden-import win32com.client ^
  --exclude-module tkinter ^
  --exclude-module tensorflow ^
  main.py || exit /b 1

REM Bieu tuong cho file .pdf khi PDF Studio la ung dung mac dinh
copy /y assets\pdf_document.ico dist\PDFStudio\ >nul

REM Kem Tesseract OCR (lay tu ban da cai tren may dong goi: C:\Program Files\Tesseract-OCR)
python tools\bundle_tesseract.py dist\PDFStudio\tesseract

echo.
echo Xong. File chay: dist\PDFStudio\PDFStudio.exe
if /i not "%1"=="nopause" pause
