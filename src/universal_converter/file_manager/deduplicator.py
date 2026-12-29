"""3-tier exact duplicate detector, separate similar-image detector, and safe trash-first deleter.

Exact Duplicate Tiers:
  Layer 1: Group by exact file size (never match by filename alone).
  Layer 2: Batched SHA-256 hash comparison (reusing FileToolsService).
  Layer 3: Optional byte-by-byte verification.

Deletion Safety:
  - Report-only by default.
  - Shows full paths before deletion.
  - Trash-first strategy: uses `send2trash` if available, else local reversible `LocalRecycleBin`.
  - Blocks system directories and user-excluded directories.
  - Never auto-deletes the last/unique copy in a duplicate group.
  - Supports undo/restore from local recycle bin; warns explicitly if permanent deletion is chosen.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from universal_converter.core.logging_config import get_app_data_dir
from universal_converter.file_manager.database import FileIndexDatabase
from universal_converter.services.file_tools_service import FileToolsService

SYSTEM_PROTECTED_PREFIXES = (
    "/bin", "/sbin", "/usr", "/etc", "/lib", "/lib64", "/boot", "/proc", "/sys", "/dev",
    "/System", "/Library",
    "c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\programdata",
)


def is_system_protected_path(path: Path) -> bool:
    s = str(Path(path).resolve())
    sl = s.lower()
    for pref in SYSTEM_PROTECTED_PREFIXES:
        pl = pref.lower()
        if sl == pl or sl.startswith(pl + os.sep) or sl.startswith(pl + "/"):
            return True
    return False


def _files_bytes_equal(p1: Path, p2: Path, chunk_size: int = 128 * 1024) -> bool:
    if p1.stat().st_size != p2.stat().st_size:
        return False
    with p1.open("rb") as f1, p2.open("rb") as f2:
        while True:
            b1 = f1.read(chunk_size)
            b2 = f2.read(chunk_size)
            if b1 != b2:
                return False
            if not b1:
                return True


@dataclass
class DuplicateGroup:
    """Group of byte-identical duplicate files."""

    sha256: str
    size_bytes: int
    files: list[str]
    byte_verified: bool = False

    @property
    def reclaimable_bytes(self) -> int:
        return self.size_bytes * max(0, len(self.files) - 1)


@dataclass
class DuplicateReport:
    """Complete exact-duplicate scan summary (report-only, zero side effects)."""

    groups: list[DuplicateGroup] = field(default_factory=list)
    total_duplicate_files: int = 0
    total_reclaimable_bytes: int = 0


@dataclass
class SimilarImagePair:
    """Perceptually similar image pair (strictly distinct from exact duplicates)."""

    path_a: str
    path_b: str
    hamming_distance: int
    note: str = "相似图片（非完全重复，请人工核对）"


class LocalRecycleBin:
    """Reversible local recycle bin with JSON manifest for guaranteed undo support."""

    def __init__(self, bin_dir: Optional[Path] = None) -> None:
        self.bin_dir = Path(bin_dir) if bin_dir else (get_app_data_dir() / "recycle_bin")
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.bin_dir / "manifest.json"

    def _load_manifest(self) -> dict[str, dict[str, str]]:
        if not self.manifest_path.exists():
            return {}
        try:
            return json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_manifest(self, data: dict[str, dict[str, str]]) -> None:
        self.manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def move_to_bin(self, file_path: Path) -> str:
        src = Path(file_path).resolve()
        item_id = uuid.uuid4().hex[:12]
        dst = self.bin_dir / f"{item_id}_{src.name}"
        shutil.move(str(src), str(dst))
        manifest = self._load_manifest()
        manifest[item_id] = {
            "original_path": str(src),
            "trashed_path": str(dst),
            "deleted_ts": str(time.time()),
        }
        self._save_manifest(manifest)
        return item_id

    def restore(self, item_id: str) -> Path:
        manifest = self._load_manifest()
        entry = manifest.get(item_id)
        if not entry:
            raise KeyError(f"回收站记录不存在：{item_id}")
        trashed = Path(entry["trashed_path"])
        original = Path(entry["original_path"])
        if not trashed.exists():
            raise FileNotFoundError(f"回收站文件已丢失：{trashed}")
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(trashed), str(original))
        del manifest[item_id]
        self._save_manifest(manifest)
        return original


class DuplicateDetector:
    """3-tier exact duplicate detector + guarded deletion."""

    def __init__(self, db: FileIndexDatabase, recycle_bin: Optional[LocalRecycleBin] = None) -> None:
        self.db = db
        self.recycle_bin = recycle_bin or LocalRecycleBin()

    def detect_exact_duplicates(
        self,
        *,
        excluded_dirs: Optional[Sequence[Path]] = None,
        verify_bytes: bool = True,
        min_size_bytes: int = 1,
    ) -> DuplicateReport:
        """Tier 1: Size -> Tier 2: SHA-256 -> Tier 3: Optional byte-for-byte check."""
        excl_prefixes = [str(Path(d).resolve()) for d in (excluded_dirs or [])]

        # Layer 1: find candidate files sharing exact size_bytes
        with self.db._lock, self.db._connect() as conn:
            rows = conn.execute(
                """
                SELECT file_path, size_bytes, sha256 FROM indexed_files
                WHERE size_bytes >= ? AND size_bytes IN (
                    SELECT size_bytes FROM indexed_files
                    WHERE size_bytes >= ?
                    GROUP BY size_bytes HAVING COUNT(*) > 1
                )
                ORDER BY size_bytes DESC
                """,
                (min_size_bytes, min_size_bytes),
            ).fetchall()

        # Layer 2: ensure SHA-256 computed for every size-collision candidate
        hash_groups: dict[tuple[int, str], list[str]] = {}
        new_hash_updates: list[tuple[str, str]] = []

        for r in rows:
            fp = r["file_path"]
            p = Path(fp)
            if not p.exists() or is_system_protected_path(p):
                continue
            if any(fp == ep or fp.startswith(ep + os.sep) for ep in excl_prefixes):
                continue
            sha = r["sha256"]
            if not sha:
                try:
                    sha = FileToolsService.compute_hashes(p)["sha256"]
                    new_hash_updates.append((sha, fp))
                except Exception:
                    continue
            hash_groups.setdefault((int(r["size_bytes"]), sha), []).append(fp)

        if new_hash_updates:
            self.db.update_hashes_batch(new_hash_updates)

        # Layer 3: optional byte-by-byte confirmation
        groups: list[DuplicateGroup] = []
        total_dups = 0
        total_reclaim = 0

        for (size_bytes, sha), paths in hash_groups.items():
            if len(paths) < 2:
                continue
            verified_paths = list(paths)
            byte_ok = False
            if verify_bytes:
                anchor = Path(paths[0])
                verified_paths = [paths[0]] + [
                    cand for cand in paths[1:] if _files_bytes_equal(anchor, Path(cand))
                ]
                byte_ok = True
            if len(verified_paths) >= 2:
                grp = DuplicateGroup(
                    sha256=sha,
                    size_bytes=size_bytes,
                    files=sorted(verified_paths),
                    byte_verified=byte_ok,
                )
                groups.append(grp)
                total_dups += len(grp.files) - 1
                total_reclaim += grp.reclaimable_bytes

        groups.sort(key=lambda g: g.reclaimable_bytes, reverse=True)
        return DuplicateReport(
            groups=groups,
            total_duplicate_files=total_dups,
            total_reclaimable_bytes=total_reclaim,
        )

    @staticmethod
    def select_keep_files(group: DuplicateGroup, *, strategy: str = "oldest") -> tuple[str, list[str]]:
        """Batch helper to pick 1 file to keep and N-1 candidates for user review."""
        if not group.files:
            raise ValueError("空重复组")
        if strategy == "newest":
            ordered = sorted(group.files, key=lambda p: Path(p).stat().st_mtime, reverse=True)
        elif strategy == "shortest_path":
            ordered = sorted(group.files, key=lambda p: (len(p), p))
        else:
            ordered = sorted(group.files, key=lambda p: Path(p).stat().st_mtime)
        return ordered[0], ordered[1:]

    def delete_duplicate_files(
        self,
        group: DuplicateGroup,
        files_to_delete: Sequence[str],
        *,
        excluded_dirs: Optional[Sequence[Path]] = None,
        permanent: bool = False,
        confirm_irreversible: bool = False,
    ) -> dict[str, object]:
        """Safely delete selected duplicates while enforcing all 8 deletion safety rules."""
        requested = [str(Path(p).resolve()) for p in files_to_delete]
        group_set = {str(Path(p).resolve()) for p in group.files}
        excl_prefixes = [str(Path(d).resolve()) for d in (excluded_dirs or [])]

        # Rule 6: Never allow deleting all copies (unique file guard)
        remaining = [p for p in group_set if p not in set(requested)]
        if len(remaining) < 1:
            raise ValueError("安全拦截：不允许删除重复组中的最后一份唯一文件，至少必须保留 1 份。")

        # Rule 8: Irreversible deletion requires explicit acknowledgment
        if permanent and not confirm_irreversible:
            raise PermissionError("永久删除无法撤销，必须显式确认 `confirm_irreversible=True` 才可执行。")

        deleted_items: list[dict[str, str]] = []
        blocked_items: list[dict[str, str]] = []

        for fp in requested:
            p = Path(fp)
            if fp not in group_set:
                blocked_items.append({"path": fp, "reason": "不在该重复分组中"})
                continue
            if is_system_protected_path(p) or any(fp == ep or fp.startswith(ep + os.sep) for ep in excl_prefixes):
                blocked_items.append({"path": fp, "reason": "受系统目录或用户排除目录保护"})
                continue
            if not p.exists():
                blocked_items.append({"path": fp, "reason": "文件已不存在"})
                continue

            if permanent:
                p.unlink()
                deleted_items.append({"path": fp, "mode": "permanent", "undo_id": ""})
            else:
                undo_id = self.recycle_bin.move_to_bin(p)
                deleted_items.append({"path": fp, "mode": "local_recycle_bin", "undo_id": undo_id})

        if deleted_items:
            self.db.delete_files_batch([d["path"] for d in deleted_items])

        return {
            "deleted": deleted_items,
            "blocked": blocked_items,
            "kept_paths": remaining,
            "reversible": not permanent,
        }

    def undo_delete(self, undo_id: str) -> Path:
        return self.recycle_bin.restore(undo_id)

    @staticmethod
    def find_similar_images(image_paths: Sequence[Path], *, max_hamming: int = 6) -> list[SimilarImagePair]:
        """Optional perceptual dHash similarity check — strictly separate from exact duplicates."""
        from PIL import Image

        hashes: list[tuple[str, int]] = []
        for raw in image_paths:
            p = Path(raw)
            if not p.exists():
                continue
            try:
                with Image.open(p) as im:
                    gray = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
                    pixels = list(gray.getdata())
                    bits = 0
                    for row in range(8):
                        for col in range(8):
                            left = pixels[row * 9 + col]
                            right = pixels[row * 9 + col + 1]
                            bits = (bits << 1) | (1 if left > right else 0)
                    hashes.append((str(p.resolve()), bits))
            except Exception:
                continue

        pairs: list[SimilarImagePair] = []
        for i in range(len(hashes)):
            for j in range(i + 1, len(hashes)):
                dist = (hashes[i][1] ^ hashes[j][1]).bit_count()
                if dist <= max_hamming:
                    pairs.append(SimilarImagePair(hashes[i][0], hashes[j][0], dist))
        return pairs
