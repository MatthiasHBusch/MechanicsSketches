; Inno Setup script of MechanicsSketches for Windows: one Setup.exe with Python and every package.
; Do not compile it by hand: installer/build_installer.py stages the files and passes the defines below to ISCC.
;
; Per user, no administrator rights. Layout of the installation:
;   {app}\runtime\                 Python with MechanicsSketches and its packages (replaced whole by every installation)
;   {app}\mechanicssketches-installation.txt   marker: this folder is an installation of MechanicsSketches
;   {app}\mechanicssketches.ico    icon of the shortcuts, of .msketch files and of the uninstall entry
;   {app}\LICENSE.txt              the MIT licence of MechanicsSketches
;   {app}\THIRD_PARTY_NOTICES.txt  the licences of Qt and PySide6 (LGPL v3), how to replace them and where
;                                  the source code is
;   {app}\LGPL-3.0.txt             the texts of the LGPL v3 and the GPL v3
;   {app}\THIRD_PARTY_LICENSES.txt licences of everything bundled (written at build time)
;   {app}\BUILD_INFO.txt           version, commit and Python of this build
; The shortcuts run  runtime\pythonw.exe -I -m MechanicsSketches.app  (app.py); .msketch files open the same way.
; Settings and discovery files live in %LOCALAPPDATA%\MechanicsSketches (platform_util.app_data_dir); the
; uninstaller asks about them.
;
; Nothing that is not the installer's own is ever deleted or overwritten: Setup refuses an existing folder that is
; neither empty nor an earlier installation (recognised by the marker and the AppId in it), and the runtime folder is
; deleted (before an installation over an earlier one, and on removal) only where the marker is.

#ifndef AppVersion
  #error Run installer/build_installer.py; it passes AppVersion, VersionNumeric, StageDir, RepoDir, OutputDir and InfoPage.
#endif

#define AppName "MechanicsSketches"
; fixed for every version: an installation of a new version replaces the old one
#define AppIdPlain "413DF04E-C428-4EB4-8807-2482EBD0565C"
; the named mutexes of a running editor and of a running MCP server (platform_util.EDITOR_MUTEX, MCP_MUTEX)
#define EditorMutex "MechanicsSketchesEditor"
#define McpMutex "MechanicsSketchesMCP"
; the marker file, written by build_installer.py with the AppId in it
#define Marker "mechanicssketches-installation.txt"
; the folder of settings and discovery files under %LOCALAPPDATA% (platform_util.APP_NAME)
#define DataFolder "MechanicsSketches"
; the taskbar groups the editor's windows under the shortcut
#define AppUserModel "MatthiasHBusch.MechanicsSketches"
; the file type of saved sketches (platform_util.SKETCH_EXTENSION)
#define SketchExt ".msketch"
#define ProgId "MechanicsSketches.Sketch"
#define Editor "-I -m MechanicsSketches.app"

[Setup]
AppId={{{#AppIdPlain}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Matthias Busch
AppPublisherURL=https://github.com/MatthiasHBusch/MechanicsSketches
AppSupportURL=https://github.com/MatthiasHBusch/MechanicsSketches/issues
AppUpdatesURL=https://github.com/MatthiasHBusch/MechanicsSketches/releases
VersionInfoVersion={#VersionNumeric}
VersionInfoProductVersion={#VersionNumeric}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DirExistsWarning=no
DisableProgramGroupPage=yes
AllowNoIcons=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex={#EditorMutex},{#McpMutex}
; information, not an agreement: the MIT licence and the LGPL v3 need no acceptance to install or run the program
InfoBeforeFile={#InfoPage}
SetupIconFile={#RepoDir}\installer\mechanicssketches.ico
UninstallDisplayIcon={app}\mechanicssketches.ico
UninstallDisplayName={#AppName}
ChangesAssociations=yes
WizardStyle=modern
ShowLanguageDialog=auto
OutputDir={#OutputDir}
OutputBaseFilename=MechanicsSketches-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Messages]
english.SetupAppRunningError=Setup has detected that %1 is running: an editor window, or its MCP server, which an AI client such as Claude Desktop starts.%n%nPlease close every MechanicsSketches window and quit the AI client (also in the notification area). Then click OK to continue, or Cancel to exit.
english.UninstallAppRunningError=Uninstall has detected that %1 is running: an editor window, or its MCP server, which an AI client such as Claude Desktop starts.%n%nPlease close every MechanicsSketches window and quit the AI client (also in the notification area). Then click OK to continue, or Cancel to exit.
german.SetupAppRunningError=Das Setup hat festgestellt, dass %1 läuft: ein Editorfenster oder der MCP-Server, den ein KI-Client wie Claude Desktop startet.%n%nBitte schließen Sie alle Fenster von MechanicsSketches und beenden Sie den KI-Client (auch im Infobereich der Taskleiste). Klicken Sie dann auf "OK", um fortzufahren, oder auf "Abbrechen", um das Setup zu beenden.
german.UninstallAppRunningError=Die Deinstallation hat festgestellt, dass %1 läuft: ein Editorfenster oder der MCP-Server, den ein KI-Client wie Claude Desktop startet.%n%nBitte schließen Sie alle Fenster von MechanicsSketches und beenden Sie den KI-Client (auch im Infobereich der Taskleiste). Klicken Sie dann auf "OK", um fortzufahren, oder auf "Abbrechen", um die Deinstallation zu beenden.

[CustomMessages]
english.ForeignFolder=The folder%n%n%1%n%nalready holds other files and is not an installation of MechanicsSketches, or it is a link to another place. Setup does not install into it, so that nothing in it is overwritten or deleted.%n%nChoose a new or empty folder. (An earlier installation of MechanicsSketches is replaced; files you put next to the program stay, but everything inside its folder "runtime" belongs to the program.)
german.ForeignFolder=Der Ordner%n%n%1%n%nenthält bereits andere Dateien und ist keine Installation von MechanicsSketches, oder er ist eine Verknüpfung zu einem anderen Ort. Das Setup installiert nicht dorthin, damit darin nichts überschrieben oder gelöscht wird.%n%nWählen Sie einen neuen oder leeren Ordner. (Eine frühere Installation von MechanicsSketches wird ersetzt; Dateien, die Sie neben das Programm legen, bleiben erhalten, aber alles im Ordner "runtime" gehört zum Programm.)
english.DeleteUserData=Also delete the settings of MechanicsSketches and the files its editor and MCP server keep for each other?%n%n%1%n%nThis folder is shared with a pip installation of MechanicsSketches by the same user. Your sketches (.msketch files) are not in it and stay where you saved them.%n%nChoose No to keep it, for example for a later installation.
german.DeleteUserData=Auch die Einstellungen von MechanicsSketches und die Dateien löschen, die Editor und MCP-Server füreinander ablegen?%n%n%1%n%nDiesen Ordner nutzt auch eine pip-Installation von MechanicsSketches desselben Benutzers. Ihre Skizzen (.msketch-Dateien) liegen nicht darin und bleiben, wo Sie sie gespeichert haben.%n%nWählen Sie "Nein", um ihn zu behalten, etwa für eine spätere Installation.
english.AssocGroup=File type:
german.AssocGroup=Dateityp:
english.AssocTask=Open sketches (.msketch) with MechanicsSketches
german.AssocTask=Skizzen (.msketch) mit MechanicsSketches öffnen
english.SketchFileType=MechanicsSketches sketch
german.SketchFileType=MechanicsSketches-Skizze
english.ShortcutComment=Draw sketches of engineering mechanics
german.ShortcutComment=Skizzen der Technischen Mechanik zeichnen

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "fileassoc"; Description: "{cm:AssocTask}"; GroupDescription: "{cm:AssocGroup}"

[InstallDelete]
; an installation over an earlier one: no file of the old Python tree stays behind (only in our own folder)
Type: filesandordirs; Name: "{app}\runtime"; Check: OwnRuntime(ExpandConstant('{app}'))

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Editor}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\mechanicssketches.ico"; Comment: "{cm:ShortcutComment}"; AppUserModelID: "{#AppUserModel}"; Check: not WizardNoIcons
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Editor}"; WorkingDir: "{userdocs}"; IconFilename: "{app}\mechanicssketches.ico"; Comment: "{cm:ShortcutComment}"; AppUserModelID: "{#AppUserModel}"; Tasks: desktopicon

[Registry]
; the file type .msketch for this user (HKA is HKCU: Setup runs without administrator rights). The default value of
; .msketch is removed on uninstall only while it still names this ProgId (CurUninstallStepChanged).
Root: HKA; Subkey: "Software\Classes\{#SketchExt}"; ValueType: string; ValueName: ""; ValueData: "{#ProgId}"; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#SketchExt}\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "{cm:SketchFileType}"; Flags: uninsdeletekey; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "{#AppUserModel}"; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\mechanicssketches.ico"; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\runtime\pythonw.exe"" {#Editor} ""%1"""; Tasks: fileassoc

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "{#Editor}"; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: postinstall nowait skipifsilent

[Code]
{ Is the path a junction, a symbolic link or another reparse point (or cannot be inspected)? }
function ReparsePoint(Dir: String): Boolean;
var
  F: TFindRec;
begin
  Result := False;
  Dir := RemoveBackslashUnlessRoot(Dir);
  if not (DirExists(Dir) or FileExists(Dir)) then
    exit;
  if FindFirst(Dir, F) then
  try
    Result := (F.Attributes and $400) <> 0;           { FILE_ATTRIBUTE_REPARSE_POINT }
  finally
    FindClose(F);
  end
  else
    Result := True;                                   { cannot be inspected: treat as foreign }
end;

{ Is Dir an installation of this application (not a link to somewhere else)? Its marker file names the AppId. }
function OwnInstallation(Dir: String): Boolean;
var
  Text: AnsiString;
begin
  Result := (not ReparsePoint(Dir)) and LoadStringFromFile(AddBackslash(Dir) + '{#Marker}', Text) and
            (Pos('{#AppIdPlain}', String(Text)) > 0);
end;

{ The runtime folder may be deleted: it lies in our own installation and is a real folder, not a link. }
function OwnRuntime(Dir: String): Boolean;
begin
  Result := OwnInstallation(Dir) and not ReparsePoint(AddBackslash(Dir) + 'runtime');
end;

{ Something at that path that holds anything at all, or that cannot be listed: fails closed. A path that does not
  exist is empty; a file at that path is not. }
function NotEmpty(Dir: String): Boolean;
var
  F: TFindRec;
begin
  Result := True;
  if FileExists(Dir) and not DirExists(Dir) then
    exit;                                             { a file, not a folder }
  if not DirExists(Dir) then
  begin
    Result := False;
    exit;
  end;
  if not FindFirst(AddBackslash(Dir) + '*', F) then
    exit;                                             { cannot be listed: not empty }
  try
    Result := False;
    repeat
      if (F.Name <> '.') and (F.Name <> '..') then
      begin
        Result := True;
        exit;
      end;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

{ Refused: a junction or other reparse point (it points somewhere else), and anything not empty that is not an
  earlier installation. }
function ForeignFolder(Dir: String): Boolean;
begin
  Result := ReparsePoint(Dir) or (NotEmpty(Dir) and not OwnInstallation(Dir));
end;

{ Interactive: refuse the folder on the folder page already (silent: PrepareToInstall below refuses it). }
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and not WizardSilent and ForeignFolder(WizardDirValue) then
  begin
    MsgBox(FmtMessage(CustomMessage('ForeignFolder'), [WizardDirValue]), mbError, MB_OK);
    Result := False;
  end;
end;

{ Interactive and silent (/DIR=...): the last check before anything is written; Setup ends with exit code 7. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if ForeignFolder(ExpandConstant('{app}')) then
    Result := FmtMessage(CustomMessage('ForeignFolder'), [ExpandConstant('{app}')]);
end;

{ The default value of .msketch goes only while it still names our ProgId (another program may have taken the
  file type over since); the keys go when they are empty. }
procedure RemoveSketchType();
var
  Value: String;
begin
  if RegQueryStringValue(HKCU, 'Software\Classes\{#SketchExt}', '', Value) and (Value = '{#ProgId}') then
    RegDeleteValue(HKCU, 'Software\Classes\{#SketchExt}', '');
  RegDeleteKeyIfEmpty(HKCU, 'Software\Classes\{#SketchExt}\OpenWithProgids');
  RegDeleteKeyIfEmpty(HKCU, 'Software\Classes\{#SketchExt}');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  { files the runtime wrote after the installation: only in our own folder }
  if (CurUninstallStep = usUninstall) and OwnRuntime(ExpandConstant('{app}')) then
    DelTree(ExpandConstant('{app}\runtime'), True, True, True);
  if CurUninstallStep = usPostUninstall then
    RemoveSketchType();
  if (CurUninstallStep <> usPostUninstall) or UninstallSilent then
    exit;                                  { a silent uninstall keeps the settings }
  Data := ExpandConstant('{localappdata}\{#DataFolder}');
  if (not DirExists(Data)) or ReparsePoint(Data) then
    exit;                                  { nothing there, or a link to somewhere else: not ours to delete }
  if MsgBox(FmtMessage(CustomMessage('DeleteUserData'), [Data]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    DelTree(Data, True, True, True);
end;
