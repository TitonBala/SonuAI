; ============================================================
;  LEGACY ALTERNATIVE — the V2.7.7 release packaging workflow is NSIS/MUI2
;  (sonu_installer.nsi + build_installer.cmd). This Inno Setup script is kept
;  for historical compatibility and is not the primary installer.
;  SonuAI.iss — Inno Setup script for the Sonu AI installer
;
;  Prerequisite : run build_exe.cmd (or build_exe.ps1) FIRST so that
;                 dist\SonuAI\SonuAI.exe exists.
;  How to build : install Inno Setup 6  (https://jrsoftware.org/isdl.php)
;                 open this file in Inno Setup, press F9 (Compile).
;  Output       : installer\SonuAI-Setup.exe
;
;  Installed per-user into %LOCALAPPDATA%\Programs\Sonu AI so that
;  SonuAI can write its own config\, memory\, logs\ and data\ folders
;  without requiring administrator rights.
; ============================================================

#define MyAppName "Sonu AI"
#define MyAppVersion "2.7.10"
#define MyAppPublisher "Sonu AI Project"
#define MyAppURL "https://github.com/TitonBala/SonuAI"
#define MyAppExeName "SonuAI.exe"

[Setup]
AppId={{A4E7C6D2-3B8F-4E1A-9C57-2F6B0D8E1A93}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=SonuAI-Setup
SetupIconFile=assets\sonuai.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startupicon"; Description: "Start Sonu AI automatically when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
; The whole portable folder produced by build_exe.cmd / build_exe.ps1
Source: "dist\SonuAI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
; Startup shortcut (Run registry key - no admin rights needed at lowest privileges)
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startupicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Runtime artifacts created next to the exe - removed only on uninstall.
; Your Gemini API key (config\) and personal memory (memory\) are
; deliberately kept, so nothing private is destroyed by accident.
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\data"
