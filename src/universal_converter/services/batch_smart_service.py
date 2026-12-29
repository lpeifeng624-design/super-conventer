"""批量智能处理中心：支持多文件/文件夹递归扫描、多条件筛选、按类别自动分组统计、分组/单文件独立目标覆盖与单文件故障隔离执行。"""

from __future__ import annotations

import fnmatch
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.services.recommendation_service import SmartRecommendationService
from universal_converter.services.smart_inspector import SmartFileInspector, SmartFileProfile


@dataclass
class BatchFilterCriteria:
    """批量文件多条件筛选规则。"""

    include_extensions: list[str] = field(default_factory=list)
    exclude_extensions: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    min_size_bytes: int | None = None
    max_size_bytes: int | None = None
    modified_after_ts: float | None = None
    modified_before_ts: float | None = None
    name_contains: str = ""
    name_glob: str = ""
    exclude_patterns: list[str] = field(default_factory=list)
    include_subdirs: list[str] = field(default_factory=list)

    def matches(self, path: Path, profile: SmartFileProfile | None = None, base_dir: Path | None = None) -> bool:
        ext = path.suffix.lower().lstrip(".")
        name = path.name
        name_lower = name.lower()

        if self.include_extensions:
            allowed = {e.lower().lstrip(".") for e in self.include_extensions}
            if ext not in allowed and (profile is None or profile.detected_format not in allowed):
                return False

        if self.exclude_extensions:
            blocked = {e.lower().lstrip(".") for e in self.exclude_extensions}
            if ext in blocked or (profile is not None and profile.detected_format in blocked):
                return False

        if self.name_contains and self.name_contains.lower() not in name_lower:
            return False

        if self.name_glob and not fnmatch.fnmatch(name_lower, self.name_glob.lower()):
            return False

        for pat in self.exclude_patterns:
            if pat and fnmatch.fnmatch(name_lower, pat.lower()):
                return False

        if self.include_subdirs and base_dir is not None:
            try:
                rel = path.relative_to(base_dir).as_posix()
                if not any(rel.startswith(sd.strip("/") + "/") or rel == sd.strip("/") for sd in self.include_subdirs):
                    return False
            except ValueError:
                pass

        try:
            st = path.stat()
            size = st.st_size
            mtime = st.st_mtime
        except OSError:
            return False

        if self.min_size_bytes is not None and size < self.min_size_bytes:
            return False
        if self.max_size_bytes is not None and size > self.max_size_bytes:
            return False
        if self.modified_after_ts is not None and mtime < self.modified_after_ts:
            return False
        if self.modified_before_ts is not None and mtime > self.modified_before_ts:
            return False

        if self.categories and profile is not None:
            if profile.smart_category not in self.categories:
                return False

        return True


@dataclass
class BatchFileItem:
    """批量队列中的单个文件条目。"""

    profile: SmartFileProfile
    target_format: str = ""
    options: dict[str, Any] = field(default_factory=dict)
    override_target: str = ""

    @property
    def effective_target(self) -> str:
        return (self.override_target or self.target_format).strip().lower()


@dataclass
class BatchCategoryGroup:
    """按智能分类聚合后的分组视图。"""

    category: str
    items: list[BatchFileItem] = field(default_factory=list)
    group_target_format: str = ""
    group_options: dict[str, Any] = field(default_factory=dict)

    @property
    def file_count(self) -> int:
        return len(self.items)

    @property
    def total_size_bytes(self) -> int:
        return sum(i.profile.file_size_bytes for i in self.items)

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "file_count": self.file_count,
            "total_size_bytes": self.total_size_bytes,
            "group_target_format": self.group_target_format,
        }


@dataclass
class BatchFileResult:
    """单文件批量转换结果（故障完全隔离）。"""

    input_path: str
    category: str
    source_format: str
    target_format: str
    status: str  # "completed" | "skipped" | "failed" | "cancelled"
    output_path: str = ""
    message: str = ""
    duration_sec: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BatchExecutionReport:
    """批量智能处理执行汇总报告。"""

    total_files: int
    completed: int
    skipped: int
    failed: int
    cancelled: int
    elapsed_sec: float
    results: list[BatchFileResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class BatchSmartService:
    """批量智能分组、筛选与故障隔离执行服务。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        inspector: SmartFileInspector | None = None,
        recommender: SmartRecommendationService | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._inspector = inspector or SmartFileInspector()
        self._recommender = recommender or SmartRecommendationService(dispatcher, self._inspector)

    def scan_and_group(
        self,
        inputs: list[Path | str],
        *,
        recursive: bool = True,
        filters: BatchFilterCriteria | None = None,
        auto_recommend_targets: bool = True,
    ) -> dict[str, BatchCategoryGroup]:
        """扫描文件或文件夹，应用筛选条件，并按 11 大智能类别分组统计。"""
        criteria = filters or BatchFilterCriteria()
        discovered: list[tuple[Path, Path | None]] = []
        seen: set[Path] = set()

        for raw in inputs:
            p = Path(raw).expanduser().resolve()
            if not p.exists():
                continue
            if p.is_file():
                if p not in seen:
                    seen.add(p)
                    discovered.append((p, p.parent))
            elif p.is_dir():
                iterator = p.rglob("*") if recursive else p.glob("*")
                for child in sorted(iterator):
                    if child.is_file() and child not in seen:
                        seen.add(child)
                        discovered.append((child, p))

        groups: dict[str, BatchCategoryGroup] = {}
        for fpath, base_dir in discovered:
            try:
                profile = self._inspector.inspect(fpath)
            except Exception:
                continue
            if not criteria.matches(fpath, profile=profile, base_dir=base_dir):
                continue

            cat = profile.smart_category
            if cat not in groups:
                groups[cat] = BatchCategoryGroup(category=cat)

            default_target = ""
            default_opts: dict[str, Any] = {}
            if auto_recommend_targets and not profile.is_unknown:
                _, recs = self._recommender.recommend(fpath)
                if recs:
                    default_target = recs[0].target_format
                    default_opts = dict(recs[0].recommended_options)

            item = BatchFileItem(profile=profile, target_format=default_target, options=default_opts)
            groups[cat].items.append(item)
            if not groups[cat].group_target_format and default_target:
                groups[cat].group_target_format = default_target
                groups[cat].group_options = dict(default_opts)

        return groups

    @staticmethod
    def set_group_target(
        groups: dict[str, BatchCategoryGroup],
        category: str,
        target_format: str,
        options: dict[str, Any] | None = None,
    ) -> None:
        """为指定分类组统一设置目标格式（不覆盖已有单文件独立覆盖项）。"""
        group = groups.get(category)
        if not group:
            return
        group.group_target_format = target_format.strip().lower()
        if options is not None:
            group.group_options = dict(options)
        for item in group.items:
            item.target_format = group.group_target_format
            if options is not None:
                item.options = dict(options)

    @staticmethod
    def set_file_target_override(
        groups: dict[str, BatchCategoryGroup],
        file_path: Path | str,
        target_format: str,
        options: dict[str, Any] | None = None,
    ) -> bool:
        """为单个文件设置独立目标格式覆盖。"""
        target_resolved = str(Path(file_path).expanduser().resolve())
        for group in groups.values():
            for item in group.items:
                if item.profile.file_path == target_resolved:
                    item.override_target = target_format.strip().lower()
                    if options is not None:
                        item.options = dict(options)
                    return True
        return False

    def execute_groups(
        self,
        groups: dict[str, BatchCategoryGroup],
        output_dir: Path | str,
        *,
        conflict_policy: str = "rename",
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[int, int, BatchFileResult], None] | None = None,
    ) -> BatchExecutionReport:
        """按分组执行批量转换，严格隔离单文件故障，未知或未设目标的文件安全跳过不碰原文件。"""
        out_root = Path(output_dir).expanduser().resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()

        all_items: list[BatchFileItem] = [item for grp in groups.values() for item in grp.items]
        total = len(all_items)
        results: list[BatchFileResult] = []
        completed = skipped = failed = cancelled = 0

        for idx, item in enumerate(all_items, start=1):
            if cancel_event is not None and cancel_event.is_set():
                res = BatchFileResult(
                    input_path=item.profile.file_path,
                    category=item.profile.smart_category,
                    source_format=item.profile.detected_format,
                    target_format=item.effective_target,
                    status="cancelled",
                    message="任务已被用户取消",
                )
                results.append(res)
                cancelled += 1
                if progress_callback:
                    progress_callback(idx, total, res)
                continue

            target = item.effective_target
            if item.profile.is_unknown or not target:
                res = BatchFileResult(
                    input_path=item.profile.file_path,
                    category=item.profile.smart_category,
                    source_format=item.profile.detected_format,
                    target_format=target,
                    status="skipped",
                    message="未知格式或未指定目标格式，已安全跳过（原文件未改动）",
                )
                results.append(res)
                skipped += 1
                if progress_callback:
                    progress_callback(idx, total, res)
                continue

            if item.profile.detected_format == target:
                res = BatchFileResult(
                    input_path=item.profile.file_path,
                    category=item.profile.smart_category,
                    source_format=item.profile.detected_format,
                    target_format=target,
                    status="skipped",
                    message="源格式与目标格式相同，已跳过",
                )
                results.append(res)
                skipped += 1
                if progress_callback:
                    progress_callback(idx, total, res)
                continue

            item_t0 = time.perf_counter()
            try:
                req = ConversionRequest(
                    input_path=Path(item.profile.file_path),
                    output_dir=out_root,
                    target_format=target,
                    options=dict(item.options),
                    conflict_policy=conflict_policy,
                )
                conv = self._dispatcher.convert(req, cancel_event=cancel_event)
                dur = round(time.perf_counter() - item_t0, 4)
                if conv.success:
                    res = BatchFileResult(
                        input_path=item.profile.file_path,
                        category=item.profile.smart_category,
                        source_format=item.profile.detected_format,
                        target_format=target,
                        status="completed",
                        output_path=str(conv.output_files[0]) if getattr(conv, "output_files", None) else "",
                        message="转换成功",
                        duration_sec=dur,
                    )
                    completed += 1
                else:
                    res = BatchFileResult(
                        input_path=item.profile.file_path,
                        category=item.profile.smart_category,
                        source_format=item.profile.detected_format,
                        target_format=target,
                        status="failed",
                        message=getattr(conv, "error_message", "") or "转换失败",
                        duration_sec=dur,
                    )
                    failed += 1
            except Exception as exc:
                dur = round(time.perf_counter() - item_t0, 4)
                res = BatchFileResult(
                    input_path=item.profile.file_path,
                    category=item.profile.smart_category,
                    source_format=item.profile.detected_format,
                    target_format=target,
                    status="failed",
                    message=str(exc),
                    duration_sec=dur,
                )
                failed += 1

            results.append(res)
            if progress_callback:
                progress_callback(idx, total, res)

        return BatchExecutionReport(
            total_files=total,
            completed=completed,
            skipped=skipped,
            failed=failed,
            cancelled=cancelled,
            elapsed_sec=round(time.perf_counter() - t0, 4),
            results=results,
        )
