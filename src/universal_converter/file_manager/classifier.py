"""Rule-driven virtual file classification system.

Default behavior is strictly non-destructive: generates virtual category trees
and saves virtual tags in SQLite without moving user files on disk.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional

from universal_converter.file_manager.database import FileIndexDatabase
from universal_converter.file_manager.indexer import classify_extension_and_mime

DEFAULT_CATEGORIES = (
    "Documents",
    "Images",
    "Videos",
    "Audio",
    "Archives",
    "3D Models",
    "Data",
    "Fonts",
    "Executables",
    "Others",
)


@dataclass
class ClassificationRule:
    """User-configurable rule for virtual categorization / tagging."""

    name: str
    tag: str
    extensions: list[str] = field(default_factory=list)
    mime_prefixes: list[str] = field(default_factory=list)
    name_keywords: list[str] = field(default_factory=list)
    min_size_bytes: Optional[int] = None
    max_size_bytes: Optional[int] = None
    modified_within_days: Optional[int] = None
    modified_older_than_days: Optional[int] = None

    def matches(self, row: dict[str, Any], *, now_ts: Optional[float] = None) -> bool:
        now = now_ts if now_ts is not None else time.time()
        ext = str(row.get("extension", "")).lower().lstrip(".")
        mime = str(row.get("mime_type", "")).lower()
        name = str(row.get("file_name", "")).lower()
        size = int(row.get("size_bytes", 0))
        mtime = float(row.get("modified_ts", 0.0))

        if self.extensions and ext not in {e.lower().lstrip(".") for e in self.extensions}:
            return False
        if self.mime_prefixes and not any(mime.startswith(p.lower()) for p in self.mime_prefixes):
            return False
        if self.name_keywords and not any(kw.lower() in name for kw in self.name_keywords):
            return False
        if self.min_size_bytes is not None and size < self.min_size_bytes:
            return False
        if self.max_size_bytes is not None and size > self.max_size_bytes:
            return False
        if self.modified_within_days is not None:
            if mtime < now - self.modified_within_days * 86400:
                return False
        if self.modified_older_than_days is not None:
            if mtime > now - self.modified_older_than_days * 86400:
                return False
        return True


class SmartFileClassifier:
    """Builds virtual category hierarchies and previews/applies custom virtual tags."""

    def __init__(self, db: FileIndexDatabase) -> None:
        self.db = db
        self._custom_rules: list[ClassificationRule] = []

    def add_rule(self, rule: ClassificationRule) -> None:
        self._custom_rules.append(rule)

    def list_rules(self) -> list[ClassificationRule]:
        return list(self._custom_rules)

    def get_default_category_tree(self) -> dict[str, dict[str, Any]]:
        """Return All Files/ -> 10 default categories with file counts and total bytes."""
        tree: dict[str, dict[str, Any]] = {
            cat: {"count": 0, "size_bytes": 0, "files": []} for cat in DEFAULT_CATEGORIES
        }
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                "SELECT file_path, file_name, extension, mime_type, size_bytes, category FROM indexed_files"
            ).fetchall()
        for r in rows:
            cat = r["category"] if r["category"] in tree else classify_extension_and_mime(r["extension"], r["mime_type"])
            if cat not in tree:
                cat = "Others"
            tree[cat]["count"] += 1
            tree[cat]["size_bytes"] += int(r["size_bytes"])
            if len(tree[cat]["files"]) < 200:
                tree[cat]["files"].append(r["file_path"])
        return tree

    def preview_rules(
        self,
        rules: Optional[list[ClassificationRule]] = None,
    ) -> list[dict[str, Any]]:
        """Preview virtual classification matches without moving or modifying any file."""
        active_rules = rules if rules is not None else self._custom_rules
        if not active_rules:
            return []
        now = time.time()
        with self.db._lock, self.db._connect() as conn:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT file_path, file_name, extension, mime_type, size_bytes, modified_ts, category FROM indexed_files"
                ).fetchall()
            ]
        previews: list[dict[str, Any]] = []
        for rule in active_rules:
            matched = [r["file_path"] for r in rows if rule.matches(r, now_ts=now)]
            previews.append(
                {
                    "rule_name": rule.name,
                    "tag": rule.tag,
                    "matched_count": len(matched),
                    "sample_paths": matched[:50],
                    "all_paths": matched,
                }
            )
        return previews

    def apply_virtual_tags(self, rules: Optional[list[ClassificationRule]] = None) -> int:
        """Persist virtual tags in SQLite (never moves files on disk)."""
        previews = self.preview_rules(rules)
        tag_rows: list[tuple[str, str, str]] = []
        for item in previews:
            for fp in item["all_paths"]:
                tag_rows.append((fp, item["tag"], item["rule_name"]))
        return self.db.save_virtual_tags(tag_rows)
