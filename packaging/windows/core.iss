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
CloseApplications=no
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "addtopath"; Description: "Add PFETL command-line directory (bin) to your user PATH"; Flags: checkedonce
Name: "desktopicon"; Description: "Create a desktop shortcut for PFETL Core"; Flags: unchecked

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
  HKEY_CURRENT_USER_VAL = $80000001;
  KEY_QUERY_VALUE = $0001;
  REG_SZ_TYPE = 1;
  REG_EXPAND_SZ_TYPE = 2;
  ERROR_SUCCESS_VAL = 0;
  ERROR_FILE_NOT_FOUND_VAL = 2;
  TH32CS_SNAPPROCESS = $00000002;
  INVALID_HANDLE_VAL = -1;
  MAX_PATH_LEN = 260;

type
  TProcessEntry32W = record
    dwSize: Cardinal;
    cntUsage: Cardinal;
    th32ProcessID: Cardinal;
    th32DefaultHeapID: Cardinal;
    th32ModuleID: Cardinal;
    cntThreads: Cardinal;
    th32ParentProcessID: Cardinal;
    pcPriClassBase: Longint;
    dwFlags: Cardinal;
    szExeFile: array[0..MAX_PATH_LEN - 1] of WideChar;
  end;

function RegOpenKeyExW(
  hKey: Cardinal;
  lpSubKey: string;
  ulOptions: Cardinal;
  samDesired: Cardinal;
  var phkResult: THandle
): Longint;
  external 'RegOpenKeyExW@advapi32.dll stdcall';

function RegQueryValueExW(
  hKey: THandle;
  lpValueName: string;
  lpReserved: Cardinal;
  var lpType: Cardinal;
  lpData: string;
  var lpcbData: Cardinal
): Longint;
  external 'RegQueryValueExW@advapi32.dll stdcall';

function RegCloseKey(hKey: THandle): Longint;
  external 'RegCloseKey@advapi32.dll stdcall';

function ExpandEnvironmentStringsW(
  lpSrc: string;
  lpDst: string;
  nSize: Cardinal
): Cardinal;
  external 'ExpandEnvironmentStringsW@kernel32.dll stdcall';

function CreateToolhelp32Snapshot(
  dwFlags: Cardinal;
  th32ProcessID: Cardinal
): THandle;
  external 'CreateToolhelp32Snapshot@kernel32.dll stdcall';

function Process32FirstW(
  hSnapshot: THandle;
  var lppe: TProcessEntry32W
): Boolean;
  external 'Process32FirstW@kernel32.dll stdcall';

function Process32NextW(
  hSnapshot: THandle;
  var lppe: TProcessEntry32W
): Boolean;
  external 'Process32NextW@kernel32.dll stdcall';

function CloseHandle(hObject: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function WideCharArrayToStr(const Arr: array of WideChar): string;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(Arr) - 1 do
  begin
    if Arr[I] = #0 then
      Break;
    Result := Result + Arr[I];
  end;
end;

function IsProcessRunningByName(const TargetExeName: string): Boolean;
var
  Snapshot: THandle;
  Entry: TProcessEntry32W;
  TargetLower, CurrentName: string;
begin
  Result := False;
  TargetLower := Lowercase(TargetExeName);
  Snapshot := CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
  if Snapshot = INVALID_HANDLE_VAL then
    Exit;
  try
    Entry.dwSize := SizeOf(Entry);
    if Process32FirstW(Snapshot, Entry) then
    begin
      repeat
        CurrentName := Lowercase(WideCharArrayToStr(Entry.szExeFile));
        if CurrentName = TargetLower then
        begin
          Result := True;
          Exit;
        end;
      until not Process32NextW(Snapshot, Entry);
    end;
  finally
    CloseHandle(Snapshot);
  end;
end;

function CheckNoCoreProcessesRunning(const ActionName: string): Boolean;
var
  Msg: string;
begin
  Result := True;
  if IsProcessRunningByName('{#ConsoleExe}') or IsProcessRunningByName('{#DesktopExe}') then
  begin
    Msg := 'PFETL Core (' + '{#ConsoleExe}' + ' or ' + '{#DesktopExe}' +
           ') is currently running. Please close all PFETL Core windows and ' +
           'active pipeline runs before ' + ActionName + '.';
    Log(Msg);
    if not WizardSilent then
      MsgBox(Msg, mbError, MB_OK);
    Result := False;
  end;
end;

function InitializeSetup(): Boolean;
begin
  Result := CheckNoCoreProcessesRunning('installing or upgrading');
end;

function InitializeUninstall(): Boolean;
begin
  Result := CheckNoCoreProcessesRunning('uninstalling');
end;

function ExpandWindowsEnv(const RawValue: string): string;
var
  Buf: string;
  Needed, BufLen: Cardinal;
begin
  Result := RawValue;
  if RawValue = '' then
    Exit;
  BufLen := 32768;
  SetLength(Buf, BufLen);
  Needed := ExpandEnvironmentStringsW(RawValue, Buf, BufLen);
  if (Needed > 0) and (Needed <= BufLen) then
    Result := Copy(Buf, 1, Needed - 1);
end;

function NormalizePathToken(const RawToken: string): string;
var
  S: string;
begin
  S := Trim(RawToken);
  if (Length(S) >= 2) and (S[1] = '"') and (S[Length(S)] = '"') then
    S := Copy(S, 2, Length(S) - 2);
  S := ExpandWindowsEnv(S);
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
    if (Trim(Tokens[I]) <> '') and (NormalizePathToken(Tokens[I]) = NormTarget) then
    begin
      Result := True;
      Exit;
    end;
  end;
end;

function RemoveOwnedTokenOnce(
  const RawPath, OwnedToken: string;
  var OutPath: string;
  var OutModified: Boolean
): Boolean;
var
  Tokens, Kept: TArrayOfString;
  NormOwned, OwnedLower: string;
  I, MatchIdx, ExactIdx, MatchCount, KeptCount: Integer;
begin
  Result := True;
  OutModified := False;
  OutPath := RawPath;
  Tokens := SplitPathTokens(RawPath);
  OwnedLower := Lowercase(Trim(OwnedToken));
  NormOwned := NormalizePathToken(OwnedToken);
  ExactIdx := -1;
  MatchIdx := -1;
  MatchCount := 0;

  for I := 0 to GetArrayLength(Tokens) - 1 do
  begin
    if Trim(Tokens[I]) = '' then
      Continue;
    if (ExactIdx = -1) and (Lowercase(Trim(Tokens[I])) = OwnedLower) then
      ExactIdx := I;
    if NormalizePathToken(Tokens[I]) = NormOwned then
    begin
      MatchIdx := I;
      MatchCount := MatchCount + 1;
    end;
  end;

  if ExactIdx <> -1 then
    MatchIdx := ExactIdx
  else if MatchCount = 0 then
    Exit
  else if MatchCount > 1 then
  begin
    Log('Skipping ambiguous PATH removal for owned token (multiple equivalent entries found): ' + OwnedToken);
    Result := False;
    Exit;
  end;

  SetArrayLength(Kept, 0);
  KeptCount := 0;
  for I := 0 to GetArrayLength(Tokens) - 1 do
  begin
    if I <> MatchIdx then
    begin
      SetArrayLength(Kept, KeptCount + 1);
      Kept[KeptCount] := Tokens[I];
      KeptCount := KeptCount + 1;
    end;
  end;
  OutPath := JoinPathTokens(Kept);
  OutModified := True;
end;

function ReadRawUserPath(var OutPath: string; var OutValueType: Cardinal): Boolean;
var
  KeyHandle: THandle;
  OpenRes, QueryRes: Longint;
  ValType, DataBytes: Cardinal;
  Buf: string;
  CharLen: Integer;
begin
  Result := False;
  OutPath := '';
  OutValueType := REG_EXPAND_SZ_TYPE;

  OpenRes := RegOpenKeyExW(HKEY_CURRENT_USER_VAL, EnvSubKey, 0, KEY_QUERY_VALUE, KeyHandle);
  if OpenRes = ERROR_FILE_NOT_FOUND_VAL then
  begin
    Result := True;
    Exit;
  end;
  if OpenRes <> ERROR_SUCCESS_VAL then
  begin
    Log('Failed to open HKCU\Environment for reading; leaving PATH untouched.');
    Exit;
  end;

  try
    ValType := 0;
    DataBytes := 0;
    QueryRes := RegQueryValueExW(KeyHandle, PathValueName, 0, ValType, '', DataBytes);
    if QueryRes = ERROR_FILE_NOT_FOUND_VAL then
    begin
      Result := True;
      Exit;
    end;
    if QueryRes <> ERROR_SUCCESS_VAL then
    begin
      Log('Failed to query HKCU\Environment\Path size; leaving PATH untouched.');
      Exit;
    end;
    if (ValType <> REG_SZ_TYPE) and (ValType <> REG_EXPAND_SZ_TYPE) then
    begin
      Log('Unexpected registry type for HKCU\Environment\Path; leaving PATH untouched.');
      Exit;
    end;

    OutValueType := ValType;
    if DataBytes = 0 then
    begin
      Result := True;
      Exit;
    end;

    CharLen := (DataBytes div 2) + 1;
    SetLength(Buf, CharLen);
    QueryRes := RegQueryValueExW(KeyHandle, PathValueName, 0, ValType, Buf, DataBytes);
    if QueryRes <> ERROR_SUCCESS_VAL then
    begin
      Log('Failed to read HKCU\Environment\Path value; leaving PATH untouched.');
      Exit;
    end;

    OutPath := Trim(Buf);
    Result := True;
  finally
    RegCloseKey(KeyHandle);
  end;
end;

function WriteRawUserPath(const NewPath: string; const ValueType: Cardinal): Boolean;
begin
  if ValueType = REG_EXPAND_SZ_TYPE then
    Result := RegWriteExpandStringValue(HKCU, EnvSubKey, PathValueName, NewPath)
  else if ValueType = REG_SZ_TYPE then
    Result := RegWriteStringValue(HKCU, EnvSubKey, PathValueName, NewPath)
  else
    Result := False;
end;

function ClearOwnedPathMetadata(): Boolean;
begin
  RegDeleteValue(HKCU, '{#RegKey}', OwnedEntryValueName);
  Result := RegWriteDWordValue(HKCU, '{#RegKey}', PathAddedValueName, 0);
end;

procedure RemoveOwnedPathEntry();
var
  RawPath, OwnedEntry, Updated: string;
  ValueType, PathAdded: Cardinal;
  Modified: Boolean;
begin
  if not RegQueryDWordValue(HKCU, '{#RegKey}', PathAddedValueName, PathAdded) then
    Exit;
  if PathAdded <> 1 then
    Exit;
  if not RegQueryStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, OwnedEntry) then
    Exit;
  if Trim(OwnedEntry) = '' then
    Exit;
  if not ReadRawUserPath(RawPath, ValueType) then
    Exit;

  if not RemoveOwnedTokenOnce(RawPath, OwnedEntry, Updated, Modified) then
    Exit;

  if Modified then
  begin
    if not WriteRawUserPath(Updated, ValueType) then
    begin
      Log('Failed to remove owned PATH entry; retaining ownership metadata for retry.');
      Exit;
    end;
  end;
  ClearOwnedPathMetadata();
end;

procedure UpdateUserPathAfterInstall();
var
  BinDir, RawPath, WorkingPath, PrevOwned, NewPath: string;
  ValueType, PrevAdded: Cardinal;
  Relocated, RemovedOld, OldModified, BinAlreadyPresent: Boolean;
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

  if not ReadRawUserPath(RawPath, ValueType) then
    Exit;

  PrevAdded := 0;
  PrevOwned := '';
  RegQueryDWordValue(HKCU, '{#RegKey}', PathAddedValueName, PrevAdded);
  RegQueryStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, PrevOwned);

  WorkingPath := RawPath;
  RemovedOld := False;
  Relocated := (PrevAdded = 1) and (Trim(PrevOwned) <> '') and
               (NormalizePathToken(PrevOwned) <> NormalizePathToken(BinDir));

  if Relocated then
  begin
    if not RemoveOwnedTokenOnce(WorkingPath, PrevOwned, WorkingPath, OldModified) then
      Exit;
    RemovedOld := OldModified;
  end;

  BinAlreadyPresent := PathContainsToken(WorkingPath, BinDir);

  if BinAlreadyPresent then
  begin
    if Relocated then
    begin
      if RemovedOld then
      begin
        if not WriteRawUserPath(WorkingPath, ValueType) then
        begin
          Log('Failed to remove previous owned PATH entry during relocation.');
          Exit;
        end;
      end;
      ClearOwnedPathMetadata();
    end;
    Exit;
  end;

  if Trim(WorkingPath) = '' then
    NewPath := BinDir
  else
    NewPath := WorkingPath + ';' + BinDir;

  if WriteRawUserPath(NewPath, ValueType) then
  begin
    if RegWriteStringValue(HKCU, '{#RegKey}', OwnedEntryValueName, BinDir) then
      RegWriteDWordValue(HKCU, '{#RegKey}', PathAddedValueName, 1);
  end
  else
  begin
    Log('Failed to write HKCU\Environment\Path; preserving previous ownership metadata.');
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
