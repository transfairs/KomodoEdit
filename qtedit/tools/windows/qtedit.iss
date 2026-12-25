; The qtedit installer (Inno Setup 6.1 or later), from the folder
; tools/build_windows.py builds; that script runs ISCC with --installer:
;
;   ISCC /DSourceDir=<build folder> /DAppVersion=<version> /O<output dir> qtedit.iss
;
; What Komodo's WiX installer did (src/install/wix): Start Menu and
; Desktop shortcuts, App Paths, the install folder on PATH, and the
; project, package and tool file types. Per user by default, so no
; administrator is needed; the first page offers an install for all users.

#ifndef SourceDir
  #error Pass /DSourceDir=<the folder tools/build_windows.py built>
#endif
#ifndef AppVersion
  #define AppVersion "0.0.1"
#endif
#ifndef Compression
  ; /DCompression=zip for a quick test build
  #define Compression "lzma2/max"
#endif
#define AppName "KomodoEdit (Qt)"
#define AppExe "qtedit.exe"

[Setup]
AppId={{6E0B2A54-3C1D-4D69-9B7E-0F5E3A9C2D71}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=qtedit
DefaultDirName={autopf}\KomodoEdit Qt
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes
ChangesEnvironment=yes
SetupIconFile={#SourceDir}\qtedit.ico
UninstallDisplayIcon={app}\qtedit.ico
OutputBaseFilename=qtedit-{#AppVersion}-setup
Compression={#Compression}
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "path"; Description: "Add the install folder to PATH (qtedit from a command prompt)"; GroupDescription: "Desktop integration:"
Name: "associate"; Description: "Open Komodo projects, packages and tools with {#AppName}"; GroupDescription: "Desktop integration:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\qtedit.ico"; AppUserModelID: "qtedit.qtedit"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\qtedit.ico"; AppUserModelID: "qtedit.qtedit"; Tasks: desktopicon

[Registry]
; App Paths: "qtedit" in the Run dialog and from start
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#AppExe}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\{#AppExe}"; ValueType: string; ValueName: "Path"; ValueData: "{app}"
; "Open with" for any file
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"
; The file types (feature-env.wxs.in FileTypes)
Root: HKA; Subkey: "Software\Classes\qtedit.Project"; ValueType: string; ValueName: ""; ValueData: "Komodo Project File"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\qtedit.ico"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Package"; ValueType: string; ValueName: ""; ValueData: "Komodo Package"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Package\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\qtedit.ico"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Package\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Tool"; ValueType: string; ValueName: ""; ValueData: "Komodo Tool"; Flags: uninsdeletekey; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Tool\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\qtedit.ico"; Tasks: associate
Root: HKA; Subkey: "Software\Classes\qtedit.Tool\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.komodoproject"; ValueType: string; ValueName: ""; ValueData: "qtedit.Project"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.kpf"; ValueType: string; ValueName: ""; ValueData: "qtedit.Project"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.kpz"; ValueType: string; ValueName: ""; ValueData: "qtedit.Package"; Flags: uninsdeletevalue; Tasks: associate
Root: HKA; Subkey: "Software\Classes\.komodotool"; ValueType: string; ValueName: ""; ValueData: "qtedit.Tool"; Flags: uninsdeletevalue; Tasks: associate
; PATH: see [Code]

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Byte code Python writes at run time beside the installed modules.
Type: filesandordirs; Name: "{app}\python"

[Code]
function PathKey(var Root: Integer): String;
begin
  if IsAdminInstallMode then begin
    Root := HKEY_LOCAL_MACHINE;
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment';
  end else begin
    Root := HKEY_CURRENT_USER;
    Result := 'Environment';
  end;
end;

{ Whether Dir is not on PATH yet. }
function NeedsAddPath(Dir: String): Boolean;
var
  Root: Integer;
  Path: String;
begin
  if not RegQueryStringValue(Root, PathKey(Root), 'Path', Path) then begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';') = 0;
end;

{ The "path" task: the folder at the end of PATH, the user's or with an
  install for all users the system's. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Root: Integer;
  Key, Path, Dir: String;
begin
  if (CurStep <> ssPostInstall) or not WizardIsTaskSelected('path') then
    exit;
  Dir := ExpandConstant('{app}');
  if not NeedsAddPath(Dir) then
    exit;
  Key := PathKey(Root);
  if not RegQueryStringValue(Root, Key, 'Path', Path) then
    Path := '';
  if (Path <> '') and (Copy(Path, Length(Path), 1) <> ';') then
    Path := Path + ';';
  RegWriteExpandStringValue(Root, Key, 'Path', Path + Dir);
end;

{ Uninstalling takes the folder off PATH again. }
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Root, P: Integer;
  Key, Path, Dir: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  Key := PathKey(Root);
  if not RegQueryStringValue(Root, Key, 'Path', Path) then
    exit;
  Dir := ExpandConstant('{app}');
  P := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Path) + ';');
  if P = 0 then
    exit;
  { P is the index in ';' + Path + ';' of the ';' before Dir. }
  if P = 1 then
    Delete(Path, 1, Length(Dir) + 1)
  else
    Delete(Path, P - 1, Length(Dir) + 1);
  if Path = '' then
    RegDeleteValue(Root, Key, 'Path')
  else
    RegWriteExpandStringValue(Root, Key, 'Path', Path);
end;
