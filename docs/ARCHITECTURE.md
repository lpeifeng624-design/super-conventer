# Universal Converter 软件架构设计文档

> 版本：v0.1.0（第一阶段基线架构）  
> 目标平台：Windows 10 / 11（兼容 Linux/macOS 开发与测试）  
> 技术栈：Python 3.11/3.12+ · PySide6 · 插件化调度内核

---

## 1. 架构目标与核心原则

Universal Converter 旨在成为一款专业级、本地优先、可扩展的通用文件格式转换平台，覆盖图片、文档、PDF、表格、演示文稿、文本数据、音视频、压缩包与 3D 模型等全品类转换需求。

架构设计严格遵循以下七大原则：

1. **分层解耦（Layered Architecture）**：表示层（PySide6 UI）、业务服务层（配置/历史）、核心调度层（格式检测/路径规划/任务调度）与转换插件层完全独立，UI 层不直接操作任何底层转换库。
2. **真实转换与强校验（Zero Fake Conversion）**：禁止通过修改扩展名伪造结果。输入必须通过字节魔数（Magic Bytes）识别，输出必须由对应插件重新打开或解析验证。
3. **显式路径与质量透明（Explicit Conversion Graph）**：使用有向图建模格式转换能力；无合理路径时直接拒绝并提示；需经过中间格式桥接或存在有损降级（如 RGBA PNG 转 JPG 丢失透明通道）时明确向用户披露。
4. **并发隔离与高稳定性（Fault-Isolated Concurrency）**：GUI 主线程与转换工作线程池彻底分离；单文件异常不会中断整个批次；支持取消令牌、防重复提交、文件名冲突处理与临时文件自动清理。
5. **本地隐私与纵深安全（Local-First & Security by Design）**：所有文件默认仅在本地处理，严禁上传；对路径遍历、图像解压炸弹、压缩包 Zip Slip、外部进程参数注入进行统一拦截。
6. **插件化热扩展（Plugin-First Extensibility）**：每类格式引擎独立成模块，实现统一 `ConverterPlugin` 接口并注册至 `PluginRegistry`，新增格式无需修改调度中心与 UI 骨架。
7. **按需依赖（Minimal Dependency Footprint）**：一期仅引入 PySide6 与 Pillow；外部工具（FFmpeg、LibreOffice、Pandoc、ImageMagick、7z、Blender）通过插件健康检查按需启用，缺失时自动降级并提示安装路径。

---

## 2. 总体技术架构

```text
+-------------------------------------------------------------------+
|                     表示层 (ui/ - PySide6 Fluent)                  |
|  MainWindow | HomePage | ConverterPage | BatchPage | TasksPage    |
|  HistoryPage | SettingsPage | RoadmapPlaceholderPage              |
+---------------------------------+---------------------------------+
                                  | Qt Signal / Slot (ui/bridge.py)
                                  v
+-------------------------------------------------------------------+
|                      应用服务层 (services/)                        |
|        SettingsService (JSON配置)    HistoryService (SQLite)       |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|                       核心调度层 (core/)                           |
|  TaskManager (ThreadPoolExecutor + 去重 + 取消 + 失败隔离)         |
|       |                                                           |
|       v                                                           |
|  ConversionDispatcher (格式检测 -> 图路径搜索 -> 执行 -> 输出验证)  |
|       |                        |                         |        |
|  FormatDetector          PluginRegistry           SecurityGuard   |
|  (Magic Bytes + Ext)     (插件能力矩阵)           (路径/参数/清理)  |
+---------------------------------+---------------------------------+
                                  | ConverterPlugin 统一抽象接口
                                  v
+-------------------------------------------------------------------+
|                      转换引擎插件层 (plugins/)                     |
|  [一期已实现] PillowImagePlugin (PNG / JPG / JPEG / WEBP)          |
|  [后续规划]  ImageMagick | PyMuPDF | LibreOffice | Pandoc          |
|              FFmpeg | Archive | TextData | PaddleOCR | Assimp/3D   |
+-------------------------------------------------------------------+
```

---

## 3. 模块划分与职责

| 层级 | 模块 | 核心职责 |
|---|---|---|
| **核心层** | `core/models.py` | 定义不可变与可变领域模型：`FileFormatInfo`、`ConversionRequest`、`ConversionPath`、`ConversionResult`、`TaskRecord`、`TaskStatus`、`ParameterSpec` |
| **核心层** | `core/exceptions.py` | 统一错误分层：`UnsupportedConversionError`、`FormatDetectionError`、`OutputValidationError`、`SecurityValidationError`、`TaskCancelledError`、`DuplicateTaskError` |
| **核心层** | `core/detector.py` | 基于文件头 Magic Bytes 的真实格式识别，并对比文件扩展名标记伪造/不匹配警告 |
| **核心层** | `core/security.py` | 路径规范化与遍历防护、压缩包解压边界检查、文件名冲突自动重命名（`name (1).ext` / 覆盖 / 跳过）、独立临时目录上下文管理器、安全子进程参数封装、转换参数合法性校验 |
| **核心层** | `core/plugin_base.py` | 定义 `ConverterPlugin` 抽象基类，规范每个引擎必须实现的方法与生命周期 |
| **核心层** | `core/registry.py` | 管理所有已注册插件，构建 `source_format -> target_format -> List[ConverterPlugin]` 能力矩阵与健康检查 |
| **核心层** | `core/dispatcher.py` | 转换调度中心：串联“检测 → 路径搜索（含 BFS 桥接路径）→ 质量损失提示 → 临时输出执行 → 输出校验 → 原子落盘” |
| **核心层** | `core/task_manager.py` | 基于 `ThreadPoolExecutor` 的异步任务管理器，提供提交去重、取消令牌、进度广播、单任务异常隔离与历史记录写入 |
| **服务层** | `services/settings_service.py` | 管理用户配置（默认输出目录、主题模式、并发线程数、重名策略、默认图片质量）并持久化至本地配置目录 |
| **服务层** | `services/history_service.py` | 基于 SQLite 持久化每次转换的历史记录（源文件、源/目标格式、输出路径、状态、耗时、大小变化、错误信息） |
| **插件层** | `plugins/image_pillow.py` | 一期核心图片插件，支持 PNG、JPG、JPEG、WEBP 真实互转、透明通道保留/合成、有损压缩、等比/指定分辨率缩放及真实输出校验 |
| **表示层** | `ui/` | Windows 11 Fluent Design 风格桌面界面，支持浅色/深色主题无缝切换、拖拽识别、动态目标格式下拉、实时任务队列、历史查询与设置管理 |

---

## 4. 项目目录结构

```text
universal_converter/
├── pyproject.toml
├── requirements.txt
├── README.md
├── main.py
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PLUGIN_INTERFACE.md
│   └── ROADMAP.md
├── src/
│   └── universal_converter/
│       ├── __init__.py
│       ├── app.py
│       ├── core/
│       │   ├── __init__.py
│       │   ├── detector.py
│       │   ├── dispatcher.py
│       │   ├── exceptions.py
│       │   ├── logging_config.py
│       │   ├── models.py
│       │   ├── plugin_base.py
│       │   ├── registry.py
│       │   ├── security.py
│       │   └── task_manager.py
│       ├── plugins/
│       │   ├── __init__.py
│       │   └── image_pillow.py
│       ├── services/
│       │   ├── __init__.py
│       │   ├── history_service.py
│       │   └── settings_service.py
│       └── ui/
│           ├── __init__.py
│           ├── bridge.py
│           ├── main_window.py
│           ├── theme.py
│           ├── widgets/
│           │   ├── __init__.py
│           │   ├── drop_zone.py
│           │   └── task_table.py
│           └── pages/
│               ├── __init__.py
│               ├── batch_page.py
│               ├── converter_page.py
│               ├── history_page.py
│               ├── home_page.py
│               ├── roadmap_placeholder_page.py
│               ├── settings_page.py
│               └── tasks_page.py
└── tests/
    ├── conftest.py
    ├── test_detector.py
    ├── test_dispatcher_and_tasks.py
    ├── test_gui_smoke.py
    ├── test_image_plugin.py
    └── test_security.py
```

---

## 5. 转换调度机制

转换调度中心（`ConversionDispatcher`）执行标准 7 步流水线：

1. **安全预检与格式检测**：调用 `SecurityGuard.validate_input_file()` 校验源文件存在、可读且非目录；再由 `FormatDetector.detect()` 读取文件头魔数确定真实源格式（如识别出把 PNG 强行改名为 `.jpg` 的文件，仍以真实格式 `png` 参与调度并附带告警）。
2. **目标格式规范化**：将用户目标格式规范化（如 `jpeg` 归并映射到 `jpg` 编码标准或保持目标后缀语义），阻止无意义的非法格式名。
3. **路径查询与最佳路由**：
   - 优先从 `PluginRegistry` 查询支持 `source -> target` 的直连插件，按插件 `priority`（优先级）和可用性（`is_available()`）排序，选出最优直连路径。
   - 若无直连插件，使用有界广度优先搜索（BFS，最大深度 2 跳）在能力图中寻找明确允许的桥接路径（如 `docx -> pdf -> png`），并在 `ConversionPath.warnings` 中附加桥接与潜在质量损失说明。
   - 若仍无有效路径，抛出 `UnsupportedConversionError`，绝不降级为改扩展名。
4. **参数校验**：调用选中插件的 `validate_options(options)` 与 `SecurityGuard` 校验质量、尺寸等用户输入参数。
5. **临时沙箱执行**：创建受控临时目录执行实际转换，实时向回调推送进度（0–100%）并轮询 `cancel_event`。多跳路径的中间文件仅存在于临时目录，任务结束或异常时通过 `finally` 强制清理。
6. **输出文件验证**：调用最终插件的 `validate_output(temp_output_path, target_format)` 独立重新解析输出文件，核验文件非空、格式签名匹配、关键元数据有效。
7. **冲突处理与原子落盘**：依据用户策略（自动编号 / 覆盖 / 跳过）确定最终路径，原子移动输出文件并生成包含输入输出大小、耗时、告警信息的 `ConversionResult`。

---

## 6. 依赖管理策略

- **核心层最小依赖**：`PySide6`（GUI）+ `Pillow`（一期图片转换）均为纯 pip 安装包，开箱即用。
- **按能力分组（`pyproject.toml` optional-dependencies）**：
  - `heif`：`pillow-heif`（HEIC/AVIF 支持）
  - `office`：`python-docx`、`openpyxl`、`python-pptx`
  - `pdf`：`PyMuPDF`
  - `build`：`pyinstaller`（Windows EXE 打包）
- **外部二进制引擎检测**：对于 FFmpeg、LibreOffice、ImageMagick、Pandoc、7-Zip、Blender，插件通过 `is_available()` 检测 `PATH` 或用户配置路径，未安装时在界面明确标注“引擎未就绪”并提供指引，不影响其他已就绪模块运行。

---

## 7. 后续扩展方案

- **新增格式插件**：在 `src/universal_converter/plugins/` 下新建模块并继承 `ConverterPlugin`，在 `plugins/__init__.py` 中注册（后续可支持 `importlib.metadata` entry_points 自动发现第三方插件）。
- **一对多 / 多对一扩展**：`ConversionRequest` 已预留 `extra_inputs: list[Path]`（用于 PDF 合并、图片合成 PDF、批量压缩）与 `ConversionResult.output_files: list[Path]`（用于 PDF 拆分、PDF 转多张图片、压缩包解压）。
- **Windows 商业化打包**：使用 PyInstaller 生成单目录/安装包（配合 Inno Setup），将外部可选工具设为按需下载或便携内置包，并通过 `PySide6` 原生 Windows 11 渲染与高 DPI 适配确保清晰度。
