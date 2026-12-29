# Word 办公文档转换引擎（`word_engine`）

## 1. 技术实现
- **核心库**：`python-docx`（DOCX 读写、合并、按一级标题拆分、内嵌图片提取、元数据与字数统计）、`markdown`、`BeautifulSoup4`（HTML 脚本与内联事件净化）、`chardet`（UTF-8 / UTF-8-BOM / GBK 编码检测）。
- **兼容引擎**：通过 `LibreOfficeRunner` 隔离临时配置目录（`-env:UserInstallation=...`）调用 `soffice --headless`，支持进程超时控制与取消令牌（`cancel_event`），处理 `DOC` / `RTF` / `ODT` / `WPS` 与高保真 `PDF` / `HTML` 导出。

## 2. 支持的转换路径
| 源格式 | 目标格式 | 实现路径 | 实测状态 |
|---|---|---|---|
| DOCX | PDF / ODT / RTF / HTML / DOC | LibreOffice 隔离转换 | 已实测（DOC 需旧版二进制样本补充） |
| DOCX | TXT / MD | python-docx 结构化提取（保留标题层级与表格） | 已实测 |
| MD / HTML / TXT | DOCX | BeautifulSoup 净化后经 python-docx 重建标题/段落/样式 | 已实测 |
| MD / HTML | PDF | 净化后经 LibreOffice 渲染导出 | 已实测 |
| ODT / RTF | DOCX | LibreOffice 隔离转换 | 已实测 |
| DOC / WPS | DOCX / PDF | LibreOffice 兼容过滤（依赖系统安装 LibreOffice） | 路径已实现，未用真实 `.doc`/`.wps` 样本验证 |
| PDF | DOCX | 由 `pdf_engine` 执行（原生 PDF 走 `pdf2docx`；扫描版支持 `ocr_fallback=True` 自动调用第二阶段本地 OCR 并附带排版误差提示） | 已实测 |

## 3. 高级文档处理
- **合并 Word（`operation="merge"`）**：合并多份 DOCX 段落、标题与表格，自动插入分页符。
- **拆分 Word（`operation="split"`）**：按一级标题拆分为多个独立 DOCX 文件。
- **提取内嵌图片（`operation="extract_images"`）**：直接从 DOCX OpenXML 媒体目录无损提取全部内嵌图像。
- **元信息与统计**：`WordDocumentPlugin.inspect_docx_metadata(path)` 读取标题、作者、段落数、表格数、图片数与中英文字数。

## 4. 安全与限制
- HTML 输入在转换前强制移除 `<script>`、`<iframe>`、`<object>`、`<embed>` 与 `on*` 事件属性。
- 复杂宏（VBA）、SmartArt、批注修订与特殊商业字体在不同平台间可能发生字体回退或微调。
