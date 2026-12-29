# 智能文件分类、去重与整理规则说明 (`v1.6.0`)

## 1. 虚拟分类体系（默认不移动文件）
系统提供 10 大默认虚拟分类目录，所有自定义规则默认以 SQLite 虚拟标签（`file_tags`）呈现，绝不擅自移动磁盘上的原文件：

```text
All Files/
├── Documents/
├── Images/
├── Videos/
├── Audio/
├── Archives/
├── 3D Models/
├── Data/
├── Fonts/
├── Executables/
└── Others/
```

支持按扩展名、MIME 类型、文件大小区间、修改日期、文件名关键词组合自定义 `ClassificationRule`，先预览命中列表再应用虚拟标签。

## 2. 三级重复文件检测与 8 项删除保护
- **第一层**：按精确文件大小分组（绝不仅凭文件名判断重复）。
- **第二层**：分批流式计算 SHA-256 完整哈希。
- **第三层**：支持逐字节内容比对（`verify_bytes=True`），消除理论哈希碰撞风险。
- **相似图片区分**：`find_similar_images()` 基于感知哈希（dHash）单独输出，明确标注“相似图片（非完全重复）”，绝不混入完全重复组。
- **8 项删除安全护栏**：默认只报告不删除；删除前展示完整路径；优先移入本地可撤销回收站（`LocalRecycleBin`，支持 `undo_delete()` 一键还原）；屏蔽系统目录与用户排除目录；禁止自动删除重复组中最后一份唯一文件；永久删除必须显式二次确认（`confirm_irreversible=True`）并提前提示不可撤销。

## 3. 计划优先的智能文件整理（Plan → Confirm → Execute → Rollback）
- 支持规则示例：下载目录 PDF 归入 `Documents`、图片按 `YYYY/MM` 归类、视频按扩展名归类、大文件单独归类、长期未修改文件进入“待整理”标签列表。
- **先生成计划**：`generate_plan()` 输出每条记录的源文件、目标位置、操作类型与 `status="待确认"`，不改动磁盘。
- **确认后执行**：仅在 `confirmed=True` 时执行，支持重名冲突策略（默认 `rename` 递增命名，可选 `skip` / `overwrite`），全部操作写入 `org_logs`。
- **失败与回滚**：支持按 `batch_id` 调用 `rollback_batch()` 将已移动文件恢复原位并同步更新本地索引。
