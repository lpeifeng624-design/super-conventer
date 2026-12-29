# 统一预览引擎架构文档 (`v1.5.0`)

## 1. 三能力解耦原则

Universal Converter 从 `v1.5.0` 起将**预览（Preview）**、**轻量编辑（Editor）**与**格式转换（Conversion）**彻底拆分为三个独立管理的模块：

- `universal_converter.preview`：只读预览调度中心与 7 类格式适配器，负责元数据提取、按需渲染、有界缓存与句柄释放。
- `universal_converter.editor`：高频低风险轻量编辑器与安全保护层（默认只读、默认另存为新文件、原子落盘、外部修改冲突检测、撤销/重做栈）。
- `universal_converter.core.dispatcher`：原有 16 插件格式转换调度中心；预览/编辑工作区通过 `PreviewEditorPage.send_to_converter(Path)` 信号将修改后的新文件交接给转换引擎，彼此零耦合。

## 2. 核心接口设计

位于 `src/universal_converter/preview/base.py`：

- `PreviewAdapter`（抽象基类）：
  - `can_preview(file_path) -> bool`：判断适配器是否真实支持该格式；未安装外部工具（如 `unrar`/`7z` 缺失时的 `.rar`）时直接返回 `False`，不伪造预览。
  - `get_preview_metadata(file_path) -> PreviewMetadata`：提取文件属性、页数、编码、尺寸及 `is_exact_layout` 标志。
  - `generate_preview(file_path, options=None, cancel_event=None) -> PreviewPayload`：按需生成单页、缩放图、文本分块、关键帧或 3D 投影图，并支持 `threading.Event` 中途取消。
  - `open_preview(file_path) -> PreviewSession`：创建会话并捕获 `(mtime_ns, size)` 快照。
  - `release_resources(file_path=None) -> None`：显式关闭底层文档句柄（如 PyMuPDF 文档句柄池）与缓存。
- `PreviewEngine`：
  - 管理 7 个内置适配器注册与路由。
  - 内置有界 LRU 缩略图缓存（默认上限 64 条），支持 `get_cache_stats()` 与 `clear_cache()`。
  - 统一拦截不存在文件、权限不足、取消事件与不支持格式，确保绝不返回虚假预览。

## 3. 7 类预览适配器

| 适配器 | 模块 | 底层引擎 | 资源保护机制 |
|---|---|---|---|
| `ImagePreviewAdapter` | `preview/image_adapter.py` | Pillow (`pillow-heif`, `pillow-avif-plugin`) | 按 `max_dim` 按需缩放，不将超大原图全分辨率常驻内存 |
| `PdfPreviewAdapter` | `preview/pdf_adapter.py` | PyMuPDF (`pymupdf`) | 最多常驻 6 个打开句柄，超限自动关闭最旧文档 |
| `OfficePreviewAdapter` | `preview/office_adapter.py` | `python-docx`, `openpyxl`, `python-pptx`, ODF ZIP/XML | 明确标记 `is_exact_layout=False`，说明为结构化预览 |
| `TextPreviewAdapter` | `preview/text_adapter.py` | `chardet`, `json`, `xml`, `markdown` | 单次默认分块 128 KB，避免大日志/文本 OOM |
| `MediaPreviewAdapter` | `preview/media_adapter.py` | `ffprobe` + `ffmpeg` | 软件兜底提取关键帧，不依赖系统硬件解码器 |
| `ArchivePreviewAdapter` | `preview/archive_adapter.py` | `zipfile`, `py7zr`, `tarfile`, `gzip/bz2/xz` | ZIP-Slip 路径穿越拦截 + 256 MB 单次解压防压缩炸弹上限 |
| `Model3DPreviewAdapter` | `preview/model3d_adapter.py` | `trimesh` + `numpy` + `Pillow` | 超过 20,000 面自动下采样投影；显式提示不支持骨骼与动画 |
