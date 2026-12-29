"""专业数据中心页：Parquet / Feather / Avro / ORC / SQLite / TOML / INI 与 CSV / JSON / YAML 互转及 SQLite 表预览。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskType
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.pro_data_engine import ProDataEnginePlugin
from universal_converter.services.settings_service import SettingsService


class ProDataPage(QWidget):
    """专业结构化数据、列式格式与 SQLite 工作台。"""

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
        self._current_file: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("专业数据与列式存储中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "支持 Parquet / Feather / Avro / ORC / SQLite / TOML / INI 与 CSV / TSV / JSON / YAML 互转，内置嵌套 JSON 展开策略与 SQLite 安全表预览"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧：数据文件加载与 SQLite/数据预览
        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        top_row = QHBoxLayout()
        self.pick_btn = QPushButton("选择专业数据文件")
        self.pick_btn.setProperty("primary", True)
        self.pick_btn.clicked.connect(self._browse_file)
        self.file_label = QLabel("未选择文件")
        self.file_label.setProperty("muted", True)
        top_row.addWidget(self.pick_btn)
        top_row.addWidget(self.file_label, 1)
        l_layout.addLayout(top_row)

        sql_row = QHBoxLayout()
        sql_row.addWidget(QLabel("SQLite 表选择："))
        self.sqlite_table_combo = QComboBox()
        self.sqlite_table_combo.currentTextChanged.connect(self._preview_sqlite_table)
        sql_row.addWidget(self.sqlite_table_combo, 1)
        l_layout.addLayout(sql_row)

        self.preview_table = QTableWidget(0, 0)
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        l_layout.addWidget(self.preview_table, 1)

        body.addWidget(left_card, 3)

        # 右侧：转换参数
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        r_title = QLabel("专业数据转换参数")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        form = QFormLayout()
        form.setSpacing(10)

        self.target_combo = QComboBox()
        for fmt in ["parquet", "feather", "avro", "orc", "sqlite", "csv", "tsv", "json", "yaml", "toml", "ini"]:
            self.target_combo.addItem(fmt.upper(), fmt)
        form.addRow("目标格式：", self.target_combo)

        self.nested_combo = QComboBox()
        self.nested_combo.addItem("自动展开嵌套字典（flatten）", "flatten")
        self.nested_combo.addItem("嵌套对象序列化为 JSON 字符串", "json_string")
        self.nested_combo.addItem("保留原始嵌套结构（keep）", "keep")
        form.addRow("嵌套 JSON 策略：", self.nested_combo)

        self.table_name_input = QLineEdit("data")
        form.addRow("SQLite 目标表名：", self.table_name_input)

        self.if_exists_combo = QComboBox()
        self.if_exists_combo.addItem("替换同名表（replace）", "replace")
        self.if_exists_combo.addItem("追加写入（append）", "append")
        self.if_exists_combo.addItem("同名报错（fail）", "fail")
        form.addRow("SQLite 写入策略：", self.if_exists_combo)

        r_layout.addLayout(form)
        r_layout.addStretch(1)

        self.start_btn = QPushButton("开始专业数据转换")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_conversion)
        r_layout.addWidget(self.start_btn)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "选择数据或配置文件",
            "",
            "专业数据 (*.parquet *.feather *.avro *.orc *.sqlite *.db *.toml *.ini *.csv *.tsv *.json *.yaml *.yml);;所有文件 (*.*)",
        )
        if path_str:
            self.load_file(Path(path_str))

    def load_file(self, path: Path) -> None:
        self._current_file = path
        self.file_label.setText(str(path))
        self.sqlite_table_combo.clear()
        self.preview_table.setRowCount(0)
        self.preview_table.setColumnCount(0)

        if path.suffix.lower() in {".sqlite", ".db"}:
            try:
                tables = ProDataEnginePlugin.list_sqlite_tables(path)
                for tbl in tables:
                    self.sqlite_table_combo.addItem(tbl)
                if tables:
                    self._preview_sqlite_table(tables[0])
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "SQLite 读取失败", str(exc))

    def _preview_sqlite_table(self, table_name: str) -> None:
        if not self._current_file or not table_name:
            return
        try:
            preview = ProDataEnginePlugin.preview_sqlite_table(self._current_file, table_name, limit=25)
            cols = preview["columns"]
            rows = preview["rows"]
            self.preview_table.setColumnCount(len(cols))
            self.preview_table.setHorizontalHeaderLabels(cols)
            self.preview_table.setRowCount(len(rows))
            for r_idx, row in enumerate(rows):
                for c_idx, val in enumerate(row):
                    self.preview_table.setItem(r_idx, c_idx, QTableWidgetItem("" if val is None else str(val)))
        except Exception as exc:  # noqa: BLE001
            self.file_label.setText(f"{self._current_file.name}（预览失败：{exc}）")

    def start_conversion(self) -> str | None:
        if self._current_file is None:
            QMessageBox.information(self, "提示", "请先选择一个专业数据文件。")
            return None
        target_fmt = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.default_output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        options = {
            "nested_strategy": str(self.nested_combo.currentData()),
            "table_name": self.sqlite_table_combo.currentText() or self.table_name_input.text().strip() or "data",
            "if_exists": str(self.if_exists_combo.currentData()),
        }
        req = ConversionRequest(
            input_path=self._current_file,
            target_format=target_fmt,
            output_dir=out_dir,
            options=options,
            conflict_policy=self._settings_service.settings.conflict_policy,
            task_type=TaskType.PRO_DATA,
        )
        record = self._task_manager.submit(req)
        QMessageBox.information(self, "已提交", f"已提交专业数据转换任务（{self._current_file.name} → {target_fmt.upper()}）。")
        return record.task_id
