"""任务中心页（方案 A · 极简原生效率风）：实时速度/ETA、状态胶囊与真实任务队列监控。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.models import TaskRecord, TaskStatus
from universal_converter.core.task_manager import TaskManager
from universal_converter.ui.widgets.task_table import TaskQueueTable


class TasksPage(QWidget):
    """极简原生风任务中心页面。"""

    def __init__(self, task_manager: TaskManager, parent=None) -> None:
        super().__init__(parent)
        self._task_manager = task_manager

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        # 顶部标题与状态摘要
        header_row = QHBoxLayout()
        header_text = QVBoxLayout()
        header_text.setSpacing(4)
        title = QLabel("任务中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("实时监控本地转换进度、处理速度与并发队列，支持单个取消与失败重试")
        subtitle.setProperty("muted", True)
        header_text.addWidget(title)
        header_text.addWidget(subtitle)
        header_row.addLayout(header_text, 1)

        self.status_banner = QLabel("队列空闲")
        self.status_banner.setProperty("badge", "accent")
        header_row.addWidget(self.status_banner)
        layout.addLayout(header_row)

        # 实时指标与批量控制栏
        bar = QFrame()
        bar.setProperty("card", True)
        b_layout = QHBoxLayout(bar)
        b_layout.setContentsMargins(14, 10, 14, 10)
        b_layout.setSpacing(8)

        self.stat_current = QLabel("当前：空闲")
        self.stat_current.setProperty("badge", "accent")
        self.stat_remaining = QLabel("剩余：0")
        self.stat_remaining.setProperty("badge", "lavender")
        self.stat_speed = QLabel("速度：0.00 文件/秒")
        self.stat_speed.setProperty("badge", "success")
        self.stat_eta = QLabel("预计剩余：--")
        self.stat_eta.setProperty("badge", "accent")
        self.stat_done = QLabel("已完成：0")
        self.stat_done.setProperty("badge", "success")
        self.stat_failed = QLabel("失败：0")
        self.stat_failed.setProperty("badge", "danger")

        b_layout.addWidget(self.stat_current)
        b_layout.addWidget(self.stat_remaining)
        b_layout.addWidget(self.stat_speed)
        b_layout.addWidget(self.stat_eta)
        b_layout.addWidget(self.stat_done)
        b_layout.addWidget(self.stat_failed)
        b_layout.addStretch(1)

        self.retry_failed_btn = QPushButton("重试失败")
        self.retry_failed_btn.setProperty("primary", True)
        self.retry_failed_btn.clicked.connect(self._retry_all_failed)
        b_layout.addWidget(self.retry_failed_btn)

        self.cancel_all_btn = QPushButton("取消全部")
        self.cancel_all_btn.setProperty("danger", True)
        self.cancel_all_btn.clicked.connect(self._cancel_all)
        b_layout.addWidget(self.cancel_all_btn)

        self.clear_done_btn = QPushButton("清理已结束")
        self.clear_done_btn.clicked.connect(self._clear_finished)
        b_layout.addWidget(self.clear_done_btn)

        layout.addWidget(bar)

        # 真实任务队列
        self.table = TaskQueueTable()
        self.table.cancel_requested.connect(self._task_manager.cancel_task)
        self.table.retry_requested.connect(self._task_manager.retry_task)
        layout.addWidget(self.table, 1)

    def on_task_updated(self, record: TaskRecord) -> None:
        self.table.upsert_task(record)
        self._refresh_stats(latest_record=record)

    def _set_banner(self, text: str, badge_kind: str) -> None:
        self.status_banner.setText(text)
        self.status_banner.setProperty("badge", badge_kind)
        self.status_banner.style().unpolish(self.status_banner)
        self.status_banner.style().polish(self.status_banner)

    def _refresh_stats(self, latest_record: TaskRecord | None = None) -> None:
        stats = self._task_manager.get_stats()
        self.stat_current.setText(f"当前：{stats['current_task']}")
        self.stat_remaining.setText(f"剩余：{stats['remaining']}")
        self.stat_speed.setText(f"速度：{stats['files_per_sec']} 文件/秒")
        eta = float(stats.get("eta_seconds", 0.0))
        self.stat_eta.setText(f"预计剩余：{eta:.1f} 秒" if eta > 0 else "预计剩余：--")
        self.stat_done.setText(f"已完成：{stats['completed']}")
        self.stat_failed.setText(f"失败：{stats['failed']}")

        if stats["running"] > 0:
            self._set_banner(f"正在处理 {stats['current_task']}（剩余 {stats['remaining']} 项）", "accent")
        elif stats["pending"] > 0:
            self._set_banner(f"排队等待中（{stats['pending']} 项）", "lavender")
        elif latest_record is not None and latest_record.status == TaskStatus.FAILED:
            err_detail = latest_record.message or "请查看下方详情"
            self._set_banner(f"存在失败任务：{err_detail[:32]}", "danger")
        elif stats["completed"] > 0 and stats["failed"] == 0:
            self._set_banner(f"已完成 {stats['completed']} 项转换任务", "success")
        else:
            self._set_banner("队列空闲", "accent")

    def _retry_all_failed(self) -> None:
        for task in self._task_manager.list_tasks():
            if task.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
                self._task_manager.retry_task(task.task_id)
        self._refresh_stats()

    def _cancel_all(self) -> None:
        self._task_manager.cancel_all()
        self._refresh_stats()

    def _clear_finished(self) -> None:
        self._task_manager.clear_finished()
        self.table.refresh_all(self._task_manager.list_tasks())
        self._refresh_stats()
