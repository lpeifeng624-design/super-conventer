# Universal Converter 全格式兼容性总表（v1.1.0）

> 生成时间：2026-12-28T05:50:45 | 数据来源：`tests/reports/matrix_results.json`（真实文件实测）与 16 个内置插件实时自检。

## 一、状态定义（7 级严格区分）

1. **已实现且测试通过**：已完成真实文件端到端转换并通过量化质量验证。
2. **已实现但未充分测试**：引擎已实现读写接口，但当前样本库尚未覆盖该格式的全部组合。
3. **部分支持**：仅支持部分子集特性（如纯几何/无材质、仅静态帧、需中间桥接）。
4. **依赖缺失**：需安装外部工具（如 Blender/Assimp、Calibre、UnRAR/7-Zip）后方可使用。
5. **仅支持读取**：当前仅支持作为输入源读取，不支持写出。
6. **仅支持写入**：当前仅支持作为目标格式写出。
7. **暂不支持**：无可靠本地转换路径（例如 CAD 参数化模型 STEP/IGES），绝不伪造转换。

## 二、格式能力总表（共注册 100 种文件扩展名，其中 46 种已完成真实文件测试）

| 格式名称 | 扩展名 | 文件类型 | MIME 类型 | 输入支持状态 | 输出支持状态 | 对应转换引擎 | 引擎版本 | 批量 | 参数配置 | 质量验证 | 外部依赖 | 真实文件测试 | 已知限制 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3GP | `.3gp` | video | `audio/3gpp` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| 3MF | `.3mf` | model3d | `application/vnd.ms-3mfdocument` | 已实现但未充分测试 | 已实现但未充分测试 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| 7Z | `.7z` | archive | `application/x-7z-compressed` | 已实现且测试通过 | 已实现且测试通过 | `archive_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| AAC | `.aac` | audio | `audio/aac` | 已实现但未充分测试 | 已实现但未充分测试 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| ABC | `.abc` | model3d | `text/vnd.abc` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| AIFF | `.aiff` | audio | `audio/x-aiff` | 已实现但未充分测试 | 已实现但未充分测试 | `audio_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| ALAC | `.alac` | audio | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `audio_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| AVI | `.avi` | video | `video/x-msvideo` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| AVIF | `.avif` | image | `image/avif` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| AVRO | `.avro` | pro_data | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| AZW3 | `.azw3` | ebook | `application/vnd.amazon.mobi8-ebook` | 依赖缺失 | 依赖缺失 | `ebook_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| BMP | `.bmp` | image | `image/bmp` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| BZ2 | `.bz2` | archive | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| CSV | `.csv` | pro_data | `text/csv` | 已实现且测试通过 | 已实现且测试通过 | `pro_data_engine, spreadsheet_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| DAE | `.dae` | model3d | `model/vnd.collada+xml` | 依赖缺失 | 依赖缺失 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| DOC | `.doc` | document | `application/msword` | 已实现但未充分测试 | 已实现但未充分测试 | `word_engine, libreoffice_pdf` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| DOCX | `.docx` | ebook | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` | 已实现且测试通过 | 已实现且测试通过 | `ebook_engine, word_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| EPUB | `.epub` | ebook | `application/epub+zip` | 已实现且测试通过 | 已实现且测试通过 | `ebook_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| ET | `.et` | spreadsheet | `application/octet-stream` | 已实现但未充分测试 | 暂不支持 | `spreadsheet_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| FB2 | `.fb2` | ebook | `application/octet-stream` | 已实现但未充分测试 | 暂不支持 | `ebook_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| FBX | `.fbx` | model3d | `application/octet-stream` | 依赖缺失 | 依赖缺失 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| FEATHER | `.feather` | pro_data | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| FLAC | `.flac` | audio | `audio/flac` | 已实现且测试通过 | 已实现且测试通过 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| FLV | `.flv` | video | `video/x-flv` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| GIF | `.gif` | image | `image/gif` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| GLB | `.glb` | model3d | `model/gltf-binary` | 已实现且测试通过 | 已实现且测试通过 | `model3d_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| GLTF | `.gltf` | model3d | `model/gltf+json` | 已实现但未充分测试 | 已实现但未充分测试 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| GZ | `.gz` | archive | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| HEIC | `.heic` | image | `image/heic` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| HEIF | `.heif` | image | `image/heif` | 已实现但未充分测试 | 已实现但未充分测试 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| HTML | `.html` | ebook | `text/html` | 已实现且测试通过 | 已实现且测试通过 | `ebook_engine, presentation_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| ICO | `.ico` | image | `image/vnd.microsoft.icon` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| IGES | `.iges` | model3d | `model/iges` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| IGS | `.igs` | model3d | `model/iges` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| INI | `.ini` | pro_data | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| JPEG | `.jpeg` | image | `image/jpeg` | 已实现但未充分测试 | 已实现但未充分测试 | `pillow_image, svg_cairo` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| JPG | `.jpg` | image | `image/jpeg` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, svg_cairo` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| JSON | `.json` | pro_data | `application/json` | 已实现且测试通过 | 已实现且测试通过 | `pro_data_engine, spreadsheet_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| M4A | `.m4a` | audio | `audio/mp4` | 已实现且测试通过 | 已实现且测试通过 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| M4V | `.m4v` | video | `video/mp4` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| MD | `.md` | ebook | `text/markdown` | 已实现且测试通过 | 已实现且测试通过 | `ebook_engine, word_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| MKV | `.mkv` | video | `video/x-matroska` | 已实现且测试通过 | 已实现且测试通过 | `video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| MOBI | `.mobi` | ebook | `application/octet-stream` | 依赖缺失 | 依赖缺失 | `ebook_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| MOV | `.mov` | video | `video/quicktime` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| MP3 | `.mp3` | audio | `audio/mpeg` | 已实现且测试通过 | 已实现且测试通过 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| MP4 | `.mp4` | video | `video/mp4` | 已实现且测试通过 | 已实现且测试通过 | `video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| MPEG | `.mpeg` | video | `video/mpeg` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| MPG | `.mpg` | video | `video/mpeg` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| OBJ | `.obj` | model3d | `model/obj` | 已实现且测试通过 | 已实现且测试通过 | `model3d_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| ODP | `.odp` | presentation | `application/vnd.oasis.opendocument.presentation` | 已实现但未充分测试 | 已实现但未充分测试 | `presentation_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| ODS | `.ods` | spreadsheet | `application/vnd.oasis.opendocument.spreadsheet` | 已实现且测试通过 | 已实现且测试通过 | `spreadsheet_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| ODT | `.odt` | document | `application/vnd.oasis.opendocument.text` | 已实现且测试通过 | 已实现且测试通过 | `word_engine, libreoffice_pdf` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| OFF | `.off` | model3d | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| OGG | `.ogg` | audio | `audio/ogg` | 已实现且测试通过 | 已实现且测试通过 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| OPUS | `.opus` | audio | `audio/ogg` | 已实现但未充分测试 | 已实现但未充分测试 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| ORC | `.orc` | pro_data | `audio/csound` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| OTF | `.otf` | font | `font/otf` | 已实现但未充分测试 | 已实现但未充分测试 | `font_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | 字体格式转换不等于渲染与微调（Hinting）完全一致；可变字体、彩色字体及特殊 OpenTyp |
| PARQUET | `.parquet` | pro_data | `application/octet-stream` | 已实现且测试通过 | 已实现且测试通过 | `pro_data_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| PDF | `.pdf` | image | `application/pdf` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, svg_cairo` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| PLY | `.ply` | model3d | `application/octet-stream` | 已实现且测试通过 | 已实现且测试通过 | `model3d_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| PNG | `.png` | image | `image/png` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, svg_cairo` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| PPS | `.pps` | presentation | `application/vnd.ms-powerpoint` | 已实现但未充分测试 | 暂不支持 | `presentation_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| PPSX | `.ppsx` | presentation | `application/vnd.openxmlformats-officedocument.presentationml.slideshow` | 已实现但未充分测试 | 暂不支持 | `presentation_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| PPT | `.ppt` | presentation | `application/vnd.ms-powerpoint` | 已实现但未充分测试 | 暂不支持 | `presentation_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| PPTX | `.pptx` | presentation | `application/vnd.openxmlformats-officedocument.presentationml.presentation` | 已实现且测试通过 | 已实现且测试通过 | `presentation_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| RAR | `.rar` | archive | `application/vnd.rar` | 依赖缺失 | 暂不支持 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| RTF | `.rtf` | document | `application/rtf` | 已实现且测试通过 | 已实现且测试通过 | `word_engine, libreoffice_pdf` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| SQL | `.sql` | text | `application/sql` | 暂不支持 | 已实现但未充分测试 | `text_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| SQLITE | `.sqlite` | pro_data | `application/vnd.sqlite3` | 已实现且测试通过 | 已实现且测试通过 | `pro_data_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| STEP | `.step` | model3d | `model/step` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| STL | `.stl` | model3d | `model/stl` | 已实现且测试通过 | 已实现且测试通过 | `model3d_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| STP | `.stp` | model3d | `model/step` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| SVG | `.svg` | image | `image/svg+xml` | 已实现且测试通过 | 暂不支持 | `svg_cairo` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| TAR | `.tar` | archive | `application/x-tar` | 已实现但未充分测试 | 已实现但未充分测试 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| TAR.GZ | `.tar.gz` | archive | `application/x-tar` | 已实现且测试通过 | 已实现且测试通过 | `archive_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| TGZ | `.tgz` | archive | `application/x-tar` | 已实现但未充分测试 | 已实现但未充分测试 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| TIF | `.tif` | image | `image/tiff` | 已实现但未充分测试 | 已实现但未充分测试 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| TIFF | `.tiff` | image | `image/tiff` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, ocr_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| TOML | `.toml` | pro_data | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| TS | `.ts` | video | `text/vnd.trolltech.linguist` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| TSV | `.tsv` | pro_data | `text/tab-separated-values` | 已实现但未充分测试 | 已实现但未充分测试 | `pro_data_engine, spreadsheet_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| TTF | `.ttf` | font | `font/ttf` | 已实现且测试通过 | 已实现且测试通过 | `font_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | 字体格式转换不等于渲染与微调（Hinting）完全一致；可变字体、彩色字体及特殊 OpenTyp |
| TXT | `.txt` | ebook | `text/plain` | 已实现且测试通过 | 已实现且测试通过 | `ebook_engine, word_engine` | 1.0.0 | 是 | 否 | 是 | 是 | 是 | PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；受 DRM 保护的电子书不支 |
| USD | `.usd` | model3d | `application/octet-stream` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| USDZ | `.usdz` | model3d | `model/vnd.usdz+zip` | 暂不支持 | 暂不支持 | `model3d_engine` | 1.0.0 | 是 | 否 | 通用校验 | 是 | 否 | STL/OFF 不保存材质与纹理；OBJ→STL 会丢失材质、UV 与场景层级；STL→OBJ  |
| WAV | `.wav` | audio | `audio/x-wav` | 已实现且测试通过 | 已实现且测试通过 | `audio_engine, video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| WEBM | `.webm` | video | `video/webm` | 已实现且测试通过 | 已实现且测试通过 | `video_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| WEBP | `.webp` | image | `image/webp` | 已实现且测试通过 | 已实现且测试通过 | `pillow_image, svg_cairo` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| WMA | `.wma` | audio | `audio/x-ms-wma` | 已实现但未充分测试 | 已实现但未充分测试 | `audio_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| WMV | `.wmv` | video | `video/x-ms-wmv` | 已实现但未充分测试 | 已实现但未充分测试 | `video_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| WOFF | `.woff` | font | `font/woff` | 已实现且测试通过 | 已实现且测试通过 | `font_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | 字体格式转换不等于渲染与微调（Hinting）完全一致；可变字体、彩色字体及特殊 OpenTyp |
| WOFF2 | `.woff2` | font | `font/woff2` | 已实现且测试通过 | 已实现且测试通过 | `font_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | 字体格式转换不等于渲染与微调（Hinting）完全一致；可变字体、彩色字体及特殊 OpenTyp |
| WPS | `.wps` | document | `application/vnd.ms-works` | 已实现但未充分测试 | 暂不支持 | `word_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| XLS | `.xls` | spreadsheet | `application/vnd.ms-excel` | 已实现但未充分测试 | 已实现但未充分测试 | `spreadsheet_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| XLSX | `.xlsx` | spreadsheet | `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` | 已实现且测试通过 | 已实现且测试通过 | `spreadsheet_engine, pdf_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| XML | `.xml` | text | `application/xml` | 已实现且测试通过 | 已实现且测试通过 | `text_data_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |
| XZ | `.xz` | archive | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `archive_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| YAML | `.yaml` | pro_data | `application/octet-stream` | 已实现且测试通过 | 已实现且测试通过 | `pro_data_engine, text_data_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序 |
| YML | `.yml` | text | `application/octet-stream` | 已实现但未充分测试 | 已实现但未充分测试 | `text_data_engine` | 1.0.0 | 是 | 否 | 通用校验 | 否 | 否 | - |
| ZIP | `.zip` | archive | `application/zip` | 已实现且测试通过 | 已实现且测试通过 | `archive_engine` | 1.0.0 | 是 | 否 | 是 | 否 | 是 | - |

## 三、真实转换组合实测记录（正向 75 组 + 负向拦截 7 组）

- **统计口径**：正向通过率 = 正向实测完全通过组合数 / 正向实测总组合数（不含未测组合与负向预期拦截用例）；负向拦截率单独统计。
- **正向组合通过率**：75/75（**100.0%**），质量校验通过率 **100.0%**，平均耗时 **0.2434s**。
- **负向安全/损坏/缺失依赖拦截率**：7/7（**100.0%**）。

| 用例 ID | 源 → 目标 | 引擎 | 状态 | 质量分 | 耗时 (s) | 诊断码 / 属性说明 |
|---|---|---|---|---|---|---|
| `img_png_to_jpg` | PNG → JPG | `pillow_image` | passed | 99.06 | 0.003 | 目标格式 JPG 不支持透明通道，已合成背景 |
| `img_png_to_webp` | PNG → WEBP | `pillow_image` | passed | 94.44 | 0.0056 | 校验通过 |
| `img_png_to_bmp` | PNG → BMP | `pillow_image` | passed | 100.0 | 0.002 | 目标格式 BMP 不支持透明通道，已合成背景 |
| `img_png_to_tiff` | PNG → TIFF | `pillow_image` | passed | 100.0 | 0.0032 | 校验通过 |
| `img_png_to_gif` | PNG → GIF | `pillow_image` | passed | 100.0 | 0.0037 | 目标格式 GIF 不支持透明通道，已合成背景 |
| `img_png_to_ico` | PNG → ICO | `pillow_image` | passed | 99.39 | 0.0067 | 校验通过 |
| `img_png_to_avif` | PNG → AVIF | `pillow_image` | passed | 95.14 | 0.0505 | 校验通过 |
| `img_png_to_heic` | PNG → HEIC | `pillow_image` | passed | 97.78 | 0.0424 | 校验通过 |
| `img_png_to_pdf` | PNG → PDF | `pillow_image` | passed | 98.0 | 0.0044 | 校验通过 |
| `img_jpg_to_png` | JPG → PNG | `pillow_image` | passed | 100.0 | 0.0165 | 校验通过 |
| `img_webp_to_png` | WEBP → PNG | `pillow_image` | passed | 100.0 | 0.016 | 校验通过 |
| `img_avif_to_png` | AVIF → PNG | `pillow_image` | passed | 100.0 | 0.0144 | 校验通过 |
| `img_heic_to_jpg` | HEIC → JPG | `pillow_image` | passed | 99.75 | 0.0037 | EXIF 元数据未完整保留（源 2 项 -> 目标 0 项） |
| `img_svg_to_png` | SVG → PNG | `svg_cairo` | passed | 95.0 | 0.0319 | 校验通过 |
| `img_svg_to_pdf` | SVG → PDF | `svg_cairo` | passed | 98.0 | 0.0039 | 校验通过 |
| `pdf_to_txt` | PDF → TXT | `pdf_engine` | passed | 97.0 | 0.0051 | 校验通过 |
| `pdf_to_docx` | PDF → DOCX | `pdf_engine` | passed | 96.0 | 0.0283 | 校验通过 |
| `pdf_to_html` | PDF → HTML | `pdf_engine` | passed | 97.0 | 0.0025 | 校验通过 |
| `pdf_to_png` | PDF → PNG | `pdf_engine` | passed | 95.0 | 0.1604 | 校验通过 |
| `pdf_to_jpg` | PDF → JPG | `pdf_engine` | passed | 95.0 | 0.012 | 校验通过 |
| `ocr_scanned_pdf_to_txt` | PDF → TXT | `ocr_engine` | passed | 97.0 | 1.3269 | 校验通过 |
| `docx_to_pdf` | DOCX → PDF | `word_engine` | passed | 98.0 | 1.4466 | 校验通过 |
| `docx_to_html` | DOCX → HTML | `word_engine` | passed | 97.0 | 1.4458 | 校验通过 |
| `docx_to_md` | DOCX → MD | `word_engine` | passed | 97.0 | 0.01 | 校验通过 |
| `docx_to_txt` | DOCX → TXT | `word_engine` | passed | 97.0 | 0.0079 | 校验通过 |
| `docx_to_odt` | DOCX → ODT | `word_engine` | passed | 92.0 | 1.4453 | 校验通过 |
| `rtf_to_docx` | RTF → DOCX | `word_engine` | passed | 96.0 | 1.3271 | 校验通过 |
| `md_to_html` | MD → HTML | `text_data_engine` | passed | 97.0 | 0.0194 | 校验通过 |
| `md_to_docx` | MD → DOCX | `word_engine` | passed | 96.0 | 0.0274 | 校验通过 |
| `html_to_txt` | HTML → TXT | `text_data_engine` | passed | 97.0 | 0.0022 | 校验通过 |
| `txt_to_pdf` | TXT → PDF | `pdf_engine` | passed | 98.0 | 0.009 | 校验通过 |
| `xlsx_to_csv` | XLSX → CSV | `spreadsheet_engine` | passed | 98.0 | 0.0132 | 校验通过 |
| `xlsx_to_json` | XLSX → JSON | `spreadsheet_engine` | passed | 98.0 | 0.0045 | 校验通过 |
| `xlsx_to_pdf` | XLSX → PDF | `spreadsheet_engine` | passed | 98.0 | 1.3261 | 校验通过 |
| `xlsx_to_ods` | XLSX → ODS | `spreadsheet_engine` | passed | 92.0 | 1.5658 | 校验通过 |
| `csv_to_xlsx` | CSV → XLSX | `spreadsheet_engine` | passed | 98.0 | 0.0117 | 校验通过 |
| `csv_to_json` | CSV → JSON | `spreadsheet_engine` | passed | 98.0 | 0.0016 | 校验通过 |
| `pptx_to_pdf` | PPTX → PDF | `presentation_engine` | passed | 98.0 | 1.4455 | 校验通过 |
| `pptx_to_png` | PPTX → PNG | `presentation_engine` | passed | 95.0 | 1.5234 | 校验通过 |
| `pptx_to_html` | PPTX → HTML | `presentation_engine` | passed | 97.0 | 0.0062 | 校验通过 |
| `wav_to_mp3` | WAV → MP3 | `audio_engine` | passed | 98.0 | 0.2098 | 校验通过 |
| `wav_to_flac` | WAV → FLAC | `audio_engine` | passed | 98.0 | 0.2574 | 校验通过 |
| `wav_to_ogg` | WAV → OGG | `audio_engine` | passed | 98.0 | 0.2308 | 校验通过 |
| `wav_to_m4a` | WAV → M4A | `audio_engine` | passed | 98.0 | 0.271 | 校验通过 |
| `mp3_to_wav` | MP3 → WAV | `audio_engine` | passed | 98.0 | 0.2074 | 校验通过 |
| `mp4_to_mkv` | MP4 → MKV | `video_engine` | passed | 97.0 | 0.3371 | 校验通过 |
| `mp4_to_webm` | MP4 → WEBM | `video_engine` | passed | 97.0 | 0.3789 | 校验通过 |
| `mp4_to_mp3` | MP4 → MP3 | `video_engine` | passed | 98.0 | 0.2657 | 校验通过 |
| `mp4_to_png` | MP4 → PNG | `video_engine` | passed | 95.0 | 0.1938 | 校验通过 |
| `zip_to_folder` | ZIP → FOLDER | `archive_engine` | passed | 98.0 | 0.0017 | 校验通过 |
| `zip_to_7z` | ZIP → 7Z | `archive_engine` | passed | 98.0 | 0.0182 | 校验通过 |
| `zip_to_tar_gz` | ZIP → TAR.GZ | `archive_engine` | passed | 98.0 | 0.0015 | 校验通过 |
| `7z_to_zip` | 7Z → ZIP | `archive_engine` | passed | 99.0 | 0.001 | 校验通过 |
| `tar_gz_to_zip` | TAR.GZ → ZIP | `archive_engine` | passed | 99.0 | 0.0009 | 校验通过 |
| `zip_password_to_folder` | ZIP → FOLDER | `archive_engine` | passed | 98.0 | 0.0024 | 校验通过 |
| `obj_to_stl` | OBJ → STL | `model3d_engine` | passed | 97.0 | 0.0064 | STL 格式仅保存三角网格几何，不包含材质、贴图与 UV 坐标 |
| `obj_to_glb` | OBJ → GLB | `model3d_engine` | passed | 97.0 | 0.0056 | 校验通过 |
| `obj_to_ply` | OBJ → PLY | `model3d_engine` | passed | 97.0 | 0.0056 | 校验通过 |
| `glb_to_obj` | GLB → OBJ | `model3d_engine` | passed | 97.0 | 0.0055 | 校验通过 |
| `stl_to_glb` | STL → GLB | `model3d_engine` | passed | 97.0 | 0.0047 | 校验通过 |
| `epub_to_html` | EPUB → HTML | `ebook_engine` | passed | 97.0 | 0.0057 | 校验通过 |
| `epub_to_txt` | EPUB → TXT | `ebook_engine` | passed | 97.0 | 0.0032 | 校验通过 |
| `epub_to_docx` | EPUB → DOCX | `ebook_engine` | passed | 96.0 | 0.0272 | 校验通过 |
| `ttf_to_woff` | TTF → WOFF | `font_engine` | passed | 99.0 | 0.1156 | 校验通过 |
| `ttf_to_woff2` | TTF → WOFF2 | `font_engine` | passed | 99.0 | 2.2635 | 校验通过 |
| `json_to_yaml` | JSON → YAML | `text_data_engine` | passed | 98.0 | 0.003 | 校验通过 |
| `json_to_xml` | JSON → XML | `text_data_engine` | passed | 98.0 | 0.002 | 校验通过 |
| `json_to_parquet` | JSON → PARQUET | `pro_data_engine` | passed | 98.0 | 0.0147 | 校验通过 |
| `json_to_sqlite` | JSON → SQLITE | `pro_data_engine` | passed | 98.0 | 0.0032 | 校验通过 |
| `parquet_to_csv` | PARQUET → CSV | `pro_data_engine` | passed | 98.0 | 0.0047 | 校验通过 |
| `sqlite_to_json` | SQLITE → JSON | `pro_data_engine` | passed | 98.0 | 0.0026 | 校验通过 |
| `yaml_to_json` | YAML → JSON | `text_data_engine` | passed | 98.0 | 0.0017 | 校验通过 |
| `edge_zh_txt_to_pdf` | TXT → PDF | `pdf_engine` | passed | 98.0 | 0.0095 | 校验通过 |
| `edge_zh_png_to_webp` | PNG → WEBP | `pillow_image` | passed | 94.44 | 0.0059 | 校验通过 |
| `edge_special_png_to_jpg` | PNG → JPG | `pillow_image` | passed | 99.06 | 0.0026 | 目标格式 JPG 不支持透明通道，已合成背景 |
| `neg_empty_png` | PNG → JPG | `dispatcher` | expected_blocked | 0.0 | 0.0002 | INVALID_INPUT_FORMAT |
| `neg_corrupt_jpg` | JPG → PNG | `dispatcher` | expected_blocked | 0.0 | 0.001 | UNKNOWN_ERROR |
| `neg_corrupt_zip` | ZIP → FOLDER | `dispatcher` | expected_blocked | 0.0 | 0.0009 | INVALID_INPUT_FORMAT |
| `neg_zipslip_security` | ZIP → FOLDER | `dispatcher` | expected_blocked | 0.0 | 0.0008 | INVALID_INPUT_FORMAT |
| `neg_unsupported_wav_to_stl` | WAV → STL | `dispatcher` | expected_blocked | 0.0 | 0.0324 | UNSUPPORTED_CONVERSION |
| `neg_missing_blender_fbx` | OBJ → FBX | `dispatcher` | expected_blocked | 0.0 | 0.0011 | UNKNOWN_ERROR |
| `neg_missing_calibre_mobi` | EPUB → MOBI | `dispatcher` | expected_blocked | 0.0 | 0.0007 | UNKNOWN_ERROR |
