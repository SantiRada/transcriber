; Transcriber — Inno Setup installer script
; Compile with: iscc installer.iss
; Requires: Inno Setup 6+ (https://jrsoftware.org/isinfo.php)
; Run compilar.bat first to generate dist\Transcriber\

#define AppName      "Transcriber"
#define AppVersion   "1.0"
#define AppPublisher "T&T"
#define AppURL       "http://localhost:5000"
#define AppExeName   "Transcriber.exe"
#define DistDir      "dist\Transcriber"

[Setup]
AppId={{A1B2C3D4-E5F6-7890-ABCD-EF1234567890}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisherURL={#AppURL}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=dist
OutputBaseFilename=Transcriber_Installer
SetupIconFile=logo.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear icono en el escritorio"; GroupDescription: "Iconos adicionales:"

[Files]
; All compiled files from PyInstaller output
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}";          Filename: "{app}\{#AppExeName}"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{commondesktop}\{#AppName}";  Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Abrir {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Remove user data only if user explicitly chooses to
; Data lives in %APPDATA%\Transcriber — left intact by default
