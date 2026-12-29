# 电子表格转换引擎（`spreadsheet_engine`）

## 1. 技术实现
- **核心库**：`openpyxl`（XLSX 读写、公式/缓存值模式、多工作表拆分与合并、大 CSV 流式 `write_only` 写入）、`csv`（分隔符自动嗅探）、`chardet`（UTF-8 / UTF-8-BOM / GBK 自动识别）。
- **兼容引擎**：通过 `LibreOfficeRunner` 隔离调用处理 `XLS` / `ODS` / `ET` 及 `XLSX → PDF`。

## 2. 支持的转换路径
| 源格式 | 目标格式 | 实现路径 | 实测状态 |
|---|---|---|---|
| XLSX | CSV / TSV | `openpyxl`（支持 `active` 单表或 `all_sheets` 全部工作表导出，支持 `cached_value` / `formula_text` 公式策略） | 已实测 |
| CSV / TSV | XLSX | 自动检测编码与分隔符（含 `;`、`\t`、`,`）；超过 5 MB 自动启用 `write_only` 流式写入 | 已实测 |
| XLSX ↔ ODS | ODS ↔ XLSX | LibreOffice 隔离转换 | 已实测 |
| XLSX | PDF | LibreOffice Calc 渲染导出 | 已实测 |
| CSV / TSV ↔ JSON | JSON ↔ CSV / XLSX | 结构化对象数组互转 | 已实测 |
| XLS / ET | XLSX / CSV / PDF | LibreOffice 兼容过滤 | 路径已实现，未用真实 `.xls`/`.et` 样本验证 |
| PDF | XLSX | 由 `pdf_engine` 的 `pdfplumber` 提取真实表格（扫描件明确拒绝，防止伪造） | 已实测 |

## 3. 高级表格处理
- **合并 Excel（`operation="merge_excel"`）**：将多份工作簿的全部工作表安全合并到单个 XLSX（自动重命名冲突工作表）。
- **拆分工作表（`operation="split_sheets"`）**：将多工作表 XLSX 拆分为多个单表文件。
- **合并 CSV（`operation="merge_csv"`）**：自动去重后续文件表头并合并数据行。
- **表格预览**：`SpreadsheetEnginePlugin.preview_table(path, sheet_name, max_rows=30)` 支持 UI 实时切换工作表预览。
