"""格式转换页：源格式/目标格式路径查询、已加载引擎能力矩阵与按格式直接转换。"""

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
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import ConversionError
from universal_converter.core.registry import PluginRegistry


class ConverterPage(QWidget):
    """格式转换路径查询与引擎能力页面。"""

    files_ready_for_home = Signal(list, str)  # list[Path], target_format

    def __init__(
        self,
        registry: PluginRegistry,
        dispatcher: ConversionDispatcher,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._dispatcher = dispatcher

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("格式转换与引擎能力")
        title.setProperty("heading", "h1")
        subtitle = QLabel("选择源格式与目标格式验证真实转换路径，所有路径均由插件调度中心动态计算")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # 路径验证卡片
        picker_card = QFrame()
        picker_card.setProperty("card", True)
        p_layout = QVBoxLayout(picker_card)
        p_layout.setContentsMargins(18, 16, 18, 16)
        p_layout.setSpacing(12)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(QLabel("源格式："))
        self.src_combo = QComboBox()
        self.src_combo.setMinimumWidth(130)
        self.src_combo.currentTextChanged.connect(self._on_source_changed)
        row.addWidget(self.src_combo)

        row.addWidget(QLabel("→ 目标格式："))
        self.dst_combo = QComboBox()
        self.dst_combo.setMinimumWidth(130)
        self.dst_combo.currentTextChanged.connect(self._update_route_preview)
        row.addWidget(self.dst_combo)

        row.addStretch(1)

        self.pick_and_convert_btn = QPushButton("选择文件并前往转换")
        self.pick_and_convert_btn.setProperty("primary", True)
        self.pick_and_convert_btn.clicked.connect(self._pick_files_for_route)
        row.addWidget(self.pick_and_convert_btn)
        p_layout.addLayout(row)

        self.route_info_label = QLabel("")
        self.route_info_label.setProperty("muted", True)
        self.route_info_label.setWordWrap(True)
        p_layout.addWidget(self.route_info_label)

        layout.addWidget(picker_card)

        # 已注册插件矩阵表
        cap_title = QLabel("当前已注册转换引擎")
        cap_title.setProperty("heading", "h2")
        layout.addWidget(cap_title)

        self.plugin_table = QTableWidget(0, 5)
        self.plugin_table.setHorizontalHeaderLabels(["引擎名称", "分类", "状态", "支持输入", "支持输出"])
        self.plugin_table.setAlternatingRowColors(True)
        self.plugin_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.plugin_table.verticalHeader().setVisible(False)
        hdr = self.plugin_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.plugin_table, 1)

        self.refresh_capabilities()

    def refresh_capabilities(self) -> None:
        """从 PluginRegistry 动态刷新引擎表与格式下拉框。"""
        summary = self._registry.get_capability_summary()
        self.plugin_table.setRowCount(0)
        all_inputs: set[str] = set()

        for item in summary:
            row = self.plugin_table.rowCount()
            self.plugin_table.insertRow(row)
            self.plugin_table.setItem(row, 0, QTableWidgetItem(str(item["display_name"])))
            self.plugin_table.setItem(row, 1, QTableWidgetItem(str(item["category"]).upper()))
            status_text = "就绪" if item["available"] else f"未就绪：{item['status_reason']}"
            status_item = QTableWidgetItem(status_text)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.plugin_table.setItem(row, 2, status_item)
            inputs = list(item["inputs"])  # type: ignore[arg-type]
            outputs = list(item["outputs"])  # type: ignore[arg-type]
            all_inputs.update(inputs)
            self.plugin_table.setItem(row, 3, QTableWidgetItem(", ".join(f.upper() for f in inputs)))
            self.plugin_table.setItem(row, 4, QTableWidgetItem(", ".join(f.upper() for f in outputs)))

        self.src_combo.blockSignals(True)
        self.src_combo.clear()
        for fmt in sorted(all_inputs):
            self.src_combo.addItem(fmt.upper(), fmt)
        self.src_combo.blockSignals(False)
        if self.src_combo.count() > 0:
            self._on_source_changed(self.src_combo.currentText())

    def _on_source_changed(self, _text: str) -> None:
        src = self.src_combo.currentData()
        self.dst_combo.blockSignals(True)
        self.dst_combo.clear()
        if src:
            targets = self._dispatcher.get_available_targets(src)
            for dst in targets:
                self.dst_combo.addItem(dst.upper(), dst)
        self.dst_combo.blockSignals(False)
        self._update_route_preview()

    def _update_route_preview(self) -> None:
        src = self.src_combo.currentData()
        dst = self.dst_combo.currentData()
        if not src or not dst:
            self.route_info_label.setText("暂无可用转换路径。")
            self.pick_and_convert_btn.setEnabled(False)
            return
        try:
            plan = self._dispatcher.plan_path(src, dst)
            mode = "直连引擎" if plan.is_direct else f"{len(plan.steps)} 步桥接"
            engines = " → ".join(s.plugin_name for s in plan.steps)
            self.route_info_label.setText(f"转换路径：{plan.route_summary}（{mode}：{engines}）")
            self.pick_and_convert_btn.setEnabled(True)
        except ConversionError as exc:
            self.route_info_label.setText(exc.message)
            self.pick_and_convert_btn.setEnabled(False)

    def _pick_files_for_route(self) -> None:
        src = self.src_combo.currentData()
        dst = self.dst_combo.currentData()
        if not src or not dst:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            f"选择 {src.upper()} 文件转换为 {dst.upper()}",
            str(Path.home()),
            f"{src.upper()} 文件 (*.{src});;所有文件 (*.*)",
        )
        if paths:
            self.files_ready_for_home.emit([Path(p) for p in paths], dst)
