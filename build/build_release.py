"""统一发布构建脚本：图标生成 -> PyInstaller 冻结 -> 便携版打包 -> Inno Setup（Windows）-> SHA256SUMS。"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from generate_icon import generate_app_icon

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = PROJECT_ROOT / "build"
DIST_DIR = PROJECT_ROOT / "dist" / "UniversalConverter"
RELEASE_DIR = PROJECT_ROOT / "release"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(256 * 1024):
            h.update(chunk)
    return h.hexdigest()


def build_portable_zip(dist_dir: Path, out_zip: Path) -> Path:
    """基于冻结产物生成便携版压缩包，并自动注入 portable.flag 隔离数据目录。"""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in sorted(dist_dir.rglob("*")):
            if item.is_file():
                arc = Path("UniversalConverter-Portable") / item.relative_to(dist_dir)
                zf.write(item, arcname=arc.as_posix())
        # 写入便携模式标记文件，使程序将数据保存在自身 data/ 目录
        zf.writestr(
            "UniversalConverter-Portable/portable.flag",
            "Portable mode enabled: settings, history, and logs are stored in ./data/\n",
        )
    return out_zip


def write_sha256_sums(release_dir: Path) -> Path:
    sums_path = release_dir / "SHA256SUMS.txt"
    lines: list[str] = []
    for item in sorted(release_dir.iterdir()):
        if item.is_file() and item.name not in {"SHA256SUMS.txt", "RELEASE_NOTES.md"}:
            lines.append(f"{sha256_file(item)}  {item.name}")
    sums_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return sums_path


def main() -> int:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    print("[1/4] Generating application icon...")
    generate_app_icon(BUILD_DIR / "assets")

    print("[2/4] Running PyInstaller build...")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(BUILD_DIR / "UniversalConverter.spec"),
    ]
    subprocess.run(cmd, cwd=PROJECT_ROOT, check=True)
    if not DIST_DIR.exists():
        raise RuntimeError(f"PyInstaller output directory missing: {DIST_DIR}")

    print("[3/4] Packaging Portable edition...")
    if sys.platform == "win32":
        portable_name = "UniversalConverter-Portable.zip"
    else:
        portable_name = f"UniversalConverter-Portable-{sys.platform}-x86_64.zip"
    portable_zip = build_portable_zip(DIST_DIR, RELEASE_DIR / portable_name)
    print(f"  -> {portable_zip} ({portable_zip.stat().st_size:,} bytes)")

    if sys.platform == "win32":
        iscc = shutil.which("iscc") or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
        if Path(iscc).exists():
            print("[3.5/4] Building Windows Setup installer via Inno Setup...")
            subprocess.run([str(iscc), str(BUILD_DIR / "UniversalConverter.iss")], cwd=BUILD_DIR, check=True)
        else:
            print("  [WARN] Inno Setup (ISCC.exe) not found; skipping UniversalConverter-Setup.exe.")
    else:
        print("  [INFO] Non-Windows host detected: Windows Setup .exe must be built on Windows 10/11.")

    print("[4/4] Generating SHA256SUMS.txt...")
    sums = write_sha256_sums(RELEASE_DIR)
    print(sums.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
