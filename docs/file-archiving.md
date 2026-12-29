# 安全自动归档与回滚机制（File Archiving）

## 1. 支持的 6 种归档模式（`ArchiveOrganizer`）
1. `by_category`：按 11 大智能文件分类目录归档
2. `by_format`：按真实检测格式（如 `PNG`、`PDF`、`DOCX`）归档
3. `by_date`：按文件修改日期（默认 `YYYY-MM-DD`）归档
4. `by_name_rule`：按自定义正则表达式提取的前缀分组归档
5. `by_source_dir`：按原始父目录名称归档
6. `by_workflow`：按触发的工作流名称归档

## 2. 安全防线
- **默认安全复制**：默认执行 `copy`，原文件保留在原位。
- **移动需显式二次确认**：执行 `move` 时必须显式传入 `confirm_move=True`（UI 需勾选安全确认框），否则抛出 `ValueError` 拒绝执行。
- **绝不覆盖已有文件**：目标路径冲突时自动递增重命名（`name (1).ext`、`name (2).ext`）。
- **全量日志与一键回滚**：每次归档生成可持久化 JSON 批次日志 `ArchiveBatchLog`；调用 `rollback()` 时，`copy` 模式精准删除副本，`move` 模式安全移回原路径且不覆盖现有文件。
