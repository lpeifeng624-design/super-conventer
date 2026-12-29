# Universal Converter 版本管理与自动化发布流程

## 1. 语义化版本号（SemVer）
- 格式：`MAJOR.MINOR.PATCH`（当前为 `1.3.0`）。
- 单一真相校验：`scripts/release_pipeline.py` 强制校验 `src/universal_converter/__init__.py` 与 `pyproject.toml` 版本一致。

## 2. 9 步门禁式 CI/CD 流水线（`.github/workflows/release-windows.yml`）
1. 检出代码（`v*.*.*` 标签或手动触发）。
2. 初始化 Python 3.11 环境。
3. 安装项目依赖与构建工具（PyInstaller / pytest）。
4. 运行 `scripts/release_pipeline.py` 执行 SemVer 一致性与第三方许可证审计门禁。
5. 运行全量 1~9 阶段自动化测试（`pytest -q`），任意失败阻断发布。
6. 在 `windows-latest` Runner 上执行 `build/build_release.py` 构建 `UniversalConverter-Setup.exe` 与 `UniversalConverter-Portable.zip`。
7. 条件执行 Windows Authenticode 代码签名（检测到 `WIN_CSC_LINK` Secret 时调用 `signtool` 加盖 DigiCert 时间戳；未配置时输出显式告警并保留未签名状态）。
8. 对冻结 EXE 执行 `--version` 与 `--self-check` 冒烟测试，并重新计算 `release/SHA256SUMS.txt` 与 `website/releases.json`。
9. 归档发布包、校验和、许可证审计报告与发布说明。

## 3. 紧急回滚流程
- 若新版本存在严重缺陷，立即将 `website/releases.json` 与更新服务端通道清单回退至上一稳定版本并发布安全通告。
