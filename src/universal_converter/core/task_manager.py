"""多线程异步任务调度器：任务分类、并发隔离（含音视频限流）、防重复提交、取消、重试与历史写入。"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .diagnostics import FailureDiagnosis, diagnose_exception
from .dispatcher import ConversionDispatcher
from .exceptions import ConversionError, DuplicateTaskError, TaskCancelledError
from .models import ConversionRequest, ConversionResult, TaskRecord, TaskStatus, TaskType

if TYPE_CHECKING:
    from universal_converter.services.history_service import HistoryService

logger = logging.getLogger(__name__)

TaskListener = Callable[[TaskRecord], None]

_MEDIA_FORMATS = frozenset(
    {
        "mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "alac",
        "mp4", "mkv", "mov", "avi", "wmv", "webm", "flv", "mpeg", "mpg", "ts", "m4v", "3gp",
    }
)
_ARCHIVE_TARGETS = frozenset({"zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz"})
_SENSITIVE_OPTION_KEYS = frozenset({"password", "passwd", "secret", "token"})


def _sanitize_options(options: dict[str, Any]) -> dict[str, Any]:
    """确保密码等敏感选项绝不进入 TaskRecord 或历史日志。"""
    cleaned: dict[str, Any] = {}
    for k, v in options.items():
        if k.lower() in _SENSITIVE_OPTION_KEYS and v:
            cleaned[k] = "***"
        else:
            cleaned[k] = v
    return cleaned


def infer_task_type(request: ConversionRequest) -> TaskType:
    """根据请求目标与源格式自动识别任务分类。"""
    if request.task_type is not None:
        return request.task_type
    dst = request.target_format.strip().lower().lstrip(".")
    src = (request.source_format or "").strip().lower().lstrip(".")
    ext = request.input_path.suffix.lower().lstrip(".")
    if dst == "folder":
        return TaskType.ARCHIVE_EXTRACT
    if dst in _ARCHIVE_TARGETS or request.options.get("operation") == "compress":
        return TaskType.ARCHIVE_COMPRESS
    if dst in _MEDIA_FORMATS or src in _MEDIA_FORMATS or ext in _MEDIA_FORMATS:
        return TaskType.MEDIA_PROCESSING
    return TaskType.FORMAT_CONVERSION


class TaskManager:
    """后台异步任务队列管理器，与 GUI 主线程解耦。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        max_workers: int = 4,
        media_concurrency: int = 2,
        history_service: HistoryService | None = None,
        task_timeout_seconds: float | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._history_service = history_service
        self._max_workers = max(1, min(16, max_workers))
        self._media_concurrency = max(1, min(8, media_concurrency))
        self._media_semaphore = threading.BoundedSemaphore(self._media_concurrency)
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix="uc_worker",
        )
        self._lock = threading.RLock()
        self._tasks: dict[str, TaskRecord] = {}
        self._requests: dict[str, ConversionRequest] = {}
        self._futures: dict[str, Future[None]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_fingerprints: dict[str, str] = {}
        self._listeners: list[TaskListener] = []
        self._diagnostics: list[FailureDiagnosis] = []
        self._task_timeout_seconds: float | None = task_timeout_seconds

    @property
    def max_workers(self) -> int:
        return self._max_workers

    @property
    def media_concurrency(self) -> int:
        return self._media_concurrency

    def set_max_workers(self, max_workers: int) -> None:
        """更新并发线程数（对后续提交的任务生效）。"""
        clamped = max(1, min(16, int(max_workers)))
        with self._lock:
            if clamped == self._max_workers:
                return
            old_executor = self._executor
            self._max_workers = clamped
            self._executor = ThreadPoolExecutor(
                max_workers=self._max_workers,
                thread_name_prefix="uc_worker",
            )
        old_executor.shutdown(wait=False)
        logger.info("任务调度器并发线程数已调整为 %d", clamped)


    def set_task_timeout(self, timeout_seconds: float | None) -> None:
        """设置单任务软超时阈值（秒），超时后触发取消事件并标记。"""
        with self._lock:
            self._task_timeout_seconds = float(timeout_seconds) if timeout_seconds and timeout_seconds > 0 else None

    @staticmethod
    def cleanup_expired_temp_files(temp_dir: Path | str, max_age_hours: float = 24.0) -> int:
        """清理过期临时文件（默认 24 小时前），返回实际删除数量。"""
        root = Path(temp_dir).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            return 0
        cutoff = time.time() - max(0.0, max_age_hours) * 3600.0
        removed = 0
        for item in root.rglob("*"):
            if not item.is_file():
                continue
            try:
                if item.stat().st_mtime < cutoff:
                    item.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def set_media_concurrency(self, limit: int) -> None:
        """更新音视频（FFmpeg）最大并发数，防止 CPU 过载。"""
        clamped = max(1, min(8, int(limit)))
        with self._lock:
            self._media_concurrency = clamped
            self._media_semaphore = threading.BoundedSemaphore(clamped)
        logger.info("音视频最大并发数已调整为 %d", clamped)

    def add_listener(self, listener: TaskListener) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def remove_listener(self, listener: TaskListener) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _notify(self, record: TaskRecord) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(record)
            except Exception:
                logger.exception("任务监听器回调异常")

    @staticmethod
    def build_fingerprint(request: ConversionRequest) -> str:
        """生成任务指纹用于防止重复提交相同活动任务。"""
        resolved_in = str(Path(request.input_path).expanduser().resolve())
        resolved_out = str(Path(request.output_dir).expanduser().resolve())
        target = request.target_format.strip().lower().lstrip(".")
        op = str(request.options.get("operation", "convert"))
        extra_cnt = len(request.extra_inputs)
        return f"{resolved_in}::{target}::{resolved_out}::{op}::{extra_cnt}"

    def submit(self, request: ConversionRequest) -> TaskRecord:
        """提交单个异步转换任务。"""
        fingerprint = self.build_fingerprint(request)
        task_type = infer_task_type(request)
        with self._lock:
            if fingerprint in self._active_fingerprints:
                raise DuplicateTaskError(
                    f"文件「{request.input_path.name}」转 {request.target_format.upper()} 已在任务队列中，请勿重复提交。"
                )

            task_id = uuid.uuid4().hex[:12]
            record = TaskRecord(
                task_id=task_id,
                fingerprint=fingerprint,
                input_path=Path(request.input_path),
                source_format=(request.source_format or "").lower(),
                target_format=request.target_format.strip().lower().lstrip("."),
                output_dir=Path(request.output_dir),
                status=TaskStatus.PENDING,
                progress=0,
                message="已加入队列，等待执行...",
                options=_sanitize_options(request.options),
                task_type=task_type,
                priority=int(request.priority),
            )
            cancel_event = threading.Event()
            self._tasks[task_id] = record
            self._requests[task_id] = request
            self._cancel_events[task_id] = cancel_event
            self._active_fingerprints[fingerprint] = task_id

            future = self._executor.submit(self._run_task, task_id, request, cancel_event)
            self._futures[task_id] = future

        self._notify(record)
        return record

    def submit_batch(
        self,
        requests: list[ConversionRequest],
    ) -> tuple[list[TaskRecord], list[tuple[ConversionRequest, str]]]:
        """批量提交任务：按 priority 升序提交，单个重复或非法任务不阻塞其余任务。"""
        ordered = sorted(requests, key=lambda r: int(r.priority))
        submitted: list[TaskRecord] = []
        rejected: list[tuple[ConversionRequest, str]] = []
        for req in ordered:
            try:
                submitted.append(self.submit(req))
            except ConversionError as exc:
                rejected.append((req, exc.message))
            except Exception as exc:
                rejected.append((req, str(exc)))
        return submitted, rejected

    def retry_task(self, task_id: str) -> TaskRecord | None:
        """重试指定的失败或已取消任务。"""
        with self._lock:
            record = self._tasks.get(task_id)
            orig_req = self._requests.get(task_id)
            if record is None or orig_req is None:
                return None
            if record.status not in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
                return None
        return self.submit(orig_req)

    def retry_all_failed(self) -> list[TaskRecord]:
        """批量重试所有失败任务。"""
        with self._lock:
            failed_ids = [
                tid for tid, rec in self._tasks.items() if rec.status == TaskStatus.FAILED
            ]
        retried: list[TaskRecord] = []
        for tid in failed_ids:
            try:
                new_rec = self.retry_task(tid)
                if new_rec is not None:
                    retried.append(new_rec)
            except ConversionError:
                pass
        return retried

    def get_stats(self) -> dict[str, float | int | str]:
        """返回任务队列实时统计：进行中、等待中、已完成、失败、平均处理速度等。"""
        with self._lock:
            tasks = list(self._tasks.values())
        pending = sum(1 for t in tasks if t.status == TaskStatus.PENDING)
        running = sum(1 for t in tasks if t.status == TaskStatus.RUNNING)
        completed = [t for t in tasks if t.status == TaskStatus.COMPLETED]
        failed = sum(1 for t in tasks if t.status == TaskStatus.FAILED)
        cancelled = sum(1 for t in tasks if t.status == TaskStatus.CANCELLED)

        total_elapsed = sum(
            (t.result.elapsed_seconds if t.result else 0.0) for t in completed
        )
        total_bytes = sum(
            (t.result.input_size_bytes if t.result else 0) for t in completed
        )
        files_per_sec = (len(completed) / total_elapsed) if total_elapsed > 0 else 0.0
        mb_per_sec = ((total_bytes / (1024 * 1024)) / total_elapsed) if total_elapsed > 0 else 0.0

        remaining = pending + running
        current_names = [t.input_path.name for t in tasks if t.status == TaskStatus.RUNNING]
        return {
            "total": len(tasks),
            "pending": pending,
            "running": running,
            "remaining": pending + running,
            "completed": len(completed),
            "failed": failed,
            "cancelled": cancelled,
            "files_per_sec": round(files_per_sec, 2),
            "eta_seconds": round(remaining / files_per_sec, 1) if (remaining > 0 and files_per_sec > 0) else 0.0,
            "mb_per_sec": round(mb_per_sec, 2),
            "current_task": current_names[0] if current_names else "空闲",
            "media_concurrency": self._media_concurrency,
        }

    def _run_task(
        self,
        task_id: str,
        request: ConversionRequest,
        cancel_event: threading.Event,
    ) -> None:
        with self._lock:
            record = self._tasks[task_id]
            task_type = record.task_type
            media_sem = self._media_semaphore
            if cancel_event.is_set():
                record.status = TaskStatus.CANCELLED
                record.message = "任务已取消"
                record.finished_at = datetime.now()
                self._active_fingerprints.pop(record.fingerprint, None)
                self._notify(record)
                self._persist_history(record)
                return

        acquired_media = False
        if task_type == TaskType.MEDIA_PROCESSING:
            with self._lock:
                record.message = "等待音视频并发槽位..."
            self._notify(record)
            while not cancel_event.is_set():
                if media_sem.acquire(timeout=0.15):
                    acquired_media = True
                    break
            if cancel_event.is_set():
                if acquired_media:
                    media_sem.release()
                with self._lock:
                    record.status = TaskStatus.CANCELLED
                    record.message = "任务已取消"
                    record.finished_at = datetime.now()
                    self._active_fingerprints.pop(record.fingerprint, None)
                self._notify(record)
                self._persist_history(record)
                return

        with self._lock:
            record.status = TaskStatus.RUNNING
            record.started_at = datetime.now()
            record.message = "开始处理..."
        self._notify(record)

        def on_progress(percent: int, message: str) -> None:
            with self._lock:
                record.progress = percent
                record.message = message
            self._notify(record)

        try:
            timeout_sec = self._task_timeout_seconds
            timer: threading.Timer | None = None
            timed_out = threading.Event()
            if timeout_sec and timeout_sec > 0:
                def _on_timeout() -> None:
                    timed_out.set()
                    cancel_event.set()
                timer = threading.Timer(timeout_sec, _on_timeout)
                timer.daemon = True
                timer.start()
            try:
                result = self._dispatcher.convert(
                    request,
                    progress_callback=on_progress,
                    cancel_event=cancel_event,
                )
            finally:
                if timer is not None:
                    timer.cancel()
            if timed_out.is_set():
                raise TimeoutError(f"任务执行超时（超过 {timeout_sec:.1f} 秒），已安全终止")
            with self._lock:
                record.source_format = result.source_format
                record.status = TaskStatus.COMPLETED
                record.progress = 100
                record.finished_at = datetime.now()
                record.result = result
                count_note = f"，共 {len(result.output_files)} 个输出" if len(result.output_files) > 1 else ""
                record.message = (
                    f"处理成功（{result.elapsed_seconds:.2f}s{count_note}）"
                    + (f" | 提示：{result.warnings[0]}" if result.warnings else "")
                )
                self._active_fingerprints.pop(record.fingerprint, None)
            logger.info("任务 %s [%s] 完成：%s -> %s", task_id, task_type.value, result.input_path.name, result.output_files)
        except TaskCancelledError as exc:
            with self._lock:
                record.status = TaskStatus.CANCELLED
                record.finished_at = datetime.now()
                record.message = exc.message
                record.result = ConversionResult(
                    success=False,
                    input_path=record.input_path,
                    source_format=record.source_format,
                    target_format=record.target_format,
                    error_message=exc.message,
                    error_code=exc.code,
                )
                self._active_fingerprints.pop(record.fingerprint, None)
            logger.info("任务 %s 已取消", task_id)
        except ConversionError as exc:
            diag = diagnose_exception(
                exc,
                input_path=record.input_path,
                source_format=record.source_format,
                target_format=record.target_format,
            )
            with self._lock:
                record.status = TaskStatus.FAILED
                record.finished_at = datetime.now()
                record.message = f"[{diag.error_code}] {exc.message}"
                record.result = ConversionResult(
                    success=False,
                    input_path=record.input_path,
                    source_format=record.source_format,
                    target_format=record.target_format,
                    error_message=exc.message,
                    error_code=diag.error_code,
                    quality_report={"diagnosis": diag.to_dict()},
                )
                self._diagnostics.append(diag)
                self._active_fingerprints.pop(record.fingerprint, None)
            logger.warning("任务 %s 失败 [%s]: %s", task_id, diag.error_code, exc.message)
        except Exception as exc:
            diag = diagnose_exception(
                exc,
                input_path=record.input_path,
                source_format=record.source_format,
                target_format=record.target_format,
            )
            with self._lock:
                record.status = TaskStatus.FAILED
                record.finished_at = datetime.now()
                record.message = f"[{diag.error_code}] {exc}"
                record.result = ConversionResult(
                    success=False,
                    input_path=record.input_path,
                    source_format=record.source_format,
                    target_format=record.target_format,
                    error_message=str(exc),
                    error_code=diag.error_code,
                    quality_report={"diagnosis": diag.to_dict()},
                )
                self._diagnostics.append(diag)
                self._active_fingerprints.pop(record.fingerprint, None)
            logger.exception("任务 %s 发生未捕获异常 [%s]", task_id, diag.error_code)
        finally:
            if acquired_media:
                media_sem.release()

        self._persist_history(record)
        self._notify(record)

    def _persist_history(self, record: TaskRecord) -> None:
        if self._history_service is None:
            return
        try:
            self._history_service.record_task(record)
        except Exception:
            logger.exception("写入转换历史失败")

    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            event = self._cancel_events.get(task_id)
            record = self._tasks.get(task_id)
            if event is None or record is None:
                return False
            if record.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
                return False
            event.set()
            record.message = "正在取消..."
            future = self._futures.get(task_id)
            if future and future.cancel():
                record.status = TaskStatus.CANCELLED
                record.message = "已取消（尚未开始执行）"
                record.finished_at = datetime.now()
                self._active_fingerprints.pop(record.fingerprint, None)
                self._persist_history(record)
        self._notify(record)
        return True

    def cancel_all_active(self) -> int:
        with self._lock:
            active_ids = [
                tid
                for tid, rec in self._tasks.items()
                if rec.status in {TaskStatus.PENDING, TaskStatus.RUNNING}
            ]
        return sum(1 for tid in active_ids if self.cancel_task(tid))

    def list_tasks(self) -> list[TaskRecord]:
        with self._lock:
            return sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)

    def list_diagnostics(self) -> list[FailureDiagnosis]:
        with self._lock:
            return list(reversed(self._diagnostics))

    def get_task(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._tasks.get(task_id)

    def clear_finished(self) -> int:
        with self._lock:
            finished = [
                tid
                for tid, rec in self._tasks.items()
                if rec.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
            ]
            for tid in finished:
                self._tasks.pop(tid, None)
                self._requests.pop(tid, None)
                self._futures.pop(tid, None)
                self._cancel_events.pop(tid, None)
            return len(finished)

    def wait_for_all(self, timeout: float | None = None) -> None:
        with self._lock:
            futures = list(self._futures.values())
        for future in futures:
            try:
                future.result(timeout=timeout)
            except CancelledError:
                pass

    def shutdown(self, wait: bool = True) -> None:
        self.cancel_all_active()
        self._executor.shutdown(wait=wait)
