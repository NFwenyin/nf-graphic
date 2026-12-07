; NF Graphic v6.39.0 安装脚本（Inno Setup 7）
#define MyAppName "NF Graphic"
#define MyAppVersion "6.39.0"
#define MyAppPublisher "NF Graphic"
#define MyAppExeName "NF Graphic v6.39.0.exe"
#define MyAppIcon "E:\NF Graphic\NF Graphic图标.ico"
#define MySourceDir "E:\NF Graphic\dist\NF Graphic v6.39.0"

[Setup]
AppId={{8F3C1D92-6A4B-4E7F-9C21-NFGRAPHIC6380}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName=D:\Program Files\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=E:\NF Graphic
OutputBaseFilename=NF Graphic v6.39.0 安装版
SetupIconFile={#MyAppIcon}
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=no
AllowNoIcons=yes
LicenseFile=

[Languages]
Name: "cn"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Files]
Source: "{#MySourceDir}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\NF Graphic"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 NF Graphic"; Filename: "{uninstallexe}"
Name: "{autodesktop}\NF Graphic"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"

[Run]
; 去掉 skipifsilent：自动更新静默安装完成后也会自动拉起新版；runasoriginaluser 保证以普通用户身份运行
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 NF Graphic"; Flags: nowait postinstall runasoriginaluser

[Code]
{ ════════════════════════════════════════════════════════════════════
  清洁安装：安装前自动卸载所有已安装的 NF Graphic 旧版本。
  1) 枚举 64 位与 32 位（WOW6432Node）卸载注册表，静默卸载匹配项；
  2) 卸载后删除残留注册表键；
  3) 清空残留安装目录；
  4) 清理旧版本残留的桌面/开始菜单快捷方式（图标名带版本号）。
  ════════════════════════════════════════════════════════════════════ }
const
  CleanUninstallKey = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall';
  CleanAppPrefix = 'NF Graphic';

{ 静默运行一个已注册的卸载程序（UninstallString），等待其结束 }
procedure CleanRunUninstaller(const UninstallString: String);
var
  ResultCode: Integer;
  Cmd: String;
begin
  if UninstallString = '' then
    Exit;
  try
    Cmd := Trim(UninstallString);
    { 追加静默参数，避免卸载时的交互弹窗 }
    if Pos('/SILENT', Uppercase(Cmd)) = 0 then
      Cmd := Cmd + ' /SILENT';
    if Pos('/SUPPRESSMSGBOXES', Uppercase(Cmd)) = 0 then
      Cmd := Cmd + ' /SUPPRESSMSGBOXES';
    { 用 '>' 技巧让 Exec 直接执行整条命令行（正确处理带引号路径） }
    Exec('>', Cmd, '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  except
  end;
end;

{ 遍历某个注册表根键（架构视图）下所有卸载项，卸载并清理匹配的旧版本 }
procedure CleanUninstallFromView(const RootKey: Integer);
var
  SubKeys: TArrayOfString;
  I: Integer;
  FullKey, DisplayName, UninstallString: String;
begin
  if not RegGetSubkeyNames(RootKey, CleanUninstallKey, SubKeys) then
    Exit;
  for I := 0 to GetArrayLength(SubKeys) - 1 do
  begin
    FullKey := CleanUninstallKey + '\' + SubKeys[I];
    if RegQueryStringValue(RootKey, FullKey, 'DisplayName', DisplayName) then
    begin
      if Pos(CleanAppPrefix, DisplayName) > 0 then
      begin
        if RegQueryStringValue(RootKey, FullKey, 'UninstallString', UninstallString) then
          CleanRunUninstaller(UninstallString);
        { 卸载后删除残留注册表键（含子键） }
        try
          if RegKeyExists(RootKey, FullKey) then
            RegDeleteKeyIncludingSubkeys(RootKey, FullKey);
        except
        end;
      end;
    end;
  end;
end;

{ 清空残留安装目录（旧版本卸载可能留下文件） }
procedure CleanRemoveInstallDir;
var
  InstallPath: String;
begin
  InstallPath := ExpandConstant('{app}');
  if (InstallPath <> '') and DirExists(InstallPath) then
  begin
    try
      DelTree(InstallPath, True, True, True);
    except
    end;
  end;
end;

{ 删除某目录下所有以 CleanAppPrefix 开头的 .lnk 快捷方式（桌面 / 开始菜单组） }
procedure CleanRemoveShortcutsIn(const Dir: String);
var
  FindRec: TFindRec;
  FullPath: String;
  Names: TArrayOfString;
  I: Integer;
begin
  if Dir = '' then
    Exit;
  if not DirExists(Dir) then
    Exit;
  { 先收集匹配文件名、关闭枚举句柄，再逐个删除，
    避免 Windows 下「枚举中删除文件导致 FindNext 行为未定义」而漏删 }
  SetArrayLength(Names, 0);
  try
    if FindFirst(Dir + '\*.lnk', FindRec) then
    begin
      repeat
        if Pos(CleanAppPrefix, FindRec.Name) > 0 then
        begin
          SetArrayLength(Names, GetArrayLength(Names) + 1);
          Names[GetArrayLength(Names) - 1] := FindRec.Name;
        end;
      until not FindNext(FindRec);
      FindClose(FindRec);
    end;
  except
  end;
  { 关闭句柄后删除 }
  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    FullPath := Dir + '\' + Names[I];
    try
      DeleteFile(FullPath);
    except
    end;
  end;
end;

{ 清理旧版本残留的桌面与开始菜单快捷方式（图标名带版本号，卸载时可能未删除） }
procedure CleanRemoveShortcuts;
begin
  { 公共桌面（管理员安装） }
  CleanRemoveShortcutsIn(ExpandConstant('{commonautodesktop}'));
  { 当前用户桌面（万一旧版本装到了用户桌面） }
  CleanRemoveShortcutsIn(ExpandConstant('{userdesktop}'));
  { 开始菜单程序组（公共） }
  CleanRemoveShortcutsIn(ExpandConstant('{commonprograms}') + '\' + CleanAppPrefix);
  { 开始菜单程序组（用户） }
  CleanRemoveShortcutsIn(ExpandConstant('{userprograms}') + '\' + CleanAppPrefix);
end;

{ 主入口：Inno Setup 在正式安装前触发 }
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  try
    { 1) 卸载 64 位视图下的旧版本 }
    CleanUninstallFromView(HKLM64);
    { 2) 卸载 32 位视图（WOW6432Node）下的旧版本 }
    CleanUninstallFromView(HKLM32);
    { 3) 清空残留安装目录，实现清洁安装 }
    CleanRemoveInstallDir;
    { 4) 清理旧版本残留的桌面/开始菜单快捷方式 }
    CleanRemoveShortcuts;
  except
  end;
end;
