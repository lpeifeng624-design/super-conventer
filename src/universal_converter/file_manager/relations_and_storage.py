"""File relationship analyzer (6 dimensions) and real-data local storage space analyzer."""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from universal_converter.file_manager.database import FileIndexDatabase
from universal_converter.file_manager.deduplicator import DuplicateDetector
from universal_converter.services.history_service import HistoryService


class FileRelationAnalyzer:
    """Discovers related files across 6 practical local dimensions."""

    def __init__(self, db: FileIndexDatabase, history_service: Optional[HistoryService] = None) -> None:
        self.db = db
        self.history_service = history_service

    def analyze(self, target_path: Path, *, time_window_seconds: float = 300.0) -> dict[str, list[str]]:
        resolved = str(Path(target_path).resolve())
        p = Path(resolved)
        parent_str = str(p.parent)
        stem_lower = p.stem.lower()

        relations: dict[str, list[str]] = {
            "same_folder": [],
            "same_stem_different_format": [],
            "same_hash": [],
            "same_conversion_batch": [],
            "same_creation_window": [],
            "same_metadata": [],
        }

        with self.db._lock, self.db._connect() as conn:
            target_row = conn.execute(
                "SELECT * FROM indexed_files WHERE file_path = ?", (resolved,)
            ).fetchone()
            all_rows = conn.execute(
                "SELECT file_path, file_name, extension, sha256, created_ts, metadata_json FROM indexed_files"
            ).fetchall()

        target_sha = target_row["sha256"] if target_row else ""
        target_ctime = float(target_row["created_ts"]) if target_row else (p.stat().st_ctime if p.exists() else 0.0)
        target_meta = target_row["metadata_json"] if target_row else "{}"

        for r in all_rows:
            fp = r["file_path"]
            if fp == resolved:
                continue
            rp = Path(fp)
            if str(rp.parent) == parent_str:
                relations["same_folder"].append(fp)
            if rp.stem.lower() == stem_lower and rp.suffix.lower() != p.suffix.lower():
                relations["same_stem_different_format"].append(fp)
            if target_sha and r["sha256"] == target_sha:
                relations["same_hash"].append(fp)
            if target_ctime > 0 and abs(float(r["created_ts"]) - target_ctime) <= time_window_seconds:
                relations["same_creation_window"].append(fp)
            if target_meta not in ("{}", "") and r["metadata_json"] == target_meta:
                relations["same_metadata"].append(fp)

        # Same conversion batch from HistoryService (if connected)
        if self.history_service is not None:
            try:
                entries = self.history_service.list_recent(limit=300)
                matched_tasks = {
                    e.task_id
                    for e in entries
                    if str(Path(e.input_path).resolve()) == resolved
                    or (e.output_path and str(Path(e.output_path).resolve()) == resolved)
                }
                for e in entries:
                    if e.task_id in matched_tasks or str(Path(e.input_path).resolve()) == resolved:
                        for cand in (e.input_path, e.output_path):
                            if cand and str(Path(cand).resolve()) != resolved:
                                relations["same_conversion_batch"].append(cand)
            except Exception:
                pass

        for k in relations:
            relations[k] = sorted(set(relations[k]))[:100]
        return relations


class StorageAnalyzer:
    """Real-data storage analyzer backed by indexed SQLite records + live cache/temp scan."""

    def __init__(self, db: FileIndexDatabase) -> None:
        self.db = db

    def analyze(
        self,
        *,
        large_file_min_bytes: int = 50 * 1024 * 1024,
        stale_days: int = 180,
        top_n: int = 20,
        cache_dirs: Optional[list[Path]] = None,
    ) -> dict[str, Any]:
        now = time.time()
        stale_cutoff = now - stale_days * 86400

        with self.db._lock, self.db._connect() as conn:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS total FROM indexed_files"
            ).fetchone()
            total_files = int(total_row["cnt"])
            total_bytes = int(total_row["total"])

            # 1. Category breakdown
            cat_rows = conn.execute(
                """
                SELECT category, COUNT(*) AS cnt, COALESCE(SUM(size_bytes), 0) AS bytes
                FROM indexed_files
                GROUP BY category
                ORDER BY bytes DESC
                """
            ).fetchall()
            by_category = [
                {
                    "category": r["category"],
                    "count": int(r["cnt"]),
                    "size_bytes": int(r["bytes"]),
                    "percent": round((int(r["bytes"]) / total_bytes * 100.0), 2) if total_bytes > 0 else 0.0,
                }
                for r in cat_rows
            ]

            # 2. Directory breakdown (computed from real indexed paths)
            dir_totals: dict[str, int] = {}
            dir_counts: dict[str, int] = {}
            for r in conn.execute("SELECT file_path, size_bytes FROM indexed_files").fetchall():
                parent = str(Path(r["file_path"]).parent)
                dir_totals[parent] = dir_totals.get(parent, 0) + int(r["size_bytes"])
                dir_counts[parent] = dir_counts.get(parent, 0) + 1
            top_directories = [
                {"directory": d, "size_bytes": sz, "file_count": dir_counts[d]}
                for d, sz in sorted(dir_totals.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
            ]

            # 3. Large files
            large_rows = conn.execute(
                """
                SELECT file_name, file_path, size_bytes, category, modified_ts
                FROM indexed_files
                WHERE size_bytes >= ?
                ORDER BY size_bytes DESC
                LIMIT ?
                """,
                (large_file_min_bytes, top_n),
            ).fetchall()
            large_files = [dict(r) for r in large_rows]

            # 4. Stale / long-unmodified files
            stale_rows = conn.execute(
                """
                SELECT file_name, file_path, size_bytes, category, modified_ts
                FROM indexed_files
                WHERE modified_ts > 0 AND modified_ts <= ?
                ORDER BY size_bytes DESC
                LIMIT ?
                """,
                (stale_cutoff, top_n),
            ).fetchall()
            stale_files = [dict(r) for r in stale_rows]

        # 5. Duplicate wasted space (real 3-tier detection)
        dup_report = DuplicateDetector(self.db).detect_exact_duplicates(verify_bytes=False)

        # 6. Cache & temporary directories actual disk usage
        scan_caches = cache_dirs if cache_dirs is not None else [
            Path(tempfile.gettempdir()) / "uc_preview_cache",
        ]
        cache_bytes = 0
        cache_files = 0
        for cdir in scan_caches:
            if cdir.exists() and cdir.is_dir():
                for root, _dirs, files in os.walk(cdir):
                    for fn in files:
                        try:
                            cache_bytes += (Path(root) / fn).stat().st_size
                            cache_files += 1
                        except OSError:
                            pass

        return {
            "total_files": total_files,
            "total_bytes": total_bytes,
            "by_category": by_category,
            "top_directories": top_directories,
            "large_files": large_files,
            "stale_files": stale_files,
            "duplicate_groups": len(dup_report.groups),
            "duplicate_reclaimable_bytes": dup_report.total_reclaimable_bytes,
            "cache_temp_bytes": cache_bytes,
            "cache_temp_files": cache_files,
        }
