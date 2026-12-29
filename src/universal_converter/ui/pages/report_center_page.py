"""测试报告与失败诊断中心页面：展示真实兼容性测试统计、多维度筛选、结构化失败诊断与 HTML/CSV/JSON 导出。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter.services.report_center_service import ReportCenterService


class ReportCenterPage(QWidget):
    """第 21 个核心页面：测试报告与失败诊断中心。"""

    def __init__(self, report_service: ReportCenterService, parent=None) -> None:
        super().__init__(parent)
        self._service = report_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("测试报告与失败诊断中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("仅基于真实文件转换与质量校验记录统计，绝不将未测组合计入通过率；支持按格式/引擎/状态筛选及导出")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # KPI 统计栏
        kpi_bar = QFrame()
        kpi_bar.setProperty("card", True)
        kpi_layout = QHBoxLayout(kpi_bar)
        kpi_layout.setContentsMargins(14, 12, 14, 12)
        kpi_layout.setSpacing(16)
        self._kpi_labels: dict[str, QLabel] = {}
        for key, caption in (
            ("tested_format_count", "实测格式数"),
            ("positive_ratio", "正向通过组合"),
            ("positive_pass_rate_pct", "正向通过率"),
            ("quality_pass_rate_pct", "质量校验通过率"),
            ("avg_elapsed_seconds", "平均转换耗时"),
            ("negative_ratio", "负向安全拦截"),
        ):
            box = QVBoxLayout()
            val_lbl = QLabel("-")
            val_lbl.setProperty("heading", "h2")
            cap_lbl = QLabel(caption)
            cap_lbl.setProperty("muted", True)
            box.addWidget(val_lbl)
            box.addWidget(cap_lbl)
            kpi_layout.addLayout(box)
            self._kpi_labels[key] = val_lbl
        kpi_layout.addStretch(1)
        layout.addWidget(kpi_bar)

        # 筛选与导出工具栏
        toolbar = QFrame()
        toolbar.setProperty("card", True)
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(14, 10, 14, 10)
        tb.setSpacing(8)

        tb.addWidget(QLabel("格式筛选："))
        self.format_filter = QLineEdit()
        self.format_filter.setPlaceholderText("如 png / pdf / mp4")
        self.format_filter.setMaximumWidth(150)
        self.format_filter.textChanged.connect(self._render_matrix_table)
        tb.addWidget(self.format_filter)

        tb.addWidget(QLabel("状态："))
        self.status_combo = QComboBox()
        for label, val in (("全部", "all"), ("通过", "passed"), ("部分通过", "partial"), ("失败", "failed"), ("预期拦截", "expected_blocked")):
            self.status_combo.addItem(label, val)
        self.status_combo.currentIndexChanged.connect(self._render_matrix_table)
        tb.addWidget(self.status_combo)

        tb.addStretch(1)

        self.refresh_btn = QPushButton("刷新报告")
        self.refresh_btn.clicked.connect(self.refresh)
        tb.addWidget(self.refresh_btn)

        self.export_html_btn = QPushButton("导出 HTML")
        self.export_html_btn.clicked.connect(lambda: self._export("html"))
        tb.addWidget(self.export_html_btn)

        self.export_csv_btn = QPushButton("导出 CSV")
        self.export_csv_btn.clicked.connect(lambda: self._export("csv"))
        tb.addWidget(self.export_csv_btn)

        self.export_json_btn = QPushButton("导出 JSON")
        self.export_json_btn.setProperty("primary", True)
        self.export_json_btn.clicked.connect(lambda: self._export("json"))
        tb.addWidget(self.export_json_btn)

        layout.addWidget(toolbar)

        # 双标签页：矩阵测试结果 + 失败诊断中心
        self.tabs = QTabWidget()

        self.matrix_table = QTableWidget(0, 7)
        self.matrix_table.setHorizontalHeaderLabels(["用例 ID", "源 → 目标", "引擎", "状态", "质量分", "耗时 (s)", "诊断码 / 备注"])
        self.matrix_table.setAlternatingRowColors(True)
        self.matrix_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.matrix_table.verticalHeader().setVisible(False)
        mh = self.matrix_table.horizontalHeader()
        for idx in range(6):
            mh.setSectionResizeMode(idx, QHeaderView.ResizeMode.ResizeToContents)
        mh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.matrix_table, "全格式兼容性矩阵结果")

        self.diag_table = QTableWidget(0, 6)
        self.diag_table.setHorizontalHeaderLabels(["标准错误码", "分类", "格式组合", "引擎", "可重试", "关键错误与建议"])
        self.diag_table.setAlternatingRowColors(True)
        self.diag_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.diag_table.verticalHeader().setVisible(False)
        dh = self.diag_table.horizontalHeader()
        for idx in range(5):
            dh.setSectionResizeMode(idx, QHeaderView.ResizeMode.ResizeToContents)
        dh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.diag_table, "失败自动诊断中心")

        layout.addWidget(self.tabs, 1)
        self.refresh()

    def refresh(self) -> None:
        m = self._service.get_summary_metrics()
        self._kpi_labels["tested_format_count"].setText(str(m["tested_format_count"]))
        self._kpi_labels["positive_ratio"].setText(f"{m['positive_passed']}/{m['positive_total']}")
        self._kpi_labels["positive_pass_rate_pct"].setText(f"{m['positive_pass_rate_pct']}%")
        self._kpi_labels["quality_pass_rate_pct"].setText(f"{m['quality_pass_rate_pct']}%")
        self._kpi_labels["avg_elapsed_seconds"].setText(f"{m['avg_elapsed_seconds']:.3f}s")
        self._kpi_labels["negative_ratio"].setText(f"{m['negative_blocked']}/{m['negative_total']}")
        self._render_matrix_table()
        self._render_diag_table()

    def _render_matrix_table(self) -> None:
        rows = self._service.filter_matrix_records(
            format_query=self.format_filter.text(),
            status=str(self.status_combo.currentData() or "all"),
        )
        self.matrix_table.setRowCount(0)
        for r in rows:
            idx = self.matrix_table.rowCount()
            self.matrix_table.insertRow(idx)
            self.matrix_table.setItem(idx, 0, QTableWidgetItem(str(r.get("case_id", ""))))
            pair = f"{str(r.get('source_format', '')).upper()} → {str(r.get('target_format', '')).upper()}"
            self.matrix_table.setItem(idx, 1, QTableWidgetItem(pair))
            eng = ", ".join(r.get("engine_chain", [])) or "dispatcher"
            self.matrix_table.setItem(idx, 2, QTableWidgetItem(eng))
            self.matrix_table.setItem(idx, 3, QTableWidgetItem(str(r.get("status", ""))))
            self.matrix_table.setItem(idx, 4, QTableWidgetItem(str(r.get("quality_score", 0.0))))
            self.matrix_table.setItem(idx, 5, QTableWidgetItem(f"{r.get('elapsed_seconds', 0.0):.3f}"))
            note = r.get("error_code") or ("; ".join(r.get("attribute_losses", [])) or "校验通过")
            self.matrix_table.setItem(idx, 6, QTableWidgetItem(str(note)))

    def _render_diag_table(self) -> None:
        items = self._service.list_failure_diagnostics()
        self.diag_table.setRowCount(0)
        for d in items:
            idx = self.diag_table.rowCount()
            self.diag_table.insertRow(idx)
            self.diag_table.setItem(idx, 0, QTableWidgetItem(str(d.get("error_code", ""))))
            self.diag_table.setItem(idx, 1, QTableWidgetItem(str(d.get("category_zh", ""))))
            pair = f"{str(d.get('source_format', '')).upper()} → {str(d.get('target_format', '')).upper()}"
            self.diag_table.setItem(idx, 2, QTableWidgetItem(pair))
            self.diag_table.setItem(idx, 3, QTableWidgetItem(str(d.get("engine_id", ""))))
            self.diag_table.setItem(idx, 4, QTableWidgetItem("是" if d.get("retryable") else "否"))
            detail = f"{d.get('key_message', '')} | 建议：{'; '.join(d.get('user_suggestions', []))}"
            self.diag_table.setItem(idx, 5, QTableWidgetItem(detail))

    def _export(self, fmt: str) -> None:
        ext_map = {"html": "HTML 文件 (*.html)", "csv": "CSV 文件 (*.csv)", "json": "JSON 文件 (*.json)"}
        path_str, _ = QFileDialog.getSaveFileName(
            self, f"导出 {fmt.upper()} 测试报告", str(Path.home() / f"universal_converter_report.{fmt}"), ext_map[fmt]
        )
        if not path_str:
            return
        target = Path(path_str)
        if fmt == "html":
            self._service.export_html(target)
        elif fmt == "csv":
            self._service.export_csv(target)
        else:
            self._service.export_json(target)
        QMessageBox.information(self, "导出成功", f"测试报告已保存至：\n{target}")
