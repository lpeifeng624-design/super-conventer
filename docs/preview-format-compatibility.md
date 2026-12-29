# 预览格式兼容性表 (`v1.5.0`)

> 说明：凡未列入“真实支持”或缺少外部依赖的格式，`PreviewEngine` 均会明确返回“当前不支持预览，不会生成虚假预览”。

| 类别 | 实际支持格式 | 预览模式与渲染引擎 | 精确排版 / 特殊限制说明 |
|---|---|---|---|
| 图片 | `PNG`, `JPG`, `JPEG`, `WEBP`, `BMP`, `GIF`, `TIFF`, `TIF`, `ICO`, `AVIF`, `HEIC`, `HEIF` | Pillow 按需缩放渲染、EXIF 读取、GIF 帧信息、旋转预览 | 像素级预览；超大图片默认按 `max_dim` 降采样展示 |
| PDF | `PDF` | PyMuPDF (`pymupdf`) 按页栅格化、缩放、旋转、全文搜索、页内文字提取 | 原版排版还原；加密 PDF 需先解密后预览 |
| 办公文档 | `DOCX`, `XLSX`, `PPTX`, `ODT`, `ODS`, `ODP` | `python-docx` / `openpyxl` / `python-pptx` / ODF XML 结构化解析 | **非像素级打印排版**（`is_exact_layout=False`），以段落/标题/表格/工作表/幻灯片结构展示 |
| 文本与代码 | `TXT`, `MD`, `JSON`, `XML`, `HTML`, `CSS`, `JS`, `TS`, `PY`, `JAVA`, `C`, `CPP`, `H`, `SQL`, `YAML`, `YML`, `TOML`, `INI`, `LOG`, `CSV` | `chardet` 编码自动识别 + 128 KB 分块加载 + JSON 大纲 / XML 格式化 / Markdown 渲染 | 默认只读加载，大文件分段浏览不 OOM |
| 音视频 | `MP4`, `MKV`, `MOV`, `AVI`, `WMV`, `WEBM`, `FLV`, `TS`, `MP3`, `WAV`, `FLAC`, `AAC`, `M4A`, `OGG`, `OPUS` | `ffprobe` 流元数据 + `ffmpeg` 视频关键帧提取 | 依赖系统 `ffmpeg` / `ffprobe`；离线软件解码兜底 |
| 压缩包 | `ZIP`, `7Z`, `TAR`, `TGZ`, `GZ`, `BZ2`, `XZ`（`RAR` 仅在系统安装 `unrar` 或 `7z` 时启用） | `zipfile` / `py7zr` / `tarfile` 目录树、压缩率统计、安全选择性解压与内部文本预览 | 本环境未安装 `unrar`/`7z`，因此 `.rar` 诚实返回不支持；内置路径穿越与 256 MB 压缩炸弹防护 |
| 3D 模型 | `OBJ`, `STL`, `GLB`, `GLTF`, `PLY`, `3MF`, `OFF` | `trimesh` 网格统计 + `numpy`/`Pillow` 离线多视角（方位角/仰角/线框）投影渲染 | **不支持骨骼蒙皮、关键帧动画与 PBR 实时光追**；超过 20,000 面自动抽样投影 |
| 明确不支持 | `RAR`（无外部工具时）、`FBX`/`DAE`/`USD`/`STEP`/`IGES` 预览、加密专有格式及未知二进制 | `unsupported` | 直接返回原因提示，绝不生成虚假预览 |
