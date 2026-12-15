; Bộ cài đặt PDF Studio – Inno Setup 6 (https://jrsoftware.org/isinfo.php)
; Biên dịch: chạy build_installer.bat (hoặc mở file này bằng Inno Setup Compiler, bấm Compile).
; Đầu vào: thư mục dist\PDFStudio do build_exe.bat tạo ra.

#define AppName "PDF Studio"
#define AppVersion "1.5.0"
#define AppPublisher "Công ty Cổ phần thương mại công nghệ Xuân Mai Green"
#define AppExe "PDFStudio.exe"
#define ProgId "PDFStudio.Document"

[Setup]
AppId={{FD20AFC3-CBA8-4FA0-AFA3-64E490C49B69}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppContact=thinguyen.xmg@xuanmaijsc.vn
DefaultDirName={autopf}\PDF Studio
DefaultGroupName=PDF Studio
DisableProgramGroupPage=yes
; Cho phép cài cho riêng người dùng hiện tại (không cần quyền quản trị) hoặc cho mọi người
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist_installer
OutputBaseFilename=PDFStudio_Setup_{#AppVersion}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo lối tắt trên màn hình nền (Desktop)"; GroupDescription: "Lối tắt:"
Name: "ocr"; Description: "Cài kèm nhận dạng chữ OCR tiếng Việt (Tesseract)"; GroupDescription: "Thành phần:"
Name: "printer"; Description: "Cài máy in ảo PDF Studio Printer (in từ mọi ứng dụng ra PDF; Windows sẽ hỏi quyền quản trị)"; GroupDescription: "Thành phần:"
Name: "pdfassoc"; Description: "Đăng ký PDF Studio để mở file PDF (chọn làm mặc định trong Settings của Windows)"; GroupDescription: "Tích hợp với Windows:"

[Files]
Source: "..\dist\PDFStudio\*"; DestDir: "{app}"; Excludes: "\tesseract\*"; Flags: ignoreversion recursesubdirs createallsubdirs
; Tesseract OCR kèm sẵn (do build_exe.bat chép vào dist\PDFStudio\tesseract)
Source: "..\dist\PDFStudio\tesseract\*"; DestDir: "{app}\tesseract"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist; Tasks: ocr

[InstallDelete]
; Bỏ chọn OCR khi cài lại/cập nhật → gỡ bản Tesseract đã kèm trước đó
Type: filesandordirs; Name: "{app}\tesseract"; Tasks: not ocr

[Icons]
Name: "{group}\PDF Studio"; Filename: "{app}\{#AppExe}"
Name: "{group}\Hướng dẫn sử dụng PDF Studio"; Filename: "{app}\_internal\pdfstudio\assets\huong_dan_su_dung.pdf"
Name: "{group}\Gỡ cài đặt PDF Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PDF Studio"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; ProgId cho tài liệu PDF
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "Tài liệu PDF (PDF Studio)"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: "FriendlyTypeName"; ValueData: "Tài liệu PDF"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\pdf_document.ico,0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: pdfassoc
; Hiện trong "Mở bằng" cho file .pdf
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: pdfassoc
; Hiện trong Settings ▸ Default apps
Root: HKA; Subkey: "Software\PDFStudio\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\PDFStudio\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Đọc, in, chỉnh sửa, ký số, bảo mật và chuyển đổi PDF"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\PDFStudio\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "{#ProgId}"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#AppName}"; ValueData: "Software\PDFStudio\Capabilities"; Flags: uninsdeletevalue; Tasks: pdfassoc

[Run]
; Máy in ảo: chạy bằng tài khoản người dùng (không phải quyền quản trị của bộ cài); ứng dụng tự hỏi UAC khi cần
Filename: "{app}\{#AppExe}"; Parameters: "--install-printer"; StatusMsg: "Đang cài máy in PDF Studio Printer…"; Flags: runasoriginaluser waituntilterminated skipifsilent; Tasks: printer
Filename: "{app}\{#AppExe}"; Description: "Mở PDF Studio ngay"; Flags: nowait postinstall skipifsilent
; Khi cập nhật tự động (bộ cài chạy /SILENT từ PDF Studio): mở lại ứng dụng sau khi cài xong
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: WizardSilent
Filename: "ms-settings:defaultapps?registeredAppUser=PDF%20Studio"; Description: "Mở Settings để chọn PDF Studio làm ứng dụng mặc định cho PDF"; Flags: shellexec postinstall skipifsilent unchecked; Tasks: pdfassoc

[Code]
// Ô đánh dấu trong danh sách Tasks/Run bị che một nửa trên một số máy (màn hình
// phóng to 125–175%, chữ tiếng Việt có dấu cao). Nới khoảng lề và chiều cao dòng.
procedure FixCheckList(List: TNewCheckListBox);
begin
  List.Offset := ScaleX(8);
  List.MinItemHeight := ScaleY(26);
end;

procedure InitializeWizard;
begin
  FixCheckList(WizardForm.TasksList);
  FixCheckList(WizardForm.RunList);
end;

[UninstallRun]
; Gỡ máy in ảo (nếu đã cài) và dừng tiến trình theo dõi trước khi xoá tệp
Filename: "{app}\{#AppExe}"; Parameters: "--uninstall-printer"; Flags: waituntilterminated; RunOnceId: "RemovePrinter"
