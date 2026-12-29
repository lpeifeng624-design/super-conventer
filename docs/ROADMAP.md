# Universal Converter 后续开发路线图（Roadmap）

本项目采用分阶段迭代交付策略，每个阶段均要求功能真实可用、通过自动化测试后才进入下一阶段。

---

## 第一阶段（v0.1.0 — 当前已完成）
- **核心架构**：分层目录结构、魔数文件格式检测、安全校验与临时目录清理、插件基类与注册中心、图路径转换调度中心、多线程异步任务队列、SQLite 历史记录与 JSON 设置服务。
- **桌面 GUI**：PySide6 Windows 11 Fluent Design 主窗口（浅色/深色主题、侧边栏导航、首页拖拽区、格式转换、批量处理、任务中心、转换历史、设置中心）。
- **首个真实插件**：`PillowImagePlugin`，实现 `PNG`、`JPG`、`JPEG`、`WEBP` 双向真实互转、透明通道保留/合成、质量压缩、分辨率缩放与输出二次校验。
- **质量保障**：全套 `pytest` 单元测试与 PySide6 无头 GUI 集成测试。

## 第二阶段（v0.2.0 — 图片全格式 + 文本与数据引擎）
- 扩展图片插件：支持 `BMP`、`GIF`、`TIFF`、`ICO`、`AVIF`、`HEIC`（`pillow-heif`）及 `SVG`（ImageMagick / CairoSVG）与图片转 PDF。
- 新增 `TextDataPlugin`：实现 `TXT`、`MD`、`HTML`、`JSON`、`XML`、`YAML`、`CSV`、`TSV`、`SQL` 互转、JSON 格式化与 UTF-8/GBK 编码转换。
- 完善格式转换页动态参数面板（自动根据插件 `ParameterSpec` 渲染控件）。

## 第三阶段（v0.3.0 — PDF 工具箱与办公文档引擎）
- 新增 `PyMuPDFPlugin`：PDF 转图片、图片转 PDF、多 PDF 合并、PDF 拆分、按页提取、PDF 转 TXT、PDF 压缩。
- 新增 `LibreOfficePlugin` 与 `PandocPlugin`：DOC/DOCX/WPS/RTF/ODT/MD/HTML/EPUB 互转，Excel/CSV/ODS 互转，PPT/PPTX/ODP 转 PDF/图片/HTML。
- 启用桌面端「PDF 工具」专属工作区。

## 第四阶段（v0.4.0 — 音视频与压缩包引擎）
- 新增 `FFmpegMediaPlugin`：MP3/WAV/FLAC/AAC/OGG/M4A/WMA 音频互转、MP4/MKV/MOV/AVI/WMV/WebM/FLV 视频互转、视频提取音频、码率与分辨率压缩、实时解析 FFmpeg 进度流。
- 新增 `ArchivePlugin`：ZIP/7Z/RAR/TAR/GZ 压缩与解压、压缩等级、密码保护、压缩前后体积对比与严格 Zip Slip 安全校验。
- 启用桌面端「音视频工具」专属工作区。

## 第五阶段（v0.5.0 — OCR、3D 模型与商业化打包）
- 新增 `PaddleOCRPlugin`：图片 OCR 与扫描版 PDF OCR 文字提取。
- 新增 `Model3DPlugin`（Assimp / Blender CLI）：OBJ/STL/GLTF/GLB/FBX/PLY 格式转换、模型顶点数/面数/材质元数据读取及属性损失提示。
- Windows EXE 打包：PyInstaller 打包脚本、应用图标与版本信息、Inno Setup 安装包构建与外部引擎引导下载器。
