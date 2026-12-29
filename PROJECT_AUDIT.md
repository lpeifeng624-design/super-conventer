# Universal Converter — 项目全面审计报告（PROJECT_AUDIT）

- **审计时间**：2026-12-28
- **审计基线版本**：v0.5.0（第五阶段收口版，80/80 项自动化测试通过）
- **当前审计环境**：Linux x86_64（Debian 12 / Python 3.11.2 / PySide6 6.12.1 / PyInstaller 6.22.3）

## 1. 模块现状分级清单

严格按实际代码与实测证据分类，不将未实现或依赖缺失项包装为已完成：

| 模块 | 当前状态 | 实测覆盖情况 | 客观说明 |
| --- | --- | --- | --- |
| 核心调度架构（`detector` / `registry` / `dispatcher` / `security` / `task_manager`） | **已经完成且测试通过** | 单元测试 + 集成测试全覆盖 | 16 个内置插件接入统一调度中心，支持魔数检测、有界 BFS 桥接、路径安全校验 |
| 图片转换与高级处理（`pillow_image`, `svg_cairo`） | **已经完成且测试通过** | 29 项实测通过 | JPG/PNG/WEBP/AVIF/BMP/GIF/TIFF/ICO/HEIC/SVG 真实互转、缩放/旋转/水印/多图 PDF |
| PDF 全能引擎与离线 OCR（`pdf_engine`, `ocr_engine`） | **已经完成且测试通过** | 7 项实测通过 | PyMuPDF/pypdf/pdf2docx/pdfplumber + PaddleOCR PP-OCRv4 ONNX 离线中英文识别 |
| 办公文档/表格/演示/文本数据（`word`/`spreadsheet`/`presentation`/`text_data`） | **已经完成且测试通过** | 10 项实测通过 | python-docx/openpyxl/python-pptx + 隔离 LibreOffice 进程；支持 GBK/UTF-8 自动嗅探 |
| 音频与视频引擎（`audio_engine`, `video_engine`） | **依赖外部软件（本机已测）** | 7 项实测通过 | 强依赖外部 `FFmpeg` / `FFprobe`；无外部工具时可优雅降级提示 |
| 压缩与安全解压（`archive_engine`） | **已经完成且测试通过（RAR 依赖外部软件）** | 5 项实测通过 | ZIP(AES)/7Z/TAR/TAR.GZ/GZ/BZ2/XZ 原生完成并防 ZIP Slip/炸弹/符号链接；RAR 解压依赖外部 `unrar`/`7z` |
| 3D 模型引擎（`model3d_engine`） | **部分原生完成 / 高级格式依赖外部软件** | 2 项实测通过 | OBJ/STL/GLB/GLTF/PLY/OFF/3MF 原生完成；FBX/DAE/USD/ABC 依赖外部 Blender/Assimp；CAD（STEP/IGES）明确不支持 |
| 电子书引擎（`ebook_engine`） | **部分原生完成 / Kindle 格式依赖外部软件** | 2 项实测通过 | EPUB/FB2 ↔ PDF/DOCX/HTML/MD/TXT 原生完成并拦截 DRM；MOBI/AZW3 依赖外部 Calibre |
| 字体处理引擎（`font_engine`） | **已经完成且测试通过（跨轮廓不支持）** | 1 项实测通过 | TTF/OTF ↔ WOFF/WOFF2 无损封装并保留版权；拒绝跨轮廓 TTF↔OTF 伪造 |
| 专业数据引擎（`pro_data_engine`） | **已经完成且测试通过** | 2 项实测通过 | Parquet/Feather/Avro/ORC/SQLite/TOML/INI 与 CSV/JSON/YAML 真实互转 |
| 通用文件工具箱（`file_tools_service`） | **已经完成且测试通过** | 1 项实测通过 | 魔数检测、流式 MD5/SHA-256、编码检测、查重与预览式防覆盖重命名 |
| 桌面 GUI（PySide6 20 页 Fluent UI） | **已经实现但测试不充分（无头验证）** | 1 项 20 页无头端到端通过 | 已验证页面切换与核心联动，需在第六阶段补充配置备份/诊断包/依赖路径配置与 Windows 实机渲染验证 |
| 统一配置（便携版/安装版分离、备份恢复、`engine_config.json`） | **尚未开发（第六阶段补齐）** | 0 | v0.5.0 仅存单一 `~/.universal_converter/settings.json`，未区分便携模式与安装模式 |
| 崩溃异常钩子与可审查诊断包导出 | **尚未开发（第六阶段补齐）** | 0 | 尚无全局未捕获异常转储与一键诊断包导出 |
| 版本管理与安全更新校验框架 | **尚未开发（第六阶段补齐）** | 0 | 尚无版本号/构建日期/更新日志/HTTPS+SHA-256 更新校验接口 |
| Windows EXE 打包与 Inno Setup 安装程序 | **尚未开发（第六阶段构建脚本，Windows 二进制受环境限制）** | 0 | 当前为 Linux 沙箱，可完成 PyInstaller Linux 冻结实测及全套 Windows 打包/安装脚本与 CI，但 Windows `.exe` 必须在 Windows 10/11 环境下编译与干净机验证 |

## 2. 第六阶段工程化补齐重点
1. **统一运行时路径与双模式数据隔离**：新增 `core/runtime_env.py`，严格区分**安装版**（用户数据位于 `%LOCALAPPDATA%\UniversalConverter` / `~/.local/share/UniversalConverter`，绝不写入安装目录）与**便携版**（检测到程序目录旁 `portable.flag` 或 `--portable` 参数时，数据写入 `<app_dir>/data/`）。
2. **配置拆分与备份恢复**：拆分为 `settings.json`、`user_preferences.json`、`engine_config.json`（保留向后兼容），损坏时自动备份损坏文件并恢复默认，提供一键导出/导入配置备份。
3. **任务中心与资源管理升级**：补齐任务估算剩余时间（ETA）、崩溃遗留任务自动标记为中断（绝不伪装完成）、转换前目标磁盘剩余空间检查、全局与引擎并发控制。
4. **日志脱敏、崩溃转储与可审查诊断包**：`sys.excepthook` + `threading.excepthook` 写入 `crash_*.log`，提供预览确认后再导出的诊断包（不含用户文件与密码）。
5. **版本管理与安全更新框架**：实现 `UpdateService`（HTTPS 校验、SHA-256 完整性验证、本地模拟测试、绝不静默安装）。
6. **PyInstaller 主打包体系 + Windows 发行工程**：基于 PyInstaller 6.22.3 构建真实冻结包并验证启动与转换，同时交付完整 Windows `.spec`、图标、版本资源、Inno Setup `.iss` 与 Windows CI 流水线。
