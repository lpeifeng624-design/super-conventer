"""转换历史页：读取本地 SQLite 持久化转换记录，支持状态筛选与清空。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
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

from universal_converter.core.models import TaskStatus
from universal_converter.services.history_service import HistoryService


class HistoryPage(QWidget):
    """本地转换历史查询页面。"""

    def __init__(self, history_service: HistoryService, parent=None) -> None:
        super().__init__(parent)
        self._history_service = history_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("转换历史")
        title.setProperty("heading", "h1")
        subtitle = QLabel("所有记录仅保存在本机 SQLite 数据库中，绝不上传至外部服务器")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        toolbar = QFrame()
        toolbar.setProperty("card", True)
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(16, 10, 16, 10)
        tb.setSpacing(10)

        tb.addWidget(QLabel("状态筛选："))
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部记录", "all")
        self.filter_combo.addItem("已完成", TaskStatus.COMPLETED.value)
        self.filter_combo.addItem("失败", TaskStatus.FAILED.value)
        self.filter_combo.addItem("已取消", TaskStatus.CANCELLED.value)
        self.filter_combo.currentIndexChanged.connect(self.refresh)
        tb.addWidget(self.filter_combo)

        tb.addStretch(1)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh)
        tb.addWidget(self.refresh_btn)

        self.clear_btn = QPushButton("清空历史")
        self.clear_btn.setProperty("danger", True)
        self.clear_btn.clicked.connect(self._clear_history)
        tb.addWidget(self.clear_btn)

        layout.addWidget(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["时间", "源文件", "转换", "状态", "耗时 / 体积", "结果 / 详情"])
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.refresh()

    def refresh(self) -> None:
        status_filter = self.filter_combo.currentData()
        entries = self._history_service.list_entries(status_filter=status_filter)
        self.table.setRowCount(0)
        for entry in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(entry.created_at))
            self.table.setItem(row, 1, QTableWidgetItem(Path(entry.input_path).name))

            route_item = QTableWidgetItem(
                f"{entry.source_format.upper()} → {entry.target_format.upper()}"
            )
            route_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 2, route_item)

            try:
                status_label = TaskStatus(entry.status).label_zh
            except ValueError:
                status_label = entry.status
            status_item = QTableWidgetItem(status_label)
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 3, status_item)

            size_text = (
                f"{entry.elapsed_seconds:.2f}s | "
                f"{entry.input_size_bytes / 1024:.1f}KB → {entry.output_size_bytes / 1024:.1f}KB"
                if entry.output_size_bytes > 0
                else f"{entry.elapsed_seconds:.2f}s"
            )
            self.table.setItem(row, 4, QTableWidgetItem(size_text))
            detail = entry.output_path if entry.output_path else entry.message
            detail_item = QTableWidgetItem(detail)
            detail_item.setToolTip(f"{entry.message}\n{entry.output_path}")
            self.table.setItem(row, 5, detail_item)

    def _clear_history(self) -> None:
        self._history_service.clear()
        self.refresh()
