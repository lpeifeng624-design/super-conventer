"""第八阶段页面：安全自动归档管理（支持回滚）与应用运行期自动化任务调度中心。"""

from __future__ import annotations

import uuid
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.services.archive_organizer import ArchiveBatchLog, ArchiveOrganizer
from universal_converter.services.automation_scheduler import (
    AutomationTaskConfig,
    RuntimeAutomationScheduler,
)
from universal_converter.workflow import WorkflowEngine, get_builtin_templates


class AutomationPage(QWidget):
    """安全自动归档管理与应用运行期自动化任务调度中心。"""

    def __init__(self, dispatcher: ConversionDispatcher, parent=None) -> None:
        super().__init__(parent)
        self._organizer = ArchiveOrganizer()
        self._engine = WorkflowEngine(dispatcher, organizer=self._organizer)
        self._scheduler = RuntimeAutomationScheduler(self._engine)
        self._last_archive_log: ArchiveBatchLog | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        title = QLabel("安全自动归档与自动化任务中心")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        notice = QLabel("说明：定时任务与文件夹监听仅在 Universal Converter 应用运行期间生效，软件关闭后自动停止并释放线程。")
        notice.setStyleSheet("color: #605E5C; padding: 6px; background: #F3F2F1; border-radius: 4px;")
        root.addWidget(notice)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        # Tab 1: 安全自动归档与回滚
        arc_tab = QWidget()
        self._build_archive_tab(arc_tab)
        tabs.addTab(arc_tab, "安全自动归档与回滚")

        # Tab 2: 应用运行期自动化调度
        sched_tab = QWidget()
        self._build_scheduler_tab(sched_tab)
        tabs.addTab(sched_tab, "自动化任务与目录监听")

    def _build_archive_tab(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        form = QFormLayout()

        src_row = QHBoxLayout()
        self._arc_src_edit = QLineEdit()
        btn_src = QPushButton("选择源目录")
        btn_src.clicked.connect(lambda: self._pick_dir(self._arc_src_edit))
        src_row.addWidget(self._arc_src_edit, 1)
        src_row.addWidget(btn_src)
        form.addRow("源目录：", src_row)

        dst_row = QHBoxLayout()
        self._arc_dst_edit = QLineEdit()
        btn_dst = QPushButton("选择归档目录")
        btn_dst.clicked.connect(lambda: self._pick_dir(self._arc_dst_edit))
        dst_row.addWidget(self._arc_dst_edit, 1)
        dst_row.addWidget(btn_dst)
        form.addRow("归档目标目录：", dst_row)

        self._arc_mode = QComboBox()
        self._arc_mode.addItems(list(ArchiveOrganizer.SUPPORTED_MODES))
        form.addRow("归档规则：", self._arc_mode)

        self._arc_op = QComboBox()
        self._arc_op.addItems(["copy", "move"])
        form.addRow("文件操作（默认复制）：", self._arc_op)

        self._arc_confirm_move = QCheckBox("我已确认允许移动原文件（仅 move 模式需要勾选）")
        form.addRow("安全确认：", self._arc_confirm_move)
        lay.addLayout(form)

        btns = QHBoxLayout()
        run_btn = QPushButton("执行安全归档")
        run_btn.clicked.connect(self._run_archive)
        rb_btn = QPushButton("回滚最近一次归档")
        rb_btn.clicked.connect(self._rollback_last_archive)
        btns.addWidget(run_btn)
        btns.addWidget(rb_btn)
        btns.addStretch(1)
        lay.addLayout(btns)

        self._arc_log = QPlainTextEdit()
        self._arc_log.setReadOnly(True)
        lay.addWidget(self._arc_log, 1)

    def _build_scheduler_tab(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        form = QFormLayout()

        self._task_name = QLineEdit("自动压缩监听任务")
        self._task_tpl = QComboBox()
        for tpl in get_builtin_templates():
            self._task_tpl.addItem(tpl.name, tpl.workflow_id)
        self._task_trigger = QComboBox()
        self._task_trigger.addItems(["watch_new", "watch_change", "interval", "manual"])
        self._task_interval = QSpinBox()
        self._task_interval.setRange(5, 86400)
        self._task_interval.setValue(60)

        w_row = QHBoxLayout()
        self._task_watch = QLineEdit()
        bw = QPushButton("选择监听目录")
        bw.clicked.connect(lambda: self._pick_dir(self._task_watch))
        w_row.addWidget(self._task_watch, 1)
        w_row.addWidget(bw)

        o_row = QHBoxLayout()
        self._task_out = QLineEdit()
        bo = QPushButton("选择输出目录")
        bo.clicked.connect(lambda: self._pick_dir(self._task_out))
        o_row.addWidget(self._task_out, 1)
        o_row.addWidget(bo)

        form.addRow("任务名称：", self._task_name)
        form.addRow("绑定工作流模板：", self._task_tpl)
        form.addRow("触发方式：", self._task_trigger)
        form.addRow("定时间隔（秒）：", self._task_interval)
        form.addRow("监听/输入目录：", w_row)
        form.addRow("输出目录（禁止与监听目录重叠）：", o_row)
        lay.addLayout(form)

        ctrl = QHBoxLayout()
        add_btn = QPushButton("添加自动化任务")
        add_btn.clicked.connect(self._add_auto_task)
        start_btn = QPushButton("启动调度器")
        start_btn.clicked.connect(self._start_scheduler)
        stop_btn = QPushButton("停止调度器")
        stop_btn.clicked.connect(self._stop_scheduler)
        ctrl.addWidget(add_btn)
        ctrl.addWidget(start_btn)
        ctrl.addWidget(stop_btn)
        ctrl.addStretch(1)
        lay.addLayout(ctrl)

        self._task_table = QTableWidget(0, 5)
        self._task_table.setHorizontalHeaderLabels(["任务ID", "名称", "触发方式", "监听目录", "状态"])
        self._task_table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self._task_table, 1)

    def _pick_dir(self, edit: QLineEdit) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择目录")
        if d:
            edit.setText(d)

    def _run_archive(self) -> None:
        src = Path(self._arc_src_edit.text().strip())
        dst = Path(self._arc_dst_edit.text().strip())
        if not src.exists() or not src.is_dir():
            QMessageBox.warning(self, "源目录无效", "请选择存在的源目录")
            return
        files = [p for p in sorted(src.iterdir()) if p.is_file()]
        try:
            log = self._organizer.organize(
                files,
                dst,
                mode=self._arc_mode.currentText(),
                operation=self._arc_op.currentText(),
                confirm_move=self._arc_confirm_move.isChecked(),
            )
            self._last_archive_log = log
            self._arc_log.appendPlainText(
                f"[归档完成 {log.batch_id}] 模式={log.rule_mode}，操作={log.operation}，成功={log.completed_count}，失败={log.failed_count}"
            )
        except Exception as exc:
            QMessageBox.warning(self, "安全拦截", str(exc))

    def _rollback_last_archive(self) -> None:
        if self._last_archive_log is None:
            return
        res = self._organizer.rollback(self._last_archive_log)
        self._arc_log.appendPlainText(
            f"[回滚完成 {self._last_archive_log.batch_id}] 已恢复={res['restored']}，失败={res['failed']}"
        )

    def _add_auto_task(self) -> None:
        tid = self._task_tpl.currentData()
        wf = next((t for t in get_builtin_templates() if t.workflow_id == tid), None)
        if wf is None:
            return
        cfg = AutomationTaskConfig(
            task_id=f"auto_{uuid.uuid4().hex[:6]}",
            name=self._task_name.text().strip() or "未命名任务",
            workflow=wf,
            trigger_type=self._task_trigger.currentText(),
            interval_seconds=float(self._task_interval.value()),
            watch_dir=self._task_watch.text().strip(),
            output_dir=self._task_out.text().strip(),
        )
        errs = self._scheduler.register_task(cfg)
        if errs:
            QMessageBox.warning(self, "任务校验未通过", "\n".join(errs))
            return
        self._refresh_task_table()

    def _refresh_task_table(self) -> None:
        tasks = self._scheduler.list_tasks()
        self._task_table.setRowCount(len(tasks))
        for i, t in enumerate(tasks):
            self._task_table.setItem(i, 0, QTableWidgetItem(t.task_id))
            self._task_table.setItem(i, 1, QTableWidgetItem(t.name))
            self._task_table.setItem(i, 2, QTableWidgetItem(t.trigger_type))
            self._task_table.setItem(i, 3, QTableWidgetItem(t.watch_dir))
            self._task_table.setItem(i, 4, QTableWidgetItem("已暂停" if t.paused else "就绪"))

    def _start_scheduler(self) -> None:
        self._scheduler.start()

    def _stop_scheduler(self) -> None:
        self._scheduler.shutdown()

    def shutdown(self) -> None:
        """供主窗口关闭时调用，安全释放后台监听线程。"""
        self._scheduler.shutdown()
