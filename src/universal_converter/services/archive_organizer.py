"""安全自动归档与文件管理服务：支持按格式/类型/日期/名称规则/来源目录/工作流归档，默认复制、移动需显式确认、防覆盖重命名、全量操作日志与安全回滚。"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.services.smart_inspector import SmartFileInspector


@dataclass
class ArchiveOperationEntry:
    """单文件归档操作记录（支持精确回滚）。"""

    source_path: str
    dest_path: str
    operation: str  # "copy" | "move"
    status: str  # "completed" | "failed" | "skipped"
    category: str = ""
    detected_format: str = ""
    message: str = ""
    rolled_back: bool = False


@dataclass
class ArchiveBatchLog:
    """一次归档任务的完整可持久化日志。"""

    batch_id: str
    created_at: str
    rule_mode: str
    operation: str
    target_root: str
    entries: list[ArchiveOperationEntry] = field(default_factory=list)

    @property
    def completed_count(self) -> int:
        return sum(1 for e in self.entries if e.status == "completed")

    @property
    def failed_count(self) -> int:
        return sum(1 for e in self.entries if e.status == "failed")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ArchiveBatchLog":
        entries = [ArchiveOperationEntry(**e) for e in data.get("entries", [])]
        return cls(
            batch_id=data["batch_id"],
            created_at=data["created_at"],
            rule_mode=data["rule_mode"],
            operation=data["operation"],
            target_root=data["target_root"],
            entries=entries,
        )


def _safe_non_overwriting_path(dest: Path) -> Path:
    """严格防止覆盖已有文件：若目标已存在，自动生成 name (1).ext 递增文件名。"""
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    parent = dest.parent
    idx = 1
    while True:
        candidate = parent / f"{stem} ({idx}){suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


class ArchiveOrganizer:
    """安全自动归档服务（默认复制，移动需显式二次确认，绝不覆盖现有文件，支持回滚）。"""

    SUPPORTED_MODES = (
        "by_format",
        "by_category",
        "by_date",
        "by_name_rule",
        "by_source_dir",
        "by_workflow",
    )

    def __init__(
        self,
        inspector: SmartFileInspector | None = None,
        log_dir: Path | str | None = None,
    ) -> None:
        self._inspector = inspector or SmartFileInspector()
        self._log_dir = Path(log_dir).expanduser().resolve() if log_dir else None
        if self._log_dir:
            self._log_dir.mkdir(parents=True, exist_ok=True)
        self._history: list[ArchiveBatchLog] = []

    def organize(
        self,
        files: list[Path | str],
        target_root: Path | str,
        *,
        mode: str = "by_category",
        operation: str = "copy",
        confirm_move: bool = False,
        workflow_name: str = "",
        name_regex: str = r"^([A-Za-z0-9_\u4e00-\u9fff]+)[_\-\s]",
        date_format: str = "%Y-%m-%d",
    ) -> ArchiveBatchLog:
        """按指定规则归档文件，返回完整操作日志（可用于回滚）。"""
        if mode not in self.SUPPORTED_MODES:
            raise ValueError(f"不支持的归档模式：{mode}，可选：{self.SUPPORTED_MODES}")
        if operation not in ("copy", "move"):
            raise ValueError(f"不支持的文件操作：{operation}，仅允许 'copy' 或 'move'")
        if operation == "move" and not confirm_move:
            raise ValueError("移动原文件属于高风险操作，必须显式传入 confirm_move=True 确认")

        root = Path(target_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)

        batch_log = ArchiveBatchLog(
            batch_id=f"arc_{uuid.uuid4().hex[:10]}",
            created_at=datetime.now().isoformat(timespec="seconds"),
            rule_mode=mode,
            operation=operation,
            target_root=str(root),
        )

        for raw in files:
            src = Path(raw).expanduser().resolve()
            if not src.exists() or not src.is_file():
                batch_log.entries.append(
                    ArchiveOperationEntry(
                        source_path=str(src),
                        dest_path="",
                        operation=operation,
                        status="failed",
                        message="源文件不存在或不是普通文件",
                    )
                )
                continue

            try:
                profile = self._inspector.inspect(src)
                subdir_name = self._compute_subdir(
                    src=src,
                    detected_format=profile.detected_format,
                    category=profile.smart_category,
                    mode=mode,
                    workflow_name=workflow_name,
                    name_regex=name_regex,
                    date_format=date_format,
                )
                dest_dir = root / subdir_name
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_path = _safe_non_overwriting_path(dest_dir / src.name)

                # 防止同路径自复制/自移动
                if dest_path.resolve() == src:
                    batch_log.entries.append(
                        ArchiveOperationEntry(
                            source_path=str(src),
                            dest_path=str(dest_path),
                            operation=operation,
                            status="skipped",
                            category=profile.smart_category,
                            detected_format=profile.detected_format,
                            message="目标路径与源路径相同，已跳过",
                        )
                    )
                    continue

                if operation == "copy":
                    shutil.copy2(src, dest_path)
                else:
                    shutil.move(str(src), str(dest_path))

                batch_log.entries.append(
                    ArchiveOperationEntry(
                        source_path=str(src),
                        dest_path=str(dest_path),
                        operation=operation,
                        status="completed",
                        category=profile.smart_category,
                        detected_format=profile.detected_format,
                        message="归档成功",
                    )
                )
            except Exception as exc:
                batch_log.entries.append(
                    ArchiveOperationEntry(
                        source_path=str(src),
                        dest_path="",
                        operation=operation,
                        status="failed",
                        message=f"归档失败（原文件已保留）：{exc}",
                    )
                )

        self._history.append(batch_log)
        if self._log_dir:
            log_file = self._log_dir / f"{batch_log.batch_id}.json"
            log_file.write_text(json.dumps(batch_log.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        return batch_log

    @staticmethod
    def _compute_subdir(
        *,
        src: Path,
        detected_format: str,
        category: str,
        mode: str,
        workflow_name: str,
        name_regex: str,
        date_format: str,
    ) -> str:
        if mode == "by_format":
            fmt = (detected_format or src.suffix.lstrip(".") or "unknown").upper()
            return re.sub(r'[<>:"/\\|?*]', "_", fmt)
        if mode == "by_category":
            return re.sub(r'[<>:"/\\|?*]', "_", category or "未知文件")
        if mode == "by_date":
            try:
                dt = datetime.fromtimestamp(src.stat().st_mtime)
            except OSError:
                dt = datetime.now()
            return dt.strftime(date_format)
        if mode == "by_name_rule":
            m = re.search(name_regex, src.stem)
            group_name = m.group(1) if m else "其他"
            return re.sub(r'[<>:"/\\|?*]', "_", group_name)
        if mode == "by_source_dir":
            return re.sub(r'[<>:"/\\|?*]', "_", src.parent.name or "根目录")
        if mode == "by_workflow":
            wf = workflow_name.strip() or "默认工作流"
            return re.sub(r'[<>:"/\\|?*]', "_", wf)
        return "其他"

    def rollback(self, batch_log: ArchiveBatchLog) -> dict[str, int]:
        """安全回滚一次归档操作：copy 模式删除副本，move 模式安全移回原位置（不覆盖）。"""
        restored = 0
        failed = 0
        for entry in reversed(batch_log.entries):
            if entry.status != "completed" or entry.rolled_back:
                continue
            dest = Path(entry.dest_path)
            src = Path(entry.source_path)
            try:
                if entry.operation == "copy":
                    if dest.exists() and dest.is_file():
                        dest.unlink()
                    entry.rolled_back = True
                    restored += 1
                elif entry.operation == "move":
                    if dest.exists():
                        src.parent.mkdir(parents=True, exist_ok=True)
                        target_back = _safe_non_overwriting_path(src)
                        shutil.move(str(dest), str(target_back))
                        entry.rolled_back = True
                        restored += 1
                    else:
                        failed += 1
            except Exception:
                failed += 1

        if self._log_dir:
            log_file = self._log_dir / f"{batch_log.batch_id}.json"
            log_file.write_text(json.dumps(batch_log.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        return {"restored": restored, "failed": failed}

    def list_logs(self) -> list[ArchiveBatchLog]:
        return list(self._history)


_CATEGORY_FOLDER_MAP: dict[str, str] = {
    "image": "Images",
    "document": "Documents",
    "pdf": "Documents",
    "spreadsheet": "Documents",
    "presentation": "Documents",
    "ebook": "Documents",
    "video": "Videos",
    "audio": "Audio",
    "archive": "Archives",
    "model3d": "3D",
    "data": "Data",
    "pro_data": "Data",
    "font": "Fonts",
}


def build_output_destination(
    source_path: Path | str,
    target_format: str,
    *,
    output_strategy: str = "custom_dir",
    custom_dir: Path | str | None = None,
    category: str = "",
    task_name: str = "default_task",
    naming_rule: str = "original",
    custom_prefix: str = "",
    sequence_index: int = 1,
    date_str: str | None = None,
) -> Path:
    """按输出策略与自定义命名规则计算安全的输出文件路径（严格防覆盖重名文件与原文件）。"""
    src = Path(source_path).expanduser().resolve()
    ext = "." + target_format.strip().lower().lstrip(".")
    d_str = date_str or datetime.now().strftime("%Y-%m-%d")

    if output_strategy == "source_dir":
        out_dir = src.parent
    elif output_strategy == "auto_subdir":
        out_dir = src.parent / "Converted"
    elif output_strategy == "by_category":
        base = Path(custom_dir).expanduser().resolve() if custom_dir else (src.parent / "Converted")
        folder = _CATEGORY_FOLDER_MAP.get(category.lower(), "Others")
        out_dir = base / folder
    elif output_strategy == "by_date":
        base = Path(custom_dir).expanduser().resolve() if custom_dir else (src.parent / "Converted")
        out_dir = base / d_str
    elif output_strategy == "by_task":
        base = Path(custom_dir).expanduser().resolve() if custom_dir else (src.parent / "Converted")
        safe_task = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "_", task_name).strip("_") or "task"
        out_dir = base / safe_task
    else:  # custom_dir
        out_dir = Path(custom_dir).expanduser().resolve() if custom_dir else (src.parent / "Converted")

    out_dir.mkdir(parents=True, exist_ok=True)
    stem = src.stem
    if naming_rule == "original_with_target":
        new_stem = f"{stem}_{target_format.strip().lower().lstrip('.')}"
    elif naming_rule == "date_prefix":
        new_stem = f"{d_str}_{stem}"
    elif naming_rule == "custom_prefix":
        new_stem = f"{custom_prefix}{stem}"
    elif naming_rule == "sequence":
        new_stem = f"{sequence_index:03d}_{stem}"
    else:
        new_stem = stem

    candidate = out_dir / f"{new_stem}{ext}"
    if candidate.resolve() == src:
        candidate = out_dir / f"{new_stem}_converted{ext}"
    return _safe_non_overwriting_path(candidate)
