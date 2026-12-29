# -*- mode: python ; coding: utf-8 -*-
"""Universal Converter PyInstaller 统一打包配置（Windows 10/11 64-bit GUI 与 Linux 冻结验证共用）。"""

from __future__ import annotations

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

PROJECT_ROOT = Path(SPECPATH).resolve().parent
SRC_DIR = PROJECT_ROOT / "src"
ICON_PATH = PROJECT_ROOT / "build" / "assets" / "UniversalConverter.ico"
VERSION_FILE = PROJECT_ROOT / "build" / "windows_version_info.txt"

datas = []
try:
    datas += collect_data_files("rapidocr_onnxruntime")
except Exception:
    pass

# 打包内附文档清单
for doc_name in ("README.md", "CHANGELOG.md", "FORMAT_COMPATIBILITY_MATRIX.md"):
    doc_file = PROJECT_ROOT / doc_name
    if doc_file.exists():
        datas.append((str(doc_file), "."))


for pkg_meta in ("trimesh", "fonttools", "EbookLib", "pyarrow", "fastavro", "tomli-w"):
    try:
        datas += copy_metadata(pkg_meta)
    except Exception:
        pass

hiddenimports = (
    collect_submodules("universal_converter")
    + [
        "pillow_heif",
        "pillow_avif",
        "rapidocr_onnxruntime",
        "py7zr",
        "pyzipper",
        "mutagen",
        "trimesh",
        "ebooklib",
        "fontTools",
        "brotli",
        "fastavro",
        "tomli_w",
        "pyarrow",
    ]
)

excludes = [
    "tkinter",
    "matplotlib",
    "pytest",
    "IPython",
    "notebook",
    "scipy.tests",
]

a = Analysis(
    [str(SRC_DIR / "universal_converter" / "app.py")],
    pathex=[str(SRC_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe_kwargs = dict(
    exclude_binaries=True,
    name="UniversalConverter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,  # GUI 模式：不弹出命令行黑框
    disable_windowed_traceback=False,
)

if sys.platform == "win32":
    if ICON_PATH.exists():
        exe_kwargs["icon"] = str(ICON_PATH)
    if VERSION_FILE.exists():
        exe_kwargs["version"] = str(VERSION_FILE)

exe = EXE(pyz, a.scripts, [], **exe_kwargs)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="UniversalConverter",
)
