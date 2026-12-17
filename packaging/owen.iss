; Inno Setup script for Owen. Build after PyInstaller:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\owen.iss
; Output: dist\OwenSetup.exe
; Installs per-user (no admin) so Owen can write config.yaml, .env and data\ next to Owen.exe.

[Setup]
AppName=Owen
AppVersion=1.0
AppPublisher=Owen Assistant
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

[Files]
Source: "..\dist\Owen\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; Default settings: never overwrite the user's own copy on upgrade.
Source: "..\config.yaml"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\.env.example"; DestDir: "{app}"; Flags: ignoreversion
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
