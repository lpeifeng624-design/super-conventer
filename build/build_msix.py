"""Build Microsoft Store MSIX package for 超级转换平台 (Universal Converter)."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = PROJECT_ROOT / "build"
DIST_DIR = PROJECT_ROOT / "dist" / "UniversalConverter"
STAGE_DIR = BUILD_DIR / "msix_stage"
RELEASE_DIR = PROJECT_ROOT / "release"
SOURCE_ICON = BUILD_DIR / "assets" / "UniversalConverter.png"

# Microsoft Partner Center Product Identity (超级转换平台)
IDENTITY_NAME = "lpf.239755FEE04E2"
IDENTITY_PUBLISHER = "CN=738360E1-6B47-4601-ABEF-6A73F7113903"
PUBLISHER_DISPLAY_NAME = "lpf"
APP_DISPLAY_NAME = "超级转换平台"
APP_DESCRIPTION = "本地全能文件格式转换、轻量预览与文件管理桌面平台"
PACKAGE_VERSION = "1.6.1.0"

INVALID_MSIX_CHARS = re.compile(r'[#%?*"<>|:\[\]]')
RESERVED_OPC_NAMES = {
    "[content_types].xml",
    "appxblockmap.xml",
    "appxsignature.p7x",
    "appxmanifest.xml",
}

MANIFEST_TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<Package
  xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"
  xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10"
  xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities"
  IgnorableNamespaces="uap rescap">

  <Identity
    Name="{identity_name}"
    Publisher="{identity_publisher}"
    Version="{version}"
    ProcessorArchitecture="x64" />

  <Properties>
    <DisplayName>{display_name}</DisplayName>
    <PublisherDisplayName>{publisher_display_name}</PublisherDisplayName>
    <Logo>Assets\\StoreLogo.png</Logo>
  </Properties>

  <Dependencies>
    <TargetDeviceFamily
      Name="Windows.Desktop"
      MinVersion="10.0.17763.0"
      MaxVersionTested="10.0.22621.0" />
  </Dependencies>

  <Resources>
    <Resource Language="zh-CN" />
    <Resource Language="en-US" />
  </Resources>

  <Applications>
    <Application
      Id="UniversalConverter"
      Executable="app\\UniversalConverter.exe"
      EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements
        DisplayName="{display_name}"
        Description="{description}"
        BackgroundColor="transparent"
        Square150x150Logo="Assets\\Square150x150Logo.png"
        Square44x44Logo="Assets\\Square44x44Logo.png">
        <uap:DefaultTile
          Wide310x150Logo="Assets\\Wide310x150Logo.png" />
      </uap:VisualElements>
    </Application>
  </Applications>

  <Capabilities>
    <rescap:Capability Name="runFullTrust" />
  </Capabilities>
</Package>
"""


def _render_asset(src_img: Image.Image, width: int, height: int, out_path: Path) -> None:
    """Center the app icon cleanly onto a transparent RGBA canvas of exact Store size."""
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pad = max(2, int(min(width, height) * 0.08))
    max_side = max(1, min(width, height) - pad * 2)
    icon = src_img.copy()
    icon.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    offset_x = (width - icon.width) // 2
    offset_y = (height - icon.height) // 2
    canvas.paste(icon, (offset_x, offset_y), icon)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")


def generate_msix_assets(assets_dir: Path) -> None:
    if not SOURCE_ICON.exists():
        raise FileNotFoundError(f"Source icon not found: {SOURCE_ICON}")
    src_img = Image.open(SOURCE_ICON).convert("RGBA")
    specs = {
        "StoreLogo.png": (50, 50),
        "Square44x44Logo.png": (44, 44),
        "Square44x44Logo.targetsize-24_altform-unplated.png": (24, 24),
        "Square150x150Logo.png": (150, 150),
        "Wide310x150Logo.png": (310, 150),
    }
    for filename, (w, h) in specs.items():
        _render_asset(src_img, w, h, assets_dir / filename)


def sanitize_msix_payload(app_dir: Path) -> list[str]:
    """Remove files/folders with OPC/MSIX-illegal names (e.g. python-docx's [Content_Types].xml)."""
    removed: list[str] = []

    # 1. Remove unused unpacked Office template directories bundled by python-docx / python-pptx
    for folder_name in ("default-docx-template", "default-pptx-template"):
        for folder in list(app_dir.rglob(folder_name)):
            if folder.is_dir():
                rel = folder.relative_to(app_dir).as_posix()
                shutil.rmtree(folder)
                removed.append(f"dir: {rel}")

    # 2. Remove any remaining files whose names violate MSIX / OPC naming rules
    for item in sorted(app_dir.rglob("*"), reverse=True):
        if not item.exists():
            continue
        name = item.name
        lower = name.lower()
        is_bad = (
            lower in RESERVED_OPC_NAMES
            or bool(INVALID_MSIX_CHARS.search(name))
            or name.endswith(".")
            or name.endswith(" ")
            or name.startswith(" ")
        )
        if is_bad:
            rel = item.relative_to(app_dir).as_posix()
            if item.is_dir():
                shutil.rmtree(item)
                removed.append(f"dir: {rel}")
            else:
                item.unlink()
                removed.append(f"file: {rel}")

    return removed


def find_makeappx() -> Path | None:
    found = shutil.which("makeappx") or shutil.which("MakeAppx.exe")
    if found:
        return Path(found)
    kits_root = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    if kits_root.exists():
        candidates = sorted(kits_root.glob("10.*/x64/MakeAppx.exe"), reverse=True)
        if candidates:
            return candidates[0]
        fallback = kits_root / "x64" / "MakeAppx.exe"
        if fallback.exists():
            return fallback
    return None


def stage_msix(version: str = PACKAGE_VERSION, copy_app: bool = True) -> Path:
    if STAGE_DIR.exists():
        shutil.rmtree(STAGE_DIR)
    STAGE_DIR.mkdir(parents=True, exist_ok=True)

    if copy_app:
        if not DIST_DIR.exists():
            raise FileNotFoundError(
                f"Frozen PyInstaller directory not found: {DIST_DIR}. "
                "Run PyInstaller first."
            )
        app_target = STAGE_DIR / "app"
        shutil.copytree(DIST_DIR, app_target)
        removed = sanitize_msix_payload(app_target)
        if removed:
            print("  -> Cleaned MSIX-incompatible entries:")
            for entry in removed:
                print(f"     - {entry}")

    generate_msix_assets(STAGE_DIR / "Assets")

    manifest_xml = MANIFEST_TEMPLATE.format(
        identity_name=IDENTITY_NAME,
        identity_publisher=IDENTITY_PUBLISHER,
        version=version,
        display_name=APP_DISPLAY_NAME,
        publisher_display_name=PUBLISHER_DISPLAY_NAME,
        description=APP_DESCRIPTION,
    )
    (STAGE_DIR / "AppxManifest.xml").write_text(manifest_xml, encoding="utf-8")
    return STAGE_DIR


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Microsoft Store MSIX package.")
    parser.add_argument("--version", default=PACKAGE_VERSION, help="4-part MSIX version (e.g. 1.6.1.0)")
    parser.add_argument("--stage-only", action="store_true", help="Only generate manifest and assets without calling MakeAppx.exe")
    args = parser.parse_args()

    print(f"[1/2] Staging MSIX manifest & Store visual assets (version {args.version})...")
    stage_dir = stage_msix(version=args.version, copy_app=not args.stage_only)
    print(f"  -> Staged at {stage_dir}")

    if args.stage_only:
        print("[2/2] Stage-only mode complete.")
        return 0

    makeappx = find_makeappx()
    if makeappx is None:
        raise RuntimeError(
            "MakeAppx.exe not found. Please install Windows 10/11 SDK or run via GitHub Actions (windows-latest)."
        )

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    out_msix = RELEASE_DIR / f"SuperConverter-Store-{args.version}-x64.msix"
    print(f"[2/2] Packing MSIX with {makeappx}...")
    subprocess.run(
        [str(makeappx), "pack", "/d", str(stage_dir), "/p", str(out_msix), "/o"],
        check=True,
    )
    print(f"  -> Built MSIX: {out_msix} ({out_msix.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())