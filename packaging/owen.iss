; Inno Setup script for Owen. Build after PyInstaller:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\owen.iss
; Output: dist\OwenSetup.exe
; Installs per-user (no admin) so Owen can write config.yaml, .env and data\ next to Owen.exe.

[Setup]
; The same id as every earlier install (Inno's default was the name), so a new setup replaces the old one.
AppId=Owen
AppName=Owen
; Keep in step with owen/__init__.py __version__ (a test checks).
AppVersion=0.1.1
AppPublisher=Owen contributors
AppPublisherURL=https://github.com/DaraTheGod/owen-assistant
LicenseFile=..\LICENSE
DefaultDirName={localappdata}\Programs\Owen
DefaultGroupName=Owen
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=OwenSetup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\Owen.exe

[Tasks]
Name: "autostart"; Description: "Start Owen when I sign in to Windows (you can change this later in the Control Center)"; Flags: checkedonce
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; The old version goes first: its program files (a new build has other file names), and the start-up shortcut from
; before Owen was installed ("Jarvis", which started the project folder's copy). config.yaml, .env and data\ stay.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\Owen.exe"
Type: files; Name: "{userstartup}\Jarvis.lnk"
Type: files; Name: "{userdesktop}\Jarvis.lnk"

[Files]
Source: "stop_owen.ps1"; Flags: dontcopy
Source: "..\dist\Owen\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Default settings: never overwrite the user's own copy on upgrade.
Source: "..\config.yaml"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
; Optional custom wake word, if you trained one (see docs\wake-word.md).
Source: "..\models\*.onnx"; DestDir: "{app}\models"; Flags: skipifsourcedoesntexist onlyifdoesntexist

[Icons]
Name: "{group}\Owen"; Filename: "{app}\Owen.exe"
Name: "{group}\Uninstall Owen"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Owen"; Filename: "{app}\Owen.exe"; Tasks: desktopicon
; Same name and folder the Control Center toggle uses (owen\core\startup.py).
Name: "{userstartup}\Owen"; Filename: "{app}\Owen.exe"; WorkingDir: "{app}"; Tasks: autostart

[Run]
Filename: "{app}\Owen.exe"; Description: "Start Owen now"; Flags: nowait postinstall skipifsilent

[Code]
// Every Owen that runs now stops first: the installed Owen.exe, and a copy started from a project folder
// (python main.py next to owen\core\app.py). Otherwise its files are in use, or it keeps answering instead of the new one.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Owen.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  ExtractTemporaryFile('stop_owen.ps1');
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{tmp}\stop_owen.ps1') + '"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(800);
  Result := '';
end;

// A private PROFILE.md in the project folder is not packed into the installer. Owen only notes where it is.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Profile: String;
  Lines: TArrayOfString;
begin
  Profile := ExpandFileName(ExpandConstant('{src}\..\PROFILE.md'));
  if (CurStep = ssPostInstall) and FileExists(Profile) then begin
    ForceDirectories(ExpandConstant('{app}\data'));
    SetArrayLength(Lines, 1);
    Lines[0] := Profile;
    SaveStringsToUTF8File(ExpandConstant('{app}\data\profile_path.txt'), Lines, False);
  end;
end;

[UninstallDelete]
Type: files; Name: "{userstartup}\Owen.lnk"
