"""实时转换任务队列与状态展示表格组件（支持取消、打开目录与失败重试）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
)

from universal_converter.core.models import TaskRecord, TaskStatus


class TaskQueueTable(QTableWidget):
    """实时任务表格：展示文件、转换路径、进度条、状态、详情及取消/重试/打开目录操作。"""

    cancel_requested = Signal(str)  # task_id
    retry_requested = Signal(str)  # task_id

    COLUMNS = ("源文件", "类型 / 转换路径", "进度", "状态", "详情 / 提示", "操作")

    def __init__(self, parent=None) -> None:
        super().__init__(0, len(self.COLUMNS), parent)
        self.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(42)

        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(2, 130)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(5, 96)

        self._row_by_task_id: dict[str, int] = {}

    def refresh_all(self, records: list[TaskRecord]) -> None:
        self.setRowCount(0)
        self._row_by_task_id.clear()
        for record in records:
            self.upsert_task(record)

    def upsert_task(self, record: TaskRecord) -> None:
        if record.task_id in self._row_by_task_id:
            row = self._row_by_task_id[record.task_id]
        else:
            row = 0
            self.insertRow(row)
            for tid in list(self._row_by_task_id.keys()):
                self._row_by_task_id[tid] += 1
            self._row_by_task_id[record.task_id] = row

        name_item = QTableWidgetItem(record.input_path.name)
        name_item.setToolTip(str(record.input_path))
        self.setItem(row, 0, name_item)

        src_text = record.source_format.upper() if record.source_format else "识别中"
        route_item = QTableWidgetItem(f"[{record.task_type.label_zh}] {src_text} → {record.target_format.upper()}")
        route_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setItem(row, 1, route_item)

        bar = self.cellWidget(row, 2)
        if not isinstance(bar, QProgressBar):
            bar = QProgressBar()
            bar.setRange(0, 100)
            self.setCellWidget(row, 2, bar)
        bar.setValue(record.progress)

        status_item = QTableWidgetItem(record.status.label_zh)
        status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setItem(row, 3, status_item)

        msg_item = QTableWidgetItem(record.message)
        msg_item.setToolTip(record.message)
        self.setItem(row, 4, msg_item)

        self.removeCellWidget(row, 5)
        if record.status in {TaskStatus.PENDING, TaskStatus.RUNNING}:
            btn = QPushButton("取消")
            btn.setProperty("danger", True)
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _checked=False, tid=record.task_id: self.cancel_requested.emit(tid))
            self.setCellWidget(row, 5, btn)
        elif record.status == TaskStatus.COMPLETED and record.result and record.result.primary_output:
            out_dir = record.result.primary_output.parent
            btn = QPushButton("打开目录")
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _checked=False, d=out_dir: self._open_folder(d))
            self.setCellWidget(row, 5, btn)
        elif record.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            btn = QPushButton("重试")
            btn.setFixedHeight(30)
            btn.clicked.connect(lambda _checked=False, tid=record.task_id: self.retry_requested.emit(tid))
            self.setCellWidget(row, 5, btn)
        else:
            self.removeCellWidget(row, 5)
            empty_item = QTableWidgetItem("—")
            empty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.setItem(row, 5, empty_item)
        self.updateGeometries()

    @staticmethod
    def _open_folder(folder: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
