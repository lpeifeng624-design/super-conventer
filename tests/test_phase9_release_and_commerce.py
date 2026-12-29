"""第九阶段专项自动化测试：品牌资产、官网完整性/SEO、安全更新与回滚、Ed25519 非对称授权、支付幂等与退款撤权、脱敏反馈与防滥用、第三方许可审计及 25 页面 GUI 冒烟。"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from server.app import ReferenceServerState, create_app
from universal_converter import __version__
from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.feedback_service import FeedbackService, sanitize_diagnostic_text
from universal_converter.services.history_service import HistoryService
from universal_converter.services.license_service import (
    FREE_CORE_FEATURES,
    LicenseManager,
    canonical_payload_bytes,
)
from universal_converter.services.settings_service import SettingsService
from universal_converter.services.update_service import UpdateManifest, UpdateService

ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 1. 品牌视觉资产与官网页面/SEO/断链测试
# ---------------------------------------------------------------------------
def test_brand_assets_and_real_screenshots_exist():
    required = [
        ROOT / "brand/logo.svg",
        ROOT / "brand/app_icon.png",
        ROOT / "brand/app_icon.ico",
        ROOT / "brand/splash_screen.png",
        ROOT / "brand/screenshots/home.png",
        ROOT / "brand/screenshots/workflow.png",
        ROOT / "brand/screenshots/comparison.png",
        ROOT / "brand/screenshots/automation.png",
    ]
    for path in required:
        assert path.exists(), f"缺少品牌资产：{path}"
        assert path.stat().st_size > 200, f"品牌资产文件过小或为空：{path}"


def test_website_pages_seo_and_no_broken_local_links():
    web_dir = ROOT / "website"
    pages = ["index.html", "features.html", "download.html", "help.html", "legal.html", "404.html"]
    for name in pages:
        p = web_dir / name
        assert p.exists(), f"缺少官网页面：{name}"
        html = p.read_text(encoding="utf-8")
        assert "<title>" in html
        # 检查所有相对 href / src 引用存在（忽略 http/https/mailto/#）
        for attr in re.findall(r'(?:href|src)="([^"]+)"', html):
            if attr.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = (web_dir / attr).resolve()
            assert target.exists(), f"官网 {name} 存在断链资源：{attr}"

    index_html = (web_dir / "index.html").read_text(encoding="utf-8")
    assert 'meta name="description"' in index_html
    assert 'rel="canonical"' in index_html
    assert 'property="og:title"' in index_html
    assert '"@type": "SoftwareApplication"' in index_html
    # 严禁夸大宣传用语
    for forbidden in ("100%无损转换", "所有文件均可互相转换", "保证绝对安全", "永不丢失数据"):
        assert forbidden not in index_html

    assert (web_dir / "sitemap.xml").exists()
    assert (web_dir / "robots.txt").exists()
    rel_data = json.loads((web_dir / "releases.json").read_text(encoding="utf-8"))
    assert rel_data["version"] == __version__


# ---------------------------------------------------------------------------
# 2. 安全自动更新测试（正常/篡改SHA-256/伪造Ed25519/非法域/失败配置回滚）
# ---------------------------------------------------------------------------
def _start_local_file_server(directory: Path):
    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            fname = Path(self.path.lstrip("/")).name
            fpath = directory / fname
            if not fpath.exists():
                self.send_response(404)
                self.end_headers()
                return
            data = fpath.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):  # noqa: A002
            pass

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_secure_update_download_verify_and_rollback(tmp_path: Path):
    srv_dir = tmp_path / "srv"
    srv_dir.mkdir()
    pkg = srv_dir / "UniversalConverter-1.4.0.zip"
    pkg.write_bytes(b"PK\x03\x04valid-release-binary-payload-v1.4.0")

    priv = Ed25519PrivateKey.generate()
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    import base64

    valid_sha = UpdateService.compute_sha256(pkg)
    valid_sig = base64.b64encode(priv.sign(pkg.read_bytes())).decode("ascii")

    # 1. URL 安全策略拦截非 HTTPS 与不可信域
    ok_http, _ = UpdateService.validate_download_url("http://evil.example.com/pkg.zip")
    assert not ok_http
    ok_untrusted, _ = UpdateService.validate_download_url(
        "https://evil.example.com/pkg.zip",
        trusted_hosts={"releases.universalconverter.org"},
    )
    assert not ok_untrusted

    http_srv, port = _start_local_file_server(srv_dir)
    try:
        base_url = f"http://127.0.0.1:{port}/{pkg.name}"
        cfg = tmp_path / "settings.json"
        cfg.write_text('{"theme":"light"}', encoding="utf-8")

        # 2. 正常下载 + SHA-256 + Ed25519 双重验签通过
        manifest_ok = UpdateManifest(
            version="1.4.0",
            build_date="2026-12-28",
            channel="stable",
            download_url=base_url,
            sha256=valid_sha,
            release_notes="Test release",
            signature_ed25519=valid_sig,
        )
        res_ok = UpdateService.download_and_verify(
            manifest_ok,
            dest_dir=tmp_path / "dl_ok",
            public_key_pem=pub_pem,
            config_to_backup=cfg,
            trusted_hosts={"127.0.0.1"},
            allow_localhost_http=True,
        )
        assert res_ok.success is True
        assert res_ok.sha256_verified is True
        assert res_ok.signature_verified is True
        assert res_ok.package_path and res_ok.package_path.exists()

        # 3. SHA-256 不一致（模拟篡改包）：自动删除坏包并触发配置回滚
        manifest_bad_sha = UpdateManifest(
            version="1.4.0",
            build_date="2026-12-28",
            channel="stable",
            download_url=base_url,
            sha256="0" * 64,
            release_notes="Tampered",
            signature_ed25519=valid_sig,
        )
        res_bad_sha = UpdateService.download_and_verify(
            manifest_bad_sha,
            dest_dir=tmp_path / "dl_bad_sha",
            public_key_pem=pub_pem,
            config_to_backup=cfg,
            trusted_hosts={"127.0.0.1"},
            allow_localhost_http=True,
        )
        assert res_bad_sha.success is False
        assert res_bad_sha.sha256_verified is False
        assert not (tmp_path / "dl_bad_sha" / pkg.name).exists()
        assert cfg.read_text(encoding="utf-8") == '{"theme":"light"}'

        # 4. 伪造 Ed25519 签名（用另一把私钥签）：即使 SHA-256 匹配也必须拒绝
        attacker_priv = Ed25519PrivateKey.generate()
        forged_sig = base64.b64encode(attacker_priv.sign(pkg.read_bytes())).decode("ascii")
        manifest_forged = UpdateManifest(
            version="1.4.0",
            build_date="2026-12-28",
            channel="stable",
            download_url=base_url,
            sha256=valid_sha,
            release_notes="Forged sig",
            signature_ed25519=forged_sig,
        )
        res_forged = UpdateService.download_and_verify(
            manifest_forged,
            dest_dir=tmp_path / "dl_forged",
            public_key_pem=pub_pem,
            config_to_backup=cfg,
            trusted_hosts={"127.0.0.1"},
            allow_localhost_http=True,
        )
        assert res_forged.success is False
        assert res_forged.signature_verified is False
    finally:
        http_srv.shutdown()


# ---------------------------------------------------------------------------
# 3. 非对称授权（Ed25519）、支付预留幂等回调与退款撤权、反馈防滥用测试
# ---------------------------------------------------------------------------
def test_license_ed25519_verification_tamper_expiry_and_offline_free(tmp_path: Path):
    srv_state = ReferenceServerState(releases_dir=tmp_path)
    app = create_app(srv_state)
    client = TestClient(app)

    pub_pem = client.get("/api/v1/licenses/public-key").json()["public_key_pem"]
    mgr = LicenseManager(
        license_file=tmp_path / "license.json",
        public_key_pem=pub_pem,
        device_id="DEV-TEST-0001",
    )

    # 免费版断网/无授权文件：核心功能 100% 可用
    free_status = mgr.get_status()
    assert free_status.tier == "free"
    for feat in FREE_CORE_FEATURES:
        assert mgr.has_feature(feat) is True
    assert mgr.has_feature("workflow_advanced") is False

    # 正常签发与离线激活
    env = client.post(
        "/api/v1/licenses/issue",
        json={"tier": "personal_pro", "device_id": "DEV-TEST-0001", "valid_days": 30},
    ).json()
    lic_file = tmp_path / "offline.lic"
    lic_file.write_text(json.dumps(env), encoding="utf-8")
    act_status = mgr.activate_offline_file(lic_file)
    assert act_status.tier == "personal_pro"
    assert mgr.has_feature("workflow_advanced") is True

    # 篡改载荷（试图改 tier 或延长有效期）：验签失败并安全降级免费版
    tampered = json.loads(json.dumps(env))
    tampered["payload"]["tier"] = "enterprise"
    ok_t, msg_t, st_t = mgr.verify_envelope(tampered)
    assert ok_t is False
    assert st_t.tier == "free"
    assert "签名验证失败" in msg_t

    # 过期授权：自动回退免费版
    expired_payload = dict(env["payload"])
    expired_payload["expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    expired_env = srv_state.sign_license_payload(expired_payload)
    ok_e, msg_e, st_e = mgr.verify_envelope(expired_env)
    assert ok_e is False
    assert st_e.tier == "free"
    assert "过期" in msg_e

    # 解绑设备：恢复免费版，但核心功能仍 100% 可用
    ub = mgr.unbind_device()
    assert ub.tier == "free"
    assert mgr.has_feature("image_convert") is True


def test_payment_reservation_hmac_idempotency_and_refund_revocation(tmp_path: Path):
    srv_state = ReferenceServerState(releases_dir=tmp_path, webhook_secret="unit-test-secret")
    app = create_app(srv_state)
    client = TestClient(app)

    # 1. 创建预留订单
    order = client.post(
        "/api/v1/payments/orders",
        json={"plan_code": "annual_subscription", "device_id": "DEV-PAY-01", "buyer_email": "alice@example.com"},
    ).json()
    assert order["status"] == "pending"
    assert order["is_simulation"] is True

    def _sign(body_bytes: bytes) -> str:
        return hmac.new(b"unit-test-secret", body_bytes, hashlib.sha256).hexdigest()

    # 2. 非法签名回调必须 401 拒绝
    bad_resp = client.post(
        "/api/v1/payments/webhook",
        content=json.dumps({"event_id": "EVT-1", "order_id": order["order_id"], "status": "paid"}).encode("utf-8"),
        headers={"X-Webhook-Signature": "deadbeef", "Content-Type": "application/json"},
    )
    assert bad_resp.status_code == 401

    # 3. 合法签名 paid 回调发证 + 重复 event_id 严格幂等不重复发证
    paid_body = json.dumps({"event_id": "EVT-1", "order_id": order["order_id"], "status": "paid"}).encode("utf-8")
    r1 = client.post(
        "/api/v1/payments/webhook",
        content=paid_body,
        headers={"X-Webhook-Signature": _sign(paid_body), "Content-Type": "application/json"},
    )
    assert r1.status_code == 200
    lic_id_1 = r1.json()["license_id"]
    assert lic_id_1.startswith("LIC-")

    r2 = client.post(
        "/api/v1/payments/webhook",
        content=paid_body,
        headers={"X-Webhook-Signature": _sign(paid_body), "Content-Type": "application/json"},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate_ignored"
    assert r2.json()["license_id"] == lic_id_1

    # 4. 退款回调自动撤销授权
    refund_body = json.dumps({"event_id": "EVT-2", "order_id": order["order_id"], "status": "refunded"}).encode("utf-8")
    r3 = client.post(
        "/api/v1/payments/webhook",
        content=refund_body,
        headers={"X-Webhook-Signature": _sign(refund_body), "Content-Type": "application/json"},
    )
    assert r3.status_code == 200
    assert r3.json()["order_status"] == "refunded"
    # 撤销后服务端拒绝再激活
    act_after_refund = client.post(
        "/api/v1/licenses/activate",
        json={"license_id": lic_id_1, "device_id": "DEV-PAY-01"},
    )
    assert act_after_refund.status_code == 403


def test_feedback_privacy_redaction_telemetry_default_off_and_rate_limit(tmp_path: Path):
    fb_service = FeedbackService(prefs_path=tmp_path / "telemetry.json")
    assert fb_service.get_telemetry_prefs().enabled is False

    raw = r"Error at C:\Users\Alice\Desktop\secret.pdf for alice@example.com with token=abc123xyz"
    cleaned = sanitize_diagnostic_text(raw)
    assert "Alice" not in cleaned
    assert "alice@example.com" not in cleaned
    assert "abc123xyz" not in cleaned

    draft = fb_service.build_preview(
        category="conversion_failure",
        title="PDF 转换报错",
        description=raw,
        include_diagnostics=True,
        raw_log_snippet="/home/bob/private.docx password=mysecret",
    )
    assert draft.raw_files_attached is False
    assert "bob" not in json.dumps(draft.to_dict(), ensure_ascii=False)
    assert "mysecret" not in json.dumps(draft.to_dict(), ensure_ascii=False)

    # 服务端防原始文件上传 + 防滥用限流
    srv_state = ReferenceServerState(releases_dir=tmp_path, feedback_rate_limit=2, feedback_rate_window_sec=60)
    client = TestClient(create_app(srv_state))

    bad_raw = client.post(
        "/api/v1/feedback",
        json={"category": "bug", "title": "测试", "description": "尝试上传文件", "raw_files_attached": True},
    )
    assert bad_raw.status_code == 400

    ok1 = client.post("/api/v1/feedback", json=draft.to_dict())
    ok2 = client.post("/api/v1/feedback", json=draft.to_dict())
    throttled = client.post("/api/v1/feedback", json=draft.to_dict())
    assert ok1.status_code == 200
    assert ok2.status_code == 200
    assert throttled.status_code == 429

    # 反馈管理状态更新
    fb_id = ok1.json()["feedback_id"]
    patched = client.patch(
        f"/api/v1/feedback/{fb_id}",
        json={"status": "resolved", "priority": "high", "fix_version": "1.3.1"},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "resolved"
    assert patched.json()["fix_version"] == "1.3.1"


# ---------------------------------------------------------------------------
# 4. 第三方许可证审计文档与 10 份发布文档完整性 + 25 页面 GUI 冒烟
# ---------------------------------------------------------------------------
def test_third_party_license_audit_and_required_docs_exist():
    lic_doc = ROOT / "LICENSES_THIRD_PARTY.md"
    assert lic_doc.exists()
    lic_text = lic_doc.read_text(encoding="utf-8")
    assert "PyMuPDF" in lic_text
    assert "PySide6" in lic_text
    assert "FFmpeg" in lic_text

    required_docs = [
        "docs/product-positioning.md",
        "docs/brand-guidelines.md",
        "docs/website-specification.md",
        "docs/release-process.md",
        "docs/update-system.md",
        "docs/license-system.md",
        "docs/privacy-policy.md",
        "docs/terms-of-service.md",
        "docs/user-manual.md",
        "docs/support-process.md",
    ]
    for rel in required_docs:
        p = ROOT / rel
        assert p.exists(), f"缺少必需文档：{rel}"
        assert len(p.read_text(encoding="utf-8").strip()) > 100


def test_main_window_25_pages_and_feedback_license_page_smoke(tmp_path: Path):
    from PySide6.QtWidgets import QApplication
    from universal_converter.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    dispatcher = ConversionDispatcher(registry)
    settings_svc = SettingsService(config_path=tmp_path / "settings.json")
    history_svc = HistoryService(db_path=tmp_path / "history.db")
    task_mgr = TaskManager(dispatcher=dispatcher, history_service=history_svc, max_workers=2)

    win = MainWindow(
        registry=registry,
        dispatcher=dispatcher,
        task_manager=task_mgr,
        settings_service=settings_svc,
        history_service=history_svc,
    )
    try:
        assert win.stack.count() >= 25
        win.navigate_to("feedback_license")
        assert win.stack.currentWidget() is win.feedback_license_page
        win.feedback_license_page.title_edit.setText("测试脱敏")
        win.feedback_license_page.desc_edit.setPlainText(r"路径 C:\Users\TestUser\doc.pdf")
        win.feedback_license_page._on_build_preview()
        preview = win.feedback_license_page.preview_box.toPlainText()
        assert "TestUser" not in preview
        assert '"raw_files_attached": false' in preview
    finally:
        win.close()
        app.processEvents()
