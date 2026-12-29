# 离线 OCR 引擎技术文档（OCR Engine）

## 1. 架构与模型方案
- 实现位置：`src/universal_converter/plugins/ocr_engine.py`（`OcrEnginePlugin`）。
- 核心推理框架：`rapidocr-onnxruntime`（内置 PaddleOCR PP-OCRv4 检测/识别/方向分类 ONNX 模型），无需重型深度学习框架即可在 Windows / Linux CPU 环境离线高速运行。
- 本地模型目录：默认 `~/.universal_converter/models/ocr/`。若用户在目录中放置自定义 `*det*.onnx` / `*rec*.onnx` / `*cls*.onnx`，引擎将优先加载本地自定义模型，否则自动使用随包安装的离线 PP-OCRv4 模型。

## 2. 支持能力
1. **图片 OCR**：支持 `PNG / JPG / WEBP / BMP / TIFF / HEIC / AVIF → TXT / DOCX`。
2. **扫描版 PDF OCR**：逐页高分辨率渲染（默认 200 DPI）并识别，支持实时逐页进度上报与中途取消。
3. **中英文混合识别与版面顺序**：按检测框坐标（行聚类 + 左到右）排序，保留页面对应关系。
4. **可搜索 PDF 生成（`operation="ocr_searchable"`）**：使用 PyMuPDF `render_mode=3` 在扫描原图对应坐标处写入不可见可选中文字层，输出既保留扫描外观又支持 Ctrl+F 全文检索的 PDF。
