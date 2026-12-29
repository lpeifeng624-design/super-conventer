; Universal Converter Windows 10/11 64-bit 标准安装程序脚本（Inno Setup 6）
; 目标产物：release\UniversalConverter-Setup.exe

#define MyAppName "Universal Converter"
#define MyAppVersion "1.0.0-rc1"
#define MyAppPublisher "Universal Converter Team"
#define MyAppExeName "UniversalConverter.exe"

[Setup]
AppId={{8F64D4A2-5D49-4C7A-9B3C-2E7B7F1E9A01}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\UniversalConverter
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\README.md
OutputDir=..\release
OutputBaseFilename=UniversalConverter-Setup
SetupIconFile=assets\UniversalConverter.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; 支持非管理员账户安装至用户目录，或管理员安装至 Program Files
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; GroupDescription: "附加任务："; Flags: checkedonce

[Files]
Source: "..\dist\UniversalConverter\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
// 卸载时允许用户自主选择是否保留或删除本地配置与转换历史（%LOCALAPPDATA%\UniversalConverter）
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserDataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    UserDataDir := ExpandConstant('{localappdata}\UniversalConverter');
    if DirExists(UserDataDir) then
    begin
      if MsgBox(
        '是否同时删除用户配置、外部引擎路径设置与转换历史记录？' + #13#10 +
        '目录：' + UserDataDir + #13#10 +
        '（选择“否”将保留个人配置以便日后重新安装或升级。）',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(UserDataDir, True, True, True);
      end;
    end;
  end;
end;
