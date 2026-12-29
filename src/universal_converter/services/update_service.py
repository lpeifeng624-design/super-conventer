"""版本管理与安全更新检查服务：强制 HTTPS、可信域名白名单、SHA-256 完整性校验、Ed25519 发布者验签、更新前配置备份与失败回滚。"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from universal_converter import __app_name__, __version__
from universal_converter.core.runtime_env import BUILD_DATE, RELEASE_CHANNEL


@dataclass(frozen=True)
class UpdateManifest:
    """远程或本地模拟更新清单。"""

    version: str
    build_date: str
    channel: str
    download_url: str
    sha256: str
    release_notes: str
    signature_info: str = ""
    file_size_bytes: int = 0
    min_system_requirements: str = "Windows 10/11 (64-bit)"
    signature_ed25519: str = ""


@dataclass(frozen=True)
class UpdateCheckResult:
    """更新检查结果。"""

    current_version: str
    latest_version: str
    has_update: bool
    manifest: UpdateManifest | None
    message: str


@dataclass(frozen=True)
class UpdateDownloadResult:
    """更新包下载与校验结果。"""

    success: bool
    package_path: Path | None
    backup_path: Path | None
    sha256_verified: bool
    signature_verified: bool
    message: str


def parse_semver(version_str: str) -> tuple[int, int, int]:
    """解析主版本号三元组（忽略 -rc/-beta 后缀进行比较）。"""
    nums = [int(x) for x in re.findall(r"\d+", version_str)]
    while len(nums) < 3:
        nums.append(0)
    return nums[0], nums[1], nums[2]


def is_newer_version(candidate: str, current: str = __version__) -> bool:
    return parse_semver(candidate) > parse_semver(current)


class UpdateService:
    """安全更新检查、下载、完整性与发布者签名校验及失败回滚服务（不执行未经校验或未经用户授权的安装）。"""

    @staticmethod
    def get_version_info() -> dict[str, str]:
        return {
            "app_name": __app_name__,
            "version": __version__,
            "build_date": BUILD_DATE,
            "channel": RELEASE_CHANNEL,
        }

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        h = hashlib.sha256()
        with file_path.open("rb") as fh:
            while chunk := fh.read(256 * 1024):
                h.update(chunk)
        return h.hexdigest().lower()

    @staticmethod
    def validate_download_url(
        url: str,
        *,
        trusted_hosts: set[str] | None = None,
        allow_localhost_http: bool = False,
    ) -> tuple[bool, str]:
        """校验更新下载地址：强制 HTTPS（本地测试显式开启 localhost 例外），并支持可信主机白名单。"""
        parsed = urllib.parse.urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        scheme = parsed.scheme.lower()
        if not host:
            return False, "下载地址缺少主机名"
        is_local = host in ("127.0.0.1", "localhost")
        if scheme != "https" and not (allow_localhost_http and scheme == "http" and is_local):
            return False, "安全策略限制：更新包下载地址必须使用 HTTPS 协议"
        if trusted_hosts is not None:
            allowed = {h.lower() for h in trusted_hosts}
            if host not in allowed:
                return False, f"安全拦截：下载地址主机 {host} 不在可信发布域白名单中"
        return True, "下载地址校验通过"

    @classmethod
    def verify_package_sha256(cls, package_path: Path, expected_sha256: str) -> tuple[bool, str]:
        """严格校验更新包 SHA-256，校验失败绝不允许执行。"""
        if not package_path.exists():
            return False, "更新包文件不存在"
        expected = expected_sha256.strip().lower()
        if len(expected) != 64 or not re.fullmatch(r"[0-9a-f]{64}", expected):
            return False, "预期 SHA-256 摘要格式非法"
        actual = cls.compute_sha256(package_path)
        if actual != expected:
            return False, f"SHA-256 校验失败（实际={actual[:16]}...，预期={expected[:16]}...），已拒绝执行"
        return True, "SHA-256 完整性校验通过"

    @staticmethod
    def verify_package_ed25519(
        package_path: Path,
        signature_b64: str,
        public_key_pem: bytes | str,
    ) -> tuple[bool, str]:
        """使用发布者 Ed25519 公钥验证更新包数字签名（证明发布者身份，防镜像替换）。"""
        if not package_path.exists():
            return False, "更新包文件不存在"
        if not signature_b64.strip():
            return False, "缺少发布者数字签名"
        try:
            pem_bytes = public_key_pem.encode("utf-8") if isinstance(public_key_pem, str) else public_key_pem
            pub = load_pem_public_key(pem_bytes)
            if not isinstance(pub, Ed25519PublicKey):
                return False, "发布者公钥类型非法"
            sig = base64.b64decode(signature_b64.strip().encode("ascii"), validate=True)
            pub.verify(sig, package_path.read_bytes())
            return True, "Ed25519 发布者数字签名验证通过"
        except (InvalidSignature, ValueError, Exception) as exc:
            return False, f"发布者数字签名验证失败，已拒绝安装：{exc}"

    @staticmethod
    def backup_config(config_path: Path, backup_dir: Path) -> Path | None:
        if not config_path.exists():
            return None
        backup_dir.mkdir(parents=True, exist_ok=True)
        bak = backup_dir / f"{config_path.name}.bak"
        shutil.copy2(config_path, bak)
        return bak

    @staticmethod
    def restore_config(backup_path: Path | None, config_path: Path) -> bool:
        if backup_path is None or not backup_path.exists():
            return False
        config_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup_path, config_path)
        return True

    @classmethod
    def check_for_updates(
        cls,
        *,
        manifest_url: str = "",
        local_manifest_path: Path | None = None,
        timeout: float = 10.0,
        allow_localhost_http: bool = False,
        trusted_hosts: set[str] | None = None,
    ) -> UpdateCheckResult:
        """检查更新：支持 HTTPS 清单或本地模拟清单文件测试；未配置服务器时如实返回。"""
        if local_manifest_path is not None:
            raw = json.loads(Path(local_manifest_path).read_text(encoding="utf-8"))
        elif manifest_url.strip():
            url = manifest_url.strip()
            ok_u, err_u = cls.validate_download_url(
                url, trusted_hosts=trusted_hosts, allow_localhost_http=allow_localhost_http
            )
            if not ok_u:
                raise ValueError(err_u)
            req = urllib.request.Request(
                url,
                headers={"User-Agent": f"UniversalConverter/{__version__}"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                raw = json.loads(resp.read().decode("utf-8"))
        else:
            return UpdateCheckResult(
                current_version=__version__,
                latest_version=__version__,
                has_update=False,
                manifest=None,
                message="当前未配置线上更新服务器，您正在使用本地离线发行版本。",
            )

        dl_url = str(raw.get("download_url", "")).strip()
        if dl_url and local_manifest_path is None:
            ok_d, err_d = cls.validate_download_url(
                dl_url, trusted_hosts=trusted_hosts, allow_localhost_http=allow_localhost_http
            )
            if not ok_d:
                raise ValueError(err_d)

        manifest = UpdateManifest(
            version=str(raw.get("version", __version__)),
            build_date=str(raw.get("build_date", "")),
            channel=str(raw.get("channel", "stable")),
            download_url=dl_url,
            sha256=str(raw.get("sha256", "")),
            release_notes=str(raw.get("release_notes", "")),
            signature_info=str(raw.get("signature_info", "")),
            file_size_bytes=int(raw.get("file_size_bytes", 0) or 0),
            min_system_requirements=str(raw.get("min_system_requirements", "Windows 10/11 (64-bit)")),
            signature_ed25519=str(raw.get("signature_ed25519", "")),
        )
        newer = is_newer_version(manifest.version, __version__)
        msg = (
            f"发现新版本 v{manifest.version}（渠道：{manifest.channel}），下载后将强制校验完整性与签名并需用户手动确认安装。"
            if newer
            else f"当前已是最新版本（v{__version__}）。"
        )
        return UpdateCheckResult(
            current_version=__version__,
            latest_version=manifest.version,
            has_update=newer,
            manifest=manifest,
            message=msg,
        )

    @classmethod
    def download_and_verify(
        cls,
        manifest: UpdateManifest,
        dest_dir: Path | str,
        *,
        public_key_pem: bytes | str | None = None,
        trusted_hosts: set[str] | None = None,
        allow_localhost_http: bool = False,
        config_to_backup: Path | None = None,
        timeout: float = 30.0,
    ) -> UpdateDownloadResult:
        """下载更新包、更新前备份配置、严格执行 SHA-256 与可选 Ed25519 验签，失败自动清理并恢复。"""
        ok_u, err_u = cls.validate_download_url(
            manifest.download_url, trusted_hosts=trusted_hosts, allow_localhost_http=allow_localhost_http
        )
        if not ok_u:
            return UpdateDownloadResult(False, None, None, False, False, err_u)

        out_dir = Path(dest_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        backup_path = cls.backup_config(config_to_backup, out_dir / "config_backup") if config_to_backup else None

        fname = Path(urllib.parse.urlparse(manifest.download_url).path).name or f"update_{manifest.version}.bin"
        tmp_pkg = out_dir / f"{fname}.part"
        final_pkg = out_dir / fname

        try:
            req = urllib.request.Request(
                manifest.download_url,
                headers={"User-Agent": f"UniversalConverter/{__version__}"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_pkg.open("wb") as out_f:  # noqa: S310
                while chunk := resp.read(128 * 1024):
                    out_f.write(chunk)
        except Exception as exc:
            if tmp_pkg.exists():
                tmp_pkg.unlink()
            if config_to_backup and backup_path:
                cls.restore_config(backup_path, config_to_backup)
            return UpdateDownloadResult(False, None, backup_path, False, False, f"更新包下载中断或失败：{exc}")

        ok_sha, msg_sha = cls.verify_package_sha256(tmp_pkg, manifest.sha256)
        if not ok_sha:
            tmp_pkg.unlink(missing_ok=True)
            if config_to_backup and backup_path:
                cls.restore_config(backup_path, config_to_backup)
            return UpdateDownloadResult(False, None, backup_path, False, False, msg_sha)

        sig_ok = False
        if public_key_pem is not None:
            sig_ok, msg_sig = cls.verify_package_ed25519(tmp_pkg, manifest.signature_ed25519, public_key_pem)
            if not sig_ok:
                tmp_pkg.unlink(missing_ok=True)
                if config_to_backup and backup_path:
                    cls.restore_config(backup_path, config_to_backup)
                return UpdateDownloadResult(False, None, backup_path, True, False, msg_sig)

        tmp_pkg.replace(final_pkg)
        return UpdateDownloadResult(
            success=True,
            package_path=final_pkg,
            backup_path=backup_path,
            sha256_verified=True,
            signature_verified=sig_ok,
            message="更新包下载与校验通过，已就绪等待用户确认启动升级。",
        )
