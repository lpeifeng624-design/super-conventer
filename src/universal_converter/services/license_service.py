"""商业化授权基础架构（客户端）：基于 Ed25519 非对称公钥验签，绝不在客户端硬编码私钥；免费版核心功能 100% 离线可用，异常或篡改自动安全降级至免费版。"""

from __future__ import annotations

import base64
import hashlib
import json
import platform
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from universal_converter import __version__

# 免费版基础功能（绝不依赖联网，绝不因商业授权或网络故障降级）
FREE_CORE_FEATURES: frozenset[str] = frozenset(
    {
        "image_convert",
        "pdf_basic",
        "office_convert",
        "media_basic",
        "archive_basic",
        "batch_basic",
        "local_processing",
    }
)

# 专业版候选功能（仅在持有有效签名授权时解锁）
PRO_CANDIDATE_FEATURES: frozenset[str] = frozenset(
    {
        "workflow_advanced",
        "automation_scheduler",
        "model3d_pro",
        "quality_report_pro",
        "comparison_pro",
        "archiving_pro",
        "enterprise_batch",
        "api_access",
    }
)

VALID_TIERS = ("free", "trial", "personal_pro", "enterprise")


def canonical_payload_bytes(payload: dict[str, Any]) -> bytes:
    """将授权载荷序列化为确定性规范 JSON 字节串用于 Ed25519 签名/验签。"""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


@dataclass
class LicenseStatus:
    """客户端当前生效的授权状态视图。"""

    tier: str = "free"
    valid: bool = True
    license_id: str = ""
    device_id: str = ""
    version_scope: str = "1.x"
    features: list[str] = field(default_factory=lambda: sorted(FREE_CORE_FEATURES))
    expires_at: str = ""
    days_remaining: int | None = None
    expiring_soon: bool = False
    is_simulation: bool = False
    message: str = "当前运行在免费版（核心本地转换功能永久离线可用）"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LicenseManager:
    """客户端授权管理器（仅持有服务端公钥，绝不包含私钥）。"""

    def __init__(
        self,
        *,
        license_file: Path | str,
        public_key_pem: bytes | str | None = None,
        device_id: str | None = None,
    ) -> None:
        self._license_file = Path(license_file).expanduser().resolve()
        self._license_file.parent.mkdir(parents=True, exist_ok=True)
        self._public_key: Ed25519PublicKey | None = None
        if public_key_pem:
            pem_bytes = public_key_pem.encode("utf-8") if isinstance(public_key_pem, str) else public_key_pem
            loaded = load_pem_public_key(pem_bytes)
            if not isinstance(loaded, Ed25519PublicKey):
                raise ValueError("授权公钥必须是 Ed25519 公钥")
            self._public_key = loaded
        self._device_id = device_id or self.compute_device_id()

    @staticmethod
    def compute_device_id() -> str:
        raw = f"{platform.node()}|{platform.system()}|{platform.machine()}"
        return "DEV-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16].upper()

    @property
    def device_id(self) -> str:
        return self._device_id

    def verify_envelope(self, envelope: dict[str, Any]) -> tuple[bool, str, LicenseStatus]:
        """严格校验授权信封：Ed25519 签名 + 设备绑定 + 版本范围 + 有效期。"""
        if self._public_key is None:
            return False, "未配置授权验证公钥，已回退为免费版", self._free_status("未配置授权公钥")

        payload = envelope.get("payload")
        sig_b64 = envelope.get("signature", "")
        if not isinstance(payload, dict) or not isinstance(sig_b64, str) or not sig_b64:
            return False, "授权文件结构不完整或缺少签名", self._free_status("授权结构无效")

        try:
            sig_bytes = base64.b64decode(sig_b64.encode("ascii"), validate=True)
            self._public_key.verify(sig_bytes, canonical_payload_bytes(payload))
        except (InvalidSignature, ValueError, Exception):
            return False, "授权签名验证失败（可能被篡改或伪造），已安全降级为免费版", self._free_status("签名校验失败")

        tier = str(payload.get("tier", "free"))
        if tier not in VALID_TIERS:
            return False, f"非法授权类型：{tier}", self._free_status("非法授权类型")

        bound_dev = str(payload.get("device_id", ""))
        if bound_dev and bound_dev != "*" and bound_dev != self._device_id:
            return False, "授权设备 ID 不匹配，请先在原设备解绑", self._free_status("设备不匹配")

        # 版本范围校验（例如 "1.x" 匹配 "1.3.0"）
        v_scope = str(payload.get("version_scope", "1.x"))
        major_prefix = v_scope.split(".")[0]
        cur_major = __version__.split(".")[0]
        if major_prefix != "*" and major_prefix != cur_major:
            return False, f"授权版本范围（{v_scope}）不适用于当前版本 v{__version__}", self._free_status("版本不匹配")

        # 有效期校验
        expires_at = str(payload.get("expires_at", ""))
        days_left: int | None = None
        expiring_soon = False
        if expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                now = datetime.now(timezone.utc)
                delta = exp_dt - now
                if delta.total_seconds() <= 0:
                    return False, f"授权已于 {expires_at} 过期，已自动回退免费版", self._free_status("授权已过期")
                days_left = delta.days
                expiring_soon = days_left <= 7
            except ValueError:
                return False, "授权有效期格式非法", self._free_status("有效期格式非法")

        granted = sorted(FREE_CORE_FEATURES | set(payload.get("features", [])))
        is_sim = bool(payload.get("is_simulation", False))
        sim_note = "（本地测试模拟授权，非真实商业凭证）" if is_sim else ""
        msg = f"已激活 {tier} 授权{sim_note}" + ("（即将到期）" if expiring_soon else "")

        status = LicenseStatus(
            tier=tier,
            valid=True,
            license_id=str(payload.get("license_id", "")),
            device_id=self._device_id,
            version_scope=v_scope,
            features=granted,
            expires_at=expires_at,
            days_remaining=days_left,
            expiring_soon=expiring_soon,
            is_simulation=is_sim,
            message=msg,
        )
        return True, msg, status

    def activate_envelope(self, envelope: dict[str, Any]) -> LicenseStatus:
        ok, _msg, status = self.verify_envelope(envelope)
        if not ok:
            return status
        self._license_file.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
        return status

    def activate_offline_file(self, lic_path: Path | str) -> LicenseStatus:
        path = Path(lic_path).expanduser().resolve()
        if not path.exists():
            return self._free_status(f"离线授权文件不存在：{path}")
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            return self._free_status(f"离线授权文件解析失败：{exc}")
        return self.activate_envelope(envelope)

    def get_status(self) -> LicenseStatus:
        if not self._license_file.exists():
            return self._free_status("未激活商业授权，当前使用免费版（本地核心功能完整可用）")
        try:
            envelope = json.loads(self._license_file.read_text(encoding="utf-8"))
        except Exception:
            return self._free_status("本地授权文件已损坏，已安全回退免费版")
        ok, _msg, status = self.verify_envelope(envelope)
        return status

    def unbind_device(self) -> LicenseStatus:
        if self._license_file.exists():
            self._license_file.unlink()
        return self._free_status("已解绑本机授权，恢复为免费版")

    def has_feature(self, feature_name: str) -> bool:
        if feature_name in FREE_CORE_FEATURES:
            return True
        status = self.get_status()
        return status.valid and (feature_name in status.features)

    def _free_status(self, message: str) -> LicenseStatus:
        return LicenseStatus(
            tier="free",
            valid=True,
            device_id=self._device_id,
            features=sorted(FREE_CORE_FEATURES),
            message=message,
        )
