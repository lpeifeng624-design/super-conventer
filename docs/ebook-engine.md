# 电子书转换引擎技术文档（`ebook_engine`）

## 1. 支持格式与引擎分工

| 转换路径 | 转换引擎 | 当前环境状态 | 说明 |
| --- | --- | --- | --- |
| EPUB ↔ PDF / DOCX / HTML / TXT | `EbookLib` + `BeautifulSoup` + `python-docx` + `PyMuPDF` | 已实现 / 已测试 | 原生解析章节目录、书名/作者元数据与中文正文 |
| DOCX / HTML / MD / TXT / FB2 / PDF → EPUB | `EbookLib` + `markdown` + `defusedxml` + `PyMuPDF` | 已实现 / 已测试 | 自动拆分章节、生成目录（NCX/Nav）并写入语言元数据 |
| EPUB 内嵌图片提取 | `EbookLib` | 已实现 / 已测试 | 支持批量提取内嵌图片至独立目录 |
| MOBI / AZW3 ↔ EPUB / PDF 等 | 外部 `Calibre (ebook-convert)` | 依赖缺失（已接入受控检测） | 未安装 Calibre 时明确提示下载指引，不自动下载大型软件 |

## 2. 合规与排版保障
- **DRM 检测与拒绝**：解析 EPUB 容器内 `META-INF/encryption.xml`、`rights.xml` 及 MOBI EXTH 加密标记；一旦检测到 DRM，立即拒绝转换并提示用户使用无 DRM 授权文件，绝不提供任何 DRM 绕过或破解能力。
- **PDF → EPUB 重排警告**：PDF 属于固定版式，转为流式 EPUB 时会在转换计划与结果警告中明确提示双栏、复杂公式或页眉页脚可能出现版式变化。
- **路由隔离**：`EbookEnginePlugin.can_convert` 要求源或目标至少一端为电子书格式（`epub`/`fb2`/`mobi`/`azw3`），避免干扰第三阶段办公文档引擎的 `DOCX ↔ PDF` 与 `HTML ↔ PDF` 路径。
