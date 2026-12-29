# 统一插件与转换调度架构文档（`plugin-system`）

## 1. 插件统一描述符协议
第五阶段在 `ConverterPlugin` 基类中正式落地统一描述符接口 `get_descriptor()`，所有 16 个内置引擎均自动向 `PluginRegistry` 与 UI「引擎与依赖管理中心」暴露以下元数据：
- `plugin_id` / `display_name` / `version`
- `supported_inputs` / `supported_outputs` / `priority`
- `capabilities`（核心能力标签列表）
- `dependencies` / `min_dependency_versions`
- `platform_limits` / `quality_limits`
- `supports_batch` / `supports_progress` / `supports_cancel`
- `available` / `status_message`

## 2. 统一转换调度生命周期
1. **魔数识别（`FormatDetector`）**：基于文件头魔数与容器特征识别真实格式，覆盖图片、办公、音视频、压缩包及第五阶段 3D/电子书/字体/列式数据/SQLite，检测后缀伪装。
2. **路径规划（`ConversionDispatcher.plan_path`）**：优先直连引擎，支持最多 2 跳有界 BFS 桥接；无合法路径时抛出 `UnsupportedConversionError`，严禁修改扩展名伪造结果。
3. **隔离执行与质量报告**：在独立临时目录执行转换，支持进度回调与取消事件；将插件产生的 `quality_report` 透传至 `ConversionResult.quality_report`。
4. **输出完整性校验与原子落盘**：所有产出文件必须通过插件 `validate_output` 校验后，按冲突策略落盘至目标目录。
