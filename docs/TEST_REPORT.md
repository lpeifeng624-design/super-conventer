# Universal Converter — 测试报告（v1.0.0-rc1 第六阶段全量发布前测试）

- **测试时间**：2026-12-28
- **运行环境**：Linux x86_64（Debian 12 / Python 3.11.2 / PySide6 6.12.1 / PyInstaller 6.22.3 / pytest 9.2.0）
- **总计自动化测试**：**85 项**
- **通过率**：**85 / 85（100.0%）**（零失败、零跳过）

## 1. 第六阶段工程化、安全与打包测试结果

| 测试项 | 状态 | 实测详情 |
| --- | :---: | --- |
| `tests/test_phase6_engineering.py`（5 项） | ✅ PASS | 三文件配置拆分、损坏 JSON 自动隔离备份与恢复默认、配置 ZIP 备份/恢复、外部工具自定义路径持久化、`portable.flag` 检测、磁盘空间预检、日志与崩溃转储密码脱敏、异常退出中断任务自动标记 `failed`、批量删除历史、可审查诊断包导出、HTTPS 强制校验与 SHA-256 篡改拦截、中文目录与中文文件名端到端转换 |
| `tests/test_gui_smoke.py`（20 页端到端） | ✅ PASS | 全部 20 个侧边栏页面切换、主题切换、任务 ETA 与统计、3D/文件工具箱/引擎依赖管理/设置中心联动 |
| PyInstaller 真实冻结构建（Linux x86_64） | ✅ PASS | 成功生成 `dist/UniversalConverter/UniversalConverter` 与 `release/UniversalConverter-Portable-linux-x86_64.zip`（568.6 MB）及 `release/SHA256SUMS.txt`；实测冻结态 `--version` 与 `--self-check --portable` 正常注册全部 16 个引擎且数据隔离写入 `dist/UniversalConverter/data/` |
| 冻结态元数据检测缺陷修复 | ✅ FIXED | 冻结实测中发现 `importlib.metadata` 在未复制 `.dist-info` 时误报 Python 库缺失，已同步修复 `ExternalToolManager._check_python_pkg` 模块回退逻辑及 `UniversalConverter.spec` 的 `copy_metadata` |
| **干净 Windows 10/11 环境实机验证** | ⚠️ **未执行（环境受限）** | 当前沙箱为 Linux x86_64，无未安装 Python 的原生 Windows 10/11 环境，未直接编译 Windows `.exe` 及运行 Inno Setup `ISCC.exe`；已交付完整 `UniversalConverter.spec`、`UniversalConverter.iss`、`build_windows.ps1` 与 `.github/workflows/release-windows.yml` 待 Windows 实机验收 |

## 2. 第一至第五阶段全量回归结果（79 项核心测试 + GUI 集成）
- 第一至第四阶段回归（图片/PDF/OCR/Word/表格/演示/文本数据/音视频/压缩安全/路径安全/调度器）：**71 / 71 PASS**
- 第五阶段回归（3D 模型/电子书/字体/专业数据/文件工具箱）：**8 / 8 PASS**
- 第六阶段工程化与安全新增：**5 / 5 PASS**
- 20 页 Fluent GUI 端到端集成：**1 / 1 PASS**
