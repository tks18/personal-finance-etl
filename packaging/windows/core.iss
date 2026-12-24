; Per-user Inno Setup installer script for PFETL Core.
; Version, source bundle directory, and output locations are injected dynamically by ISCC /D flags.

#ifndef AppVersion
  #error "AppVersion must be passed via /DAppVersion=..."
#endif
#ifndef SourceDir
  #error "SourceDir must be passed via /DSourceDir=..."
#endif
#ifndef OutputDir
  #error "OutputDir must be passed via /DOutputDir=..."
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "PFETL-Core-" + AppVersion + "-windows-x64-setup"
#endif

#define AppName "PFETL Core"
#define AppPublisher "Sudharshan TK"
#define AppURL "https://github.com/tks18/personal-finance-etl"
#define ConsoleExe "PFETL.exe"
#define DesktopExe "PFETL Desktop.exe"
#define RegKey "Software\PFETL\Core"

[Setup]
AppId={{8B5E4E9C-3F1D-4A72-9C64-D8B2A1E5F031}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={localappdata}\Programs\PFETL\Core
DefaultGroupName=PFETL
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesEnvironment=yes
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile={#SourcePath}\..\..\src\personal_finance_etl\presentation\assets\logo.ico
UninstallDisplayIcon={app}\bin\{#DesktopExe}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "addtopath"; Description: "Add PFETL command-line directory (bin) to your user PATH"; Flags: checkedonce
Name: "desktopicon"; Description: "Create a desktop shortcut for PFETL Core"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\bin"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}\bin"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\PFETL Core"; Filename: "{app}\bin\{#DesktopExe}"; WorkingDir: "{app}\bin"
Name: "{autodesktop}\PFETL Core"; Filename: "{app}\bin\{#DesktopExe}"; WorkingDir: "{app}\bin"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "{#RegKey}"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletevalue

[Code]
const
  EnvSubKey = 'Environment';
  PathValueName = 'Path';
  OwnedEntryValueName = 'PathOwnedEntry';
  PathAddedValueName = 'PathAdded';

function NormalizePathToken(const RawToken: string): string;
var
  S: string;
begin
  S := Trim(RawToken);
  if (Length(S) >= 2) and (S[1] = '"') and (S[Length(S)] = '"') then
    S := Copy(S, 2, Length(S) - 2);
  S := ExpandConstant(S);
  while (Length(S) > 3) and (S[Length(S)] = '\') do
    S := Copy(S, 1, Length(S) - 1);
  Result := Lowercase(S);
end;

function SplitPathTokens(const RawPath: string): TArrayOfString;
var
  Rest, Token: string;
  SepPos, Count: Integer;
begin
  SetArrayLength(Result, 0);
  Count := 0;
  Rest := RawPath;
  while Rest <> '' do
  begin
    SepPos := Pos(';', Rest);
    if SepPos = 0 then
    begin
      Token := Rest;
      Rest := '';
    end
    else
    begin
      Token := Copy(Rest, 1, SepPos - 1);
      Rest := Copy(Rest, SepPos + 1, Length(Rest));
    end;
    SetArrayLength(Result, Count + 1);
    Result[Count] := Token;
    Count := Count + 1;
  end;
end;

function JoinPathTokens(const Tokens: TArrayOfString): string;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(Tokens) - 1 do
  begin
    if Trim(Tokens[I]) = '' then
      Continue;
    if Result <> '' then
      Result := Result + ';';
    Result := Result + Tokens[I];
  end;
end;

function PathContainsToken(const RawPath, Target: string): Boolean;
var
  Tokens: TArrayOfString;
  NormTarget: string;
  I: Integer;
begin
  Result := False;
  NormTarget := NormalizePathToken(Target);
  Tokens := SplitPathTokens(RawPath);
  for I := 0 to GetArrayLength(Tokens) - 1 do
  begin
    if NormalizePathToken(Tokens[I]) = NormTarget then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

function RemoveTokenFromPath(const RawPath, Target: string): string;
var
  Tokens, Kept: TArrayOfString;
  NormTarget: string;
  I, KeptCount: Integer;
begin
  NormTarget := NormalizePathToken(Target);
  Tokens := SplitPathTokens(RawPath);
  SetArrayLength(Kept, 0);
  KeptCount := 0;
  for I := 0 to GetArrayLength(Tokens) - 1 do
  begin
    if NormalizePathToken(Tokens[I]) <> NormTarget then
    begin
      SetArrayLength(Kept, KeptCount + 1);
      Kept[KeptCount] := Tokens[I];
      KeptCount := KeptCount + 1;
    end;
  end;
  Result := JoinPathTokens(Kept);
end;

function ReadRawUserPath(var OutPath: string; var IsExpandSz: Boolean): Boolean;
begin
  IsExpandSz := True;
  OutPath := '';
  if not RegValueExists(HKCU, EnvSubKey, PathValueName) then
  begin
    Result := True;
    Exit;
  end;
  if RegQueryStringValue(HKCU, EnvSubKey, PathValueName, OutPath) then
  begin
    IsExpandSz := (Pos('%', OutPath) > 0);
    Result := True;
    Exit;
  end;
  Result := False;
end;

function WriteRawUserPath(const NewPath: string; const IsExpandSz: Boolean): Boolean;
begin
  if IsExpandSz then
    Result := RegWriteExpandStringValue(HKCU, EnvSubKey, PathValueName, NewPath)
  else
    Result := RegWriteStringValue(HKCU, EnvSubKey, PathValueName, NewPath);
end;

procedure RemoveOwnedPathEntry();
var
  RawPath, OwnedEntry: string;
  IsExpandSz: Boolean;
  PathAdded: Cardinal;
  Updated: string;
begin
  if not RegQueryDWordValue(HKCU, '{#RegKey}', PathAddedValueName, PathAdded) then
    Exit;
  if PathAdded <> 1 then
    Exit;
  if not RegQueryStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, OwnedEntry) then
    Exit;
  if Trim(OwnedEntry) = '' then
    Exit;
  if not ReadRawUserPath(RawPath, IsExpandSz) then
    Exit;
  if PathContainsToken(RawPath, OwnedEntry) then
  begin
    Updated := RemoveTokenFromPath(RawPath, OwnedEntry);
    WriteRawUserPath(Updated, IsExpandSz);
  end;
  RegDeleteValue(HKCU, '{#RegKey}', OwnedEntryValueName);
  RegWriteDWordValue(HKCU, '{#RegKey}', PathAddedValueName, 0);
end;

procedure UpdateUserPathAfterInstall();
var
  BinDir, RawPath, PrevOwned, NewPath: string;
  IsExpandSz: Boolean;
  PrevAdded: Cardinal;
begin
  BinDir := ExpandConstant('{app}\bin');
  if Pos(';', BinDir) > 0 then
  begin
    Log('Skipping PATH update because install directory contains a semicolon: ' + BinDir);
    Exit;
  end;

  if not WizardIsTaskSelected('addtopath') then
  begin
    RemoveOwnedPathEntry();
    Exit;
  end;

  if not ReadRawUserPath(RawPath, IsExpandSz) then
    Exit;

  PrevAdded := 0;
  PrevOwned := '';
  RegQueryDWordValue(HKCU, '{#RegKey}', PathAddedValueName, PrevAdded);
  RegQueryStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, PrevOwned);

  if (PrevAdded = 1) and (PrevOwned <> '') and
     (NormalizePathToken(PrevOwned) <> NormalizePathToken(BinDir)) then
  begin
    RawPath := RemoveTokenFromPath(RawPath, PrevOwned);
  end;

  if PathContainsToken(RawPath, BinDir) then
  begin
    if (PrevAdded = 1) and (NormalizePathToken(PrevOwned) = NormalizePathToken(BinDir)) then
      Exit;
    Exit;
  end;

  if Trim(RawPath) = '' then
    NewPath := BinDir
  else
    NewPath := RawPath + ';' + BinDir;

  if WriteRawUserPath(NewPath, IsExpandSz) then
  begin
    RegWriteStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, BinDir);
    RegWriteDWordValue(HKCU, '{#RegKey}', PathAddedValueName, 1);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    UpdateUserPathAfterInstall();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RemoveOwnedPathEntry();
    RegDeleteKeyIfEmpty(HKCU, '{#RegKey}');
  end;
end;
