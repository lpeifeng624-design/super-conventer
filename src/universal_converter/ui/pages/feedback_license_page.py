"""第九阶段：授权状态、软件更新与隐私脱敏反馈中心页面。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from universal_converter import __app_name__, __version__
from universal_converter.core.runtime_env import resolve_app_data_dir
from universal_converter.services.feedback_service import FEEDBACK_CATEGORIES, FeedbackService
from universal_converter.services.license_service import LicenseManager
from universal_converter.services.update_service import UpdateService

_CATEGORY_LABELS = {
    "bug": "缺陷报告 (Bug)",
    "feature": "功能建议",
    "conversion_failure": "转换失败排查",
    "ui_issue": "界面与体验问题",
    "general": "一般咨询与反馈",
}


class FeedbackLicensePage(QWidget):
    """桌面端授权状态、安全更新检查与用户脱敏反馈中心。"""

    def __init__(
        self,
        *,
        license_manager: LicenseManager | None = None,
        feedback_service: FeedbackService | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        data_dir = resolve_app_data_dir()
        self._license_manager = license_manager or LicenseManager(license_file=data_dir / "license.json")
        self._feedback_service = feedback_service or FeedbackService(prefs_path=data_dir / "telemetry_prefs.json")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 22, 24, 24)
        layout.setSpacing(16)

        title = QLabel("授权、更新与用户反馈")
        title.setObjectName("PageTitle")
        subtitle = QLabel(
            f"{__app_name__} v{__version__} · 免费版核心本地转换功能永久离线可用，不强制联网，不上传原始文件。"
        )
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # --- 1. 授权状态卡片 ---
        lic_card = QFrame()
        lic_card.setObjectName("Card")
        lic_layout = QVBoxLayout(lic_card)
        lic_layout.setContentsMargins(16, 14, 16, 14)
        lic_layout.setSpacing(8)

        lic_hdr = QLabel("一、软件授权与设备状态（Ed25519 公钥本地验签）")
        lic_hdr.setStyleSheet("font-weight: 600; font-size: 14px;")
        lic_layout.addWidget(lic_hdr)

        self.license_status_label = QLabel()
        self.license_status_label.setWordWrap(True)
        lic_layout.addWidget(self.license_status_label)

        payment_notice = QLabel(
            "商业化说明：个人生产力版本（v1.4.0）已暂停商业化、会员、支付与云端账号扩展；"
            "授权模块仅支持导入经服务端 Ed25519 私钥签发的离线 .lic 测试授权文件。"
        )
        payment_notice.setWordWrap(True)
        payment_notice.setStyleSheet("color: #64748B; font-size: 12px;")
        lic_layout.addWidget(payment_notice)

        lic_btns = QHBoxLayout()
        self.import_lic_btn = QPushButton("导入离线授权文件 (.lic)")
        self.import_lic_btn.clicked.connect(self._on_import_license)
        self.unbind_lic_btn = QPushButton("解绑本机授权")
        self.unbind_lic_btn.clicked.connect(self._on_unbind_license)
        lic_btns.addWidget(self.import_lic_btn)
        lic_btns.addWidget(self.unbind_lic_btn)
        lic_btns.addStretch(1)
        lic_layout.addLayout(lic_btns)
        layout.addWidget(lic_card)

        # --- 2. 安全更新检查卡片 ---
        upd_card = QFrame()
        upd_card.setObjectName("Card")
        upd_layout = QVBoxLayout(upd_card)
        upd_layout.setContentsMargins(16, 14, 16, 14)
        upd_layout.setSpacing(8)

        upd_hdr = QLabel("二、版本与安全更新（HTTPS + SHA-256 + Ed25519 验签）")
        upd_hdr.setStyleSheet("font-weight: 600; font-size: 14px;")
        upd_layout.addWidget(upd_hdr)

        self.update_info_label = QLabel(
            f"当前版本：v{__version__}（发布通道：{UpdateService.get_version_info()['channel']}）。"
            "更新包必须通过 SHA-256 哈希与发布者签名校验，绝不自动静默安装。"
        )
        self.update_info_label.setWordWrap(True)
        upd_layout.addWidget(self.update_info_label)

        upd_row = QHBoxLayout()
        self.manifest_url_edit = QLineEdit()
        self.manifest_url_edit.setPlaceholderText("输入更新清单 URL 或本地 releases.json 路径（生产公网服务待部署）")
        self.check_update_btn = QPushButton("检查更新")
        self.check_update_btn.clicked.connect(self._on_check_update)
        upd_row.addWidget(self.manifest_url_edit, 1)
        upd_row.addWidget(self.check_update_btn)
        upd_layout.addLayout(upd_row)
        layout.addWidget(upd_card)

        # --- 3. 脱敏用户反馈与可选遥测卡片 ---
        fb_card = QFrame()
        fb_card.setObjectName("Card")
        fb_layout = QVBoxLayout(fb_card)
        fb_layout.setContentsMargins(16, 14, 16, 14)
        fb_layout.setSpacing(8)

        fb_hdr = QLabel("三、用户反馈与脱敏诊断预览")
        fb_hdr.setStyleSheet("font-weight: 600; font-size: 14px;")
        fb_layout.addWidget(fb_hdr)

        row1 = QHBoxLayout()
        self.category_combo = QComboBox()
        for code in FEEDBACK_CATEGORIES:
            self.category_combo.addItem(_CATEGORY_LABELS.get(code, code), code)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("简明标题（例如：PDF 导出 Word 时表格错位）")
        row1.addWidget(QLabel("分类："))
        row1.addWidget(self.category_combo)
        row1.addWidget(self.title_edit, 1)
        fb_layout.addLayout(row1)

        self.desc_edit = QTextEdit()
        self.desc_edit.setPlaceholderText("请描述复现步骤或建议（系统会自动屏蔽本地路径、邮箱与密码）")
        self.desc_edit.setFixedHeight(84)
        fb_layout.addWidget(self.desc_edit)

        self.include_diag_cb = QCheckBox("附带脱敏系统诊断信息（不含任何原始用户文件或个人目录）")
        self.include_diag_cb.setChecked(True)
        fb_layout.addWidget(self.include_diag_cb)

        self.telemetry_cb = QCheckBox("允许发送匿名崩溃摘要与功能计数（默认关闭，可随时撤回）")
        self.telemetry_cb.setChecked(self._feedback_service.get_telemetry_prefs().enabled)
        self.telemetry_cb.toggled.connect(self._on_telemetry_toggled)
        fb_layout.addWidget(self.telemetry_cb)

        fb_btns = QHBoxLayout()
        self.preview_btn = QPushButton("生成脱敏预览")
        self.preview_btn.clicked.connect(self._on_build_preview)
        fb_btns.addWidget(self.preview_btn)
        fb_btns.addStretch(1)
        fb_layout.addLayout(fb_btns)

        self.preview_box = QTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setFixedHeight(120)
        self.preview_box.setPlaceholderText("点击“生成脱敏预览”后，可在此完整审阅即将发送的 JSON 数据。")
        fb_layout.addWidget(self.preview_box)
        layout.addWidget(fb_card)

        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.refresh()

    def refresh(self) -> None:
        status = self._license_manager.get_status()
        exp_text = status.expires_at or "永久（免费核心版）"
        self.license_status_label.setText(
            f"授权等级：{status.tier} ｜ 设备 ID：{status.device_id} ｜ 有效期：{exp_text}\n"
            f"状态说明：{status.message}"
        )

    def _on_import_license(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择离线授权文件",
            str(Path.home()),
            "License Files (*.lic *.json);;All Files (*)",
        )
        if not file_path:
            return
        status = self._license_manager.activate_offline_file(file_path)
        self.refresh()
        QMessageBox.information(self, "授权校验结果", status.message)

    def _on_unbind_license(self) -> None:
        status = self._license_manager.unbind_device()
        self.refresh()
        QMessageBox.information(self, "解绑结果", status.message)

    def _on_check_update(self) -> None:
        target = self.manifest_url_edit.text().strip()
        if not target:
            self.update_info_label.setText(
                f"当前版本 v{__version__}：尚未配置公网更新清单地址，请输入本地测试清单路径或 HTTPS URL。"
            )
            return
        path = Path(target)
        if path.exists() and path.is_file():
            res = UpdateService.check_for_updates(local_manifest_path=path)
        else:
            res = UpdateService.check_for_updates(manifest_url=target)
        self.update_info_label.setText(res.message)

    def _on_telemetry_toggled(self, checked: bool) -> None:
        self._feedback_service.set_telemetry_prefs(
            enabled=checked,
            allow_crash_summary=checked,
            allow_feature_counts=checked,
        )

    def _on_build_preview(self) -> None:
        cat = str(self.category_combo.currentData())
        title = self.title_edit.text().strip() or "未填写标题"
        desc = self.desc_edit.toPlainText().strip() or "未填写描述"
        draft = self._feedback_service.build_preview(
            category=cat,
            title=title,
            description=desc,
            include_diagnostics=self.include_diag_cb.isChecked(),
        )
        self.preview_box.setPlainText(json.dumps(draft.to_dict(), ensure_ascii=False, indent=2))
