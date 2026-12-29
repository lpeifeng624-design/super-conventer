# 可视化工作流引擎架构（Workflow Engine）

## 1. 引擎架构
- **模块位置**：`src/universal_converter/workflow/`（`schema.py`、`engine.py`、`templates.py`）。
- **调度模型**：有向无环图（DAG）拓扑排序执行，节点间传递 `WorkflowFileToken` 文件令牌，支持条件节点 `true` / `false` 双端口分流。
- **真实引擎复用**：所有处理与输出节点均直接调用 `ConversionDispatcher`、`SmartFileInspector` 与 `ArchiveOrganizer`，不伪造任何结果。

## 2. 内置节点清单（共 22 种节点）
| 节点分组 | 节点类型 ID | 说明 |
|---|---|---|
| 输入节点 (`input`) | `input_files`, `input_folder`, `input_recursive` | 选择文件、文件夹或递归扫描文件夹 |
| 识别节点 (`identify`) | `identify_format` | 多维度格式与深度属性识别 |
| 条件节点 (`condition`) | `condition_ext`, `condition_size`, `condition_category`, `condition_name`, `condition_result` | 按扩展名/大小/智能分类/名称通配符/转换结果分流 |
| 处理节点 (`process`) | `process_image`, `process_pdf`, `process_document`, `process_audio`, `process_video`, `process_archive_pack`, `process_archive_extract`, `process_data`, `process_rename` | 图片/PDF/文档/音频/视频/压缩/安全解压/数据转换与批量重命名 |
| 输出节点 (`output`) | `output_dir`, `output_categorize`, `output_date_dir`, `output_report` | 保存到目录、按类型归档、按日期归档、生成 JSON 执行报告 |

## 3. 安全校验与错误处理
- **运行前严格校验（`validate_workflow`）**：拦截未知节点、缺失输入节点、非法端口、输入节点作为目标、输出节点下游连向非报告节点以及循环依赖（Kahn 拓扑检测）。
- **三种错误处理策略**：`skip_file`（默认，单文件失败隔离）、`abort`（遇错立即中止下游）、`continue_branch`（独立分支继续执行）。
- **安全取消**：通过 `threading.Event` 在节点与文件级边界安全中止并记录 `cancelled` 状态。
