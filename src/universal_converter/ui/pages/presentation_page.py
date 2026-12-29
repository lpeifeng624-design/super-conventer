"""演示文稿转换中心（PPT / PPTX / PPS / PPSX / ODP / PDF 互转与合并拆分）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.presentation_engine import PresentationEnginePlugin
from universal_converter.services.settings_service import SettingsService


class PresentationPage(QWidget):
    """演示文稿专页：幻灯片目录检查、页码范围导出、DPI 设置、PDF→PPTX 模式与合并拆分。"""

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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("演示文稿中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持 PPT / PPTX / PPS / PPSX / ODP / PDF 互转，导出高清图片与 HTML，以及幻灯片合并拆分")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        bar = QFrame()
        bar.setProperty("card", True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(8)

        self.add_btn = QPushButton("选择演示文稿...")
        self.add_btn.clicked.connect(self._choose_files)
        bl.addWidget(self.add_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_all)
        bl.addWidget(self.clear_btn)

        bl.addStretch(1)
        bl.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        for fmt in ("pdf", "png", "jpg", "html", "odp", "pptx"):
            self.target_combo.addItem(fmt.upper(), fmt)
        bl.addWidget(self.target_combo)

        bl.addWidget(QLabel("页码："))
        self.pages_edit = QLineEdit("all")
        self.pages_edit.setFixedWidth(84)
        self.pages_edit.setPlaceholderText("如 1-3,5")
        bl.addWidget(self.pages_edit)

        bl.addWidget(QLabel("DPI："))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 400)
        self.dpi_spin.setValue(150)
        bl.addWidget(self.dpi_spin)

        bl.addWidget(QLabel("PDF→PPTX："))
        self.pdf_mode_combo = QComboBox()
        self.pdf_mode_combo.addItem("可编辑文本", "editable")
        self.pdf_mode_combo.addItem("高保真图片背景", "image_background")
        bl.addWidget(self.pdf_mode_combo)

        self.convert_btn = QPushButton("开始转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self.start_conversion)
        bl.addWidget(self.convert_btn)
        layout.addWidget(bar)

        body = QHBoxLayout()
        body.setSpacing(14)

        left = QFrame()
        left.setProperty("card", True)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.addWidget(QLabel("演示文稿队列"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.file_list, 1)

        ops = QHBoxLayout()
        self.merge_btn = QPushButton("合并 PPTX")
        self.merge_btn.setEnabled(False)
        self.merge_btn.clicked.connect(self.merge_presentations)
        ops.addWidget(self.merge_btn)

        self.split_btn = QPushButton("拆分为单页")
        self.split_btn.setEnabled(False)
        self.split_btn.clicked.connect(self.split_presentation)
        ops.addWidget(self.split_btn)

        self.extract_btn = QPushButton("按页提取")
        self.extract_btn.setEnabled(False)
        self.extract_btn.clicked.connect(self.extract_slides)
        ops.addWidget(self.extract_btn)
        ll.addLayout(ops)

        right = QFrame()
        right.setProperty("card", True)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        self.meta_label = QLabel("请选择演示文稿以查看页数与大纲目录")
        self.meta_label.setWordWrap(True)
        rl.addWidget(self.meta_label)

        self.outline_list = QListWidget()
        rl.addWidget(self.outline_list, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setProperty("muted", True)
        rl.addWidget(self.status_label)

        body.addWidget(left, 2)
        body.addWidget(right, 3)
        layout.addLayout(body, 1)

    def _choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择演示文稿或 PDF",
            "",
            "演示文稿 (*.pptx *.ppt *.pps *.ppsx *.odp *.pdf);;所有文件 (*.*)",
        )
        if files:
            self.load_presentations([Path(f) for f in files])

    def load_presentations(self, paths: list[Path]) -> None:
        for p in paths:
            if p.exists() and p not in self._files:
                self._files.append(p)
                self.file_list.addItem(f"{p.name} ({p.suffix.lstrip('.').upper()})")
        self._refresh_buttons()
        if self._files and self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def clear_all(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self.outline_list.clear()
        self.meta_label.setText("请选择演示文稿以查看页数与大纲目录")
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        pptx_files = [f for f in self._files if f.suffix.lower() == ".pptx"]
        self.convert_btn.setEnabled(len(self._files) > 0)
        self.merge_btn.setEnabled(len(pptx_files) >= 2)
        self.split_btn.setEnabled(len(pptx_files) >= 1)
        self.extract_btn.setEnabled(len(pptx_files) >= 1)

    def _on_row_changed(self, row: int) -> None:
        self.outline_list.clear()
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        if path.suffix.lower() == ".pptx":
            try:
                info = PresentationEnginePlugin.inspect_pptx(path)
                self.meta_label.setText(
                    f"幻灯片页数：{info['slide_count']} | 尺寸：{info['width_inches']}×{info['height_inches']} 英寸 | "
                    f"文件大小：{path.stat().st_size / 1024:.1f} KB"
                )
                for idx, title in enumerate(info.get("titles", []), start=1):
                    self.outline_list.addItem(f"第 {idx} 页：{title or '（无标题）'}")
                return
            except Exception as exc:
                self.meta_label.setText(f"PPTX 解析失败：{exc}")
                return
        self.meta_label.setText(f"文件：{path.name} | 大小：{path.stat().st_size / 1024:.1f} KB")

    def start_conversion(self) -> list[TaskRecord]:
        if not self._files:
            return []
        target = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.output_dir)
        opts = {
            "pages": self.pages_edit.text().strip() or "all",
            "dpi": self.dpi_spin.value(),
            "pdf_to_pptx_mode": str(self.pdf_mode_combo.currentData()),
        }
        records: list[TaskRecord] = []
        for p in self._files:
            rec = self._task_manager.submit(
                ConversionRequest(
                    input_path=p,
                    target_format=target,
                    output_dir=out_dir,
                    options=dict(opts),
                )
            )
            records.append(rec)
        self.status_label.setText(f"已提交 {len(records)} 个演示文稿任务 → {target.upper()}")
        return records

    def merge_presentations(self) -> TaskRecord | None:
        pptx_files = [f for f in self._files if f.suffix.lower() == ".pptx"]
        if len(pptx_files) < 2:
            QMessageBox.information(self, "提示", "合并 PPTX 至少需要 2 个文件。")
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=pptx_files[0],
                extra_inputs=pptx_files[1:],
                target_format="pptx",
                output_dir=out_dir,
                output_name="merged_presentation",
                options={"operation": "merge"},
            )
        )
        self.status_label.setText(f"已提交合并任务（共 {len(pptx_files)} 份 PPTX）")
        return rec

    def split_presentation(self) -> TaskRecord | None:
        pptx_files = [f for f in self._files if f.suffix.lower() == ".pptx"]
        if not pptx_files:
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=pptx_files[0],
                target_format="pptx",
                output_dir=out_dir,
                options={"operation": "split"},
            )
        )
        self.status_label.setText(f"已提交拆分任务：{pptx_files[0].name}")
        return rec

    def extract_slides(self) -> TaskRecord | None:
        pptx_files = [f for f in self._files if f.suffix.lower() == ".pptx"]
        if not pptx_files:
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=pptx_files[0],
                target_format="pptx",
                output_dir=out_dir,
                output_name=f"{pptx_files[0].stem}_extracted",
                options={"operation": "extract", "pages": self.pages_edit.text().strip() or "1"},
            )
        )
        self.status_label.setText(f"已提交提取任务（页码：{self.pages_edit.text().strip() or '1'}）")
        return rec
