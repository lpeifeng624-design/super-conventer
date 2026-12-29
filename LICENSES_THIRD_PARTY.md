# 第三方开源许可证真实审计报告（LICENSES_THIRD_PARTY）

- 审计产品：Universal Converter v1.6.0
- 审计时间：2026-12-28 16:32 UTC
- 审计方式：由 `scripts/release_pipeline.py` 直接读取当前 Python 运行环境 `importlib.metadata` 元数据，并结合外部 CLI 引擎清单生成。

## 一、商业分发前必须处理的强传染性许可风险（高优先级）

以下组件包含 **AGPL / GPL** 强传染性开源许可。在正式以闭源商业软件形式对外销售前，必须完成商业授权采购、独立进程隔离或替代组件迁移：

- **PySide6 (6.12.1)**：LGPL-3.0 / 商业授权：动态链接发布需保留替换 LGPL 库的能力并附带许可证文本与版权声明。
- **cairosvg (2.9.1)**：LGPL-3.0：动态分发需保留 LGPL 声明与源码获取说明。
- **PyMuPDF (2.3)**：AGPL-3.0 / 商业授权双许可：若闭源商业分发，必须采购 Artifex 商业许可证或替换为纯 Permissive 引擎。
- **pdf2docx (0.5.13)**：MIT（但运行期强依赖 PyMuPDF/AGPL-3.0）：闭源商业发行前需连同 PyMuPDF 一并评估商业授权或替换。
- **html2text (2025.4.15)**：GPL-3.0：强传染性开源许可！闭源商业发行前必须替换为 MIT/BSD 解析器（如 markdownify 或自研 BeautifulSoup 提取）。
- **mutagen (1.48.1)**：GPL-2.0-or-later：强传染性开源许可！闭源商业发行前必须替换为独立进程调用（如 ffprobe）或 Permissive 元数据库。
- **EbookLib (0.20)**：AGPL-3.0：强传染性许可！闭源商业发行前必须替换或获得作者商业授权。

## 二、Python 核心依赖审计清单

| 依赖包 | 当前版本 | 检测到的许可证 | 商业分发合规说明 |
|---|---|---|---|
| `PySide6` | `6.12.1` | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | LGPL-3.0 / 商业授权：动态链接发布需保留替换 LGPL 库的能力并附带许可证文本与版权声明。 |
| `Pillow` | `11.1.0` | MIT-CMU | HPND (MIT-CMU 类似宽松许可)：允许商业使用，需保留版权与许可声明。 |
| `pillow-heif` | `1.8.1` | BSD-3-Clause | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `pillow-avif-plugin` | `1.6.0` | MIT License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `cairosvg` | `2.9.1` | LGPL-3.0-or-later | LGPL-3.0：动态分发需保留 LGPL 声明与源码获取说明。 |
| `PyMuPDF` | `2.3` | Dual Licensed - GNU AFFERO GPL 3.0 or Artifex Commercial License | AGPL-3.0 / 商业授权双许可：若闭源商业分发，必须采购 Artifex 商业许可证或替换为纯 Permissive 引擎。 |
| `pypdf` | `7.2.0` | BSD-3-Clause | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `pdf2docx` | `0.5.13` | MIT | MIT（但运行期强依赖 PyMuPDF/AGPL-3.0）：闭源商业发行前需连同 PyMuPDF 一并评估商业授权或替换。 |
| `pdfplumber` | `0.11.9` | MIT License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `reportlab` | `4.3.1` | BSD License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `python-docx` | `1.1.2` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `openpyxl` | `3.1.5` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `python-pptx` | `1.0.2` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `rapidocr-onnxruntime` | `1.4.4` | Apache-2.0 | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `PyYAML` | `6.0` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `markdown` | `3.7` | BSD License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `beautifulsoup4` | `4.15.0` | MIT License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `html2text` | `2025.4.15` | GPL-3.0-or-later | GPL-3.0：强传染性开源许可！闭源商业发行前必须替换为 MIT/BSD 解析器（如 markdownify 或自研 BeautifulSoup 提取）。 |
| `defusedxml` | `0.7.1` | PSFL | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `chardet` | `5.2.0` | LGPL | LGPL-2.1：建议商业发布时替换为 MIT 许可的 charset-normalizer。 |
| `lxml` | `5.3.1` | BSD-3-Clause | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `mutagen` | `1.48.1` | GPL-2.0-or-later | GPL-2.0-or-later：强传染性开源许可！闭源商业发行前必须替换为独立进程调用（如 ffprobe）或 Permissive 元数据库。 |
| `py7zr` | `1.1.5` | LGPL-2.1-or-later | LGPL-2.1+：需保留 LGPL 声明，动态调用合规。 |
| `pyzipper` | `0.4.0` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `trimesh` | `5.2.6` | MIT License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `EbookLib` | `0.20` | GNU Affero General Public License | AGPL-3.0：强传染性许可！闭源商业发行前必须替换或获得作者商业授权。 |
| `fonttools` | `4.61.1` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `brotli` | `1.2.1` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `pandas` | `2.2.3` | BSD License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `pyarrow` | `26.0.1` | Apache-2.0 | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `fastavro` | `1.14.0` | MIT | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `tomli-w` | `1.2.0` | MIT License | 常规开源许可，商业分发需保留原始版权与许可文本。 |
| `cryptography` | `38.0.4` | BSD-3-Clause OR Apache-2.0 | 常规开源许可，商业分发需保留原始版权与许可文本。 |

## 三、外部可选 CLI 转换引擎审计清单

| 外部工具 | 许可证类型 | 调用方式与合规边界 |
|---|---|---|
| FFmpeg / FFprobe | LGPL-2.1+ 或 GPL-2.0+（取决于编译选项） | 外部独立进程调用，不静态链接；若随安装包捆绑，须提供对应版本源码与编译参数说明，优先选用 LGPL 构建。 |
| LibreOffice | MPL-2.0 | 外部独立进程调用；若捆绑或引导下载，须保留 MPL-2.0 声明。 |
| Pandoc | GPL-2.0+ | 外部独立进程调用（通过 CLI 通信），不直接链接。 |
| 7-Zip (7z) | LGPL-2.1+（含部分 BSD/unRAR 限制模块） | 外部独立进程调用；商业分发禁止附带非自由 unRAR 代码或须遵循对应许可。 |
| Tesseract OCR | Apache-2.0 | 外部独立进程调用，商业友好，需保留 Apache-2.0 NOTICE。 |
| Calibre (ebook-convert) | GPL-3.0 | 外部独立进程调用，仅在用户本机已安装时自动探测使用，不随安装包捆绑。 |
| Blender | GPL-2.0+ | 外部独立进程调用，仅在用户本机已安装时自动探测使用，不随安装包捆绑。 |

## 四、审计结论

1. 本项目所有直接声明的依赖均已列入审计清单，不存在隐藏或未经声明的第三方闭源组件。
2. 若仅以开源/非商业预览形式发布，当前依赖清单透明且可追溯；若进行闭源商业收费发行，须先解决 `PyMuPDF`（AGPL-3.0）、`pdf2docx`（GPL-3.0）与 `EbookLib`（AGPL-3.0）的商业许可或引擎替换问题，并遵守 `PySide6`（LGPL-3.0）动态链接与声明要求。
