"""批量处理页：多文件/文件夹导入、自动分类、批量压缩、批量 PDF 转图、批量 OCR 与失败隔离。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConversionRequest
from universal_converter.core.task_manager import TaskManager
from universal_converter.services.batch_rules_service import BatchRulesService
from universal_converter.services.settings_service import SettingsService

_CATEGORY_LABEL = {
    "image": "图片",
    "pdf": "PDF",
    "document": "文档",
    "text": "文本",
    "spreadsheet": "表格",
    "presentation": "演示文稿",
    "other": "其他",
}


class BatchPage(QWidget):
    """多文件与文件夹批量转换管理页。"""

    batch_submitted = Signal(int)  # count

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
        self._rules_service = BatchRulesService()
        # (path, detected_fmt, category, note)
        self._items: list[tuple[Path, str, str, str]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("批量处理中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持多文件与整目录导入、自动识别与分类；单文件异常自动隔离，支持一键批量 OCR 与失败重试")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        toolbar = QFrame()
        toolbar.setProperty("card", True)
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(14, 10, 14, 10)
        tb.setSpacing(8)

        self.add_btn = QPushButton("添加文件...")
        self.add_btn.clicked.connect(self._choose_files)
        tb.addWidget(self.add_btn)

        self.add_folder_btn = QPushButton("导入文件夹...")
        self.add_folder_btn.clicked.connect(self._choose_folder)
        tb.addWidget(self.add_folder_btn)

        self.remove_btn = QPushButton("移除选中")
        self.remove_btn.clicked.connect(self._remove_selected)
        tb.addWidget(self.remove_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_all)
        tb.addWidget(self.clear_btn)

        tb.addStretch(1)

        tb.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        for fmt in ("pdf", "docx", "xlsx", "csv", "pptx", "html", "md", "txt", "json", "xml", "yaml", "png", "jpg", "webp", "avif", "bmp", "tiff"):
            self.target_combo.addItem(fmt.upper(), fmt)
        tb.addWidget(self.target_combo)

        tb.addWidget(QLabel("质量："))
        self.quality_spin = QSpinBox()
        self.quality_spin.setRange(1, 100)
        self.quality_spin.setValue(self._settings_service.settings.default_image_quality)
        self.quality_spin.setSuffix("%")
        tb.addWidget(self.quality_spin)

        tb.addWidget(QLabel("DPI："))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 600)
        self.dpi_spin.setValue(150)
        tb.addWidget(self.dpi_spin)

        self.batch_ocr_btn = QPushButton("批量 OCR → TXT")
        self.batch_ocr_btn.setEnabled(False)
        self.batch_ocr_btn.clicked.connect(self.submit_batch_ocr)
        tb.addWidget(self.batch_ocr_btn)

        self.run_btn = QPushButton("开始批量转换")
        self.run_btn.setProperty("primary", True)
        self.run_btn.setEnabled(False)
        self.run_btn.clicked.connect(self.submit_all)
        tb.addWidget(self.run_btn)

        layout.addWidget(toolbar)

        preset_bar = QFrame()
        preset_bar.setProperty("card", True)
        pb = QHBoxLayout(preset_bar)
        pb.setContentsMargins(14, 8, 14, 8)
        pb.setSpacing(8)
        pb.addWidget(QLabel("规则方案："))
        self.preset_combo = QComboBox()
        for preset in self._rules_service.list_presets():
            self.preset_combo.addItem(preset.name, preset.rule_id)
        pb.addWidget(self.preset_combo, 1)
        self.apply_preset_btn = QPushButton("应用预设")
        self.apply_preset_btn.clicked.connect(self.apply_selected_preset)
        pb.addWidget(self.apply_preset_btn)
        self.preflight_btn = QPushButton("转换前预检")
        self.preflight_btn.clicked.connect(self.run_preflight_check)
        pb.addWidget(self.preflight_btn)
        layout.addWidget(preset_bar)

        self.summary_label = QLabel("当前列表为空")
        self.summary_label.setProperty("muted", True)
        layout.addWidget(self.summary_label)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["文件名", "自动分类", "识别格式", "路径", "识别备注"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

    def _choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "添加批量转换文件",
            str(Path.home()),
            "支持的文件 (*.png *.jpg *.jpeg *.webp *.avif *.bmp *.gif *.tiff *.tif *.ico *.heic *.svg *.pdf *.docx *.txt);;所有文件 (*.*)",
        )
        if paths:
            self.add_files([Path(p) for p in paths])

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择要递归导入的文件夹", str(Path.home()))
        if folder:
            self.add_folder(Path(folder))

    def add_folder(self, folder: Path) -> int:
        """递归导入目录中的支持文件并自动分类。"""
        supported_exts = {
            ".png", ".jpg", ".jpeg", ".webp", ".avif", ".bmp", ".gif",
            ".tiff", ".tif", ".ico", ".heic", ".heif", ".svg", ".pdf", ".docx", ".txt",
        }
        discovered = [
            p for p in sorted(folder.rglob("*"))
            if p.is_file() and p.suffix.lower() in supported_exts
        ]
        before = len(self._items)
        self.add_files(discovered)
        return len(self._items) - before

    def add_files(self, paths: list[Path]) -> None:
        existing = {p.resolve() for p, _, _, _ in self._items}
        for path in paths:
            resolved = path.expanduser().resolve()
            if resolved in existing or not resolved.is_file():
                continue
            try:
                info = self._dispatcher.inspect_file(resolved)
                fmt = info.detected_format
                cat = _CATEGORY_LABEL.get(info.category, "其他")
                note = info.warning or "魔数校验通过"
            except ConversionError as exc:
                fmt = "unknown"
                cat = "未识别"
                note = exc.message
            self._items.append((resolved, fmt, cat, note))
            existing.add(resolved)
        self._render_table()

    def _render_table(self) -> None:
        self.table.setRowCount(0)
        cat_counts: dict[str, int] = {}
        for path, fmt, cat, note in self._items:
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(path.name))
            cat_item = QTableWidgetItem(cat)
            cat_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, cat_item)
            fmt_item = QTableWidgetItem(fmt.upper())
            fmt_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 2, fmt_item)
            self.table.setItem(row, 3, QTableWidgetItem(str(path)))
            self.table.setItem(row, 4, QTableWidgetItem(note))

        has_items = len(self._items) > 0
        self.run_btn.setEnabled(has_items)
        self.batch_ocr_btn.setEnabled(has_items)
        if has_items:
            breakdown = " · ".join(f"{k} {v} 个" for k, v in cat_counts.items())
            self.summary_label.setText(f"共 {len(self._items)} 个文件（{breakdown}）")
        else:
            self.summary_label.setText("当前列表为空")

    def _remove_selected(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._items):
                self._items.pop(row)
        self._render_table()

    def clear_all(self) -> None:
        self._items.clear()
        self._render_table()

    def submit_all(self) -> int:
        if not self._items:
            return 0
        target = str(self.target_combo.currentData())
        settings = self._settings_service.settings
        out_dir = settings.resolved_output_dir()
        policy = settings.get_conflict_policy()
        options = {
            "quality": self.quality_spin.value(),
            "dpi": self.dpi_spin.value(),
        }

        requests = [
            ConversionRequest(
                input_path=path,
                source_format=fmt if fmt != "unknown" else None,
                target_format=target,
                output_dir=out_dir,
                options=dict(options),
                conflict_policy=policy,
            )
            for path, fmt, _, _ in self._items
        ]
        submitted, rejected = self._task_manager.submit_batch(requests)
        if rejected:
            msg = "\n".join(f"• {r.input_path.name}：{err}" for r, err in rejected)
            QMessageBox.warning(self, "部分文件未提交", msg)
        if submitted:
            self.batch_submitted.emit(len(submitted))
        return len(submitted)

    def submit_batch_ocr(self) -> int:
        """对当前列表中的所有图片与 PDF 执行批量离线 OCR 并导出 TXT。"""
        if not self._items:
            return 0
        settings = self._settings_service.settings
        out_dir = settings.resolved_output_dir()
        policy = settings.get_conflict_policy()
        requests = [
            ConversionRequest(
                input_path=path,
                source_format=fmt if fmt != "unknown" else None,
                target_format="txt",
                output_dir=out_dir,
                output_name=f"{path.stem}_ocr",
                options={"engine": "ocr_engine", "operation": "ocr", "dpi": 200},
                conflict_policy=policy,
            )
            for path, fmt, _, _ in self._items
        ]
        submitted, rejected = self._task_manager.submit_batch(requests)
        if rejected:
            msg = "\n".join(f"• {r.input_path.name}：{err}" for r, err in rejected)
            QMessageBox.warning(self, "部分 OCR 任务未提交", msg)
        if submitted:
            self.batch_submitted.emit(len(submitted))
        return len(submitted)

    def apply_selected_preset(self) -> None:
        rule_id = str(self.preset_combo.currentData() or "")
        preset = self._rules_service.get_preset(rule_id)
        if not preset:
            return
        idx = self.target_combo.findData(preset.target_format)
        if idx >= 0:
            self.target_combo.setCurrentIndex(idx)
        else:
            self.target_combo.addItem(preset.target_format.upper(), preset.target_format)
            self.target_combo.setCurrentIndex(self.target_combo.count() - 1)
        if "quality" in preset.options:
            self.quality_spin.setValue(int(preset.options["quality"]))

    def run_preflight_check(self) -> tuple[int, int]:
        target = str(self.target_combo.currentData())
        pf = self._rules_service.preflight_check(
            self._dispatcher, [p for p, _, _, _ in self._items], target
        )
        self.summary_label.setText(
            f"预检完成：可转换 {len(pf.compatible)} 个，不兼容/跳过 {len(pf.incompatible)} 个（目标 {target.upper()}）"
        )
        return len(pf.compatible), len(pf.incompatible)
