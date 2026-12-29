# 压缩与安全解压引擎（Archive Engine）

## 1. 支持格式与后端

| 格式 | 压缩 | 解压 | 预览/完整性校验 | 实现后端 |
| :--- | :---: | :---: | :---: | :--- |
| ZIP（含 AES 加密） | ✅ | ✅ | ✅ | `pyzipper` / `zipfile` |
| 7Z | ✅ | ✅ | ✅ | `py7zr` |
| TAR / TAR.GZ / TGZ | ✅ | ✅ | ✅ | Python 标准库 `tarfile` |
| GZ / BZ2 / XZ | ✅ | ✅ | ✅ | Python 标准库 `gzip` / `bz2` / `lzma` |
| RAR | ❌（专有格式） | ⚠ 需外部 `unrar`/`7z` | ⚠ 需外部 `unrar`/`7z` | `ExternalToolManager` 安全子进程 |

## 2. 强制安全护栏（Security Guardrails）

解压任何来源不明的压缩包前与解压过程中均强制执行以下检查：

1. **防 ZIP Slip 路径穿越**：规范化所有成员路径，拦截包含 `..`、空字符、前导 `/` 或 Windows 盘符（如 `C:`）的条目，并校验 `target.is_relative_to(dest_root)`。
2. **拒绝符号链接 / 硬链接 / 特殊设备**：拦截 ZIP 外部属性为 `S_IFLNK` 及 TAR 中的 `SYMTYPE` / `LNKTYPE` / 块设备 / 字符设备 / FIFO 条目。
3. **防压缩炸弹（Zip Bomb）**：
   - 文件总数上限：`max_file_count`（默认 `10,000`）
   - 解压总字节数上限：`max_extract_bytes`（默认 `2 GB`），流式逐块计数，超限立即中止并清理临时目录
   - 压缩比异常检测：防止极高膨胀比恶意包耗尽磁盘
4. **防文件覆盖**：默认遵循 `ConflictPolicy.RENAME`，输出目录重名自动编号，绝不静默覆盖用户已有文件。
5. **密码安全**：`TaskManager` 自动将 `password` 字段脱敏为 `***`，原始密码绝不写入普通日志或历史记录。
