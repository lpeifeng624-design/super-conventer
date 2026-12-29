# Universal Converter — 构建与依赖许可报告（BUILD_DEPENDENCY_REPORT）

- **版本**：v1.0.0-rc1（第六阶段工程化交付）
- **主打包方案**：**PyInstaller 6.22.3**（选用理由：与 PySide6、PyArrow、RapidOCR-ONNXRuntime、PyMuPDF、trimesh 等大量 C/C++ 扩展库兼容度最高、构建速度快、支持单目录 `onedir` 快速冷启动与 Inno Setup 无缝封装；不并行维护 Nuitka 避免双套构建维护成本）

## 1. 分级依赖部署策略

| 分级 | 类别 | 代表组件 | 部署方式 |
| --- | --- | --- | --- |
| **第一类** | 核心 Python 运行库 | `PySide6`, `Pillow`, `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `trimesh`, `fontTools`, `brotli`, `pandas`, `pyarrow`, `fastavro`, `py7zr`, `pyzipper`, `tomli-w`, `PyYAML`, `lxml`, `defusedxml`, `chardet` | 随 PyInstaller 打包入程序目录，用户无需安装 Python |
| **第二类** | 许可允许的轻量原生组件 | `rapidocr-onnxruntime`（Apache-2.0，约 15MB 离线模型） | 随程序打包或按需本地导入模型目录 |
| **第三类** | 体积较大或强 Copyleft 外部工具 | `FFmpeg / FFprobe`（LGPL/GPL）、`LibreOffice`（MPL-2.0）、`Blender`（GPL-3.0）、`Assimp`（BSD-3）、`Calibre`（GPL-3.0）、`7-Zip`（LGPL/BSD）、`Pandoc`（GPL-2.0） | **不强行捆绑进安装包**；用户自行安装或放置便携目录后，在「引擎与依赖管理」中自动检测或手动指定路径 |
| **第四类** | 大型扩展模型资源 | 自定义 OCR 语言包 / 高精度模型 | 支持本地目录导入，绝不静默联网下载 |

## 2. 第三方 Python 依赖及许可证合规审查

| 依赖包 | 当前版本 | 许可证 | 商业分发合规提示 |
| --- | --- | --- | --- |
| `PySide6` | 6.12.1 | LGPL-3.0 / GPL / Commercial | 采用动态链接（PyInstaller `onedir` 模式保留 `.dll`/`.so`）并附带 LGPL 声明可合规闭源分发 |
| `PyMuPDF` | 2.3 (1.24+) | **AGPL-3.0 / Artifex 商业授权** | **高风险**：闭源商业发行前需购买 Artifex 商业授权或替换为纯 BSD/MIT PDF 方案（`pypdf` + `pdfium`） |
| `EbookLib` | 0.20 | **AGPL-3.0** | **高风险**：闭源商业发行前需替换为 MIT/BSD EPUB 打包实现或遵循 AGPL 开源义务 |
| `html2text` | 2025.4.15 | **GPL-3.0-or-later** | **中高风险**：闭源商业发行前建议替换为自研 BeautifulSoup Markdown 转换器 |
| `mutagen` | 1.48.1 | **GPL-2.0-or-later** | **中高风险**：闭源商业发行前建议替换为 `tinytag`（MIT）或通过 FFmpeg `-metadata` 读写 |
| `cairosvg` | 2.9.1 | LGPL-3.0-or-later | 动态分发并保留许可声明 |
| `py7zr` | 1.1.5 | LGPL-2.1-or-later | 动态分发并保留许可声明 |
| `chardet` | 5.2.0 | LGPL-2.1 | 动态分发并保留许可声明（或替换为 `charset-normalizer` MIT） |
| `Pillow`, `pillow-avif-plugin`, `pdf2docx`, `pdfplumber`, `python-docx`, `openpyxl`, `python-pptx`, `PyYAML`, `beautifulsoup4`, `pyzipper`, `trimesh`, `fonttools`, `brotli`, `fastavro`, `tomli-w` | 见 `requirements.txt` | MIT / MIT-CMU | 允许商业分发，附带版权声明即可 |
| `pillow-heif`, `pypdf`, `reportlab`, `markdown`, `lxml`, `pandas` | 见 `requirements.txt` | BSD-3-Clause / BSD | 允许商业分发，附带版权声明即可 |
| `rapidocr-onnxruntime`, `pyarrow` | 1.4.4 / 26.0.1 | Apache-2.0 | 允许商业分发，附带 NOTICE 声明 |
| `defusedxml` | 0.7.1 | PSFL | 允许商业分发 |
