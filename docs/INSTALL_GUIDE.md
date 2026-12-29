# Universal Converter 安装与构建指南（INSTALL_GUIDE）

## 一、普通用户安装指南（Windows 10/11 64-bit）

### 方式 A：标准安装版（`UniversalConverter-Setup.exe`）
1. 双击运行 `UniversalConverter-Setup.exe`（无需安装 Python，支持非管理员用户目录安装或管理员全局安装）。
2. 选择安装目录与是否创建桌面快捷方式。
3. 用户配置与转换历史保存在 `%LOCALAPPDATA%\UniversalConverter`，升级安装不会清空个人配置；卸载时向导会询问是否保留配置和历史记录。

### 方式 B：便携版（`UniversalConverter-Portable.zip`）
1. 将压缩包解压至任意目录（支持中文路径与 U 盘目录）。
2. 目录中已包含 `portable.flag`，双击 `UniversalConverter.exe` 即可直接运行，所有配置与日志保存在软件目录下的 `data/` 文件夹内。

### 可选外部专业引擎安装
- **音视频转换（FFmpeg / FFprobe）**：安装后加入 `PATH`，或在软件「引擎与依赖管理」中手动指定 `ffmpeg.exe` 与 `ffprobe.exe` 路径。
- **传统 Office 格式（DOC/XLS/PPT/ODT/WPS）**：安装 LibreOffice。
- **3D 复杂场景（FBX/DAE/USD/ABC）**：安装 Blender 或 Assimp。
- **Kindle 电子书（MOBI/AZW3）**：安装 Calibre（`ebook-convert.exe`）。
- 外部工具缺失时，软件仍可正常启动并使用全部内置引擎（图片、PDF、离线 OCR、DOCX/XLSX/PPTX/CSV/JSON、ZIP/7Z/TAR、OBJ/STL/GLB/PLY、EPUB、TTF/WOFF2、Parquet/Avro/ORC/SQLite/TOML）。

## 二、开发者在 Windows 10/11 上一键构建安装包与便携版
```powershell
powershell -ExecutionPolicy Bypass -File build\build_windows.ps1
```
构建完成后将在 `release\` 目录生成：
- `UniversalConverter-Setup.exe`
- `UniversalConverter-Portable.zip`
- `SHA256SUMS.txt`
