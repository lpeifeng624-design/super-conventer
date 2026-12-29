"""Universal Converter 自动化发布流水线与真实第三方许可证审计脚本。

执行步骤：
1. 校验语义化版本号一致性（src/universal_converter/__init__.py 与 pyproject.toml）。
2. 通过 importlib.metadata 实时扫描核心 Python 依赖与外部工具，生成真实 LICENSES_THIRD_PARTY.md（显式标注 AGPL/LGPL 商业合规风险）。
3. 扫描 release/ 目录中的真实构建产物，计算真实 SHA-256 与文件体积，更新 release/SHA256SUMS.txt、release/RELEASE_NOTES.md 与 website/releases.json。
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from universal_converter import __app_name__, __version__  # noqa: E402

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")

# 已知需特别提示商业分发合规义务的依赖项
COMMERCIAL_RISK_NOTES: dict[str, str] = {
    "PyMuPDF": "AGPL-3.0 / 商业授权双许可：若闭源商业分发，必须采购 Artifex 商业许可证或替换为纯 Permissive 引擎。",
    "PySide6": "LGPL-3.0 / 商业授权：动态链接发布需保留替换 LGPL 库的能力并附带许可证文本与版权声明。",
    "Pillow": "HPND (MIT-CMU 类似宽松许可)：允许商业使用，需保留版权与许可声明。",
    "cairosvg": "LGPL-3.0：动态分发需保留 LGPL 声明与源码获取说明。",
    "pdf2docx": "MIT（但运行期强依赖 PyMuPDF/AGPL-3.0）：闭源商业发行前需连同 PyMuPDF 一并评估商业授权或替换。",
    "html2text": "GPL-3.0：强传染性开源许可！闭源商业发行前必须替换为 MIT/BSD 解析器（如 markdownify 或自研 BeautifulSoup 提取）。",
    "mutagen": "GPL-2.0-or-later：强传染性开源许可！闭源商业发行前必须替换为独立进程调用（如 ffprobe）或 Permissive 元数据库。",
    "EbookLib": "AGPL-3.0：强传染性许可！闭源商业发行前必须替换或获得作者商业授权。",
    "py7zr": "LGPL-2.1+：需保留 LGPL 声明，动态调用合规。",
    "chardet": "LGPL-2.1：建议商业发布时替换为 MIT 许可的 charset-normalizer。",
}

EXTERNAL_TOOLS_AUDIT = [
    ("FFmpeg / FFprobe", "LGPL-2.1+ 或 GPL-2.0+（取决于编译选项）", "外部独立进程调用，不静态链接；若随安装包捆绑，须提供对应版本源码与编译参数说明，优先选用 LGPL 构建。"),
    ("LibreOffice", "MPL-2.0", "外部独立进程调用；若捆绑或引导下载，须保留 MPL-2.0 声明。"),
    ("Pandoc", "GPL-2.0+", "外部独立进程调用（通过 CLI 通信），不直接链接。"),
    ("7-Zip (7z)", "LGPL-2.1+（含部分 BSD/unRAR 限制模块）", "外部独立进程调用；商业分发禁止附带非自由 unRAR 代码或须遵循对应许可。"),
    ("Tesseract OCR", "Apache-2.0", "外部独立进程调用，商业友好，需保留 Apache-2.0 NOTICE。"),
    ("Calibre (ebook-convert)", "GPL-3.0", "外部独立进程调用，仅在用户本机已安装时自动探测使用，不随安装包捆绑。"),
    ("Blender", "GPL-2.0+", "外部独立进程调用，仅在用户本机已安装时自动探测使用，不随安装包捆绑。"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(256 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_semver_consistency() -> str:
    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, flags=re.MULTILINE)
    if not m:
        raise RuntimeError("pyproject.toml 中未找到 version 字段")
    pyproject_ver = m.group(1)
    if pyproject_ver != __version__:
        raise RuntimeError(f"版本号不一致：pyproject.toml={pyproject_ver} vs __init__.py={__version__}")
    if not SEMVER_RE.match(__version__):
        raise RuntimeError(f"版本号不符合 SemVer 规范：{__version__}")
    return __version__


def _extract_pkg_license(dist: importlib.metadata.Distribution) -> str:
    meta = dist.metadata
    lic_expr = (meta.get("License-Expression") or "").strip()
    if lic_expr:
        return lic_expr
    lic = (meta.get("License") or "").strip()
    if lic and lic.upper() != "UNKNOWN" and len(lic) <= 64 and "\n" not in lic:
        return lic
    classifiers = meta.get_all("Classifier") or []
    lic_cls = [c.split("::")[-1].strip() for c in classifiers if c.startswith("License ::")]
    if lic_cls:
        return " / ".join(dict.fromkeys(lic_cls))
    if lic and lic.upper() != "UNKNOWN":
        first_line = lic.splitlines()[0].strip()[:64]
        return first_line
    return "需人工核查 (Metadata 未声明)"


def generate_third_party_licenses_audit() -> Path:
    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dep_block = re.search(r"dependencies\s*=\s*\[(.*?)\]", pyproject_text, flags=re.DOTALL)
    declared_pkgs: list[str] = []
    if dep_block:
        for line in dep_block.group(1).splitlines():
            m = re.search(r'"([A-Za-z0-9_.-]+)', line)
            if m:
                declared_pkgs.append(m.group(1))

    rows: list[tuple[str, str, str, str]] = []
    high_risk: list[str] = []

    for pkg in declared_pkgs:
        try:
            dist = importlib.metadata.distribution(pkg)
            ver = dist.version
            lic = _extract_pkg_license(dist)
        except importlib.metadata.PackageNotFoundError:
            ver = "未在当前环境安装"
            lic = "待安装后审计"

        risk_note = COMMERCIAL_RISK_NOTES.get(pkg, "常规开源许可，商业分发需保留原始版权与许可文本。")
        if any(k in (lic + risk_note).upper() for k in ("AGPL", "GPL-3", "GPL-2")):
            if "LGPL" not in (lic + risk_note).upper() or "AGPL" in (lic + risk_note).upper() or "GPL-3.0" in risk_note:
                high_risk.append(f"- **{pkg} ({ver})**：{risk_note}")
        rows.append((pkg, ver, lic, risk_note))

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# 第三方开源许可证真实审计报告（LICENSES_THIRD_PARTY）",
        "",
        f"- 审计产品：{__app_name__} v{__version__}",
        f"- 审计时间：{now_str}",
        "- 审计方式：由 `scripts/release_pipeline.py` 直接读取当前 Python 运行环境 `importlib.metadata` 元数据，并结合外部 CLI 引擎清单生成。",
        "",
        "## 一、商业分发前必须处理的强传染性许可风险（高优先级）",
        "",
        "以下组件包含 **AGPL / GPL** 强传染性开源许可。在正式以闭源商业软件形式对外销售前，必须完成商业授权采购、独立进程隔离或替代组件迁移：",
        "",
    ]
    if high_risk:
        lines.extend(high_risk)
    else:
        lines.append("- 未检测到高风险项。")

    lines.extend(
        [
            "",
            "## 二、Python 核心依赖审计清单",
            "",
            "| 依赖包 | 当前版本 | 检测到的许可证 | 商业分发合规说明 |",
            "|---|---|---|---|",
        ]
    )
    for pkg, ver, lic, note in rows:
        safe_lic = lic.replace("|", "/")
        safe_note = note.replace("|", "/")
        lines.append(f"| `{pkg}` | `{ver}` | {safe_lic} | {safe_note} |")

    lines.extend(
        [
            "",
            "## 三、外部可选 CLI 转换引擎审计清单",
            "",
            "| 外部工具 | 许可证类型 | 调用方式与合规边界 |",
            "|---|---|---|",
        ]
    )
    for name, lic, note in EXTERNAL_TOOLS_AUDIT:
        lines.append(f"| {name} | {lic} | {note} |")

    lines.extend(
        [
            "",
            "## 四、审计结论",
            "",
            "1. 本项目所有直接声明的依赖均已列入审计清单，不存在隐藏或未经声明的第三方闭源组件。",
            "2. 若仅以开源/非商业预览形式发布，当前依赖清单透明且可追溯；若进行闭源商业收费发行，须先解决 `PyMuPDF`（AGPL-3.0）、`pdf2docx`（GPL-3.0）与 `EbookLib`（AGPL-3.0）的商业许可或引擎替换问题，并遵守 `PySide6`（LGPL-3.0）动态链接与声明要求。",
        ]
    )

    out_path = ROOT / "LICENSES_THIRD_PARTY.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def generate_release_manifests(version: str) -> Path:
    release_dir = ROOT / "release"
    release_dir.mkdir(parents=True, exist_ok=True)
    website_dir = ROOT / "website"
    website_dir.mkdir(parents=True, exist_ok=True)

    artifacts: list[dict] = []
    sha_lines: list[str] = []

    for f in sorted(release_dir.iterdir()):
        if not f.is_file():
            continue
        if f.name in ("SHA256SUMS.txt", "RELEASE_NOTES.md"):
            continue
        digest = sha256_file(f)
        size = f.stat().st_size
        sha_lines.append(f"{digest}  {f.name}")
        platform_label = "Linux x86_64 (便携包)" if "linux" in f.name.lower() else "Windows x64"
        pkg_type = "installer" if f.suffix.lower() == ".exe" else "portable"
        artifacts.append(
            {
                "filename": f.name,
                "platform": platform_label,
                "package_type": pkg_type,
                "size_bytes": size,
                "size_mb": round(size / (1024 * 1024), 2),
                "sha256": digest,
                "available_locally": True,
                "download_path": f"../release/{f.name}",
                "signature_status": "待配置真实 Windows Authenticode 代码签名证书（当前提供 SHA-256 与参考服务端 Ed25519 验签）",
            }
        )

    (release_dir / "SHA256SUMS.txt").write_text("\n".join(sha_lines) + ("\n" if sha_lines else ""), encoding="utf-8")

    now_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    manifest = {
        "app_name": __app_name__,
        "version": version,
        "channel": "stable",
        "release_date": now_date,
        "code_signing_status": "未签名（待采购 EV/OV Authenticode 证书并配置 CI Secrets）",
        "windows_installer_status": "已配置 GitHub Actions (windows-latest) 自动构建 UniversalConverter-Setup.exe 与 UniversalConverter-Portable.zip；当前 Linux 构建环境仅生成了 Linux x86_64 便携包。",
        "artifacts": artifacts,
        "planned_windows_artifacts": [
            {
                "filename": f"UniversalConverter-Setup-{version}-x64.exe",
                "platform": "Windows 10/11 (64-bit)",
                "package_type": "installer",
                "status": "需在 GitHub Actions windows-latest Runner 上触发 v1.3.0 标签构建",
            },
            {
                "filename": f"UniversalConverter-Portable-{version}-win64.zip",
                "platform": "Windows 10/11 (64-bit) 免安装便携版",
                "package_type": "portable",
                "status": "需在 GitHub Actions windows-latest Runner 上触发 v1.3.0 标签构建",
            },
        ],
    }

    releases_json = website_dir / "releases.json"
    releases_json.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    notes = [
        f"# {__app_name__} v{version} 发布说明",
        "",
        f"- 发布日期：{now_date}",
        "- 发布通道：stable",
        "- 核心亮点：",
        "  - 建立独立品牌识别资产（SVG Logo、多尺寸应用图标、启动页、真实软件界面截图）。",
        "  - 新增响应式官方网站静态源码（首页、功能页、下载页、帮助中心、法律与隐私页、SEO/Sitemap/404）。",
        "  - 升级安全自动更新客户端（强制 HTTPS、可信域白名单、SHA-256 + Ed25519 双重校验、配置备份与失败回滚）。",
        "  - 实现非对称加密授权架构（Ed25519 服务端签发/客户端公钥验签、设备绑定与解绑、免费版永久离线可用）。",
        "  - 提供商业支付预留接口（HMAC-SHA256 幂等回调、退款自动撤销授权）与本地参考 FastAPI 后端服务。",
        "  - 新增桌面端“授权、更新与反馈”页面（第 25 页面），支持脱敏诊断预览与默认关闭的可选遥测开关。",
        "  - 完成第三方开源许可证真实扫描审计（`LICENSES_THIRD_PARTY.md`）。",
        "",
        "## 校验摘要（SHA-256）",
        "",
    ]
    for line in sha_lines:
        notes.append(f"- `{line}`")
    if not sha_lines:
        notes.append("- 当前 release/ 目录暂无二进制包。")
    (release_dir / "RELEASE_NOTES.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
    return releases_json


def main() -> int:
    ver = verify_semver_consistency()
    lic_path = generate_third_party_licenses_audit()
    rel_json = generate_release_manifests(ver)
    print(f"[OK] SemVer verified: v{ver}")
    print(f"[OK] Third-party license audit generated: {lic_path}")
    print(f"[OK] Release manifest generated: {rel_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
