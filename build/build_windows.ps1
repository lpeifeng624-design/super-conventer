# Universal Converter Windows 10/11 64-bit 一键构建与验证脚本
$ErrorActionPreference = "Stop"

Write-Host "=== Universal Converter Windows Release Build ===" -ForegroundColor Cyan
python --version
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

# 运行打包前全量测试
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = "src;tests"
python -m pytest -q

# 执行 PyInstaller + 便携版 + Inno Setup 安装包构建
python build/build_release.py

# 冻结后 EXE 自检与便携模式验证
.\dist\UniversalConverter\UniversalConverter.exe --version
.\dist\UniversalConverter\UniversalConverter.exe --self-check

Write-Host "=== Release artifacts ready in .\release ===" -ForegroundColor Green
Get-ChildItem .\release
