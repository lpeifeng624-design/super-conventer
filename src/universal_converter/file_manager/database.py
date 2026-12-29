"""SQLite local file index database with FTS5 full-text search & automatic LIKE fallback.

All data stays strictly local. Supports WAL concurrency, incremental upsert,
deleted-file pruning, directory-scoped clearing, backup/restore, and full wipe.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from universal_converter.core.logging_config import get_app_data_dir


@dataclass
class IndexedFileRecord:
    """Single row stored in `indexed_files`."""

    file_path: str
    file_name: str
    extension: str
    mime_type: str
    size_bytes: int
    created_ts: float
    modified_ts: float
    mtime_ns: int
    sha256: str = ""
    category: str = "Others"
    metadata_json: str = "{}"
    index_status: str = "indexed"  # indexed | error | metadata_only | pending_hash
    last_indexed_ts: float = 0.0
    root_dir: str = ""
    content_text: str = ""


class FileIndexDatabase:
    """Thread-safe local SQLite + FTS5 index store."""

    def __init__(self, db_path: Optional[Path] = None, *, force_disable_fts5: bool = False) -> None:
        self.db_path = Path(db_path) if db_path else (get_app_data_dir() / "file_index.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts5_enabled = False
        self._force_disable_fts5 = force_disable_fts5
        self._init_schema()

    @property
    def fts5_enabled(self) -> bool:
        return self._fts5_enabled

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS index_roots (
                    root_path TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    excluded_dirs_json TEXT NOT NULL DEFAULT '[]',
                    excluded_exts_json TEXT NOT NULL DEFAULT '[]',
                    added_ts REAL NOT NULL,
                    last_scan_ts REAL NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS indexed_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL UNIQUE,
                    file_name TEXT NOT NULL,
                    extension TEXT NOT NULL DEFAULT '',
                    mime_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    created_ts REAL NOT NULL DEFAULT 0,
                    modified_ts REAL NOT NULL DEFAULT 0,
                    mtime_ns INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'Others',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    index_status TEXT NOT NULL DEFAULT 'indexed',
                    last_indexed_ts REAL NOT NULL DEFAULT 0,
                    root_dir TEXT NOT NULL DEFAULT '',
                    content_text TEXT NOT NULL DEFAULT ''
                );

                CREATE INDEX IF NOT EXISTS idx_files_name ON indexed_files(file_name);
                CREATE INDEX IF NOT EXISTS idx_files_ext ON indexed_files(extension);
                CREATE INDEX IF NOT EXISTS idx_files_category ON indexed_files(category);
                CREATE INDEX IF NOT EXISTS idx_files_size ON indexed_files(size_bytes);
                CREATE INDEX IF NOT EXISTS idx_files_modified ON indexed_files(modified_ts);
                CREATE INDEX IF NOT EXISTS idx_files_sha256 ON indexed_files(sha256);
                CREATE INDEX IF NOT EXISTS idx_files_root ON indexed_files(root_dir);

                CREATE TABLE IF NOT EXISTS file_tags (
                    file_path TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    rule_name TEXT NOT NULL DEFAULT '',
                    created_ts REAL NOT NULL,
                    PRIMARY KEY (file_path, tag)
                );

                CREATE TABLE IF NOT EXISTS org_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    target_path TEXT NOT NULL,
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    created_ts REAL NOT NULL
                );
                """
            )

            if not self._force_disable_fts5:
                try:
                    conn.execute(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
                            file_name,
                            file_path,
                            content_text,
                            metadata_json,
                            content='indexed_files',
                            content_rowid='id',
                            tokenize='unicode61'
                        )
                        """
                    )
                    # Triggers to keep FTS5 synchronized with indexed_files
                    conn.executescript(
                        """
                        CREATE TRIGGER IF NOT EXISTS files_ai AFTER INSERT ON indexed_files BEGIN
                            INSERT INTO files_fts(rowid, file_name, file_path, content_text, metadata_json)
                            VALUES (new.id, new.file_name, new.file_path, new.content_text, new.metadata_json);
                        END;
                        CREATE TRIGGER IF NOT EXISTS files_ad AFTER DELETE ON indexed_files BEGIN
                            INSERT INTO files_fts(files_fts, rowid, file_name, file_path, content_text, metadata_json)
                            VALUES ('delete', old.id, old.file_name, old.file_path, old.content_text, old.metadata_json);
                        END;
                        CREATE TRIGGER IF NOT EXISTS files_au AFTER UPDATE ON indexed_files BEGIN
                            INSERT INTO files_fts(files_fts, rowid, file_name, file_path, content_text, metadata_json)
                            VALUES ('delete', old.id, old.file_name, old.file_path, old.content_text, old.metadata_json);
                            INSERT INTO files_fts(rowid, file_name, file_path, content_text, metadata_json)
                            VALUES (new.id, new.file_name, new.file_path, new.content_text, new.metadata_json);
                        END;
                        """
                    )
                    self._fts5_enabled = True
                except sqlite3.OperationalError:
                    self._fts5_enabled = False
            conn.commit()

    # --- Root Directory Management ---
    def add_root(
        self,
        root_path: Path,
        *,
        excluded_dirs: Optional[list[str]] = None,
        excluded_exts: Optional[list[str]] = None,
    ) -> str:
        resolved = str(Path(root_path).resolve())
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO index_roots (root_path, enabled, excluded_dirs_json, excluded_exts_json, added_ts, last_scan_ts)
                VALUES (?, 1, ?, ?, ?, 0)
                ON CONFLICT(root_path) DO UPDATE SET
                    enabled=1,
                    excluded_dirs_json=excluded.excluded_dirs_json,
                    excluded_exts_json=excluded.excluded_exts_json
                """,
                (
                    resolved,
                    json.dumps(excluded_dirs or [], ensure_ascii=False),
                    json.dumps([e.lower().lstrip(".") for e in (excluded_exts or [])], ensure_ascii=False),
                    time.time(),
                ),
            )
            conn.commit()
        return resolved

    def list_roots(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM index_roots ORDER BY added_ts ASC").fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "root_path": r["root_path"],
                        "enabled": bool(r["enabled"]),
                        "excluded_dirs": json.loads(r["excluded_dirs_json"] or "[]"),
                        "excluded_exts": json.loads(r["excluded_exts_json"] or "[]"),
                        "added_ts": r["added_ts"],
                        "last_scan_ts": r["last_scan_ts"],
                    }
                )
            return out

    def update_root_scan_time(self, root_path: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE index_roots SET last_scan_ts = ? WHERE root_path = ?",
                (time.time(), root_path),
            )
            conn.commit()

    def clear_directory_index(self, root_path: Path) -> int:
        resolved = str(Path(root_path).resolve())
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM indexed_files WHERE root_dir = ? OR file_path LIKE ?",
                (resolved, f"{resolved}%"),
            )
            conn.execute("DELETE FROM index_roots WHERE root_path = ?", (resolved,))
            conn.execute("DELETE FROM file_tags WHERE file_path LIKE ?", (f"{resolved}%",))
            conn.commit()
            return cur.rowcount

    # --- Batch File Upsert & Incremental Snapshot ---
    def get_root_file_snapshots(self, root_dir: str) -> dict[str, tuple[int, int, str]]:
        """Return {file_path: (size_bytes, mtime_ns, index_status)} for incremental diffing."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, size_bytes, mtime_ns, index_status FROM indexed_files WHERE root_dir = ?",
                (root_dir,),
            ).fetchall()
            return {r["file_path"]: (r["size_bytes"], r["mtime_ns"], r["index_status"]) for r in rows}

    def upsert_files_batch(self, records: Iterable[IndexedFileRecord]) -> int:
        batch = list(records)
        if not batch:
            return 0
        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO indexed_files (
                    file_path, file_name, extension, mime_type, size_bytes,
                    created_ts, modified_ts, mtime_ns, sha256, category,
                    metadata_json, index_status, last_indexed_ts, root_dir, content_text
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    file_name=excluded.file_name,
                    extension=excluded.extension,
                    mime_type=excluded.mime_type,
                    size_bytes=excluded.size_bytes,
                    created_ts=excluded.created_ts,
                    modified_ts=excluded.modified_ts,
                    mtime_ns=excluded.mtime_ns,
                    sha256=CASE WHEN excluded.sha256 != '' THEN excluded.sha256 ELSE indexed_files.sha256 END,
                    category=excluded.category,
                    metadata_json=excluded.metadata_json,
                    index_status=excluded.index_status,
                    last_indexed_ts=excluded.last_indexed_ts,
                    root_dir=excluded.root_dir,
                    content_text=excluded.content_text
                """,
                [
                    (
                        r.file_path,
                        r.file_name,
                        r.extension,
                        r.mime_type,
                        r.size_bytes,
                        r.created_ts,
                        r.modified_ts,
                        r.mtime_ns,
                        r.sha256,
                        r.category,
                        r.metadata_json,
                        r.index_status,
                        r.last_indexed_ts,
                        r.root_dir,
                        r.content_text,
                    )
                    for r in batch
                ],
            )
            conn.commit()
        return len(batch)

    def delete_files_batch(self, file_paths: Iterable[str]) -> int:
        paths = list(file_paths)
        if not paths:
            return 0
        removed = 0
        with self._lock, self._connect() as conn:
            for i in range(0, len(paths), 500):
                chunk = paths[i : i + 500]
                placeholders = ",".join("?" for _ in chunk)
                cur = conn.execute(f"DELETE FROM indexed_files WHERE file_path IN ({placeholders})", chunk)
                conn.execute(f"DELETE FROM file_tags WHERE file_path IN ({placeholders})", chunk)
                removed += cur.rowcount
            conn.commit()
        return removed

    def update_hashes_batch(self, updates: list[tuple[str, str]]) -> int:
        """Update (sha256, file_path) pairs."""
        if not updates:
            return 0
        with self._lock, self._connect() as conn:
            conn.executemany(
                "UPDATE indexed_files SET sha256 = ?, index_status = 'indexed' WHERE file_path = ?",
                updates,
            )
            conn.commit()
        return len(updates)

    # --- Tags & Organization Logs ---
    def save_virtual_tags(self, tag_rows: list[tuple[str, str, str]]) -> int:
        """Persist (file_path, tag, rule_name) virtual classification tags without moving files."""
        if not tag_rows:
            return 0
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO file_tags (file_path, tag, rule_name, created_ts)
                VALUES (?, ?, ?, ?)
                """,
                [(fp, tag, rule, now) for fp, tag, rule in tag_rows],
            )
            conn.commit()
        return len(tag_rows)

    def get_tags_for_file(self, file_path: str) -> list[str]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT tag FROM file_tags WHERE file_path = ? ORDER BY tag ASC", (file_path,)
            ).fetchall()
            return [r["tag"] for r in rows]

    def log_org_action(
        self,
        batch_id: str,
        source_path: str,
        target_path: str,
        action: str,
        status: str,
        message: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO org_logs (batch_id, source_path, target_path, action, status, message, created_ts)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (batch_id, source_path, target_path, action, status, message, time.time()),
            )
            conn.commit()

    def get_org_batch_logs(self, batch_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM org_logs WHERE batch_id = ? ORDER BY id DESC", (batch_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    # --- Queries, Stats, Backup, Restore & Wipe ---
    def get_stats(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c, COALESCE(SUM(size_bytes), 0) AS s FROM indexed_files").fetchone()
            roots = conn.execute("SELECT COUNT(*) AS c FROM index_roots").fetchone()
            hashed = conn.execute("SELECT COUNT(*) AS c FROM indexed_files WHERE sha256 != ''").fetchone()
            db_bytes = self.db_path.stat().st_size if self.db_path.exists() else 0
            return {
                "total_files": int(total["c"]),
                "total_size_bytes": int(total["s"]),
                "root_count": int(roots["c"]),
                "hashed_files": int(hashed["c"]),
                "db_size_bytes": db_bytes,
                "fts5_enabled": self._fts5_enabled,
            }

    def backup_database(self, backup_path: Path) -> Path:
        target = Path(backup_path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as src_conn:
            dst_conn = sqlite3.connect(str(target))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        return target

    def restore_database(self, backup_path: Path) -> None:
        src = Path(backup_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"备份文件不存在：{src}")
        with self._lock:
            src_conn = sqlite3.connect(str(src))
            try:
                with self._connect() as dst_conn:
                    src_conn.backup(dst_conn)
            finally:
                src_conn.close()
            self._init_schema()

    def wipe_all_data(self) -> None:
        """Completely clear all local index records, tags, roots, and reclaim space."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM indexed_files")
            conn.execute("DELETE FROM index_roots")
            conn.execute("DELETE FROM file_tags")
            conn.execute("DELETE FROM org_logs")
            conn.commit()
            conn.execute("VACUUM")
