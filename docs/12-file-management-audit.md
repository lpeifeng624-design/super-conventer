# 第十二阶段开发前审计报告：现有文件管理能力与复用评估

> 审计时间：2026-12-28 | 目标版本：`v1.6.0`（本地智能文件管理与全文搜索系统，纯本地离线，不涉及商业化、支付或云端上传）

## 1. 现有项目能力逐项审计

| 审计项 | 现有状态 | 所在模块 | 第十二阶段复用与扩展方案 |
|---|---|---|---|
| 1. 文件管理模块 | 已有基础工具与归档组织器 | `services/file_tools_service.py`、`services/archive_organizer.py` | 复用流式哈希与防重名策略；新增独立 `file_manager/` 子包承载索引、搜索、虚拟分类、三级去重、计划式整理与空间分析 |
| 2. 文件元数据提取 | 已有魔数/MIME 与 7 类预览适配器元数据 | `core/detector.py`、`services/smart_inspector.py`、`preview/*_adapter.py` | 复用 `FormatDetector` 及各解析库（PyMuPDF/docx/openpyxl/pptx/PIL/mutagen/trimesh）提取索引元数据与全文文本 |
| 3. 文件哈希计算 | 已实现流式 256 KB 分块 MD5 + SHA-256 | `FileToolsService.compute_hashes()` | 直接复用流式 SHA-256，并在索引器与去重器中增加分批与可恢复调度 |
| 4. 缩略图缓存 | 已实现有界 64 条 LRU 缩略图缓存 | `preview/base.py` (`PreviewEngine`) | 保持与预览中心共享，不在文件管理模块重复造缩略图缓存；点击搜索结果直接打开预览中心 |
| 5. 历史记录数据库 | 已实现线程安全 SQLite 转换历史库 | `services/history_service.py` (`history.db`) | 复用 `history.db` 读取“同一批次转换生成的文件”关联关系，不改动原有表结构 |
| 6. 文件夹监听功能 | 已实现应用运行期轮询监听与下载稳定性过滤 | `services/automation_scheduler.py` | 保持独立运行；索引系统独立支持增量扫描、修改检测与删除检测，避免每次搜索重扫硬盘 |
| 7. 可复用搜索组件 | 仅 PDF/文本单文件内搜索，无跨目录本地全文索引 | `preview/pdf_adapter.py`、`preview/text_adapter.py` | 新增基于 SQLite **FTS5**（实测当前环境 SQLite `3.40.1`，FTS5 已启用）的跨目录统一索引与结构化语法搜索，并提供 `LIKE` 回退方案 |

## 2. 运行环境依赖核查
- **SQLite**：`3.40.1`，已编译启用 `FTS5` 虚拟表支持，可直接提供高性能倒排全文检索与命中摘要（`snippet()`）。
- **文本/文档/OCR 解析库**：`pymupdf`、`python-docx`、`openpyxl`、`python-pptx`、`beautifulsoup4`、`chardet`、`rapidocr_onnxruntime` 均已安装就绪。
- **回收站策略**：当前环境未安装 `send2trash` 第三方包；因此设计**优先检测 `send2trash` + 内置本地安全回收站（`LocalRecycleBin`）**双层策略，删除文件默认移入本地安全回收站并写入 JSON 恢复清单，保证真正可撤销；若执行不可撤销的永久删除则提前显式警示。

## 3. 架构隔离与不干扰原则
- 新建 `src/universal_converter/file_manager/` 独立模块与 `ui/pages/file_manager_page.py` 集成页面（内置 6 个子标签页），既满足全部文件管理功能，又保持主窗口侧边栏简洁，不破坏前十一阶段 16 大转换引擎与预览编辑器的既有工作流。
