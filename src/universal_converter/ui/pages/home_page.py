"""首页：拖入文件 -> 自动识别真实格式 -> 选择目标格式 -> 开始转换 + 常用入口 + 实时任务队列。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConversionRequest, FileFormatInfo, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.widgets.drop_zone import FileDropZone
from universal_converter.ui.widgets.mascot_widget import StickerBadge
from universal_converter.ui.widgets.task_table import TaskQueueTable


class HomePage(QWidget):
    """首页核心转换工作台。"""

    navigate_to_batch = Signal(list)  # list[Path]

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        task_manager: TaskManager,
        settings_service: SettingsService,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dispatcher = dispatcher
        self._task_manager = task_manager
        self._settings_service = settings_service
        self._selected_files: list[tuple[Path, FileFormatInfo]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(16)

        # 顶部标题
        header = QVBoxLayout()
        header.setSpacing(4)
        title = QLabel("快速转换")
        title.setProperty("heading", "h1")
        subtitle = QLabel("拖入单个/多个混合文件或整个文件夹，自动识别真实格式、推荐转换路径并匹配最佳本地引擎")
        subtitle.setProperty("muted", True)
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        # 1. 核心拖拽区
        self.drop_zone = FileDropZone()
        self.drop_zone.files_selected.connect(self.load_files)
        root.addWidget(self.drop_zone)

        # 2. 识别结果与目标格式配置卡片
        self.config_card = QFrame()
        self.config_card.setProperty("card", True)
        cfg_layout = QVBoxLayout(self.config_card)
        cfg_layout.setContentsMargins(18, 14, 18, 14)
        cfg_layout.setSpacing(12)

        top_row = QHBoxLayout()
        self.file_summary_label = QLabel("尚未选择文件 — 请拖入或点击上方按钮选择文件")
        self.file_summary_label.setProperty("heading", "h2")
        self.detected_badge = QLabel("等待识别")
        self.detected_badge.setProperty("badge", "accent")
        top_row.addWidget(self.file_summary_label, 1)
        top_row.addWidget(self.detected_badge)
        cfg_layout.addLayout(top_row)

        self.warning_label = QLabel("")
        self.warning_label.setProperty("badge", "warning")
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(False)
        cfg_layout.addWidget(self.warning_label)

        controls_row = QHBoxLayout()
        controls_row.setSpacing(12)

        controls_row.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        self.target_combo.setMinimumWidth(130)
        self.target_combo.currentTextChanged.connect(self._on_target_changed)
        controls_row.addWidget(self.target_combo)

        controls_row.addWidget(QLabel("压缩质量："))
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(self._settings_service.settings.default_image_quality)
        self.quality_spin.setSuffix(" %")
        controls_row.addWidget(self.quality_spin)

        controls_row.addWidget(QLabel("最大宽(px)："))
        self.max_width_spin = QSpinBox()
        self.max_width_spin.setRange(0, 16384)
        self.max_width_spin.setSpecialValueText("不限制")
        self.max_width_spin.setValue(0)
        controls_row.addWidget(self.max_width_spin)

        self.lossless_check = QCheckBox("WEBP 无损")
        self.lossless_check.setVisible(False)
        controls_row.addWidget(self.lossless_check)

        controls_row.addStretch(1)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_selection)
        self.clear_btn.setEnabled(False)
        controls_row.addWidget(self.clear_btn)

        self.convert_btn = QPushButton("开始转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self.start_conversion)
        controls_row.addWidget(self.convert_btn)

        cfg_layout.addLayout(controls_row)
        root.addWidget(self.config_card)

        # 3. 常用转换快捷入口（全部真实可执行）
        quick_card = QFrame()
        quick_card.setProperty("card", True)
        quick_layout = QHBoxLayout(quick_card)
        quick_layout.setContentsMargins(16, 12, 16, 12)
        quick_layout.setSpacing(10)

        quick_title = QLabel("常用转换快捷入口：")
        quick_title.setProperty("heading", "h2")
        quick_layout.addWidget(quick_title)

        shortcuts = [
            ("PNG → JPG", "png", "jpg"),
            ("JPG → WEBP", "jpg", "webp"),
            ("WEBP → PNG", "webp", "png"),
            ("PNG → WEBP", "png", "webp"),
        ]
        for label_text, src_hint, dst_fmt in shortcuts:
            btn = QPushButton(label_text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, s=src_hint, d=dst_fmt: self._quick_convert_preset(s, d)
            )
            quick_layout.addWidget(btn)
        quick_layout.addStretch(1)
        root.addWidget(quick_card)

        # 4. 实时任务队列状态区
        queue_header = QHBoxLayout()
        queue_title = QLabel("实时转换队列")
        queue_title.setProperty("heading", "h2")
        self.queue_stat_label = QLabel("当前无任务")
        self.queue_stat_label.setProperty("muted", True)
        queue_header.addWidget(queue_title)
        queue_header.addStretch(1)
        queue_header.addWidget(self.queue_stat_label)
        root.addLayout(queue_header)

        self.task_table = TaskQueueTable()
        self.task_table.cancel_requested.connect(self._task_manager.cancel_task)
        root.addWidget(self.task_table, 1)

    def _quick_convert_preset(self, src_hint: str, target_fmt: str) -> None:
        """快捷入口：打开筛选后的文件对话框，选好文件后自动预设目标格式。"""
        ext_filter = f"{src_hint.upper()} 图片 (*.{src_hint}" + (" *.jpeg)" if src_hint == "jpg" else ");;所有图片 (*.png *.jpg *.jpeg *.webp)")
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            f"选择要转换为 {target_fmt.upper()} 的文件",
            str(Path.home()),
            ext_filter,
        )
        if not paths:
            return
        self.load_files([Path(p) for p in paths], preferred_target=target_fmt)

    def load_files(self, paths: list[Path], preferred_target: str | None = None) -> None:
        """加载用户拖入或选择的文件，执行魔数真实格式识别并更新可选目标格式。"""
        detected_items: list[tuple[Path, FileFormatInfo]] = []
        errors: list[str] = []

        for path in paths:
            try:
                info = self._dispatcher.inspect_file(path)
                detected_items.append((path, info))
            except ConversionError as exc:
                errors.append(f"{path.name}：{exc.message}")

        if not detected_items:
            self.clear_selection()
            if errors:
                self._show_warning("文件识别失败：\n" + "\n".join(errors))
            return

        self._selected_files = detected_items
        self.clear_btn.setEnabled(True)

        # 汇总已识别格式与公共可用目标格式
        source_formats = sorted({info.detected_format for _, info in detected_items})
        common_targets: set[str] | None = None
        for fmt in source_formats:
            targets = set(self._dispatcher.get_available_targets(fmt))
            common_targets = targets if common_targets is None else (common_targets & targets)

        available_targets = sorted(common_targets or set())
        if len(detected_items) == 1:
            p, info = detected_items[0]
            size_kb = info.file_size_bytes / 1024.0
            self.file_summary_label.setText(f"{p.name}（{size_kb:.1f} KB）")
            self.detected_badge.setText(f"已识别：{info.display_format}")
        else:
            self.file_summary_label.setText(f"已选择 {len(detected_items)} 个文件")
            self.detected_badge.setText("源格式：" + " / ".join(f.upper() for f in source_formats))

        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for fmt in available_targets:
            self.target_combo.addItem(fmt.upper(), fmt)
        self.target_combo.blockSignals(False)

        if available_targets:
            # 优先选中预设目标，其次选不同于源格式的第一个目标
            selected_idx = 0
            if preferred_target and preferred_target.lower() in available_targets:
                selected_idx = available_targets.index(preferred_target.lower())
            elif len(source_formats) == 1:
                for idx, fmt in enumerate(available_targets):
                    if fmt != source_formats[0]:
                        selected_idx = idx
                        break
            self.target_combo.setCurrentIndex(selected_idx)
            self.convert_btn.setEnabled(True)
        else:
            self.convert_btn.setEnabled(False)

        warnings: list[str] = list(errors)
        for _, info in detected_items:
            if info.warning:
                warnings.append(f"{info.file_path.name}：{info.warning}")
        if not available_targets:
            warnings.append(
                f"当前已安装插件暂不支持转换 {', '.join(f.upper() for f in source_formats)} 格式，不会通过修改扩展名伪造结果。"
            )

        self._update_quality_warnings(extra_warnings=warnings)

    def _on_target_changed(self, _text: str) -> None:
        target = self.target_combo.currentData()
        self.lossless_check.setVisible(target == "webp")
        self._update_quality_warnings()

    def _update_quality_warnings(self, extra_warnings: list[str] | None = None) -> None:
        warnings: list[str] = list(extra_warnings or [])
        target = self.target_combo.currentData()
        if target and self._selected_files:
            for path, info in self._selected_files[:5]:
                try:
                    plan = self._dispatcher.plan_path(info.detected_format, target, input_path=path)
                    for w in plan.warnings:
                        if w not in warnings:
                            warnings.append(w)
                except ConversionError as exc:
                    if exc.message not in warnings:
                        warnings.append(exc.message)

        if warnings:
            self._show_warning("；".join(warnings))
        else:
            self.warning_label.setVisible(False)

    def _show_warning(self, text: str) -> None:
        self.warning_label.setText(f"提示：{text}")
        self.warning_label.setVisible(True)

    def clear_selection(self) -> None:
        self._selected_files.clear()
        self.file_summary_label.setText("尚未选择文件 — 请拖入或点击上方按钮选择文件")
        self.detected_badge.setText("等待识别")
        self.target_combo.clear()
        self.convert_btn.setEnabled(False)
        self.clear_btn.setEnabled(False)
        self.warning_label.setVisible(False)
        self.lossless_check.setVisible(False)

    def start_conversion(self) -> list[TaskRecord]:
        """提交当前选中文件到后台异步任务队列。"""
        target_fmt = self.target_combo.currentData()
        if not self._selected_files or not target_fmt:
            return []

        settings = self._settings_service.settings
        output_dir = settings.resolved_output_dir()
        policy = settings.get_conflict_policy()

        options = {
            "quality": self.quality_spin.value(),
            "lossless": self.lossless_check.isChecked(),
            "max_width": self.max_width_spin.value(),
            "max_height": 0,
        }

        requests = [
            ConversionRequest(
                input_path=path,
                source_format=info.detected_format,
                target_format=target_fmt,
                output_dir=output_dir,
                options=dict(options),
                conflict_policy=policy,
            )
            for path, info in self._selected_files
        ]

        submitted, rejected = self._task_manager.submit_batch(requests)
        if rejected:
            reasons = "\n".join(f"• {req.input_path.name}：{reason}" for req, reason in rejected)
            QMessageBox.warning(self, "部分任务未提交", reasons)
        return submitted

    def on_task_updated(self, record: TaskRecord) -> None:
        from universal_converter.core.models import TaskStatus
        if record.status == TaskStatus.RUNNING:
            self.drop_zone.set_mascot_state("working", "「别催！正在施法！」", bg_color="#FFB547", animate=False)
        elif record.status == TaskStatus.COMPLETED:
            self.drop_zone.set_mascot_state("ecstatic", "「搞定！这把稳了。」", bg_color="#C7F464", animate=True)
        elif record.status == TaskStatus.FAILED:
            self.drop_zone.set_mascot_state("collapsed", f"「完了，这题超纲了。」{record.message[:40]}", bg_color="#FF8178", animate=True)
        """主线程接收任务进度更新。"""
        self.task_table.upsert_task(record)
        tasks = self._task_manager.list_tasks()
        total = len(tasks)
        done = sum(1 for t in tasks if t.status.value == "completed")
        failed = sum(1 for t in tasks if t.status.value == "failed")
        running = sum(1 for t in tasks if t.status.value in {"pending", "running"})
        self.queue_stat_label.setText(
            f"共 {total} 项 · 进行中 {running} · 已完成 {done} · 失败 {failed}"
        )
