"""基于 SQLite 的转换历史持久化服务。"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from universal_converter.core.logging_config import get_app_data_dir
from universal_converter.core.models import TaskRecord


@dataclass(frozen=True)
class HistoryEntry:
    """持久化历史记录条目的只读视图。"""

    id: int
    task_id: str
    input_path: str
    source_format: str
    target_format: str
    output_path: str
    status: str
    input_size_bytes: int
    output_size_bytes: int
    elapsed_seconds: float
    message: str
    created_at: str


class HistoryService:
    """线程安全的本地 SQLite 转换历史记录存储。"""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or (get_app_data_dir() / "history.db")
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversion_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    input_path TEXT NOT NULL,
                    source_format TEXT NOT NULL,
                    target_format TEXT NOT NULL,
                    output_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    input_size_bytes INTEGER NOT NULL DEFAULT 0,
                    output_size_bytes INTEGER NOT NULL DEFAULT 0,
                    elapsed_seconds REAL NOT NULL DEFAULT 0.0,
                    message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record_task(self, record: TaskRecord) -> None:
        """将已结束的任务写入 SQLite 历史表。"""
        result = record.result
        output_path = ""
        input_size = 0
        output_size = 0
        elapsed = 0.0
        if result is not None:
            output_path = str(result.primary_output) if result.primary_output else ""
            input_size = result.input_size_bytes
            output_size = result.output_size_bytes
            elapsed = result.elapsed_seconds

        timestamp = (record.finished_at or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO conversion_history (
                    task_id, input_path, source_format, target_format,
                    output_path, status, input_size_bytes, output_size_bytes,
                    elapsed_seconds, message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.task_id,
                    str(record.input_path),
                    record.source_format or "unknown",
                    record.target_format,
                    output_path,
                    record.status.value,
                    input_size,
                    output_size,
                    elapsed,
                    record.message,
                    timestamp,
                ),
            )
            conn.commit()

    def list_entries(self, status_filter: str | None = None, limit: int = 200) -> list[HistoryEntry]:
        """按时间倒序查询转换历史。"""
        with self._lock, self._connect() as conn:
            if status_filter and status_filter != "all":
                rows = conn.execute(
                    """
                    SELECT * FROM conversion_history
                    WHERE status = ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (status_filter, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM conversion_history
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

        return [
            HistoryEntry(
                id=int(row["id"]),
                task_id=str(row["task_id"]),
                input_path=str(row["input_path"]),
                source_format=str(row["source_format"]),
                target_format=str(row["target_format"]),
                output_path=str(row["output_path"]),
                status=str(row["status"]),
                input_size_bytes=int(row["input_size_bytes"]),
                output_size_bytes=int(row["output_size_bytes"]),
                elapsed_seconds=float(row["elapsed_seconds"]),
                message=str(row["message"]),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def clear(self) -> None:
        """清空全部历史记录。"""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM conversion_history")
            conn.commit()

    def recover_interrupted_tasks(self) -> int:
        """将上次异常退出时残留的 pending/running 状态修正为 failed，绝不伪装成已完成。"""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE conversion_history
                SET status = 'failed',
                    message = CASE
                        WHEN message = '' THEN '软件异常退出，任务未完成'
                        ELSE message || '（软件异常退出，任务未完成）'
                    END
                WHERE status IN ('pending', 'running')
                """
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def delete_entries(self, entry_ids: list[int]) -> int:
        """批量删除指定 ID 的历史记录。"""
        clean_ids = [int(i) for i in entry_ids]
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                f"DELETE FROM conversion_history WHERE id IN ({placeholders})",
                clean_ids,
            )
            conn.commit()
            return int(cur.rowcount or 0)
