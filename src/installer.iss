; makes Awoovie-Setup.exe, build.py runs it with Inno Setup and fills in Version, Numbers, Exe and Out
#define Id "31C4DA06-4347-4F73-99DD-14722406CA23"
#define Run "Software\Microsoft\Windows\CurrentVersion\Run"

[Setup]
; the same forever, or Windows takes a new version for another app. updates.py has it too
AppId={{{#Id}}
AppName=Awoovie
AppVersion={#Version}
AppVerName=Awoovie {#Version}
AppPublisher=maybeJari
AppPublisherURL=https://github.com/maybeJari/Awoovie
AppSupportURL=https://github.com/maybeJari/Awoovie/issues
VersionInfoVersion={#Numbers}
; settings are next to the exe and the app updates itself, so it needs a folder it may write to
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Awoovie
DisableDirPage=no
DisableProgramGroupPage=yes
DirExistsWarning=no
ArchitecturesAllowed=x64compatible
MinVersion=10.0
CloseApplications=force
RestartApplications=no
SetupIconFile=pages\shared\icon.ico
UninstallDisplayIcon={app}\Awoovie.exe
UninstallDisplayName=Awoovie
WizardStyle=modern dynamic
Compression=lzma2
OutputDir={#Out}
OutputBaseFilename=Awoovie-Setup

[Tasks]
Name: desktop; Description: "Put an icon on the desktop"
Name: autostart; Description: "Start with Windows, hidden next to the clock"; Flags: unchecked; Check: IsNew

[Files]
Source: "{#Exe}"; DestDir: "{app}"; DestName: "Awoovie.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Awoovie"; Filename: "{app}\Awoovie.exe"
Name: "{autodesktop}\Awoovie"; Filename: "{app}\Awoovie.exe"; Tasks: desktop

[Registry]
; what the switch in Settings does
Root: HKCU; Subkey: "{#Run}"; ValueType: string; ValueName: "Awoovie"; ValueData: """{app}\Awoovie.exe"" --no-window"; Tasks: autostart

[Run]
Filename: "{app}\Awoovie.exe"; Description: "Open Awoovie"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\Awoovie.exe"; Parameters: "--quit"; RunOnceId: "Quit"; Flags: runhidden

[UninstallDelete]
Type: files; Name: "{app}\Awoovie-before-update.exe"
Type: files; Name: "{app}\Awoovie-new.exe"

[Code]
function IsNew: Boolean;
begin
  // later the switch in Settings decides
  Result := not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#Id}}_is1');
end;

function UpdateReadyMemo(Space, NewLine, UserInfo, Dir, SetupType, Components, Group, Tasks: String): String;
begin
  Result := Dir + NewLine + NewLine;
  if Tasks <> '' then
    Result := Result + Tasks + NewLine + NewLine;
  Result := Result + 'If Awoovie is running, Setup closes it. That stops the website and any conversions.';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  // the new one asks, versions before 1.2.0 do not know how to
  ExtractTemporaryFile(ExtractFileName('{#Exe}'));
  Exec(ExpandConstant('{tmp}\') + ExtractFileName('{#Exe}'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Command: String;
begin
  if Step <> usPostUninstall then
    exit;
  // only when it starts this copy, there can be another one
  if RegQueryStringValue(HKCU, '{#Run}', 'Awoovie', Command) then
    if Pos(Lowercase(ExpandConstant('"{app}\Awoovie.exe"')), Lowercase(Command)) = 1 then
      RegDeleteValue(HKCU, '{#Run}', 'Awoovie');
  if not DirExists(ExpandConstant('{app}\data')) then
    exit;
  if SuppressibleMsgBox('Also delete your settings, accounts, added plugins and the programs Awoovie downloaded?' + #13#10#13#10 +
      'This can''t be undone. Your videos are kept either way.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
  begin
    DelTree(ExpandConstant('{app}\data'), True, True, True);
    DelTree(ExpandConstant('{app}\server'), True, True, True);
    DelTree(ExpandConstant('{app}\plugins'), True, True, True);
    RemoveDir(ExpandConstant('{app}'));
  end;
end;
