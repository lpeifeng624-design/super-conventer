# Universal Converter 完整用户手册（v1.3.0）

欢迎使用 **Universal Converter**（一站式全能本地文件格式转换平台）。本手册涵盖安装、全部核心转换域、批量与自动化工作流、安全更新、授权及排查方法。

![Universal Converter 主界面](../brand/screenshots/home.png)

## 第 1 章 安装与启动
- **Windows 安装版 / 便携版**：运行由 GitHub Actions `windows-latest` 构建的 `UniversalConverter-Setup-1.3.0-x64.exe` 或解压 `UniversalConverter-Portable-1.3.0-win64.zip` 启动 `UniversalConverter.exe`。
- **Linux 便携版 / 源码运行**：解压 `UniversalConverter-Portable-linux-x86_64.zip`，或在 Python 3.11+ 环境执行 `pip install -e .` 后运行 `universal-converter`。

## 第 2 章 界面导览与主题切换
主窗口采用 Windows 11 Fluent Design 布局，左侧为 25 页面可滚动导航栏，底部支持一键切换浅色/深色主题。

## 第 3 章 图片格式转换
进入“图片工具”页面，拖入 PNG、JPG、WEBP、BMP、TIFF、GIF、ICO、HEIC/HEIF、AVIF 或 SVG 文件，按需设置质量、尺寸与 EXIF 方向校正后执行转换。

## 第 4 章 PDF 工具与离线 OCR
进入“PDF 工具 & OCR”页面，可执行 PDF 转图片/DOCX/TXT/HTML、合并、拆分、加密/解密、加水印，以及基于 RapidOCR 的本地离线中英文文字识别。

## 第 5 章 办公文档、表格与演示文稿
分别进入“文档中心”“表格中心”“演示文稿中心”与“文本与数据”页面，完成 DOCX/ODT/RTF/MD/HTML/TXT、XLSX/ODS/CSV/JSON、PPTX/ODP 之间的真实互转。

## 第 6 章 音视频转换
进入“音视频中心”，在已安装本机 FFmpeg/FFprobe 的前提下完成 MP3/WAV/FLAC/AAC/OGG/M4A 与 MP4/MKV/WEBM/AVI/MOV/GIF 转码、音轨提取与码率配置。

## 第 7 章 压缩包处理
进入“压缩工具中心”，支持 ZIP、7Z、TAR、GZ、BZ2、XZ 的安全解压（防路径穿越）与重新打包。

## 第 8 章 3D 模型、电子书、字体与专业数据
- **3D 模型中心**：支持 OBJ、STL、GLTF、GLB、PLY、OFF、3MF（CAD 格式 STEP/IGES 明确区分）。
- **电子书中心**：支持 EPUB、HTML、TXT、PDF 互转（安装 Calibre 后可扩展更多路径）。
- **字体工具中心**：支持 TTF、OTF、WOFF、WOFF2 互转与子集化。
- **专业数据中心**：支持 Parquet、Arrow/Feather、Avro、CSV、JSON、NDJSON、YAML、XML、TOML、SQLite 互转。

## 第 9 章 智能文件识别与批量处理
在“首页”或“批量处理”页面拖入混合文件后，离线智能识别中心通过魔数与结构探测真实格式并推荐目标转换路径，支持并发限流与单文件错误隔离。

## 第 10 章 可视化工作流与模板
![工作流与模板](../brand/screenshots/workflow.png)

进入“工作流与模板”页面，可直接加载 6 套内置 DAG 处理模板（如图片压缩归档、PDF 提取并脱敏、数据清洗转 Parquet 等），支持保存、复用与单步状态追踪。

## 第 11 章 转换前后文件对比预览
![文件对比预览](../brand/screenshots/comparison.png)

进入“文件对比预览”页面，可对比源文件与目标文件的体积变化、像素/文本/PDF 页面与结构差异，辅助核查转换质量。

## 第 12 章 自动归档与定时调度
![自动归档与调度](../brand/screenshots/automation.png)

进入“自动归档与调度”页面，可配置按扩展名/日期/类别的自动分类归档规则（附带完整事务回滚日志），并开启目录监听或定时批处理任务。

## 第 13 章 外部依赖管理、安全更新与授权
- **引擎与依赖管理**：一键探测 FFmpeg、LibreOffice、Pandoc、7-Zip、Tesseract、Calibre、Blender 状态。
- **授权、更新与反馈**：支持 HTTPS + SHA-256 + Ed25519 验签更新检查、离线 `.lic` 授权文件导入与本机解绑；免费核心功能永久离线可用。

## 第 14 章 常见问题与错误排查
- **`UNSUPPORTED_ROUTE`**：目标格式与源格式不存在合理转换路径，请更换目标格式或查看兼容性矩阵。
- **`MISSING_DEPENDENCY`**：请在“引擎与依赖管理”中安装并配置对应外部 CLI 工具。
- **反馈提交**：在“授权、更新与反馈”页面点击“生成脱敏预览”，确认个人路径与凭据已自动隐藏后再提交。
