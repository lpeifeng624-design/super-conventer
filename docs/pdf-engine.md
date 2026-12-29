# PDF 转换引擎技术文档（PDF Engine）

## 1. 引擎组成
- **`PdfEnginePlugin`**（`src/universal_converter/plugins/pdf_engine.py`）：整合 PyMuPDF (`pymupdf`)、pdf2docx、pdfplumber 与 openpyxl，提供 PDF 结构分析、页面编辑、安全加解密与多格式导出。
- **`LibreOfficePdfPlugin`**（`src/universal_converter/plugins/office_libreoffice.py`）：以隔离临时配置目录无头调用本地 `soffice` 完成 `DOCX / DOC / ODT / RTF → PDF`。

## 2. PDF 内容结构自动分类（`analyze_pdf`）
为避免把扫描件简单提取空文本后伪装成 Word/Excel，引擎先抽样分析页面文本密度与嵌入图像情况，明确区分：
- **`native_text`（原生文本 PDF）**：允许直接 `pdf2docx` 还原排版、提取文本与结构化表格。
- **`scanned_image`（扫描图片 PDF）**：明确拦截直接转 DOCX / XLSX，并提示用户改用离线 OCR 引擎。
- **`hybrid`（混合型 PDF）**：允许原生转换并在界面标注含图片区域。
- **`encrypted`（加密 PDF）**：需用户提供合法访问密码后方可执行预览、转换或解密。

## 3. 安全与稳定性
- 使用 PyMuPDF 原生 C 实现 `PDF_ENCRYPT_AES_256` 加密与合法密码解密，不额外引入重量级加密库。
- 所有页码字符串（如 `1,3-5`）经 `parse_page_spec` 严格越界校验；损坏 PDF 统一捕获并转化为可读业务异常。
