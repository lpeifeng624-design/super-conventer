"""Universal Converter 本地参考后端服务（FastAPI）。

重要说明：
- 本服务为可运行的本地开发/测试参考实现，涵盖：
  1. 版本发布与 Ed25519 签名更新分发接口（/api/v1/releases/...）
  2. 非对称 Ed25519 授权签发、激活、解绑与公钥导出接口（/api/v1/licenses/...）
  3. 商业化支付预留接口（订单创建、HMAC-SHA256 幂等回调、退款撤销授权，/api/v1/payments/...）
  4. 用户脱敏反馈接收、限流防滥用与状态管理接口（/api/v1/feedback...）
- 尚未部署至公网 HTTPS 服务器，也未接入真实第三方支付商户通道；所有签发标记 is_simulation=True（除非通过生产环境变量关闭）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from universal_converter.services.feedback_service import FEEDBACK_CATEGORIES, sanitize_diagnostic_text
from universal_converter.services.license_service import (
    FREE_CORE_FEATURES,
    PRO_CANDIDATE_FEATURES,
    VALID_TIERS,
    canonical_payload_bytes,
)

PAYMENT_PLANS: dict[str, dict[str, Any]] = {
    "one_time": {"tier": "personal_pro", "amount_cny": 99, "days": 3650, "label": "个人专业版（买断预留）"},
    "annual_subscription": {"tier": "personal_pro", "amount_cny": 49, "days": 365, "label": "个人专业版（年订阅预留）"},
    "team": {"tier": "enterprise", "amount_cny": 499, "days": 365, "label": "团队版（5席位预留）"},
    "enterprise": {"tier": "enterprise", "amount_cny": 1999, "days": 365, "label": "企业版（年授权预留）"},
}


class LicenseIssueRequest(BaseModel):
    tier: str = Field(default="personal_pro")
    device_id: str = Field(default="*")
    version_scope: str = Field(default="1.x")
    valid_days: int = Field(default=365, ge=1, le=3650)
    features: list[str] | None = None
    order_id: str = ""
    is_simulation: bool = True


class LicenseActivateRequest(BaseModel):
    license_id: str
    device_id: str


class LicenseUnbindRequest(BaseModel):
    license_id: str
    device_id: str


class PaymentOrderCreateRequest(BaseModel):
    plan_code: str
    device_id: str = "*"
    buyer_email: str = ""


class PaymentWebhookRequest(BaseModel):
    event_id: str
    order_id: str
    status: str  # paid | refunded | failed


class FeedbackSubmitRequest(BaseModel):
    category: str
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=4, max_length=4000)
    app_version: str = "1.3.0"
    include_diagnostics: bool = False
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    raw_files_attached: bool = False


class FeedbackPatchRequest(BaseModel):
    status: str | None = None
    priority: str | None = None
    fix_version: str | None = None


class ReferenceServerState:
    """内存态参考服务存储（支持单元测试隔离实例化）。"""

    def __init__(
        self,
        *,
        releases_dir: Path | None = None,
        webhook_secret: str = "local-dev-webhook-secret-change-in-prod",
        feedback_rate_limit: int = 5,
        feedback_rate_window_sec: int = 60,
    ) -> None:
        self.releases_dir = (releases_dir or Path("release")).resolve()
        self.webhook_secret = webhook_secret
        self.feedback_rate_limit = feedback_rate_limit
        self.feedback_rate_window_sec = feedback_rate_window_sec

        # 服务端独占 Ed25519 私钥（客户端永远只拿到 public_key_pem）
        self.license_private_key = Ed25519PrivateKey.generate()
        self.release_private_key = Ed25519PrivateKey.generate()

        self.licenses: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.processed_webhook_events: set[str] = set()
        self.feedback_items: dict[str, dict[str, Any]] = {}
        self.feedback_hits: dict[str, list[float]] = defaultdict(list)

        # 可注册的发布通道清单
        self.channel_releases: dict[str, dict[str, Any]] = {}

    @property
    def license_public_key_pem(self) -> str:
        return (
            self.license_private_key.public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )

    @property
    def release_public_key_pem(self) -> str:
        return (
            self.release_private_key.public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("utf-8")
        )

    def sign_license_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        sig = self.license_private_key.sign(canonical_payload_bytes(payload))
        return {
            "payload": payload,
            "signature": base64.b64encode(sig).decode("ascii"),
            "algorithm": "Ed25519",
        }

    def sign_release_file(self, file_path: Path) -> tuple[str, str, int]:
        data = file_path.read_bytes()
        sha256 = hashlib.sha256(data).hexdigest().lower()
        sig_b64 = base64.b64encode(self.release_private_key.sign(data)).decode("ascii")
        return sha256, sig_b64, len(data)

    def register_release_file(
        self,
        *,
        channel: str,
        version: str,
        file_path: Path,
        download_base_url: str,
        release_notes: str = "",
    ) -> dict[str, Any]:
        sha256, sig_b64, size = self.sign_release_file(file_path)
        manifest = {
            "version": version,
            "build_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "channel": channel,
            "filename": file_path.name,
            "download_url": f"{download_base_url.rstrip('/')}/api/v1/releases/download/{file_path.name}",
            "sha256": sha256,
            "signature_ed25519": sig_b64,
            "signature_info": "Ed25519 (本地参考发布签名，生产环境需结合 Authenticode 证书)",
            "file_size_bytes": size,
            "min_system_requirements": "Windows 10/11 (64-bit) / Linux x86_64",
            "release_notes": release_notes or f"Universal Converter v{version} ({channel})",
        }
        self.channel_releases[channel] = manifest
        return manifest

    def issue_license(self, req: LicenseIssueRequest) -> dict[str, Any]:
        if req.tier not in VALID_TIERS:
            raise HTTPException(status_code=400, detail=f"非法授权等级：{req.tier}")
        license_id = f"LIC-{uuid.uuid4().hex[:12].upper()}"
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(days=req.valid_days)).isoformat(timespec="seconds")
        features = req.features if req.features is not None else sorted(FREE_CORE_FEATURES | PRO_CANDIDATE_FEATURES)
        payload = {
            "license_id": license_id,
            "tier": req.tier,
            "device_id": req.device_id,
            "version_scope": req.version_scope,
            "issued_at": now.isoformat(timespec="seconds"),
            "expires_at": expires_at,
            "features": sorted(set(features)),
            "order_id": req.order_id,
            "is_simulation": req.is_simulation,
        }
        envelope = self.sign_license_payload(payload)
        self.licenses[license_id] = {
            "license_id": license_id,
            "revoked": False,
            "bound_device_id": req.device_id if req.device_id != "*" else "",
            "envelope": envelope,
        }
        return envelope


def create_app(state: ReferenceServerState | None = None) -> FastAPI:
    app = FastAPI(
        title="Universal Converter Local Reference Service",
        version="1.3.0",
        description="本地参考更新、Ed25519 授权、支付预留与脱敏反馈服务端（非公网生产部署）",
    )
    srv = state or ReferenceServerState()
    app.state.srv = srv

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "local_reference_server",
            "payment_gateway_live": False,
            "version": "1.3.0",
        }

    # --- 1. 更新发布接口 ---
    @app.get("/api/v1/releases/public-key")
    def get_release_public_key() -> dict[str, str]:
        return {"algorithm": "Ed25519", "public_key_pem": srv.release_public_key_pem}

    @app.get("/api/v1/releases/latest")
    def get_latest_release(channel: str = "stable") -> dict[str, Any]:
        if channel not in ("stable", "beta", "nightly"):
            raise HTTPException(status_code=400, detail="不支持的发布通道")
        if channel in srv.channel_releases:
            return srv.channel_releases[channel]
        raise HTTPException(status_code=404, detail=f"通道 {channel} 尚未注册发布包")

    @app.get("/api/v1/releases/download/{filename}")
    def download_release_file(filename: str):
        safe_name = Path(filename).name
        target = (srv.releases_dir / safe_name).resolve()
        if not target.exists() or target.parent != srv.releases_dir:
            raise HTTPException(status_code=404, detail="发布包文件不存在")
        return FileResponse(path=target, filename=safe_name, media_type="application/octet-stream")

    # --- 2. 非对称授权接口 ---
    @app.get("/api/v1/licenses/public-key")
    def get_license_public_key() -> dict[str, str]:
        return {"algorithm": "Ed25519", "public_key_pem": srv.license_public_key_pem}

    @app.post("/api/v1/licenses/issue")
    def issue_license(req: LicenseIssueRequest) -> dict[str, Any]:
        return srv.issue_license(req)

    @app.post("/api/v1/licenses/activate")
    def activate_license(req: LicenseActivateRequest) -> dict[str, Any]:
        rec = srv.licenses.get(req.license_id)
        if not rec:
            raise HTTPException(status_code=404, detail="授权不存在")
        if rec["revoked"]:
            raise HTTPException(status_code=403, detail="该授权已因退款或违规被撤销")
        if rec["bound_device_id"] and rec["bound_device_id"] != req.device_id:
            raise HTTPException(status_code=409, detail="该授权已绑定其他设备，请先解绑")
        rec["bound_device_id"] = req.device_id
        payload = dict(rec["envelope"]["payload"])
        payload["device_id"] = req.device_id
        rec["envelope"] = srv.sign_license_payload(payload)
        return rec["envelope"]

    @app.post("/api/v1/licenses/unbind")
    def unbind_license(req: LicenseUnbindRequest) -> dict[str, Any]:
        rec = srv.licenses.get(req.license_id)
        if not rec:
            raise HTTPException(status_code=404, detail="授权不存在")
        if rec["bound_device_id"] and rec["bound_device_id"] != req.device_id:
            raise HTTPException(status_code=403, detail="当前设备无权解绑该授权")
        rec["bound_device_id"] = ""
        return {"status": "unbound", "license_id": req.license_id}

    # --- 3. 支付系统预留接口（非真实收款，支持 HMAC 验签、幂等、退款撤权） ---
    @app.get("/api/v1/payments/plans")
    def list_payment_plans() -> dict[str, Any]:
        return {
            "payment_gateway_live": False,
            "notice": "商业支付通道待商户认证后接入，当前仅用于联调与接口验证，不产生真实扣款。",
            "plans": PAYMENT_PLANS,
        }

    @app.post("/api/v1/payments/orders")
    def create_payment_order(req: PaymentOrderCreateRequest) -> dict[str, Any]:
        plan = PAYMENT_PLANS.get(req.plan_code)
        if not plan:
            raise HTTPException(status_code=400, detail=f"不支持的商业方案：{req.plan_code}")
        order_id = f"ORD-{uuid.uuid4().hex[:12].upper()}"
        order = {
            "order_id": order_id,
            "plan_code": req.plan_code,
            "tier": plan["tier"],
            "amount_cny": plan["amount_cny"],
            "valid_days": plan["days"],
            "device_id": req.device_id,
            "buyer_email": sanitize_diagnostic_text(req.buyer_email) if req.buyer_email else "",
            "status": "pending",
            "license_id": "",
            "license_envelope": None,
            "is_simulation": True,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        srv.orders[order_id] = order
        return order

    @app.get("/api/v1/payments/orders/{order_id}")
    def get_payment_order(order_id: str) -> dict[str, Any]:
        order = srv.orders.get(order_id)
        if not order:
            raise HTTPException(status_code=404, detail="订单不存在")
        return order

    @app.post("/api/v1/payments/webhook")
    async def payment_webhook(
        request: Request,
        x_webhook_signature: str = Header(default=""),
    ) -> dict[str, Any]:
        raw_body = await request.body()
        expected_sig = hmac.new(
            srv.webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
        if not x_webhook_signature or not hmac.compare_digest(expected_sig, x_webhook_signature.strip()):
            raise HTTPException(status_code=401, detail="Webhook HMAC 签名验证失败")

        try:
            body_dict = json.loads(raw_body.decode("utf-8"))
            event = PaymentWebhookRequest(**body_dict)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Webhook 载荷非法：{exc}") from exc

        # 严格幂等去重：防止重复回调导致重复发证
        if event.event_id in srv.processed_webhook_events:
            order = srv.orders.get(event.order_id)
            return {
                "status": "duplicate_ignored",
                "event_id": event.event_id,
                "order_status": order["status"] if order else "unknown",
                "license_id": order["license_id"] if order else "",
            }

        order = srv.orders.get(event.order_id)
        if not order:
            raise HTTPException(status_code=404, detail="回调关联订单不存在")

        srv.processed_webhook_events.add(event.event_id)

        if event.status == "paid":
            if order["status"] != "paid":
                envelope = srv.issue_license(
                    LicenseIssueRequest(
                        tier=order["tier"],
                        device_id=order["device_id"],
                        valid_days=order["valid_days"],
                        order_id=order["order_id"],
                        is_simulation=True,
                    )
                )
                order["status"] = "paid"
                order["license_id"] = envelope["payload"]["license_id"]
                order["license_envelope"] = envelope
            return {"status": "processed", "order_status": "paid", "license_id": order["license_id"]}

        if event.status == "refunded":
            order["status"] = "refunded"
            lic_id = order.get("license_id", "")
            if lic_id and lic_id in srv.licenses:
                srv.licenses[lic_id]["revoked"] = True
            return {"status": "processed", "order_status": "refunded", "revoked_license_id": lic_id}

        order["status"] = "failed"
        return {"status": "processed", "order_status": "failed"}

    # --- 4. 用户反馈接收与管理接口（防原始文件上传 + 速率限制） ---
    @app.post("/api/v1/feedback")
    def submit_feedback(req: FeedbackSubmitRequest, request: Request) -> dict[str, Any]:
        if req.category not in FEEDBACK_CATEGORIES:
            raise HTTPException(status_code=400, detail=f"不支持的反馈分类：{req.category}")
        if req.raw_files_attached:
            raise HTTPException(status_code=400, detail="隐私策略拦截：拒绝接收包含原始用户文件的反馈载荷")

        client_key = request.client.host if request.client else "local"
        now_ts = time.monotonic()
        recent = [t for t in srv.feedback_hits[client_key] if now_ts - t < srv.feedback_rate_window_sec]
        if len(recent) >= srv.feedback_rate_limit:
            raise HTTPException(status_code=429, detail="反馈提交过于频繁，请稍后再试")
        recent.append(now_ts)
        srv.feedback_hits[client_key] = recent

        fb_id = f"FB-{uuid.uuid4().hex[:10].upper()}"
        record = {
            "feedback_id": fb_id,
            "category": req.category,
            "title": sanitize_diagnostic_text(req.title),
            "description": sanitize_diagnostic_text(req.description),
            "app_version": req.app_version,
            "include_diagnostics": req.include_diagnostics,
            "diagnostics": req.diagnostics if req.include_diagnostics else {},
            "status": "new",
            "priority": "normal",
            "fix_version": "",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        srv.feedback_items[fb_id] = record
        return {"status": "accepted", "feedback_id": fb_id, "record": record}

    @app.get("/api/v1/feedback")
    def list_feedback() -> dict[str, Any]:
        return {"count": len(srv.feedback_items), "items": list(srv.feedback_items.values())}

    @app.patch("/api/v1/feedback/{feedback_id}")
    def patch_feedback(feedback_id: str, req: FeedbackPatchRequest) -> dict[str, Any]:
        rec = srv.feedback_items.get(feedback_id)
        if not rec:
            raise HTTPException(status_code=404, detail="反馈记录不存在")
        if req.status is not None:
            rec["status"] = req.status
        if req.priority is not None:
            rec["priority"] = req.priority
        if req.fix_version is not None:
            rec["fix_version"] = req.fix_version
        return rec

    return app


app = create_app()
