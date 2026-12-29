"""设置中心页：输出目录、浅色/深色主题、全局与音视频并发、日志等级、配置备份恢复、诊断包导出与版本更新检查。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.models import ConflictPolicy
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.runtime_env import get_runtime_environment
from universal_converter.services.diagnostic_service import DiagnosticService
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.services.update_service import UpdateService
from universal_converter.ui.widgets.mascot_widget import MascotWidget


class SettingsPage(QWidget):
    """应用设置、配置备份恢复、诊断导出与版本管理页面。"""

    theme_changed = Signal(str)  # "light" | "dark"
    workers_changed = Signal(int)
    media_concurrency_changed = Signal(int)
    animations_changed = Signal(bool)

    def __init__(
        self,
        settings_service: SettingsService,
        registry: PluginRegistry | None = None,
        history_service: HistoryService | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._settings_service = settings_service
        self._registry = registry
        self._history_service = history_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("设置中心")
        title.setProperty("heading", "h1")
        env = get_runtime_environment(override_data_dir=settings_service.data_dir)
        mode_tag = "便携版（Portable）" if env.is_portable else "标准安装版"
        subtitle = QLabel(
            f"当前版本：v{env.version}（{mode_tag} · 构建日期 {env.build_date}） | 数据目录：{settings_service.data_dir}"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        card = QFrame()
        card.setProperty("card", True)
        form = QFormLayout(card)
        form.setContentsMargins(22, 16, 22, 16)
        form.setSpacing(12)

        dir_row = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        self.output_dir_edit.setText(str(self._settings_service.settings.resolved_output_dir()))
        self.browse_dir_btn = QPushButton("选择目录...")
        self.browse_dir_btn.clicked.connect(self._browse_output_dir)
        dir_row.addWidget(self.output_dir_edit, 1)
        dir_row.addWidget(self.browse_dir_btn)
        form.addRow("默认输出目录：", dir_row)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("浅色模式（Minimal Light）", "light")
        self.theme_combo.addItem("深色模式（Minimal Dark）", "dark")
        self.theme_combo.setCurrentIndex(1 if self._settings_service.settings.theme == "dark" else 0)
        form.addRow("界面主题：", self.theme_combo)

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("简体中文（默认）", "zh_CN")
        form.addRow("界面语言：", self.lang_combo)

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 16)
        self.workers_spin.setValue(self._settings_service.settings.max_workers)
        self.workers_spin.setSuffix(" 线程")
        form.addRow("全局并发线程数：", self.workers_spin)

        self.media_spin = QSpinBox()
        self.media_spin.setRange(1, 8)
        self.media_spin.setValue(self._settings_service.settings.media_concurrency)
        self.media_spin.setSuffix(" 路")
        form.addRow("音视频（FFmpeg）并发上限：", self.media_spin)

        self.conflict_combo = QComboBox()
        for policy in ConflictPolicy:
            self.conflict_combo.addItem(policy.label_zh, policy.value)
        current_policy = self._settings_service.settings.conflict_policy
        for idx in range(self.conflict_combo.count()):
            if self.conflict_combo.itemData(idx) == current_policy:
                self.conflict_combo.setCurrentIndex(idx)
                break
        form.addRow("文件名冲突策略：", self.conflict_combo)

        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(self._settings_service.settings.default_image_quality)
        self.quality_spin.setSuffix(" %")
        form.addRow("默认图片压缩质量：", self.quality_spin)

        self.log_level_combo = QComboBox()
        for lvl in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
            self.log_level_combo.addItem(lvl, lvl)
        cur_lvl = self._settings_service.settings.log_level
        lvl_idx = self.log_level_combo.findData(cur_lvl)
        if lvl_idx >= 0:
            self.log_level_combo.setCurrentIndex(lvl_idx)
        form.addRow("日志记录等级：", self.log_level_combo)

        self.animations_check = QCheckBox("启用界面微过渡动效（低性能设备可随时关闭）")
        self.animations_check.setChecked(bool(getattr(self._settings_service.settings, "enable_animations", True)))
        form.addRow("界面动效：", self.animations_check)

        layout.addWidget(card)

        # 维护、备份、诊断与更新卡片
        ops_card = QFrame()
        ops_card.setProperty("card", True)
        ops_layout = QHBoxLayout(ops_card)
        ops_layout.setContentsMargins(16, 12, 16, 12)
        ops_layout.setSpacing(10)

        self.backup_btn = QPushButton("导出配置备份")
        self.backup_btn.clicked.connect(self._backup_config)
        self.restore_btn = QPushButton("恢复配置备份")
        self.restore_btn.clicked.connect(self._restore_config)
        self.diag_btn = QPushButton("预览并导出诊断包")
        self.diag_btn.clicked.connect(self._export_diagnostics)
        self.update_btn = QPushButton("检查软件更新")
        self.update_btn.clicked.connect(self._check_updates)

        ops_layout.addWidget(self.backup_btn)
        ops_layout.addWidget(self.restore_btn)
        ops_layout.addWidget(self.diag_btn)
        ops_layout.addWidget(self.update_btn)
        ops_layout.addStretch(1)
        layout.addWidget(ops_card)

        action_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setProperty("badge", "success")
        self.status_label.setVisible(False)
        action_row.addWidget(self.status_label)
        action_row.addStretch(1)

        self.save_btn = QPushButton("保存并应用设置")
        self.save_btn.setProperty("primary", True)
        self.save_btn.clicked.connect(self.save_settings)
        action_row.addWidget(self.save_btn)

        layout.addLayout(action_row)
        layout.addStretch(1)

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "选择默认输出目录",
            self.output_dir_edit.text().strip() or "",
        )
        if chosen:
            self.output_dir_edit.setText(chosen)

    def save_settings(self) -> None:
        theme = str(self.theme_combo.currentData())
        workers = int(self.workers_spin.value())
        media_limit = int(self.media_spin.value())
        updated = self._settings_service.update(
            output_dir=self.output_dir_edit.text().strip(),
            theme=theme,
            language=str(self.lang_combo.currentData()),
            max_workers=workers,
            media_concurrency=media_limit,
            conflict_policy=str(self.conflict_combo.currentData()),
            default_image_quality=int(self.quality_spin.value()),
            log_level=str(self.log_level_combo.currentData()),
        )
        self.output_dir_edit.setText(str(updated.resolved_output_dir()))
        self.theme_changed.emit(updated.theme)
        self.workers_changed.emit(updated.max_workers)
        self.media_concurrency_changed.emit(updated.media_concurrency)
        self.status_label.setText("设置已保存并立即生效")
        self.status_label.setVisible(True)

    def _backup_config(self) -> None:
        save_path, _ = QFileDialog.getSaveFileName(
            self, "导出配置备份", "universal_converter_config_backup.zip", "ZIP 压缩包 (*.zip)"
        )
        if not save_path:
            return
        try:
            out = self._settings_service.backup_config(Path(save_path))
            QMessageBox.information(self, "备份成功", f"配置已安全导出至：{out}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "备份失败", str(exc))

    def _restore_config(self) -> None:
        pick_path, _ = QFileDialog.getOpenFileName(
            self, "选择配置备份文件", "", "ZIP 压缩包 (*.zip)"
        )
        if not pick_path:
            return
        try:
            restored = self._settings_service.restore_config(Path(pick_path))
            self.output_dir_edit.setText(str(restored.resolved_output_dir()))
            self.theme_combo.setCurrentIndex(1 if restored.theme == "dark" else 0)
            self.workers_spin.setValue(restored.max_workers)
            self.media_spin.setValue(restored.media_concurrency)
            self.quality_spin.setValue(restored.default_image_quality)
            self.theme_changed.emit(restored.theme)
            self.workers_changed.emit(restored.max_workers)
            self.media_concurrency_changed.emit(restored.media_concurrency)
            QMessageBox.information(self, "恢复成功", "已从备份恢复配置并立即生效。")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "恢复失败", str(exc))

    def _export_diagnostics(self) -> None:
        if self._registry is None or self._history_service is None:
            QMessageBox.information(self, "提示", "诊断服务尚未就绪。")
            return
        log_dir = self._settings_service.data_dir / "logs"
        preview = DiagnosticService.build_preview(
            registry=self._registry,
            history_service=self._history_service,
            log_dir=log_dir,
        )
        summary = (
            f"{preview['privacy_notice']}\n\n"
            f"将包含内容：\n"
            f"• 系统与运行模式信息（{preview['environment']['os']}）\n"
            f"• 外部工具检测项：{len(preview['external_tools'])} 项\n"
            f"• 插件状态：{len(preview['plugins'])} 个\n"
            f"• 最近失败任务摘要：{len(preview['recent_failed_tasks'])} 条\n"
            f"• 脱敏日志末尾与崩溃记录：{len(preview['crash_log_files'])} 份\n\n"
            f"确认导出此诊断包？"
        )
        ans = QMessageBox.question(self, "诊断包内容审查与确认", summary)
        if ans != QMessageBox.StandardButton.Yes:
            return
        save_path, _ = QFileDialog.getSaveFileName(
            self, "导出诊断报告包", "universal_converter_diagnostics.zip", "ZIP 压缩包 (*.zip)"
        )
        if not save_path:
            return
        out = DiagnosticService.export_bundle(
            Path(save_path),
            registry=self._registry,
            history_service=self._history_service,
            log_dir=log_dir,
        )
        QMessageBox.information(self, "导出完成", f"诊断报告包已导出至：{out}")

    def _check_updates(self) -> None:
        res = UpdateService.check_for_updates()
        info = UpdateService.get_version_info()
        QMessageBox.information(
            self,
            "版本与更新检查",
            f"软件：{info['app_name']} v{info['version']}（{info['channel']} · {info['build_date']}）\n\n{res.message}",
        )
