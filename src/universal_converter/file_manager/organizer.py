"""Plan-first smart file organizer with conflict handling, operation logs, and rollback.

Never moves or deletes files automatically:
1. User defines or picks OrganizationRules.
2. `generate_plan()` builds an explicit preview list with status='待确认'.
3. Only after explicit confirmation does `execute_plan()` apply the moves/copies,
   logging every step in SQLite so `rollback_batch()` can restore files cleanly.
"""

from __future__ import annotations

import shutil
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional, Sequence

from universal_converter.file_manager.database import FileIndexDatabase


@dataclass
class OrganizationRule:
    """Declarative smart organization rule."""

    name: str
    target_root: Path
    mode: str = "flat"  # "flat" | "by_year_month" | "by_extension" | "review_list"
    action: str = "move"  # "move" | "copy" | "flag_only"
    source_dir_contains: str = ""
    extensions: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    min_size_bytes: Optional[int] = None
    unmodified_older_than_days: Optional[int] = None


@dataclass
class OrganizationPlanItem:
    """Preview item shown to user before any disk mutation occurs."""

    source_path: Path
    target_path: Path
    action: str  # "移动" | "复制" | "标记待整理"
    rule_name: str
    status: str = "待确认"
    conflict: bool = False
    reason: str = ""


def _resolve_non_colliding_target(target: Path) -> Path:
    if not target.exists():
        return target
    idx = 2
    while True:
        cand = target.with_name(f"{target.stem}_{idx}{target.suffix}")
        if not cand.exists():
            return cand
        idx += 1


class SmartFileOrganizer:
    """Generates previewable organization plans, executes confirmed batches, and rolls back."""

    def __init__(self, db: FileIndexDatabase) -> None:
        self.db = db

    def generate_plan(
        self,
        rules: Sequence[OrganizationRule],
        *,
        now_ts: Optional[float] = None,
    ) -> list[OrganizationPlanItem]:
        """Generate a dry-run plan from indexed files without touching disk."""
        now = now_ts if now_ts is not None else time.time()
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, file_name, extension, category, size_bytes, modified_ts FROM indexed_files"
            ).fetchall()

        plan: list[OrganizationPlanItem] = []
        claimed_sources: set[str] = set()

        for r in rows:
            fp_str = r["file_path"]
            if fp_str in claimed_sources:
                continue
            src = Path(fp_str)
            if not src.exists():
                continue

            ext = (r["extension"] or "").lower().lstrip(".")
            cat = r["category"] or "Others"
            size = int(r["size_bytes"])
            mtime = float(r["modified_ts"])

            for rule in rules:
                if rule.source_dir_contains and rule.source_dir_contains.lower() not in fp_str.lower():
                    continue
                if rule.extensions and ext not in {e.lower().lstrip(".") for e in rule.extensions}:
                    continue
                if rule.categories and cat not in rule.categories:
                    continue
                if rule.min_size_bytes is not None and size < rule.min_size_bytes:
                    continue
                if rule.unmodified_older_than_days is not None:
                    if mtime > now - rule.unmodified_older_than_days * 86400:
                        continue

                base_target = Path(rule.target_root).resolve()
                if rule.mode == "by_year_month":
                    dt = datetime.fromtimestamp(mtime)
                    dest_dir = base_target / f"{dt.year:04d}" / f"{dt.month:02d}"
                elif rule.mode == "by_extension":
                    dest_dir = base_target / (ext.upper() if ext else "NO_EXT")
                elif rule.mode == "review_list":
                    dest_dir = base_target / "待整理"
                else:
                    dest_dir = base_target

                target = dest_dir / src.name
                if target.resolve() == src.resolve():
                    continue

                action_cn = {"move": "移动", "copy": "复制", "flag_only": "标记待整理"}.get(rule.action, "移动")
                plan.append(
                    OrganizationPlanItem(
                        source_path=src,
                        target_path=target,
                        action=action_cn,
                        rule_name=rule.name,
                        status="待确认",
                        conflict=target.exists(),
                        reason=f"命中规则：{rule.name}",
                    )
                )
                claimed_sources.add(fp_str)
                break

        return plan

    def execute_plan(
        self,
        plan_items: Sequence[OrganizationPlanItem],
        *,
        confirmed: bool = False,
        conflict_policy: str = "rename",  # "rename" | "skip" | "overwrite"
    ) -> dict[str, object]:
        """Execute a user-confirmed organization plan and persist logs for rollback."""
        if not confirmed:
            raise PermissionError("安全保护：整理操作必须经过用户明确确认（confirmed=True）才能执行。")

        batch_id = f"org_{uuid.uuid4().hex[:10]}"
        succeeded: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []
        failed: list[dict[str, str]] = []

        for item in plan_items:
            src = Path(item.source_path)
            dst = Path(item.target_path)

            if item.action == "标记待整理":
                self.db.save_virtual_tags([(str(src), "待整理", item.rule_name)])
                self.db.log_org_action(batch_id, str(src), str(src), "flag_only", "ok", "已添加虚拟待整理标签")
                succeeded.append({"source": str(src), "target": str(src), "action": "flag_only"})
                continue

            if not src.exists():
                self.db.log_org_action(batch_id, str(src), str(dst), item.action, "failed", "源文件不存在")
                failed.append({"source": str(src), "reason": "源文件不存在"})
                continue

            if dst.exists():
                if conflict_policy == "skip":
                    self.db.log_org_action(batch_id, str(src), str(dst), item.action, "skipped", "目标重名已跳过")
                    skipped.append({"source": str(src), "target": str(dst), "reason": "目标已存在"})
                    continue
                if conflict_policy == "rename":
                    dst = _resolve_non_colliding_target(dst)

            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if item.action == "复制":
                    shutil.copy2(str(src), str(dst))
                    act_code = "copy"
                else:
                    shutil.move(str(src), str(dst))
                    act_code = "move"
                    # Update index path immediately so search stays accurate
                    with self.db._lock, self.db._connect() as conn:
                        conn.execute(
                            "UPDATE indexed_files SET file_path = ?, file_name = ? WHERE file_path = ?",
                            (str(dst.resolve()), dst.name, str(src.resolve())),
                        )
                        conn.commit()
                self.db.log_org_action(batch_id, str(src), str(dst), act_code, "ok", "")
                succeeded.append({"source": str(src), "target": str(dst), "action": act_code})
            except Exception as exc:
                self.db.log_org_action(batch_id, str(src), str(dst), item.action, "failed", str(exc))
                failed.append({"source": str(src), "reason": str(exc)})

        return {
            "batch_id": batch_id,
            "succeeded": succeeded,
            "skipped": skipped,
            "failed": failed,
        }

    def rollback_batch(self, batch_id: str) -> dict[str, int]:
        """Undo a previously executed organization batch using SQLite org_logs."""
        logs = self.db.get_org_batch_logs(batch_id)
        restored = 0
        failed = 0
        for row in logs:
            if row["status"] != "ok":
                continue
            src = Path(row["source_path"])
            dst = Path(row["target_path"])
            act = row["action"]
            try:
                if act == "move" and dst.exists():
                    src.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dst), str(src))
                    with self.db._lock, self.db._connect() as conn:
                        conn.execute(
                            "UPDATE indexed_files SET file_path = ?, file_name = ? WHERE file_path = ?",
                            (str(src.resolve()), src.name, str(dst.resolve())),
                        )
                        conn.commit()
                    restored += 1
                elif act == "copy" and dst.exists():
                    dst.unlink()
                    restored += 1
            except Exception:
                failed += 1
        return {"restored": restored, "failed": failed}
