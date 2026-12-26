; Per-user installer: no administrator, one app, a clean uninstall.
; Build: ISCC /DAppVersion=x.y.z /DStageDir=<build.ps1 output>\app installer.iss

#define AppName "KiCad MCP Pro"
#define AppArgs "-P -m kicad_mcp.cloud_desktop_tray"
#define AppIcon "python\Lib\site-packages\kicad_mcp\tray_assets\app.ico"

[Setup]
AppId={{8C3E1F0A-6B7D-4E25-9A51-1B6C9D2E7F43}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=oaslananka
AppPublisherURL=https://kicad-mcp-pro.oaslananka.dev
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=KiCadMcpPro-Setup-{#AppVersion}
UninstallDisplayName={#AppName}
SetupIconFile=..\..\src\kicad_mcp\tray_assets\app.ico
UninstallDisplayIcon={app}\{#AppIcon}
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "{#AppArgs}"; IconFilename: "{app}\{#AppIcon}"; AppUserModelID: "oaslananka.KiCadMcpPro"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "KiCadMcpPro"; ValueData: """{app}\python\pythonw.exe"" {#AppArgs} --background"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "{#AppArgs}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Python writes caches beside the installed files; the app writes its log and pause choice.
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\KiCadMCPPro\desktop"

[Code]
procedure RunApp(const Arguments: String);
var
  Code: Integer;
  Python: String;
begin
  Python := ExpandConstant('{app}\python\pythonw.exe');
  if FileExists(Python) then
    Exec(Python, '{#AppArgs} ' + Arguments, '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  // An update cannot replace files the running app holds open.
  RunApp('--quit');
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usUninstall then
    exit;
  if SuppressibleMsgBox('Also disconnect this computer from KiCad MCP Pro Cloud?' + #13#10 +
    'Its saved key is deleted. KiCad projects and backups stay.',
    mbConfirmation, MB_YESNO, IDYES) = IDYES then
    RunApp('--cleanup')
  else
    RunApp('--quit');
end;
