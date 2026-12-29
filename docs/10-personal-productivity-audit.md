# 第十阶段项目全面审计报告（个人生产力版）

- **审计时间**：2026-12-28
- **审计基线版本**：v1.3.0（16 个内置插件、25 页面 Fluent UI、119/119 现有自动化测试通过）
- **本阶段定位**：服务开发者本人的**个人本地文件处理中心**，暂停会员/付费授权/支付/订阅/云端账号/插件市场/商业官网/用户增长相关扩展工作，聚焦稳定性、易用性与本地自动化。

## 一、10 大维度审计结果与问题优先级

| # | 审计维度 | 现状评估 | 发现的问题 | 优先级 |
|---|---|---|---|---|
| 1 | 已实现格式与真实转换能力 | 16 个插件已注册（Pillow、CairoSVG、PyMuPDF/pypdf/pdf2docx/pdfplumber、Word/Spreadsheet/Presentation/TextData、LibreOffice、PaddleOCR、FFmpeg Audio/Video、Archive、trimesh 3D、EbookLib、fontTools、PyArrow/fastavro/SQLite）。 | `FBX/DAE/USD` 依赖未安装的 Blender/Assimp；`MOBI/AZW3` 依赖未安装的 Calibre；`RAR` 解压依赖 unrar/7z。需要继续保持诚实提示，禁止标记为已验证可用。 | P2 |
| 2 | 转换引擎是否重复实现 | 调度中心统一注册；`libreoffice_pdf` 与 `word_engine` 均涉及 DOC/DOCX/ODT/RTF → PDF，存在轻量重叠但通过优先级路由解耦。 | 建议保持现有插件注册，不重写，由推荐引擎明确展示选中的主引擎与依赖。 | P3 |
| 3 | 格式间无法转换的路径 | `ConversionDispatcher` 支持直接匹配与多步路径搜索，但缺少统一的「转化前路径详情对象」输出（含步骤、引擎、依赖、信息损失、风险与预检）。 | `recommendation_service.py` 仅返回直接插件推荐，未暴露完整的中间路径步骤与统一转换前检查结果。 | **P1** |
| 4 | 任务取消、失败恢复与异常处理 | `TaskManager` 已支持 `cancel_event`、`retry_task`、`retry_all_failed`、音视频并发信号量与 13 类诊断错误码。 | **缺少任务级超时机制（`timeout_seconds`）**；**缺少任务队列过期临时文件统一清理接口**；**缺少取消时对运行中超长任务的超时兜底**。 | **P0** |
| 5 | 批量转换任务状态一致性 | `build_fingerprint` 防止重复提交活动任务；`RLock` 保护 `_tasks` 与 `_active_fingerprints`。 | `set_max_workers()` 替换线程池时对旧池调用 `shutdown(wait=False)` 正常，但缺少统一的「清空已完成记录 + 释放引用」与周期性状态一致性审计。 | P2 |
| 6 | 大文件处理与内存溢出风险 | `FileToolsService.compute_hashes` 已采用 256KB 流式分块；音视频通过 FFmpeg 子进程处理。 | `quality_evaluator` 与部分预览逻辑在大文件场景需确保仅在安全阈值内读取像素/文本，对超大未知文件返回「无法自动验证」而非 OOM。 | **P1** |
| 7 | GUI 是否存在卡顿 | `MainWindow` 已使用 `TaskSignalBridge` 跨线程分发任务进度，不阻塞主线程。 | 首页 `HomePage` 仍偏「单一目标下拉框」，未原生支持同时拖入混合文件/文件夹并分文件展示属性、状态与可用操作；缺少底部全局任务状态栏与右侧属性摘要。 | **P1** |
| 8 | EXE 运行是否依赖开发环境 | 第六阶段已具备 `runtime_env.py` 与 PyInstaller/Inno Setup 规范。 | 当前 Linux 环境无 Windows EXE 产物，Windows 打包需在 `windows-latest` Runner 执行；源码模式完全独立。 | P2 |
| 9 | 配置、缓存、临时文件管理 | `resolve_app_data_dir` 已统一数据目录；`SettingsService` 持久化配置。 | 缺少通用的过期临时文件自动清理工具函数（`cleanup_expired_temp_files`）及用户在设置中一键清理缓存/历史/日志的统一入口。 | **P1** |
| 10 | 是否存在未实现却显示可用的功能 | `FeedbackLicensePage` 为第九阶段商业化预留页面，在个人生产力模式下属于非核心干扰入口。 | 须明确将其标注为「已暂停（个人生产力模式）」，默认关闭网络/遥测/API；同时在文件工具箱补齐「文件夹大小统计」「文本批量编码转换」等日常工具。 | **P1** |

## 二、本阶段增量修复与升级计划
1. **P0（稳定性与核心调度）**：为 `TaskManager` 增加任务超时控制（`task_timeout_seconds`）、运行期临时文件清理方法（`cleanup_temp_files`）与状态一致性保障。
2. **P1（智能路径推荐）**：在 `recommendation_service.py` 中新增统一 `ConversionPathPlan` 与 `evaluate_conversion_path()`，支持直接路径与可靠中间路径探测，并完整输出步骤、引擎、依赖、信息损失、风险提示与转换前检查。
3. **P1（输出质量验证分级）**：在 `quality_evaluator.py` 中新增标准 5 级中文验证状态映射（`验证通过` / `验证通过但存在损失` / `部分验证通过` / `验证失败` / `无法自动验证`），绝不将无法自动验证的结果标记为通过。
4. **P1（自动归档策略扩展）**：在 `archive_organizer.py` 中扩展 `output_strategy`（原文件目录 / 指定目录 / 自动子文件夹 / 按类型 / 按日期 / 按任务）与自定义命名规则（原名 / 原名+目标格式 / 日期+原名 / 自定义前缀 / 序号），严格防重名覆盖。
5. **P1（文件处理工具箱补齐）**：在 `file_tools_service.py` 中复用已有能力，新增 `folder_size_stats()`（文件夹大小与分类统计）与 `batch_convert_encoding()`（文本批量编码转换，防覆盖）。
6. **P1（文件夹监听自动化加固）**：在 `automation_scheduler.py` 中补齐下载稳定性检查（文件大小稳定时间窗防未下完提前处理）、扩展名过滤、文件大小范围过滤与排除子目录规则，保持默认关闭、软件退出即停。
7. **P1（个人生产力 UI 优化）**：在 `MainWindow` 新增底部全局任务状态栏与个人生产力精简导航/设置清理提示；在 `HomePage` 增强混合文件/文件夹导入与右侧属性推荐展示。
8. **P0（完整测试与交付文档）**：编写 `tests/test_phase10_personal_productivity.py`，覆盖全部 10 项测试重点并回归第 1~9 阶段全量测试，更新 6 份交付文档。
