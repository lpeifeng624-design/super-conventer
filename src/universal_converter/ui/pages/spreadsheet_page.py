"""表格转换中心（XLS / XLSX / CSV / TSV / ODS / ET / JSON ↔ PDF 与工作表拆分合并）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.spreadsheet_engine import SpreadsheetEnginePlugin
from universal_converter.services.settings_service import SettingsService


class SpreadsheetPage(QWidget):
    """电子表格专页：工作表预览、编码与公式导出策略、批量互转及拆分合并。"""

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

        title = QLabel("表格处理中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持 XLS / XLSX / CSV / TSV / ODS / ET / JSON / PDF 互转、工作表预览与多表拆分合并")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        bar = QFrame()
        bar.setProperty("card", True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(8)

        self.add_btn = QPushButton("选择表格...")
        self.add_btn.clicked.connect(self._choose_files)
        bl.addWidget(self.add_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_all)
        bl.addWidget(self.clear_btn)

        bl.addStretch(1)
        bl.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        for fmt in ("xlsx", "csv", "tsv", "ods", "xls", "pdf", "json"):
            self.target_combo.addItem(fmt.upper(), fmt)
        bl.addWidget(self.target_combo)

        bl.addWidget(QLabel("工作表："))
        self.sheet_strategy_combo = QComboBox()
        self.sheet_strategy_combo.addItem("仅当前工作表", "active")
        self.sheet_strategy_combo.addItem("导出全部工作表", "all_sheets")
        bl.addWidget(self.sheet_strategy_combo)

        bl.addWidget(QLabel("公式策略："))
        self.formula_combo = QComboBox()
        self.formula_combo.addItem("保留计算结果", "cached_value")
        self.formula_combo.addItem("保留公式文本", "formula_text")
        bl.addWidget(self.formula_combo)

        bl.addWidget(QLabel("编码："))
        self.encoding_combo = QComboBox()
        for enc in ("utf-8-sig", "utf-8", "gbk"):
            self.encoding_combo.addItem(enc.upper(), enc)
        bl.addWidget(self.encoding_combo)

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
        ll.addWidget(QLabel("已添加表格"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.file_list, 1)

        ops = QHBoxLayout()
        self.merge_btn = QPushButton("合并 Excel / CSV")
        self.merge_btn.setEnabled(False)
        self.merge_btn.clicked.connect(self.merge_spreadsheets)
        ops.addWidget(self.merge_btn)

        self.split_btn = QPushButton("拆分多工作表")
        self.split_btn.setEnabled(False)
        self.split_btn.clicked.connect(self.split_sheets)
        ops.addWidget(self.split_btn)
        ll.addLayout(ops)

        right = QFrame()
        right.setProperty("card", True)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)

        sheet_row = QHBoxLayout()
        self.info_label = QLabel("请选择表格以预览前 30 行数据")
        sheet_row.addWidget(self.info_label, 1)
        sheet_row.addWidget(QLabel("预览工作表："))
        self.sheet_combo = QComboBox()
        self.sheet_combo.currentTextChanged.connect(self._reload_preview)
        sheet_row.addWidget(self.sheet_combo)
        rl.addLayout(sheet_row)

        self.preview_table = QTableWidget(0, 0)
        rl.addWidget(self.preview_table, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setProperty("muted", True)
        rl.addWidget(self.status_label)

        body.addWidget(left, 2)
        body.addWidget(right, 4)
        layout.addLayout(body, 1)

    def _choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择电子表格文件",
            "",
            "电子表格 (*.xlsx *.xls *.csv *.tsv *.ods *.et *.json);;所有文件 (*.*)",
        )
        if files:
            self.load_spreadsheets([Path(f) for f in files])

    def load_spreadsheets(self, paths: list[Path]) -> None:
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
        self.sheet_combo.clear()
        self.preview_table.setRowCount(0)
        self.preview_table.setColumnCount(0)
        self.info_label.setText("请选择表格以预览前 30 行数据")
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        self.convert_btn.setEnabled(len(self._files) > 0)
        self.merge_btn.setEnabled(len(self._files) >= 2)
        self.split_btn.setEnabled(any(f.suffix.lower() == ".xlsx" for f in self._files))

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        self._load_preview(self._files[row], sheet_name=None)

    def _reload_preview(self, sheet_name: str) -> None:
        row = self.file_list.currentRow()
        if row < 0 or row >= len(self._files) or not sheet_name:
            return
        self._load_preview(self._files[row], sheet_name=sheet_name)

    def _load_preview(self, path: Path, sheet_name: str | None) -> None:
        try:
            data = SpreadsheetEnginePlugin.preview_table(path, sheet_name=sheet_name, max_rows=30)
        except Exception as exc:
            self.info_label.setText(f"预览失败：{exc}")
            return
        sheets = data.get("sheets") or []
        if sheet_name is None:
            self.sheet_combo.blockSignals(True)
            self.sheet_combo.clear()
            for s in sheets:
                self.sheet_combo.addItem(s)
            self.sheet_combo.blockSignals(False)

        rows = data.get("rows") or []
        max_cols = max((len(r) for r in rows), default=0)
        self.preview_table.setRowCount(len(rows))
        self.preview_table.setColumnCount(max_cols)
        for r_idx, row_vals in enumerate(rows):
            for c_idx, val in enumerate(row_vals):
                self.preview_table.setItem(r_idx, c_idx, QTableWidgetItem(str(val)))
        self.info_label.setText(
            f"{path.name} | 编码：{data.get('encoding', '-')} | 工作表数：{len(sheets)} | 预览行数：{len(rows)}"
        )

    def start_conversion(self) -> list[TaskRecord]:
        if not self._files:
            return []
        target = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.output_dir)
        opts = {
            "sheet_strategy": str(self.sheet_strategy_combo.currentData()),
            "formula_mode": str(self.formula_combo.currentData()),
            "encoding": str(self.encoding_combo.currentData()),
        }
        if self.sheet_combo.currentText():
            opts["sheet_name"] = self.sheet_combo.currentText()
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
        self.status_label.setText(f"已提交 {len(records)} 个表格转换任务 → {target.upper()}")
        return records

    def merge_spreadsheets(self) -> TaskRecord | None:
        if len(self._files) < 2:
            QMessageBox.information(self, "提示", "合并表格至少需要 2 个文件。")
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        first = self._files[0]
        if first.suffix.lower() == ".csv":
            op, target = "merge_csv", "csv"
        else:
            op, target = "merge_excel", "xlsx"
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=first,
                extra_inputs=self._files[1:],
                target_format=target,
                output_dir=out_dir,
                output_name="merged_table",
                options={"operation": op, "encoding": str(self.encoding_combo.currentData())},
            )
        )
        self.status_label.setText(f"已提交表格合并任务（{op}）")
        return rec

    def split_sheets(self) -> TaskRecord | None:
        xlsx_files = [f for f in self._files if f.suffix.lower() == ".xlsx"]
        if not xlsx_files:
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=xlsx_files[0],
                target_format="xlsx",
                output_dir=out_dir,
                options={"operation": "split_sheets"},
            )
        )
        self.status_label.setText(f"已提交工作表拆分任务：{xlsx_files[0].name}")
        return rec
