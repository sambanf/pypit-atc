; Inno Setup 6 script for PypitATC — Local AI ATC Companion for MSFS 2024
; Build via: installer\build_installer.bat (outputs dist\PypitATC-Setup-0.1.0.exe)

#define MyAppName "PypitATC"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "PypitATC"
#define MyAppURL "https://github.com/sambanf/PypitATC"

[Setup]
AppId={{8E74D43A-7F18-4D9C-9D8B-4B9E35A2C811}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
SetupIconFile=pypit_atc.ico
UninstallDisplayIcon={app}\PypitATC.exe
OutputDir=..\dist
OutputBaseFilename=PypitATC-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut for PypitATC"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "..\PypitATC.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\PypitATC-Setup.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "pypit_atc.ico"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "pypit_atc_logo.png"; DestDir: "{app}\installer"; Flags: ignoreversion
Source: "..\src\*.py"; DestDir: "{app}\src"; Flags: ignoreversion
Source: "..\config.example.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\PypitATC"; Filename: "{app}\PypitATC.exe"; WorkingDir: "{app}"; Comment: "Open PypitATC Launcher & Local AI ATC Companion"
Name: "{group}\PypitATC Setup Wizard"; Filename: "{app}\PypitATC-Setup.exe"; WorkingDir: "{app}"; Comment: "Re-run PypitATC Setup & Model Downloader"
Name: "{group}\Uninstall PypitATC"; Filename: "{uninstallexe}"
Name: "{autodesktop}\PypitATC"; Filename: "{app}\PypitATC.exe"; WorkingDir: "{app}"; Tasks: desktopicon; Comment: "Open PypitATC Launcher & Local AI ATC Companion"

[Run]
Filename: "{app}\PypitATC-Setup.exe"; WorkingDir: "{app}"; Description: "Run PypitATC Setup Wizard now (installs Python env, voice, airport DB & Ollama model)"; Flags: postinstall shellexec skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\voices"
Type: filesandordirs; Name: "{app}\src\__pycache__"
