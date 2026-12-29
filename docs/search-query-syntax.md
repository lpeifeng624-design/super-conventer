# 本地全文搜索与查询语法指南 (`v1.6.0`)

## 1. 支持的全文内容提取格式
- **文本文档与办公格式**：`PDF`（PyMuPDF，扫描版仅在显式开启 OCR 且 `rapidocr_onnxruntime` 就绪时执行 OCR）、`DOCX`（段落+表格）、`XLSX`（多工作表单元格）、`PPTX`（幻灯片文本）、`TXT`、`MD`、`HTML`/`HTM`（BeautifulSoup 去标签）、`CSV`、`JSON`、`XML`（自动编码检测）。
- **仅提取元数据（不强行做正文全文索引）**：图片（尺寸/色彩模式）、音视频（时长等元数据）、3D 模型、压缩包、字体与可执行文件。

## 2. 统一查询语法（支持多条件任意组合）

| 语法 | 示例 | 说明 |
|---|---|---|
| `type:<类别或格式>` | `type:pdf`、`type:image`、`type:document`、`type:video`、`type:audio`、`type:archive`、`type:3d`、`type:data`、`type:font` | 按智能类别或指定扩展名过滤 |
| `ext:<扩展名>` | `ext:docx`、`ext:xlsx` | 精确匹配文件扩展名 |
| `size:<比较符><体积>` | `size:>100MB`、`size:<10KB`、`size:>=500B`、`size:<=2GB` | 支持 `>`、`>=`、`<`、`<=`、`=` 与 `B/KB/MB/GB/TB` |
| `modified:<时间窗口>` | `modified:7d`、`modified:24h`、`modified:2w`、`modified:1m` | 筛选最近指定时间内修改的文件（`h/d/w/m/y`） |
| `created:<时间窗口>` | `created:30d` | 筛选最近指定时间内创建的文件 |
| `name:<关键词>` | `name:合同`、`name:方案` | 匹配文件名子串 |
| `path:<路径片段>` | `path:Documents`、`path:Downloads` | 匹配完整路径子串 |
| 自由关键词 | `年度合同 AlphaToken` | 同时检索文件名、路径与正文内容并生成命中摘要 |

## 3. FTS5 与中文/回退策略
- 英文与数字关键词优先走 SQLite **FTS5** 倒排索引与原生 `snippet()` 摘要（10 万条记录下实测 < 1 ms）。
- 含中文（CJK）关键词或运行环境不支持 FTS5 时，自动无缝切换至带上下文摘录的 `LIKE` 子串检索，确保无空格中文词组（如 `量子本地索引引擎`、`合同`）100% 准确命中。
