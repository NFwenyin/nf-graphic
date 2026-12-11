; ⚠ 编译前必须先把新打包产物同步到 dist_release，
;   否则安装包里装的是上一次的 exe。
;   v9.1.0 / 9.1.1 / 9.1.2 三个安装包就是因此全是旧文件。
;   打包后必须把 dist_xxx\NF Graphic v9 整个目录拷到 dist_release\ 下。

; NF Graphic v9 安装脚本（Inno Setup 7）
;
; 设计要点：
;   1. AppId 沿用 v8 的 {{8F3C1D92-6A4B-4E7F-9C21-NFGRAPHIC6380}
;      —— v8 用户升级时安装器识别为同一产品，自动卸载旧版再装新版，
;         不会出现「两份程序并存」。
;   2. 资产名固定 NF-Graphic-Setup.exe，v8 更新器按这个名找资产，找得到才不会更新失败。
;   3. PrivilegesRequired=admin：装在 Program Files 需要提权，v8 就是这样。
;   4. 装完写注册表 DisplayVersion，v9 更新器的 installer_installed() 靠它判断
;      「当前是安装版」，进而决定能否走增量补丁。
;   5. 卸载旧版由 Inno 的 [InstallDelete]/自动识别处理，无需手写。

#define MyAppName "NF Graphic"
#define MyAppVersion "9.1.46"
#define MyAppPublisher "NFwenyin"
#define MyAppExeName "NF Graphic.exe"
#define MySourceDir "E:\NF Graphic\v9\dist_release\NF Graphic v9"
#define MyAppIcon "E:\NF Graphic\v9\NF Graphic 图标.ico"

[Setup]
AppId={{8F3C1D92-6A4B-4E7F-9C21-NFGRAPHIC6380}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName=D:\Program Files\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=E:\NF Graphic\v9\out_installer
OutputBaseFilename=NF Graphic v9.1.46 安装版
SetupIconFile={#MyAppIcon}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
; 升级时先关掉正在运行的旧版，否则文件被占用覆盖失败
CloseApplications=yes
RestartApplications=no
; 静默安装时不弹「已存在旧版」询问，直接覆盖升级
UsePreviousAppDir=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Files]
; 整目录递归（含 _internal 依赖与模型）
Source: "{#MySourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 清理运行期可能残留的日志与缓存目录（桌面上的更新包由更新器自行清除，不在此处理）
Type: filesandordirs; Name: "{localappdata}\NFGraphicUpdater"
Type: filesandordirs; Name: "{localappdata}\NFStudioUpdater"
