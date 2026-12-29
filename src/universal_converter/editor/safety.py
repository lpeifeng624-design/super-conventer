"""Edit safety utilities for Universal Converter lightweight editor.

Enforces personal-productivity safety guarantees:
- Read-only open by default (explicit edit unlock required in UI/session).
- Never overwrite original files by default (generates non-colliding copy path).
- Atomic temp-file write + replace so failed saves never corrupt files or lose edits.
- External modification detection via (mtime_ns, size_bytes) file snapshots.
- Bounded in-memory undo/redo stack for reversible editing operations.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Generic, Optional, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class FileSnapshot:
    """Lightweight stat snapshot used to detect external file modifications."""

    path: Path
    mtime_ns: int
    size_bytes: int

    @classmethod
    def capture(cls, path: Path) -> "FileSnapshot":
        stat = Path(path).stat()
        return cls(
            path=Path(path).resolve(),
            mtime_ns=stat.st_mtime_ns,
            size_bytes=stat.st_size,
        )


def check_external_conflict(snapshot: Optional[FileSnapshot]) -> tuple[bool, str]:
    """Return (has_conflict, reason) comparing current disk state to snapshot."""
    if snapshot is None:
        return False, ""
    if not snapshot.path.exists():
        return True, f"源文件已被外部删除或移动：{snapshot.path.name}"
    try:
        current = FileSnapshot.capture(snapshot.path)
    except OSError as exc:
        return True, f"无法读取源文件状态：{exc}"
    if current.mtime_ns != snapshot.mtime_ns or current.size_bytes != snapshot.size_bytes:
        return (
            True,
            f"检测到源文件在外部被修改（原大小 {snapshot.size_bytes}B，现大小 {current.size_bytes}B），"
            "已阻止覆盖，请另存为新文件或重新加载。",
        )
    return False, ""


def resolve_safe_save_path(
    source_path: Path,
    target_path: Optional[Path] = None,
    *,
    suffix_tag: str = "_edited",
    new_ext: Optional[str] = None,
    allow_overwrite: bool = False,
) -> Path:
    """Resolve a safe output path.

    By default (`allow_overwrite=False`), NEVER overwrites `source_path` and never
    silently clobbers an existing file—instead appends `_edited`, `_edited_2`, etc.
    """
    src = Path(source_path).resolve()
    ext = (new_ext if new_ext is not None else src.suffix).lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"

    if target_path is not None:
        candidate = Path(target_path).resolve()
        if candidate == src and not allow_overwrite:
            candidate = src.with_name(f"{src.stem}{suffix_tag}{ext}")
    else:
        candidate = src.with_name(f"{src.stem}{suffix_tag}{ext}")

    if not allow_overwrite and candidate.exists():
        stem_base = candidate.stem
        counter = 2
        while True:
            alt = candidate.with_name(f"{stem_base}_{counter}{candidate.suffix}")
            if not alt.exists():
                candidate = alt
                break
            counter += 1

    # Validate parent directory writability before committing
    parent = candidate.parent
    parent.mkdir(parents=True, exist_ok=True)
    if not os.access(parent, os.W_OK):
        raise PermissionError(f"目标目录不可写：{parent}")
    return candidate


def atomic_write_bytes(target_path: Path, data: bytes) -> Path:
    """Atomically write bytes via a same-directory temp file + os.replace()."""
    target = Path(target_path)
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.stem}_", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


class UndoRedoStack(Generic[T]):
    """Bounded snapshot-based undo/redo stack."""

    def __init__(self, max_steps: int = 50) -> None:
        self._max_steps = max(2, int(max_steps))
        self._undo: list[T] = []
        self._redo: list[T] = []

    def reset(self, initial_state: T) -> None:
        self._undo = [initial_state]
        self._redo.clear()

    def push(self, state: T) -> None:
        self._undo.append(state)
        if len(self._undo) > self._max_steps:
            self._undo.pop(0)
        self._redo.clear()

    @property
    def current(self) -> Optional[T]:
        return self._undo[-1] if self._undo else None

    @property
    def can_undo(self) -> bool:
        return len(self._undo) > 1

    @property
    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def undo(self) -> Optional[T]:
        if not self.can_undo:
            return self.current
        state = self._undo.pop()
        self._redo.append(state)
        return self._undo[-1]

    def redo(self) -> Optional[T]:
        if not self.can_redo:
            return self.current
        state = self._redo.pop()
        self._undo.append(state)
        return state


@dataclass
class EditResult:
    """Standardized return object for all lightweight edit operations."""

    success: bool
    operation: str
    source_path: Optional[Path] = None
    output_path: Optional[Path] = None
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    details: dict[str, object] = field(default_factory=dict)
