# Universal Converter v1.6.0（个人生产力版）

**全能本地文件格式转换平台** — 基于 Python 3.11+ 与 PySide6（Windows 11 Fluent Design）构建的插件化、隐私优先、可扩展桌面格式转换软件。

## 核心能力（v1.6.0 已实现 16 大转换引擎 · 7 类预览适配器 · 5 类轻量编辑器 · 本地全文索引与管理 · 27 个桌面页面）

1. **图片转换与高级处理 (`pillow_image`, `svg_cairo`)**：JPG/PNG/WEBP/AVIF/BMP/GIF/TIFF/ICO/HEIC/SVG 互转、压缩、等比缩放、旋转、水印、透明通道背景合成、多图合并 PDF。
2. **PDF 工具与离线 OCR (`pdf_engine`, `ocr_engine`)**：PDF 合并/拆分/提取/旋转/压缩/AES 加密解密、PDF ↔ DOCX/XLSX/HTML/TXT/图片、离线 PaddleOCR（PP-OCRv4 ONNX）扫描件识别与双层可搜索 PDF。
3. **办公文档、表格、演示与数据 (`word_engine`, `spreadsheet_engine`, `presentation_engine`, `text_data_engine`, `libreoffice_pdf`)**：DOC/DOCX/RTF/ODT/MD/HTML/TXT、XLS/XLSX/CSV/TSV/ODS/JSON、PPT/PPTX/ODP、XML/YAML/SQL 真实转换与安全隔离执行。
4. **音视频转换与处理 (`audio_engine`, `video_engine`, 基于 FFmpeg/FFprobe + Mutagen)**：10 种音频格式与 12 种视频容器互转、智能区分无损封装（`-c copy`）与重编码、缩放/CRF/旋转/裁剪/合并/分割、音轨提取与封面截帧。
5. **压缩与安全解压 (`archive_engine`)**：ZIP（含 AES 加密）、7Z、TAR/TAR.GZ/TGZ、GZ/BZ2/XZ 压缩/解压/预览/校验，强制防 ZIP Slip、防符号链接、防压缩炸弹与日志密码脱敏。
6. **3D 模型转换引擎 (`model3d_engine`)**：原生基于 `trimesh` 支持 OBJ/STL/GLB/GLTF/PLY/OFF/3MF 互转、网格拓扑诊断、三角化/法线重算/简化与质量报告；FBX/DAE/USD/ABC 接入 Blender/Assimp 受控检测；STEP/IGES CAD 明确区分拒绝伪造。
7. **电子书转换引擎 (`ebook_engine`)**：EPUB ↔ PDF/DOCX/HTML/TXT 及 DOCX/HTML/MD/TXT/FB2/PDF → EPUB，元数据与章节目录提取、内嵌图片提取、PDF→EPUB 重排警告与严格 DRM 检测拒绝；MOBI/AZW3 接入 Calibre 受控检测。
8. **字体格式处理引擎 (`font_engine`)**：基于 `fontTools` + `brotli` 实现 TTF/OTF ↔ WOFF/WOFF2 无损封装/解包，版权信息严格保留，明确拒绝伪造跨轮廓 TTF↔OTF。
9. **专业结构化数据引擎 (`pro_data_engine`)**：Parquet/Feather/Avro/ORC/SQLite/TOML/INI 与 CSV/TSV/JSON/YAML 互转，支持嵌套 JSON 展开策略、中文字段 Avro 自动去重与 SQLite 表预览/防注入写入。
10. **通用文件工具箱与依赖管理中心 (`file_tools_service`, `ExternalToolManager`)**：魔数真实格式检测、后缀伪装警告、流式 MD5/SHA-256、编码检测、重复文件查找、预览式防覆盖批量重命名，以及 16 引擎描述符与 CLI/Python 依赖状态集中管理。

## 快速启动

```bash
pip install -r requirements.txt
PYTHONPATH=src python3 -m universal_converter.app
```

## 运行全量测试

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest -v
```

## 技术文档索引

- 格式兼容性矩阵：[FORMAT_COMPATIBILITY_MATRIX.md](FORMAT_COMPATIBILITY_MATRIX.md)
- 版本更新日志：[CHANGELOG.md](CHANGELOG.md)
- 自动化测试报告：[docs/TEST_REPORT.md](docs/TEST_REPORT.md)
- 统一插件架构：[docs/plugin-system.md](docs/plugin-system.md) | 依赖管理规范：[docs/dependency-management.md](docs/dependency-management.md)
- 3D 模型引擎：[docs/3d-engine.md](docs/3d-engine.md) | 电子书引擎：[docs/ebook-engine.md](docs/ebook-engine.md) | 字体引擎：[docs/font-engine.md](docs/font-engine.md) | 专业数据引擎：[docs/data-engine.md](docs/data-engine.md)
- 音视频总架构：[docs/media-engine.md](docs/media-engine.md) | 音频：[docs/audio-engine.md](docs/audio-engine.md) | 视频：[docs/video-engine.md](docs/video-engine.md) | 压缩安全引擎：[docs/archive-engine.md](docs/archive-engine.md)

## 第八阶段（v1.2.0）新增智能与自动化能力
- 离线智能文件识别（11 类）与动态转换方案推荐（`docs/smart-conversion.md`）
- 批量智能分组、多条件筛选与故障隔离执行（`docs/batch-processing.md`）
- 可视化节点 DAG 工作流编辑器与 6 大内置模板（`docs/workflow-engine.md`、`docs/workflow-templates.md`）
- 多模态转换前后预览与差异对比中心（`docs/file-comparison.md`）
- 安全自动归档与一键回滚（`docs/file-archiving.md`）
- 应用运行期定时与文件夹监听自动化调度（`docs/automation-scheduler.md`）

## 第九阶段（v1.3.0）正式发布、品牌与商业化架构
- 品牌资产与真实截图（`brand/`）及响应式官网源码（`website/`）
- 9 步门禁 CI/CD 与真实第三方许可证审计（`scripts/release_pipeline.py`、`LICENSES_THIRD_PARTY.md`）
- 安全自动更新（HTTPS + SHA-256 + Ed25519 + 回滚）、非对称授权、支付预留与脱敏反馈服务端（`server/app.py`）
- 完整 14 章用户手册与合规文档（`docs/user-manual.md`、`docs/privacy-policy.md`、`docs/terms-of-service.md`）

## 第十阶段（v1.4.0）个人生产力增强（当前默认模式）
- 已暂停商业化扩展，聚焦本地稳定性、易用性与自动化
- 审计与交付报告：[docs/10-personal-productivity-audit.md](docs/10-personal-productivity-audit.md) | [docs/10-personal-productivity-report.md](docs/10-personal-productivity-report.md)
- 快速使用指南：[docs/user-guide.md](docs/user-guide.md) | 格式实测矩阵：[docs/format-compatibility-matrix.md](docs/format-compatibility-matrix.md)

## 第十一阶段（v1.5.0）全格式文件预览中心与轻量编辑器
- 预览、轻量编辑与格式转换三能力严格解耦，默认只读保护、默认另存为新文件、不覆盖原文件
- 统一 `PreviewEngine` 与 7 类适配器（图片 / PDF / Office / 文本代码 / 音视频 / 压缩包 / 3D 模型）
- 5 类高频低风险轻量编辑器（图片 / PDF / 文本代码 / Excel / 音视频）与 7 项安全机制（原子落盘、外部修改冲突检测、撤销/重做）
- 预览与轻量编辑工作区（`PreviewEditorPage`），支持快捷键与一键交接至格式转换引擎
- 专项文档：[docs/preview-engine-architecture.md](docs/preview-engine-architecture.md) | [docs/preview-format-compatibility.md](docs/preview-format-compatibility.md) | [docs/lightweight-editor.md](docs/lightweight-editor.md) | [docs/11-preview-and-editor-test-report.md](docs/11-preview-and-editor-test-report.md)

## 第十二阶段（v1.6.0）本地智能文件管理与全文搜索系统
- 完全本地离线运行，基于 SQLite + **FTS5**（支持 `LIKE` 自动回退）建立多目录增量文件索引，绝不默认扫描全盘或网络驱动器
- 支持 10 类格式全文内容提取（PDF/DOCX/XLSX/PPTX/TXT/MD/HTML/CSV/JSON/XML）及组合搜索语法（`type:`、`ext:`、`size:`、`modified:`、`created:`、`name:`、`path:`）
- 规则驱动虚拟分类（10 大默认类别 + 自定义标签，默认不移动磁盘文件）、三级重复文件检测（大小 + SHA-256 + 逐字节验证 + 本地可撤销回收站）、计划优先智能整理与批次一键回滚、6 维文件关联分析与真实存储空间分析
- 27 页面 Fluent UI：新增 6 标签页 `FileManagerPage`，支持双击直达预览中心与多选发送至转换中心
- 专项文档：[docs/12-file-management-audit.md](docs/12-file-management-audit.md) | [docs/file-index-architecture.md](docs/file-index-architecture.md) | [docs/search-query-syntax.md](docs/search-query-syntax.md) | [docs/file-organization-rules.md](docs/file-organization-rules.md) | [docs/12-file-management-test-report.md](docs/12-file-management-test-report.md)
