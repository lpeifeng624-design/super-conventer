# Changelog

## [1.6.0] - 2026-12-28（第十二阶段：本地智能文件管理与全文搜索系统）

### 新增功能
- **SQLite + FTS5 本地索引库 (`file_manager/database.py`)**：WAL 并发模式、FTS5 倒排全文索引与触发器自动同步（无 FTS5 环境自动回退 `LIKE`）、多目录管理、WAL 安全原子备份/恢复（`sqlite3.backup`）、单目录清除与彻底擦除。
- **增量本地索引器 (`file_manager/indexer.py`)**：支持多目录递归扫描、基于 `(size_bytes, mtime_ns)` 的增量跳过、文件修改与删除检测、目录/扩展名排除、符号链接循环防护、网络驱动器拦截、后台线程暂停/恢复/取消及分批可恢复 SHA-256 计算。
- **全文检索与结构化语法 (`file_manager/search.py`)**：支持 10 类格式正文全文提取（扫描 PDF 仅在开启 OCR 且离线引擎就绪时提取，音视频/3D 仅提元数据）以及 `type:`、`ext:`、`size:`、`modified:`、`created:`、`name:`、`path:` 多条件组合与中文精准摘要命中。
- **虚拟分类与标签 (`file_manager/classifier.py`)**：10 大默认虚拟类别 + 自定义规则预览与 SQLite 虚拟标签（默认不移动原文件）。
- **三级去重与安全删除 (`file_manager/deduplicator.py`)**：大小筛选 → SHA-256 → 逐字节验证；相似图片（dHash）严格独立区分；8 项删除安全保护（默认只报告、完整路径展示、内置可撤销本地回收站 `LocalRecycleBin`、禁止删唯一文件、屏蔽系统/排除目录、永久删除二次确认）。
- **计划优先智能整理 (`file_manager/organizer.py`)**：先生成 `待确认` 计划表，用户确认后按重名策略执行并写 SQLite 日志，支持按批次一键回滚。
- **文件关联与空间分析 (`file_manager/relations_and_storage.py`)**：6 维关联分析（含 `HistoryService` 同批次转换关联）与真实数据空间统计（类型占比、目录排行、大文件、长期未修改、重复可释放与缓存临时目录）。
- **27 页面 Fluent UI (`ui/pages/file_manager_page.py`, `ui/main_window.py`)**：新增 6 标签页文件管理与搜索中心，支持列表/详情切换、排序、多选及一键发送至预览中心或转换中心。
- **测试与文档**：新增 `tests/test_phase12_file_manager.py`（147/147 全量通过）及 1万/5万/10万规模性能基准实测；新增 5 份专项文档。

## [1.5.0] - 2026-12-28（第十一阶段：全格式文件预览中心与轻量编辑器）

### 新增功能
- **统一预览引擎 (`preview/base.py`)**：建立与转换引擎解耦的 `PreviewEngine` 与 `PreviewAdapter` 接口，支持有界 LRU 缩略图缓存（64 条上限）、按需渲染、取消事件（`cancel_event`）、句柄释放（`release_resources()`）与缓存清空（`clear_cache()`），不支持格式诚实拒绝绝不伪造预览。
- **7 类文件预览适配器 (`preview/*_adapter.py`)**：
  - 图片（PNG/JPG/WEBP/BMP/GIF/TIFF/ICO/AVIF/HEIC，EXIF/缩放/旋转）
  - PDF（PyMuPDF 按页渲染、缩放、全文搜索、文字提取、6 句柄上限池）
  - 办公文档（DOCX/XLSX/PPTX/ODT/ODS/ODP 结构化预览，显式标注 `is_exact_layout=False`）
  - 文本与代码（20+ 后缀、`chardet` 编码自动识别与切换、128 KB 分段加载、JSON 大纲 / XML / Markdown）
  - 音视频（`ffprobe` 元数据 + `ffmpeg` 离线关键帧提取）
  - 压缩包（ZIP/7Z/TAR/GZ/BZ2/XZ，中文路径、安全内部预览、选择性解压、ZIP-Slip 与 256 MB 压缩炸弹防护）
  - 3D 模型（OBJ/STL/GLB/GLTF/PLY/3MF/OFF 网格统计与 `numpy`+`Pillow` 多视角/线框投影，显式标注不支持骨骼动画）
- **5 类轻量编辑器与安全保护层 (`editor/safety.py`, `editor/lightweight_editor.py`)**：
  - 图片裁剪/旋转/翻转/缩放/压缩转格式/文字水印
  - PDF 删页/旋转/重排/提取/合并/文字水印
  - 文本只读锁定/撤销重做/查找替换/编码转换/JSON&XML 格式化
  - Excel 单元格编辑/工作表切换/撤销重做/CSV 导入导出（明确不含公式重算引擎）
  - 音视频裁剪/提取音频/音量调节/视频截图（复用 FFmpeg）
  - 7 项安全机制：默认只读、默认另存新文件不覆盖原文件、原子写入（`mkstemp` + `fsync` + `os.replace`）、`(mtime_ns, size)` 外部修改冲突检测、撤销/重做栈。
- **26 页面 Fluent UI 升级 (`ui/pages/preview_editor_page.py`, `ui/main_window.py`)**：新增三栏式预览与轻量编辑工作区，支持快捷键（`Ctrl+O`/`Ctrl+S`/`Ctrl+Shift+S`/`Ctrl+F`/`Ctrl++`/`Ctrl+-`/`Esc`）与“发送至格式转换”一键交接。
- **测试与文档**：新增 `tests/test_phase11_preview_and_editor.py`（14 项端到端测试）及 4 份专项文档；全量回归 **140/140** 项自动化测试通过。

## [1.4.0] - 2026-12-28（第十阶段：个人生产力版——稳定性、易用性与本地自动化）

### 变更与新增
- **定位调整**：暂停商业化（会员、付费授权、支付、订阅、云端账号、插件市场与营销扩展），聚焦开发者本人的本地稳定性、易用性与自动化。
- **核心任务调度加固 (`core/task_manager.py`)**：新增任务级软超时控制（`task_timeout_seconds`）与过期临时文件清理（`cleanup_expired_temp_files`）。
- **统一转换路径规划 (`services/recommendation_service.py`)**：新增 `ConversionPathPlan` 与 `evaluate_conversion_path()`，支持直连与两步可靠中间路径评估，输出步骤、引擎、依赖、信息损失、风险提示与转换前检查。
- **5 级中文质量验证分级 (`services/quality_evaluator.py`)**：新增 `classify_quality_label()`（验证通过 / 验证通过但存在损失 / 部分验证通过 / 验证失败 / 无法自动验证），杜绝将无法验证标记为通过。
- **多策略自动归档与命名 (`services/archive_organizer.py`)**：新增 `build_output_destination()` 支持 6 种输出策略与 5 种命名规则，严格防重名覆盖且绝不覆盖原文件。
- **日常文件工具箱补齐 (`services/file_tools_service.py`)**：新增 `folder_size_stats()` 与 `batch_convert_encoding()`。
- **文件夹监听稳定性增强 (`services/automation_scheduler.py`)**：新增扩展名过滤、排除目录、体积上下限、下载中临时文件忽略（`.part`/`.crdownload`/`.tmp`/`.download`）与稳定性等待窗口检测（默认关闭、软件退出即停）。
- **界面优化 (`ui/main_window.py`)**：新增底部全局任务状态栏并标注商业化模块在个人生产力模式下已暂停。
- **文档与测试**：新增 `docs/10-personal-productivity-audit.md`、`docs/10-personal-productivity-report.md`、`docs/format-compatibility-matrix.md`、`docs/user-guide.md` 与 `tests/test_phase10_personal_productivity.py`；全量回归 **126/126** 项测试通过。

## [1.3.0] - 2026-12-28（第九阶段：正式发布体系、品牌建设与商业化架构）

### 新增功能
- **品牌识别与真实视觉资产 (`brand/`)**：矢量 `logo.svg`、多尺寸应用图标 (`app_icon.png` / `app_icon.ico`)、启动页 (`splash_screen.png`) 及 4 张真实桌面端运行截图。
- **响应式官方网站 (`website/`)**：包含首页、功能介绍、下载与校验、帮助中心、隐私与许可、404、SEO (`sitemap.xml`、`robots.txt`、Open Graph、JSON-LD) 与动态读取 `releases.json` 真实构建清单。
- **版本管理与 CI/CD 门禁发布流水线 (`scripts/release_pipeline.py`、`.github/workflows/release-windows.yml`)**：SemVer 一致性校验、自动扫描 `importlib.metadata` 生成真实 `LICENSES_THIRD_PARTY.md`、全量测试门禁、Windows Setup/Portable 构建、条件 Authenticode 代码签名及 SHA-256 清单更新。
- **安全自动更新客户端 (`services/update_service.py`)**：强制 HTTPS 与可信域白名单、SHA-256 + Ed25519 发布者双重验签、更新前配置自动备份与失败自动清理回滚。
- **非对称加密授权与支付预留体系 (`services/license_service.py`、`server/app.py`)**：服务端 Ed25519 私钥签发、客户端纯公钥验签、设备绑定/解绑、免费版永久离线可用；支付预留接口支持 HMAC-SHA256 验签、严格 `event_id` 幂等去重与退款自动撤销授权。
- **隐私脱敏反馈与 25 页面主窗口 (`services/feedback_service.py`、`ui/pages/feedback_license_page.py`)**：自动脱敏路径/邮箱/凭据、提交前强制预览、默认关闭的可选遥测开关及服务端防滥用限流。
- **完整发布与用户文档 (`docs/`)**：新增 10 份正式发布、合规与 14 章完整用户手册文档。

## [1.2.0] - 2026-12-28（第八阶段：智能文件处理与自动化工作流平台）

### 新增功能
- **智能文件识别中心 (`services/smart_inspector.py`)**：融合扩展名、魔数签名、MIME、容器结构与解析库探测，支持 11 大智能文件分类、伪装扩展名检测、全模态深度属性提取与未知文件安全隔离。
- **离线动态转换推荐 (`services/recommendation_service.py`)**：100% 离线运行，实时对照当前可用引擎动态过滤推荐目标，支持可选本地历史偏好加权，绝不虚构预估体积或耗时。
- **批量智能处理中心 (`services/batch_smart_service.py`)**：支持多文件/目录递归扫描、多条件筛选、按分类自动分组统计、分组/单文件双层目标覆盖与单文件故障隔离执行。
- **可视化 DAG 工作流引擎 (`workflow/schema.py`, `workflow/engine.py`, `workflow/templates.py`)**：支持 22 种节点、严格端口与环路校验、可版本化 JSON 持久化与旧版迁移、`skip_file`/`abort`/`continue_branch` 错误策略、安全取消与 6 大内置可执行模板。
- **转换前后多模态文件对比 (`services/comparison_service.py`)**：支持图片（PSNR/MAE/像素差异热力图/50% 叠加图）、PDF/文档（页数/首页渲染/Unified Diff 文本相似度）、音视频（FFprobe 指标与关键帧提取）及 3D 模型对比。
- **安全自动归档与回滚 (`services/archive_organizer.py`)**：支持 6 种归档模式，默认安全复制、移动需显式确认、防覆盖递增命名、全量 JSON 日志与一键回滚。
- **应用运行期自动化调度 (`services/automation_scheduler.py`)**：支持手动、定时、目录新增与变化触发，内置防死循环重叠拦截、文件指纹去重、权限异常隔离与退出清理（明确仅在应用运行期间生效）。
- **24 页面 Fluent UI 升级**：新增可视化工作流画布编辑器（`WorkflowPage`）、多模态文件对比中心（`ComparisonPage`）与自动归档调度中心（`AutomationPage`）。
- **全量回归与文档交付**：新增 5 个第八阶段专项测试模块，全项目 **111/111** 项自动化测试 100% 通过；新增 8 份 `docs/*.md` 技术规范文档。


## [1.1.0] - 2026-12-28（第七阶段：全格式兼容性测试、量化质量评估与性能优化）

### 新增
- **自动化真实测试样本库**（`tests/fixtures/sample_builder.py` + `tests/samples/`）：覆盖 50 个全类别真实样本与中文/特殊字符/空文件/损坏/ZIP-slip 边界样本。
- **量化转换质量评估系统**（`services/quality_evaluator.py`）：实测图片 SSIM/PSNR/Alpha/EXIF、PDF/Office 乱码与结构、音视频 FFprobe、3D 包围盒/面数与属性降级、字体字形、压缩包 CRC 与结构化数据回读。
- **结构化失败自动诊断引擎**（`core/diagnostics.py`）：统一 13 类标准错误码，全量接入 `TaskManager`。
- **批量规则方案服务**（`services/batch_rules_service.py` + `ui/pages/batch_page.py`）：5 套内置规则预设、自定义规则 JSON 导入导出与转换前单文件预检隔离。
- **测试报告与失败诊断中心**（`services/report_center_service.py` + `ui/pages/report_center_page.py`，主窗口升级至 21 页面）：真实数据统计、多维筛选与 HTML/CSV/JSON 导出。
- **完整质量与测试文档**：`FORMAT_COMPATIBILITY_MATRIX.md`、`CONVERSION_QUALITY_GUIDE.md`、`TESTING_GUIDE.md`、`BENCHMARK_RESULTS.md`、`FAILURE_DIAGNOSTICS.md`、`RELEASE_TEST_REPORT.md`。

### 修复与性能优化
- 修复 `ExternalToolManager._read_version()` 与 `PluginRegistry.get_conversion_graph()` 缺少缓存导致的不支持路径查询耗时 ~35s 问题（提速约 120×）。
- 修复 `PillowImagePlugin` 中 RGBA 透明图片转 GIF 的色彩量化失真问题。
- 修复 `TaskManager.wait_for_all()` 在存在已取消任务时抛出 `CancelledError` 的问题。

### 测试验证
- 全量 7 阶段自动化测试 **96/96 通过**；75 组正向真实转换组合 **100% 通过**，7 组负向安全/损坏/缺失依赖用例 **100% 拦截**；连续 100 文件压测 0.48s 完成、0 临时目录残留。

## [1.0.0-rc1] — 第六阶段：产品工程化、双模式发行、安全加固与 Windows 打包体系
### 新增
- **项目审计与商业合规报告**：输出 `PROJECT_AUDIT.md`、`BUILD_DEPENDENCY_REPORT.md`、`RELEASE_RISK_REPORT.md`。
- **统一运行时与双模式数据隔离 (`core/runtime_env.py`)**：严格区分标准安装版（`%LOCALAPPDATA%\UniversalConverter`）与便携版（`portable.flag` / `--portable` → `<app_dir>/data/`），新增目标磁盘空间预检与构建元数据。
- **三文件配置拆分与备份恢复 (`services/settings_service.py`)**：拆分 `settings.json`、`user_preferences.json`、`engine_config.json`，支持配置损坏自动隔离备份并恢复默认、外部工具自定义路径持久化及一键 ZIP 配置备份/恢复。
- **日志脱敏、崩溃转储与可审查诊断包 (`core/logging_config.py`, `services/diagnostic_service.py`)**：密码/令牌自动脱敏、`sys.excepthook`/`threading.excepthook` 崩溃转储，以及导出前供用户确认的脱敏诊断报告包。
- **版本管理与安全更新框架 (`services/update_service.py`)**：强制 HTTPS 与 SHA-256 完整性校验，支持离线模拟更新测试，绝不静默安装。
- **任务中心与启动恢复 (`core/task_manager.py`, `services/history_service.py`, `app.py`)**：新增实时 ETA 估算、重启恢复异常中断任务（标记为失败，绝不伪装已完成）与历史批量删除。
- **Windows 10/11 打包与发布流水线 (`build/`, `.github/workflows/release-windows.yml`, `release/`)**：新增多分辨率 `.ico` 图标生成、`UniversalConverter.spec`、`windows_version_info.txt`、Inno Setup `UniversalConverter.iss`、`build_release.py`、`build_windows.ps1`、安装指南与用户手册；完成 Linux PyInstaller 6.22.3 真实冻结构建验证与 85/85 全量自动化测试。

## [0.5.0] — 第五阶段：3D 模型、电子书、字体、专业数据引擎与通用文件工具箱
### 新增
- **3D 模型转换引擎 (`plugins/model3d_engine.py`)**：原生基于 `trimesh` 支持 OBJ / STL / GLB / GLTF / PLY / OFF / 3MF 网格互转、拓扑检测（顶点数/面数/材质/纹理/单位/坐标轴/法线/UV/流形状态）、三角化、法线重算、面数简化与质量损失报告；FBX / DAE / USD / USDZ / ABC 接入外部 `Blender` / `Assimp` 受控检测；CAD（STEP / IGES）明确区分并拒绝伪造转换。
- **电子书转换引擎 (`plugins/ebook_engine.py`)**：原生支持 EPUB ↔ PDF / DOCX / HTML / TXT 以及 DOCX / HTML / MD / TXT / FB2 / PDF → EPUB，自动提取书名/作者/语言元数据、章节目录与内嵌图片；内置 PDF → EPUB 版式重排警告与严格 DRM 检测/拒绝机制（绝不绕过 DRM）；MOBI / AZW3 接入外部 `Calibre (ebook-convert)` 受控检测。
- **字体格式处理引擎 (`plugins/font_engine.py`)**：基于 `fontTools` + `brotli` 实现 TTF ↔ WOFF / WOFF2 与 OTF ↔ WOFF / WOFF2 无损封装/解包，提供字体元数据、版权、字符集、可变/彩色字体诊断，严格保留原始版权信息并拒绝跨轮廓（`glyf` ↔ `CFF`）伪造转换。
- **专业结构化数据引擎 (`plugins/pro_data_engine.py`)**：基于 `pandas` + `pyarrow` + `fastavro` + `tomli-w` + `sqlite3` 实现 Parquet / Feather / Avro / ORC / SQLite / TOML / INI 与 CSV / TSV / JSON / YAML 互转；支持嵌套 JSON 策略（`flatten` / `json_string` / `keep`）、中文字段 Avro Schema 自动去重与 SQLite 表预览/白名单防注入安全写入。
- **通用文件工具中心 (`services/file_tools_service.py`)**：提供魔数真实格式识别、后缀伪装警告、流式 MD5/SHA-256 哈希、编码检测、结构完整性校验、目录重复文件查找及预览式防覆盖批量重命名（支持正则）。
- **统一转换引擎与依赖检测中心升级**：扩展 `ConverterPlugin.get_descriptor()` 统一能力元数据、`ConversionResult.quality_report`、`FormatDetector` 第五阶段魔数识别，以及 `ExternalToolManager.get_dependency_center_report()`（覆盖 CLI 工具与 Python 依赖、最低版本核验与安装指引，绝不静默自动下载大型软件）。
- **UI 全面升级至 20 页**：新增 3D 模型中心、电子书中心、字体工具中心、专业数据中心、文件工具箱、引擎与依赖管理 6 个 Fluent UI 专页，主窗口侧边栏升级为无边框滚动导航。
- **全量五阶段自动化测试与专业文档**：新增 5 套第五阶段真实文件测试并扩展 20 页 `test_gui_smoke.py`，全量 **80/80** 项测试全部通过；新增 6 篇专项技术文档。

## [0.4.0] — 第四阶段：音视频转换引擎 + 压缩安全引擎 + 任务调度升级
### 新增
- **外部工具统一检测与管理 (`core/external_tools.py`)**：统一检测 `ffmpeg`、`ffprobe`、`7z`、`unrar`、`soffice`，支持版本号识别与自定义路径覆盖，缺失时明确提示而非静默假设可用。
- **FFmpeg / FFprobe 安全运行器 (`plugins/ffmpeg_runner.py`)**：支持 FFprobe JSON 媒体流解析、编码器能力缓存、`-progress pipe:1` 实时进度与速率解析、`cancel_event` 即时终止进程与超时清理。
- **音频转换与处理引擎 (`plugins/audio_engine.py`)**：支持 MP3/WAV/FLAC/AAC/M4A/OGG/OPUS/WMA/AIFF/ALAC 10 种格式互转，支持比特率/采样率/声道/音量 dB 调整、裁剪、合并、分割（自动过滤末尾无效空片段）、Mutagen 标签读写，以及无损↔有损音质如实警示。
- **视频转换与处理引擎 (`plugins/video_engine.py`)**：支持 MP4/MKV/MOV/AVI/WMV/WebM/FLV/MPEG/MPG/TS/M4V/3GP 12 种容器格式、智能区分无损封装（`-c copy`）与重新编码（H.264/H.265/VP9/AV1）、等比缩放（偶数像素对齐）、CRF/帧率/旋转/裁剪/合并/分割、音轨提取（7 种音频格式）、封面截帧（PNG/JPG）及首帧缩略图提取。
- **压缩与安全解压引擎 (`plugins/archive_engine.py`)**：支持 ZIP（含 AES 加密 `pyzipper`）、7Z（`py7zr`）、TAR/TAR.GZ/TGZ、GZ/BZ2/XZ 压缩与解压，支持排除过滤、内容预览与完整性校验；强制内置防 ZIP Slip 路径穿越、防符号链接/硬链接、防压缩炸弹（总大小/文件数/压缩比上限）、防文件覆盖与密码日志脱敏。
- **统一任务调度升级 (`core/models.py`, `core/dispatcher.py`, `core/task_manager.py`, `core/detector.py`)**：新增 `TaskType` 四类任务区分（`格式转换` / `音视频处理` / `压缩归档` / `安全解压`）、`priority` 优先级队列、音视频独立并发限流（默认 2 并发）、目录输入/输出及复合 `.tar.gz` 支持、密码自动脱敏。
- **UI 全面升级**：新增「音视频中心 (`MediaPage`)」与「压缩工具中心 (`ArchivePage`)」，移除旧音视频占位页，主窗口升级至 14 页导航，任务队列表格展示任务类型标签。
- **真实文件与安全自动化测试**：新增 `test_audio_engine.py`、`test_video_engine.py`、`test_archive_engine.py` 并升级 14 页 `test_gui_smoke.py`，全量 **72/72** 测试全部通过。

## [0.3.0] — 第三阶段：办公文档、电子表格、演示文稿与文本数据引擎
### 新增
- Word、电子表格、演示文稿、文本与结构化数据四大引擎，以及 4 个 Fluent UI 专页，60 项测试全部通过。

## [0.2.0] — 第二阶段：图片高级处理、PDF 全能引擎与离线 OCR
- 扩展图片格式至 AVIF / BMP / GIF / TIFF / ICO / HEIC / SVG，新增 PDF 全能引擎与 PaddleOCR PP-OCRv4 ONNX 离线 OCR 引擎，50 项测试全部通过。

## [0.1.0] — 第一阶段：核心插件化架构与桌面 MVP
- 建立分层核心架构（Detector / PluginRegistry / ConversionDispatcher / TaskManager / SecurityGuard）与 Fluent Design 桌面端，24 项基础测试通过。
