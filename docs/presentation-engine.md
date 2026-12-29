# 演示文稿转换引擎（`presentation_engine`）

## 1. 技术实现
- **核心库**：`python-pptx`（PPTX 大纲读取、HTML 导出、PDF→PPTX 重建、合并/拆分/按页提取）、`PyMuPDF`（高分辨率幻灯片光栅化渲染为 PNG / JPG）。
- **兼容引擎**：通过 `LibreOfficeRunner` 隔离调用 Impress 渲染 `PPT` / `PPTX` / `PPS` / `PPSX` / `ODP` 到 `PDF` / `ODP` / `PPTX`。

## 2. 支持的转换路径
| 源格式 | 目标格式 | 实现路径 | 实测状态 |
|---|---|---|---|
| PPTX | PDF | LibreOffice Impress 隔离导出 | 已实测 |
| PPTX | PNG / JPG | LibreOffice → 临时 PDF → PyMuPDF 按页码与 DPI 光栅化 | 已实测 |
| PPTX | HTML | `python-pptx` 提取各页标题与要点生成语义化单页 HTML 幻灯片 | 已实测 |
| PPTX ↔ ODP | ODP ↔ PPTX | LibreOffice 隔离转换 | 已实测 |
| PDF | PPTX | 支持 `editable`（提取文本框重建可编辑页）与 `image_background`（高清整页位图背景，最大化还原版式），并自动附带排版限制提示 | 已实测 |
| PPT / PPS / PPSX | PPTX / PDF / ODP | LibreOffice 兼容过滤 | 路径已实现，未用真实 `.ppt`/`.pps`/`.ppsx` 样本验证 |

## 3. 高级演示文稿处理
- **合并 PPTX（`operation="merge"`）**：按顺序合并多份演示文稿幻灯片内容。
- **拆分单页（`operation="split"`）**：将每页幻灯片导出为独立 PPTX 文件。
- **按页提取（`operation="extract"`）**：支持 `1,3`、`2-4` 等页码表达式提取子集。
- **大纲检测**：`PresentationEnginePlugin.inspect_pptx(path)` 返回页数、幻灯片尺寸（英寸）与每页标题摘要。
