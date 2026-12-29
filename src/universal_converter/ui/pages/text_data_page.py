"""文本与结构化数据转换中心（TXT / MD / HTML / JSON / XML / YAML / CSV / SQL）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.text_data_engine import (
    SUPPORTED_ENCODINGS,
    SUPPORTED_SQL_DIALECTS,
    TextDataEnginePlugin,
)
from universal_converter.services.settings_service import SettingsService


class TextDataPage(QWidget):
    """文本与结构化数据专页：编码识别互转、JSON/XML/YAML 校验与格式化、SQL 方言导出。"""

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

        title = QLabel("文本与数据中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持 TXT / MD / HTML / JSON / XML / YAML / CSV / SQL 互转、语法校验、多编码转换与 SQL 方言导出")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        bar = QFrame()
        bar.setProperty("card", True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(8)

        self.add_btn = QPushButton("选择文件...")
        self.add_btn.clicked.connect(self._choose_files)
        bl.addWidget(self.add_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.clicked.connect(self.clear_all)
        bl.addWidget(self.clear_btn)

        bl.addStretch(1)
        bl.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        for fmt in ("json", "xml", "yaml", "html", "md", "txt", "csv", "sql"):
            self.target_combo.addItem(fmt.upper(), fmt)
        bl.addWidget(self.target_combo)

        bl.addWidget(QLabel("目标编码："))
        self.encoding_combo = QComboBox()
        for enc in SUPPORTED_ENCODINGS:
            self.encoding_combo.addItem(enc.upper(), enc)
        bl.addWidget(self.encoding_combo)

        bl.addWidget(QLabel("SQL 方言："))
        self.dialect_combo = QComboBox()
        for d in SUPPORTED_SQL_DIALECTS:
            self.dialect_combo.addItem(d.upper(), d)
        bl.addWidget(self.dialect_combo)

        self.convert_btn = QPushButton("开始转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self.start_conversion)
        bl.addWidget(self.convert_btn)
        layout.addWidget(bar)

        # 二级参数栏
        opt_bar = QFrame()
        opt_bar.setProperty("card", True)
        ol = QHBoxLayout(opt_bar)
        ol.setContentsMargins(14, 8, 14, 8)
        ol.setSpacing(12)

        ol.addWidget(QLabel("JSON 缩进："))
        self.indent_spin = QSpinBox()
        self.indent_spin.setRange(0, 8)
        self.indent_spin.setValue(2)
        ol.addWidget(self.indent_spin)

        self.minify_cb = QCheckBox("压缩 JSON 为单行")
        ol.addWidget(self.minify_cb)

        ol.addWidget(QLabel("SQL 表名："))
        self.table_name_edit = QLineEdit()
        self.table_name_edit.setPlaceholderText("留空默认使用源文件名")
        self.table_name_edit.setFixedWidth(180)
        ol.addWidget(self.table_name_edit)
        ol.addStretch(1)
        layout.addWidget(opt_bar)

        body = QHBoxLayout()
        body.setSpacing(14)

        left = QFrame()
        left.setProperty("card", True)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.addWidget(QLabel("待处理文本与数据文件"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.file_list, 1)

        right = QFrame()
        right.setProperty("card", True)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        self.meta_label = QLabel("请选择文件以查看字符编码、行数与语法校验状态")
        self.meta_label.setWordWrap(True)
        rl.addWidget(self.meta_label)

        self.preview_edit = QPlainTextEdit()
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setPlaceholderText("文件内容预览...")
        rl.addWidget(self.preview_edit, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setProperty("muted", True)
        rl.addWidget(self.status_label)

        body.addWidget(left, 2)
        body.addWidget(right, 3)
        layout.addLayout(body, 1)

    def _choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择文本或结构化数据文件",
            "",
            "文本与数据 (*.txt *.md *.html *.json *.xml *.yaml *.yml *.csv *.tsv);;所有文件 (*.*)",
        )
        if files:
            self.load_files([Path(f) for f in files])

    def load_files(self, paths: list[Path]) -> None:
        for p in paths:
            if p.exists() and p not in self._files:
                self._files.append(p)
                self.file_list.addItem(f"{p.name} ({p.suffix.lstrip('.').upper()})")
        self.convert_btn.setEnabled(len(self._files) > 0)
        if self._files and self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def clear_all(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self.preview_edit.clear()
        self.meta_label.setText("请选择文件以查看字符编码、行数与语法校验状态")
        self.convert_btn.setEnabled(False)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        try:
            info = TextDataEnginePlugin.preview_text_data(path)
            status_tag = "✓ 语法正常" if info["valid_syntax"] else f"✗ {info['syntax_message']}"
            self.meta_label.setText(
                f"编码：{info['encoding'].upper()} | 行数：{info['line_count']} | "
                f"字符数：{info['char_count']} | {status_tag}"
            )
            self.preview_edit.setPlainText(info["preview"])
        except Exception as exc:
            self.meta_label.setText(f"预览失败：{exc}")

    def start_conversion(self) -> list[TaskRecord]:
        if not self._files:
            return []
        target = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.output_dir)
        opts = {
            "source_encoding": "auto",
            "target_encoding": str(self.encoding_combo.currentData()),
            "indent": self.indent_spin.value(),
            "minify": self.minify_cb.isChecked(),
            "sql_dialect": str(self.dialect_combo.currentData()),
            "table_name": self.table_name_edit.text().strip(),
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
        self.status_label.setText(f"已提交 {len(records)} 个文本与数据转换任务 → {target.upper()}")
        return records
