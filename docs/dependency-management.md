# 外部工具与依赖管理规范（`dependency-management`）

## 1. 分层依赖策略
Universal Converter 将依赖严格分为两层，并在 `ExternalToolManager.get_dependency_center_report()` 与 UI「引擎与依赖管理中心」中统一呈现：

1. **核心 Python 引擎库（随环境安装）**：
   `Pillow`、`PyMuPDF`、`python-docx`、`openpyxl`、`python-pptx`、`rapidocr-onnxruntime`、`mutagen`、`py7zr`、`pyzipper`、`trimesh`、`EbookLib`、`fontTools`、`brotli`、`pandas`、`pyarrow`、`fastavro`、`tomli-w`。
2. **外部命令行工具（受控检测，绝不静默自动下载）**：
   - `FFmpeg / FFprobe`：音视频转码与媒体探测（当前环境已就绪）。
   - `LibreOffice (soffice)`：DOC/XLS/PPT/ODT/ODS/ODP/RTF/WPS 办公转换（当前环境已就绪）。
   - `Blender` / `Assimp`：3D 复杂场景格式（FBX/DAE/USD/ABC）。
   - `Calibre (ebook-convert)`：MOBI/AZW3 电子书转换。
   - `7-Zip (7z)` / `UnRAR`：RAR 解压与分卷扩展。
   - `Pandoc`：可选学术文档增强。

## 2. 缺失依赖处理原则
- 启动与转换前执行真实探测与最低版本比对（`meets_min_version`）。
- 依赖缺失时，在引擎状态栏、依赖管理中心与报错信息中给出清晰的功能影响范围与官方安装指引（`install_hint`）。
- **绝不在后台静默下载或安装大型外部应用程序**（如 Blender、Calibre、LibreOffice、FFmpeg），保障本地隐私与可控性。
