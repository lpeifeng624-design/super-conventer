"""图片专业工作台页面：图片预览、元数据、压缩/尺寸/旋转/翻转、前后体积对比与多图合并 PDF。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord, TaskStatus
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.image_pillow import PillowImagePlugin
from universal_converter.services.settings_service import SettingsService


class ImagePage(QWidget):
    """图片格式转换与高级处理专页。"""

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
        self._files: list[Path] = []
        self._tracked_task_ids: set[str] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # 标题
        title = QLabel("图片转换与处理")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "支持 JPG/PNG/WEBP/AVIF/BMP/GIF/TIFF/ICO/HEIC/SVG 互转、压缩、缩放、旋转翻转及多图合并 PDF"
        )
        subtitle.setProperty("muted", True)
        root.addWidget(title)
        root.addWidget(subtitle)

        # 顶部工具条
        top_card = QFrame()
        top_card.setProperty("card", True)
        top_row = QHBoxLayout(top_card)
        top_row.setContentsMargins(16, 10, 16, 10)
        top_row.setSpacing(10)

        self.pick_btn = QPushButton("选择图片...")
        self.pick_btn.setProperty("primary", True)
        self.pick_btn.clicked.connect(self._pick_images)
        top_row.addWidget(self.pick_btn)

        self.file_count_label = QLabel("尚未选择图片")
        self.file_count_label.setProperty("muted", True)
        top_row.addWidget(self.file_count_label, 1)

        self.compare_badge = QLabel("转换前后体积对比：等待执行")
        self.compare_badge.setProperty("badge", "accent")
        top_row.addWidget(self.compare_badge)
        root.addWidget(top_card)

        # 中间主区域：左侧预览与信息，右侧参数配置
        body = QHBoxLayout()
        body.setSpacing(16)

        # 左：预览 + 元数据卡片
        preview_card = QFrame()
        preview_card.setProperty("card", True)
        preview_card.setMinimumWidth(310)
        pv_layout = QVBoxLayout(preview_card)
        pv_layout.setContentsMargins(16, 14, 16, 14)
        pv_layout.setSpacing(10)

        pv_title = QLabel("图片预览与元数据")
        pv_title.setProperty("heading", "h2")
        pv_layout.addWidget(pv_title)

        self.preview_label = QLabel("请选择图片以预览")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(220)
        self.preview_label.setStyleSheet("border: 1px dashed #888; border-radius: 8px;")
        pv_layout.addWidget(self.preview_label, 1)

        self.info_label = QLabel("尺寸：— | 模式：— | DPI：— | 大小：—")
        self.info_label.setWordWrap(True)
        self.info_label.setProperty("muted", True)
        pv_layout.addWidget(self.info_label)
        body.addWidget(preview_card, 4)

        # 右：转换与高级处理参数卡片
        ctrl_card = QFrame()
        ctrl_card.setProperty("card", True)
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(18, 16, 18, 16)
        ctrl_layout.setSpacing(12)

        ctrl_title = QLabel("输出格式与高级处理")
        ctrl_title.setProperty("heading", "h2")
        ctrl_layout.addWidget(ctrl_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        grid.addWidget(QLabel("目标格式："), 0, 0)
        self.target_combo = QComboBox()
        for fmt in ("png", "jpg", "webp", "avif", "bmp", "gif", "tiff", "ico", "heic", "pdf"):
            self.target_combo.addItem(fmt.upper(), fmt)
        grid.addWidget(self.target_combo, 0, 1)

        grid.addWidget(QLabel("压缩质量："), 0, 2)
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(self._settings_service.settings.default_image_quality)
        self.quality_spin.setSuffix(" %")
        grid.addWidget(self.quality_spin, 0, 3)

        grid.addWidget(QLabel("宽度(px)："), 1, 0)
        self.width_spin = QSpinBox()
        self.width_spin.setRange(0, 16384)
        self.width_spin.setSpecialValueText("原始")
        grid.addWidget(self.width_spin, 1, 1)

        grid.addWidget(QLabel("高度(px)："), 1, 2)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(0, 16384)
        self.height_spin.setSpecialValueText("原始")
        grid.addWidget(self.height_spin, 1, 3)

        grid.addWidget(QLabel("缩放比例："), 2, 0)
        self.scale_spin = QSpinBox()
        self.scale_spin.setRange(10, 400)
        self.scale_spin.setValue(100)
        self.scale_spin.setSuffix(" %")
        grid.addWidget(self.scale_spin, 2, 1)

        grid.addWidget(QLabel("输出 DPI："), 2, 2)
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(0, 1200)
        self.dpi_spin.setSpecialValueText("保留原值")
        grid.addWidget(self.dpi_spin, 2, 3)

        grid.addWidget(QLabel("旋转角度："), 3, 0)
        self.rotate_combo = QComboBox()
        for deg in (0, 90, 180, 270):
            self.rotate_combo.addItem(f"{deg}°", deg)
        grid.addWidget(self.rotate_combo, 3, 1)

        grid.addWidget(QLabel("色彩模式："), 3, 2)
        self.color_combo = QComboBox()
        for mode in ("original", "RGB", "RGBA", "L", "CMYK"):
            label = "保持原样" if mode == "original" else mode
            self.color_combo.addItem(label, mode)
        grid.addWidget(self.color_combo, 3, 3)

        grid.addWidget(QLabel("透明背景色："), 4, 0)
        self.bg_edit = QLineEdit("#FFFFFF")
        grid.addWidget(self.bg_edit, 4, 1)

        grid.addWidget(QLabel("PNG 压缩级："), 4, 2)
        self.png_level_spin = QSpinBox()
        self.png_level_spin.setRange(0, 9)
        self.png_level_spin.setValue(6)
        grid.addWidget(self.png_level_spin, 4, 3)

        ctrl_layout.addLayout(grid)

        flags_row = QHBoxLayout()
        self.keep_ratio_chk = QCheckBox("保持原始比例")
        self.keep_ratio_chk.setChecked(True)
        self.flip_h_chk = QCheckBox("水平翻转")
        self.flip_v_chk = QCheckBox("垂直翻转")
        self.export_frames_chk = QCheckBox("多页 TIFF/GIF 拆全帧")
        flags_row.addWidget(self.keep_ratio_chk)
        flags_row.addWidget(self.flip_h_chk)
        flags_row.addWidget(self.flip_v_chk)
        flags_row.addWidget(self.export_frames_chk)
        flags_row.addStretch(1)
        ctrl_layout.addLayout(flags_row)

        ctrl_layout.addStretch(1)

        btn_row = QHBoxLayout()
        self.merge_pdf_btn = QPushButton("多图合并为一个 PDF (A4)")
        self.merge_pdf_btn.setEnabled(False)
        self.merge_pdf_btn.clicked.connect(self.merge_to_single_pdf)
        btn_row.addWidget(self.merge_pdf_btn)

        btn_row.addStretch(1)

        self.convert_btn = QPushButton("开始批量转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self.start_conversion)
        btn_row.addWidget(self.convert_btn)
        ctrl_layout.addLayout(btn_row)

        body.addWidget(ctrl_card, 6)
        root.addLayout(body, 1)

    def _pick_images(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择图片文件",
            str(Path.home()),
            "图片文件 (*.png *.jpg *.jpeg *.webp *.avif *.bmp *.gif *.tiff *.tif *.ico *.heic *.heif *.svg);;所有文件 (*.*)",
        )
        if paths:
            self.load_images([Path(p) for p in paths])

    def load_images(self, paths: list[Path]) -> None:
        self._files = [p.expanduser().resolve() for p in paths if p.exists() and p.is_file()]
        if not self._files:
            return
        self.file_count_label.setText(f"已加载 {len(self._files)} 张图片：{self._files[0].name}" + (" 等" if len(self._files) > 1 else ""))
        self.convert_btn.setEnabled(True)
        self.merge_pdf_btn.setEnabled(len(self._files) >= 1)

        first = self._files[0]
        pix = QPixmap(str(first))
        if not pix.isNull():
            self.preview_label.setPixmap(
                pix.scaled(280, 220, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        else:
            self.preview_label.setText(f"已加载：{first.name}\n（矢量/特殊格式在转换时渲染）")

        try:
            meta = PillowImagePlugin.inspect_image_metadata(first)
            alpha_str = "含透明通道" if meta["has_alpha"] else "无透明"
            self.info_label.setText(
                f"格式：{meta['format']} | 尺寸：{meta['width']}×{meta['height']} | 模式：{meta['mode']}（{alpha_str}）\n"
                f"帧数：{meta['n_frames']} | DPI：{meta['dpi'][0]}×{meta['dpi'][1]} | 大小：{meta['file_size_bytes']/1024:.1f} KB"
            )
        except Exception:
            self.info_label.setText(f"文件：{first.name} | 大小：{first.stat().st_size / 1024:.1f} KB")

    def _collect_options(self) -> dict[str, object]:
        return {
            "quality": self.quality_spin.value(),
            "png_compress_level": self.png_level_spin.value(),
            "width": self.width_spin.value(),
            "height": self.height_spin.value(),
            "scale_percent": self.scale_spin.value(),
            "keep_aspect_ratio": self.keep_ratio_chk.isChecked(),
            "dpi": self.dpi_spin.value(),
            "rotate": int(self.rotate_combo.currentData()),
            "color_mode": str(self.color_combo.currentData()),
            "background_color": self.bg_edit.text().strip() or "#FFFFFF",
            "flip_horizontal": self.flip_h_chk.isChecked(),
            "flip_vertical": self.flip_v_chk.isChecked(),
            "export_all_frames": self.export_frames_chk.isChecked(),
        }

    def start_conversion(self) -> list[TaskRecord]:
        if not self._files:
            return []
        target = str(self.target_combo.currentData())
        settings = self._settings_service.settings
        out_dir = settings.resolved_output_dir()
        policy = settings.get_conflict_policy()
        opts = self._collect_options()

        reqs = [
            ConversionRequest(
                input_path=p,
                target_format=target,
                output_dir=out_dir,
                options=dict(opts),
                conflict_policy=policy,
            )
            for p in self._files
        ]
        submitted, rejected = self._task_manager.submit_batch(reqs)
        for rec in submitted:
            self._tracked_task_ids.add(rec.task_id)
        if rejected:
            QMessageBox.warning(self, "部分图片未提交", "\n".join(f"• {r.input_path.name}：{e}" for r, e in rejected))
        return submitted

    def merge_to_single_pdf(self) -> TaskRecord | None:
        if not self._files:
            return None
        settings = self._settings_service.settings
        opts = self._collect_options()
        opts["pdf_page_size"] = "A4"
        opts["pdf_margin_mm"] = 10.0
        req = ConversionRequest(
            input_path=self._files[0],
            extra_inputs=self._files[1:],
            target_format="pdf",
            output_dir=settings.resolved_output_dir(),
            output_name=f"{self._files[0].stem}_album",
            options=opts,
            conflict_policy=settings.get_conflict_policy(),
        )
        rec = self._task_manager.submit(req)
        self._tracked_task_ids.add(rec.task_id)
        return rec

    def on_task_updated(self, record: TaskRecord) -> None:
        if record.task_id not in self._tracked_task_ids:
            return
        if record.status == TaskStatus.COMPLETED and record.result:
            in_kb = record.result.input_size_bytes / 1024.0
            out_kb = record.result.output_size_bytes / 1024.0
            ratio = ((1.0 - out_kb / in_kb) * 100.0) if in_kb > 0 else 0.0
            sign = "减小" if ratio >= 0 else "增加"
            self.compare_badge.setText(
                f"体积对比：{in_kb:.1f} KB → {out_kb:.1f} KB（{sign} {abs(ratio):.1f}%）"
            )
