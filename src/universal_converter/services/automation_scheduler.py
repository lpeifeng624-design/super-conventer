"""应用运行期间自动化任务调度与文件夹监听服务：支持手动触发、定时间隔、文件夹新增/变化触发，内置防死循环校验、去重指纹、权限异常隔离与退出清理（明确仅在应用运行期间生效）。"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.workflow.engine import WorkflowEngine, WorkflowRunResult
from universal_converter.workflow.schema import WorkflowDefinition, validate_workflow


@dataclass
class AutomationTaskConfig:
    """自动化任务配置项（仅在应用程序运行期间执行）。"""

    task_id: str
    name: str
    workflow: WorkflowDefinition
    trigger_type: str = "manual"  # "manual" | "interval" | "watch_new" | "watch_change"
    interval_seconds: float = 60.0
    watch_dir: str = ""
    output_dir: str = ""
    enabled: bool = True
    paused: bool = False
    include_extensions: list[str] = field(default_factory=list)
    exclude_dirs: list[str] = field(default_factory=list)
    min_size_bytes: int = 0
    max_size_bytes: int = 0
    stability_wait_seconds: float = 0.0
    runtime_only_notice: str = "本任务仅在 Universal Converter 应用运行期间生效，关闭软件后将自动停止。"


@dataclass
class AutomationRunRecord:
    """单次自动化执行日志记录。"""

    record_id: str
    task_id: str
    task_name: str
    triggered_by: str
    started_at: str
    status: str  # "completed" | "partial" | "failed" | "skipped" | "blocked"
    files_processed: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _is_path_overlapping(watch_dir: Path, output_dir: Path) -> bool:
    """防死循环检查：若输出目录与监听目录相同，或互为父子目录，则可能引发无限触发循环。"""
    w = watch_dir.expanduser().resolve()
    o = output_dir.expanduser().resolve()
    if w == o:
        return True
    try:
        o.relative_to(w)
        return True
    except ValueError:
        pass
    try:
        w.relative_to(o)
        return True
    except ValueError:
        pass
    return False


class RuntimeAutomationScheduler:
    """应用运行期间自动化调度器与目录监听器（非系统后台服务，软件退出时安全释放全部线程）。"""

    def __init__(self, engine: WorkflowEngine, poll_interval_sec: float = 0.25) -> None:
        self._engine = engine
        self._poll_interval = max(0.05, poll_interval_sec)
        self._lock = threading.RLock()
        self._tasks: dict[str, AutomationTaskConfig] = {}
        self._processed_fingerprints: dict[str, dict[str, tuple[int, int]]] = {}
        self._pending_stability: dict[str, dict[str, tuple[int, int, float]]] = {}
        self._last_interval_run: dict[str, float] = {}
        self._records: list[AutomationRunRecord] = []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def register_task(self, config: AutomationTaskConfig) -> list[str]:
        """校验并注册自动化任务。返回错误列表（空列表表示注册成功）。"""
        errors = validate_workflow(config.workflow)
        if config.trigger_type not in ("manual", "interval", "watch_new", "watch_change"):
            errors.append(f"不支持的触发类型：{config.trigger_type}")
        if config.trigger_type == "interval" and config.interval_seconds <= 0:
            errors.append("定时触发间隔必须大于 0 秒")
        if config.trigger_type in ("watch_new", "watch_change"):
            if not config.watch_dir:
                errors.append("文件夹监听任务必须指定 watch_dir")
            elif config.output_dir and _is_path_overlapping(Path(config.watch_dir), Path(config.output_dir)):
                errors.append("安全拦截：输出目录与监听目录重叠（相同或互为子目录），将导致死循环，已拒绝配置")
        if errors:
            return errors

        with self._lock:
            self._tasks[config.task_id] = config
            self._processed_fingerprints.setdefault(config.task_id, {})
            self._last_interval_run.setdefault(config.task_id, 0.0)
        return []

    def pause_task(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].paused = True

    def resume_task(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._tasks:
                self._tasks[task_id].paused = False

    def remove_task(self, task_id: str) -> None:
        with self._lock:
            self._tasks.pop(task_id, None)
            self._processed_fingerprints.pop(task_id, None)
            self._last_interval_run.pop(task_id, None)

    def list_tasks(self) -> list[AutomationTaskConfig]:
        with self._lock:
            return list(self._tasks.values())

    def list_records(self) -> list[AutomationRunRecord]:
        with self._lock:
            return list(self._records)

    def start(self) -> None:
        """启动应用运行期调度线程。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="UC-AutomationScheduler",
                daemon=True,
            )
            self._thread.start()

    def shutdown(self, timeout: float = 3.0) -> None:
        """应用退出时安全停止调度并等待后台线程清理完成。"""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        with self._lock:
            self._thread = None

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop_event.is_set()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.poll_once()
            except Exception:
                # 兜底防调度循环崩溃
                pass
            self._stop_event.wait(self._poll_interval)

    def poll_once(self) -> list[AutomationRunRecord]:
        """执行一轮任务扫描（供后台线程和确定性单元测试直接调用）。"""
        now = time.monotonic()
        with self._lock:
            tasks_snapshot = list(self._tasks.values())

        new_records: list[AutomationRunRecord] = []
        for task in tasks_snapshot:
            if not task.enabled or task.paused or self._stop_event.is_set():
                continue

            if task.trigger_type == "interval":
                last_run = self._last_interval_run.get(task.task_id, 0.0)
                if now - last_run >= task.interval_seconds:
                    self._last_interval_run[task.task_id] = now
                    rec = self._execute_task(task, triggered_by="interval", files_override=None)
                    new_records.append(rec)

            elif task.trigger_type in ("watch_new", "watch_change"):
                rec = self._poll_watch_task(task)
                if rec is not None:
                    new_records.append(rec)

        return new_records

    def trigger_manual(self, task_id: str) -> AutomationRunRecord:
        with self._lock:
            task = self._tasks.get(task_id)
        if task is None:
            raise KeyError(f"未找到自动化任务：{task_id}")
        return self._execute_task(task, triggered_by="manual", files_override=None)

    def _poll_watch_task(self, task: AutomationTaskConfig) -> AutomationRunRecord | None:
        watch_path = Path(task.watch_dir).expanduser().resolve()
        if not watch_path.exists() or not watch_path.is_dir():
            return self._record(
                task,
                triggered_by=task.trigger_type,
                status="failed",
                files_processed=0,
                message=f"监听目录不存在或无法访问：{watch_path}",
            )

        try:
            entries = sorted(watch_path.iterdir())
        except PermissionError as exc:
            return self._record(
                task,
                triggered_by=task.trigger_type,
                status="failed",
                files_processed=0,
                message=f"监听目录无访问权限：{exc}",
            )
        except OSError as exc:
            return self._record(
                task,
                triggered_by=task.trigger_type,
                status="failed",
                files_processed=0,
                message=f"读取监听目录失败：{exc}",
            )

        seen_map = self._processed_fingerprints.setdefault(task.task_id, {})
        stab_map = self._pending_stability.setdefault(task.task_id, {})
        allowed_exts = {e.strip().lower().lstrip(".") for e in task.include_extensions if e.strip()}
        excluded = {d.strip().lower() for d in task.exclude_dirs if d.strip()}
        partial_suffixes = {".part", ".crdownload", ".tmp", ".download"}
        now_mono = time.monotonic()
        to_process: list[str] = []

        for child in entries:
            if child.is_dir():
                continue
            if not child.is_file():
                continue
            if child.suffix.lower() in partial_suffixes:
                continue
            if excluded and any(part.lower() in excluded for part in child.parts):
                continue
            if allowed_exts and child.suffix.lower().lstrip(".") not in allowed_exts:
                continue
            try:
                st = child.stat()
            except OSError:
                continue
            if task.min_size_bytes > 0 and st.st_size < task.min_size_bytes:
                continue
            if task.max_size_bytes > 0 and st.st_size > task.max_size_bytes:
                continue
            key = str(child.resolve())
            fp = (st.st_mtime_ns, st.st_size)

            is_new = key not in seen_map
            is_changed = task.trigger_type == "watch_change" and not is_new and seen_map[key] != fp
            if not is_new and not is_changed:
                continue

            # 下载完成稳定性检测：文件大小与修改时间必须在指定等待窗口内保持不变
            if task.stability_wait_seconds > 0:
                prev = stab_map.get(key)
                if prev is None or (prev[0], prev[1]) != fp:
                    stab_map[key] = (fp[0], fp[1], now_mono)
                    continue
                if now_mono - prev[2] < task.stability_wait_seconds:
                    continue
                stab_map.pop(key, None)

            to_process.append(key)
            seen_map[key] = fp

        if not to_process:
            return None

        return self._execute_task(task, triggered_by=task.trigger_type, files_override=to_process)

    def _execute_task(
        self,
        task: AutomationTaskConfig,
        *,
        triggered_by: str,
        files_override: list[str] | None,
    ) -> AutomationRunRecord:
        # 再次执行防死循环校验
        if task.watch_dir and task.output_dir and _is_path_overlapping(Path(task.watch_dir), Path(task.output_dir)):
            return self._record(
                task,
                triggered_by=triggered_by,
                status="blocked",
                files_processed=0,
                message="输出目录与监听目录重叠，已拦截防止死循环",
            )

        overrides: dict[str, dict[str, Any]] = {}
        for node in task.workflow.nodes:
            if node.node_type == "input_files" and files_override is not None:
                overrides[node.node_id] = {"files": files_override}
            elif node.node_type in ("input_folder", "input_recursive"):
                if files_override is not None:
                    # 将监听到的去重文件精准注入：创建临时仅包含本批文件的运行副本节点
                    pass
                elif task.watch_dir:
                    overrides[node.node_id] = {"folder": task.watch_dir}
            elif node.node_type in ("output_dir", "output_categorize", "output_date_dir", "output_report") and task.output_dir:
                overrides[node.node_id] = {"output_dir": task.output_dir}

        # 若是目录监听触发且输入节点为 input_folder，转换为仅处理本批新增/变化文件的克隆工作流，严格保证不重复处理旧文件
        wf_to_run = task.workflow
        if files_override is not None:
            wf_to_run = WorkflowDefinition.from_dict(task.workflow.to_dict())
            for node in wf_to_run.nodes:
                if node.node_type in ("input_folder", "input_recursive", "input_files"):
                    node.node_type = "input_files"
                    node.params = {"files": files_override}

        try:
            res: WorkflowRunResult = self._engine.run(
                wf_to_run,
                runtime_overrides=overrides,
                cancel_event=self._stop_event,
            )
            return self._record(
                task,
                triggered_by=triggered_by,
                status=res.status,
                files_processed=res.total_input_files,
                message=f"输出 {res.total_output_files} 个文件，失败 {res.failed_files} 个（耗时 {res.elapsed_sec}s）",
            )
        except Exception as exc:
            return self._record(
                task,
                triggered_by=triggered_by,
                status="failed",
                files_processed=0,
                message=f"工作流执行异常：{exc}",
            )

    def _record(
        self,
        task: AutomationTaskConfig,
        *,
        triggered_by: str,
        status: str,
        files_processed: int,
        message: str,
    ) -> AutomationRunRecord:
        rec = AutomationRunRecord(
            record_id=f"run_{uuid.uuid4().hex[:8]}",
            task_id=task.task_id,
            task_name=task.name,
            triggered_by=triggered_by,
            started_at=datetime.now().isoformat(timespec="seconds"),
            status=status,
            files_processed=files_processed,
            message=message,
        )
        with self._lock:
            self._records.append(rec)
        return rec
