# 轻量编辑器设计与安全规范 (`v1.5.0`)

## 1. 定位边界

轻量编辑器面向**个人日常高频、低风险**的本地修改操作，不试图替代 Photoshop、Microsoft Word/Excel 或 Premiere 等重型专业软件。修改完成后可通过“发送至格式转换”一键送入既有转换调度中心。

## 2. 实际支持的 5 类轻量编辑能力

1. **图片轻量编辑（`ImageLightweightEditor`，Pillow）**：
   - 裁剪（`crop`）、旋转（`rotate`）、水平/垂直翻转（`flip`）、调整尺寸（`resize`）、质量压缩与格式导出（`compress_and_convert`）、文字水印（`add_watermark`）。
2. **PDF 轻量编辑（`PdfLightweightEditor`，PyMuPDF）**：
   - 删除指定页面（`delete_pages`）、旋转页面（`rotate_pages`）、页面重排（`reorder_pages`）、提取页面（`extract_pages`）、合并多个 PDF（`merge_pdfs`）、添加文字水印（`add_watermark`）。
3. **文本/代码轻量编辑（`TextLightweightEditor`）**：
   - 默认只读打开，解锁后支持内容修改、撤销/重做（60 步）、查找与替换（区分/不区分大小写）、编码转换保存、JSON/XML 一键格式化。
4. **Excel 轻量编辑（`ExcelLightweightEditor`，openpyxl）**：
   - 工作表切换、单元格内容修改、撤销/重做、当前工作表导出 CSV、CSV 导入为新工作表。
   - **明确限制**：不包含完整 Excel 公式实时重算引擎，复杂宏（VBA）和图表样式不做重算保证。
5. **音视频轻量编辑（`MediaLightweightEditor`，复用 FFmpeg）**：
   - 视频/音频时间段裁剪（`trim_media`）、视频提取音频（`extract_audio`）、音量倍率调节（`adjust_volume`）、指定时间点视频截图为 PNG（`capture_screenshot`）。

## 3. 7 项强制安全保护机制

位于 `src/universal_converter/editor/safety.py` 与 `PreviewEditorPage`：

1. **默认只读打开**：所有文本与表格文件打开时 `read_only=True`，必须显式点击“启用编辑”解锁；按 `Esc` 可立即退回只读保护。
2. **默认不覆盖原文件**：`resolve_safe_save_path(..., allow_overwrite=False)` 默认输出 `<原文件名>_edited.<ext>`，若已存在则自动递增 `_edited_2` 等后缀。
3. **撤销/重做栈**：`UndoRedoStack` 支持文本与 Excel 单元格修改的多步撤销/重做。
4. **保存前路径校验 + 原子落盘**：保存前检查目标目录写权限，通过同目录临时文件 + `os.fsync` + `os.replace` 原子替换，保存失败时不会损坏目标文件或丢失内存修改。
5. **大文件分段加载**：文本预览单次加载 128 KB，超大图片按需缩略，避免编辑前内存溢出。
6. **外部修改冲突检测**：打开时记录 `FileSnapshot(mtime_ns, size_bytes)`；若磁盘文件在编辑期间被外部程序改动，`check_external_conflict()` 会拦截覆盖并提示另存为新文件。
7. **不可编辑格式只读锁定与风险提示**：压缩包、3D 模型与不支持格式保持只读锁定；PDF 删页等结构变更操作会返回明确风险提示。
