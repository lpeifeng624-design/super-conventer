Universal Converter - Windows 使用与快捷方式指南
============================================================

请先将压缩包完整解压到一个固定文件夹（建议纯英文路径，如 D:\UniversalConverter），
不要直接在压缩软件里双击运行！

1. start.bat（双击一键启动）
   - 首次双击会自动检测本机 Python 3，创建隔离环境 .venv 并安装核心依赖；
   - 安装完成后自动打开 Universal Converter 桌面界面；
   - 如果电脑未安装 Python，窗口会明确提示下载地址（安装时务必勾选 Add python.exe to PATH）。

2. create_shortcut.bat（双击创建桌面快捷方式 + 开始菜单图标）
   - 自动在桌面和开始菜单生成带软件图标的 "Universal Converter"；
   - 以后双击桌面图标即可无黑框静默启动，也可以右键固定到任务栏。

3. build_exe.bat（双击生成免 Python 独立 EXE 与可分享安装包）
   - 会在 release\ 目录生成两份可直接发给别人使用的成品：
     * UniversalConverter-Portable.zip（绿色免安装版，解压双击 EXE 即用）
     * UniversalConverter-Setup.exe（标准 Windows 安装向导，需本机安装 Inno Setup 6）
