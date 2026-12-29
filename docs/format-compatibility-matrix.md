# 格式兼容性与实测状态总表（v1.4.0）

> 完整详细矩阵同步维护于项目根目录 [FORMAT_COMPATIBILITY_MATRIX.md](../FORMAT_COMPATIBILITY_MATRIX.md)。本表聚焦开发者个人日常高频格式与**是否经过真实自动化测试验证**。

| 类别 | 常见转换方向 | 主要引擎 | 外部依赖 | 自动化实测状态 | 已知损失/注意事项 |
|---|---|---|---|---|---|
| 图片 | PNG/JPG/WEBP/BMP/TIFF/GIF/ICO/HEIC/AVIF ↔ 互转 / PDF | `pillow_image` | 无 | **已实测通过** | JPG 不支持透明通道；有损格式存在压缩损失 |
| 矢量图 | SVG → PNG/JPG/WEBP/PDF | `svg_cairo` | 无 | **已实测通过** | 转为位图后失去矢量无限缩放能力 |
| PDF | PDF ↔ DOCX/HTML/TXT/PNG/JPG/XLSX、OCR | `pdf_engine` / `ocr_engine` | 无（内置 PaddleOCR ONNX） | **已实测通过** | 复杂跨页排版转 DOCX 可能微调；扫描件建议走 OCR |
| 办公文档 | DOCX/RTF/ODT/MD/HTML/TXT ↔ PDF/DOCX/MD/HTML | `word_engine` / `text_data_engine` | LibreOffice（部分格式） | **已实测通过** | 复杂字体/样式在不同渲染器下存在细微差异 |
| 表格 | XLSX/CSV/TSV/ODS/JSON ↔ 互转 / PDF | `spreadsheet_engine` | LibreOffice（PDF/ODS） | **已实测通过** | XLSX → CSV 仅保留值，不包含公式与样式 |
| 演示文稿 | PPTX/ODP ↔ PDF/PNG/HTML | `presentation_engine` | LibreOffice | **已实测通过** | 动画与切换效果在导出 PDF/图片后不保留 |
| 音频 | WAV/MP3/FLAC/OGG/M4A/AAC/OPUS 互转 | `audio_engine` | FFmpeg / FFprobe | **已实测通过** | 转 MP3/AAC 为有损编码 |
| 视频 | MP4/MKV/WEBM/MOV/AVI ↔ 互转 / 提取 MP3/截帧 | `video_engine` | FFmpeg / FFprobe | **已实测通过** | 跨编码重编码耗时受 CPU 影响，建议限流并发 |
| 压缩包 | ZIP/7Z/TAR/TAR.GZ/GZ/BZ2/XZ 解压与互转 | `archive_engine` | 无（内置安全防护） | **已实测通过** | 已拦截 ZIP-slip 路径穿越；**RAR 解压需外部 unrar/7z** |
| 3D 模型 | OBJ/STL/GLB/GLTF/PLY/OFF/3MF 互转 | `model3d_engine` | 无（trimesh） | **已实测通过** | STL 仅保留几何网格不含材质/UV；**FBX/DAE/USD 需 Blender/Assimp** |
| 电子书 | EPUB ↔ HTML/TXT/DOCX | `ebook_engine` | 无（EbookLib） | **已实测通过** | **MOBI/AZW3 需安装 Calibre**；DRM 受保护文件明确拒绝 |
| 字体 | TTF/OTF ↔ WOFF/WOFF2 | `font_engine` | 无（fontTools + brotli） | **已实测通过** | 明确拒绝伪造跨轮廓 TTF↔OTF |
| 专业数据 | JSON/CSV/YAML/XML/Parquet/SQLite/TOML/Feather | `pro_data_engine` / `text_data_engine` | 无 | **已实测通过** | 嵌套 JSON 转 CSV 会扁平化 |
| CAD | STEP / IGES | — | 未集成 CAD 内核 | **未支持（明确拒绝）** | 不与三角网格模型混淆 |
