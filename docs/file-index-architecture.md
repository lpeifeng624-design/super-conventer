# 本地文件索引架构文档 (`v1.6.0`)

## 1. 设计目标与隐私边界
- **100% 本地离线**：索引数据库（`file_index.db`）与安全回收站（`recycle_bin/`）仅存储在本地应用数据目录，绝不上传任何文件内容。
- **显式目录授权**：默认不扫描整个磁盘，仅在用户手动添加目录后执行扫描；内置网络路径拦截（`is_network_path()` 阻止 UNC/SMB/NFS 远程驱动器自动扫描）。
- **不阻塞 GUI**：`LocalFileIndexer.start_background_index()` 在后台线程执行，支持暂停（`pause()`）、恢复（`resume()`）与安全取消（`cancel()`）。

## 2. SQLite + FTS5 数据库表结构

位于 `src/universal_converter/file_manager/database.py`（启用 `PRAGMA journal_mode=WAL` 与 `synchronous=NORMAL`）：

1. `index_roots`：记录已授权索引目录、启用状态、排除目录列表、排除扩展名列表与最后扫描时间。
2. `indexed_files`：主索引表，字段涵盖 `file_path`（唯一键）、`file_name`、`extension`、`mime_type`、`size_bytes`、`created_ts`、`modified_ts`、`mtime_ns`、`sha256`、`category`、`metadata_json`、`index_status`、`last_indexed_ts`、`root_dir`、`content_text`，并在常用筛选字段上建立 B-Tree 索引。
3. `files_fts`（SQLite FTS5 虚拟表）：通过 `AFTER INSERT / UPDATE / DELETE` 触发器与 `indexed_files` 自动同步，使用 `unicode61` 分词器；若运行环境未编译 FTS5，自动降级为 `LIKE` 子串全文检索。
4. `file_tags`：虚拟分类标签表，持久化自定义分类规则命中结果而不移动原文件。
5. `org_logs`：智能整理操作日志表，按 `batch_id` 记录每次移动/复制/标记，用于一键回滚。

## 3. 增量索引与异常防护
- **增量比对**：扫描前拉取目录快照 `{file_path: (size_bytes, mtime_ns, index_status)}`，未变化文件直接跳过；修改文件触发重新提取与更新；扫描完整结束后自动清理磁盘上已删除的索引条目。
- **循环与符号链接防护**：`os.walk(..., followlinks=False)` 配合已访问 `(st_dev, st_ino)` 集合，彻底杜绝符号链接死循环。
- **分批可恢复哈希**：`compute_missing_hashes_batched()` 复用 `FileToolsService.compute_hashes()`（256 KB 流式 SHA-256），默认仅对大小相同的重复候选集按批计算并支持中途暂停恢复。
- **备份、恢复与彻底清除**：`backup_database()` 与 `restore_database()` 均采用 SQLite 原生 `backup()` API（WAL 安全）；`wipe_all_data()` 清空全部记录并执行 `VACUUM` 回收空间。
