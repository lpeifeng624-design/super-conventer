"""Qt 线程安全信号桥接器：将后台 TaskManager 事件安全投递到 GUI 主线程。"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from universal_converter.core.models import TaskRecord


class TaskSignalBridge(QObject):
    """跨线程事件桥接：工作线程调用 emit_task_updated，主线程槽函数接收刷新 UI。"""

    task_updated = Signal(object)

    def emit_task_updated(self, record: TaskRecord) -> None:
        self.task_updated.emit(record)
