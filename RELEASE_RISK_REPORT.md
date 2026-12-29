# Universal Converter — 正式发布风险评估报告（RELEASE_RISK_REPORT）

- **评估时间**：2026-12-28
- **目标交付形态**：Windows 10/11 64-bit 标准安装版（`UniversalConverter-Setup.exe`）与便携版（`UniversalConverter-Portable.zip`）

## 1. 关键发布阻塞项与风险分级

| 编号 | 风险项 | 级别 | 客观现状 | 缓解措施与放行条件 |
| :---: | --- | :---: | --- | --- |
| **R-01** | **当前环境为 Linux x86_64，无原生 Windows 10/11 构建机与干净测试机** | **严重（阻塞正式 GA）** | PyInstaller 不支持从 Linux 交叉编译原生 Windows `.exe`，且本沙箱缺少未安装 Python 的干净 Windows 10/11 实机环境 | 本阶段已在 Linux 实测 PyInstaller 真实冻结打包与启动转换，并完整交付 Windows `.spec`、`.ico`、`version_info.txt`、Inno Setup `.iss`、`build_windows.ps1` 与 GitHub Actions `windows-latest` 自动构建工作流；**正式对外发布前必须在 Windows 10/11 干净环境完成一次完整构建与验收** |
| **R-02** | **AGPL / GPL 依赖商业合规风险** | **高（商业闭源前必须处理）** | `PyMuPDF`（AGPL-3.0）、`EbookLib`（AGPL-3.0）、`html2text`（GPL-3.0）、`mutagen`（GPL-2.0）包含强传染性开源许可 | 若以开源协议（AGPL-3.0）发布则合规；若以闭源商业软件发布，必须在正式商用前购买商业许可或替换为 MIT/BSD/Apache 替代库 |
| **R-03** | **Windows 代码签名与 SmartScreen 拦截** | **中** | 未签名的 `.exe` 安装包在 Windows 10/11 上会触发 SmartScreen 未知发布者告警 | 发布前使用 EV/OV 代码签名证书对 `UniversalConverter.exe` 与 `UniversalConverter-Setup.exe` 签名 |
| **R-04** | **外部重型引擎（FFmpeg / LibreOffice / Blender / Calibre）未随包捆绑** | **中（可控）** | 安装包体积控制在合理范围，但用户未安装对应外部软件时相关转换不可用 | 已在「引擎与依赖管理」中实现自动探测、自定义路径配置与清晰安装指引，缺失时绝不影响其余功能 |
| **R-05** | **Windows 运行时 DLL（VC++ Redistributable / Cairo DLL）** | **中** | `PySide6` 与 `cairosvg` 在极早期 Windows 10 上依赖 Microsoft Visual C++ 2015–2022 Redistributable 及 `libcairo-2.dll` | Inno Setup 脚本已标注 VC++ 运行时检查逻辑；`cairosvg` 不可用时自动降级提示而不导致主程序崩溃 |
| **R-06** | **在线更新服务器尚未部署** | **低** | 当前无公网 HTTPS 发布服务器 | 已实现 `UpdateService` 完整 HTTPS + SHA-256 校验与本地模拟更新测试，待公网发布源就绪后填入 `manifest_url` 即可启用 |

## 2. 当前版本发布结论
- **工程化代码、自动化测试、安全加固、Linux 真实冻结构建与 Windows 全套发布工程脚本**：**已达 RC（Release Candidate）标准**。
- **Windows 10/11 正式面向普通用户 GA 发布**：**暂未达标**，需在 Windows 10/11 干净实机上执行 `build/build_windows.ps1` 或触发 `.github/workflows/release-windows.yml`，生成并实测 `UniversalConverter-Setup.exe` 与 `UniversalConverter-Portable.zip` 后方可正式对外发布。
