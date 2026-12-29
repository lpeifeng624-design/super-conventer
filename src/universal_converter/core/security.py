"""安全校验、路径防护、冲突命名、临时目录隔离与安全子进程工具。"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

from .exceptions import SecurityValidationError
from .models import ConflictPolicy

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# 允许常规格式（mp4/7z/docx）以及单层复合格式（tar.gz），严禁路径分隔符或连续点号
_VALID_FORMAT_RE = re.compile(r"^[a-z0-9]{1,12}(\.[a-z0-9]{1,8})?$")


class SecurityGuard:
    """集中式安全与文件系统防护工具。"""

    MAX_INPUT_FILE_BYTES: int = 2 * 1024 * 1024 * 1024  # 2 GiB 默认安全上限

    @classmethod
    def normalize_format(cls, fmt: str) -> str:
        """规范化并校验格式名称，防止注入非法字符或路径分隔符。"""
        cleaned = fmt.strip().lower().lstrip(".")
        if not cleaned or not _VALID_FORMAT_RE.match(cleaned):
            raise SecurityValidationError(f"非法的格式名称：{fmt!r}")
        return cleaned

    @classmethod
    def validate_input_file(cls, file_path: Path, max_bytes: int | None = None) -> Path:
        """校验输入文件存在、为普通文件、可读且不超过安全体积上限。"""
        resolved = Path(file_path).expanduser().resolve()
        if not resolved.exists():
            raise SecurityValidationError(f"输入文件不存在：{resolved}")
        if not resolved.is_file():
            raise SecurityValidationError(f"输入路径不是有效文件：{resolved}")
        if not os.access(resolved, os.R_OK):
            raise SecurityValidationError(f"输入文件不可读：{resolved}")
        size = resolved.stat().st_size
        if size == 0:
            raise SecurityValidationError(f"输入文件为空（0 字节）：{resolved.name}")
        limit = max_bytes if max_bytes is not None else cls.MAX_INPUT_FILE_BYTES
        if size > limit:
            raise SecurityValidationError(
                f"文件体积超出安全上限（{size / (1024 * 1024):.1f} MB > {limit / (1024 * 1024):.1f} MB）"
            )
        return resolved

    @classmethod
    def validate_input_path(
        cls,
        path: Path,
        allow_dir: bool = False,
        max_bytes: int | None = None,
    ) -> Path:
        """校验输入路径（支持普通文件；当 allow_dir=True 时也支持非空可读目录）。"""
        resolved = Path(path).expanduser().resolve()
        if not resolved.exists():
            raise SecurityValidationError(f"输入路径不存在：{resolved}")
        if resolved.is_dir():
            if not allow_dir:
                raise SecurityValidationError(f"输入路径不是有效文件：{resolved}")
            if not os.access(resolved, os.R_OK):
                raise SecurityValidationError(f"输入目录不可读：{resolved}")
            return resolved
        return cls.validate_input_file(resolved, max_bytes=max_bytes)

    @classmethod
    def validate_output_dir(cls, output_dir: Path) -> Path:
        """校验并创建输出目录。"""
        resolved = Path(output_dir).expanduser().resolve()
        if resolved.exists() and not resolved.is_dir():
            raise SecurityValidationError(f"输出路径不是目录：{resolved}")
        resolved.mkdir(parents=True, exist_ok=True)
        if not os.access(resolved, os.W_OK):
            raise SecurityValidationError(f"输出目录不可写：{resolved}")
        return resolved

    @classmethod
    def sanitize_filename(cls, stem: str) -> str:
        """清理文件名中的危险字符和路径遍历片段。"""
        cleaned = _INVALID_FILENAME_CHARS.sub("_", stem).strip(" .")
        if not cleaned or cleaned in {".", ".."}:
            cleaned = "converted_output"
        return cleaned[:180]

    @classmethod
    def ensure_within_directory(cls, base_dir: Path, target_path: Path) -> Path:
        """防范路径遍历（Path Traversal / Zip Slip），确保目标路径位于基准目录内。"""
        base_resolved = Path(base_dir).expanduser().resolve()
        target_resolved = (base_resolved / target_path).resolve()
        try:
            target_resolved.relative_to(base_resolved)
        except ValueError as exc:
            raise SecurityValidationError(
                f"检测到越界路径访问（路径遍历风险）：{target_path}"
            ) from exc
        return target_resolved

    @classmethod
    def resolve_output_path(
        cls,
        output_dir: Path,
        base_stem: str,
        target_ext: str,
        policy: ConflictPolicy = ConflictPolicy.RENAME,
        source_path: Path | None = None,
    ) -> Path:
        """生成安全的最终输出文件路径，按策略处理文件名冲突且避免覆盖源文件。"""
        safe_dir = cls.validate_output_dir(output_dir)
        safe_stem = cls.sanitize_filename(base_stem)
        safe_ext = cls.normalize_format(target_ext)
        candidate = cls.ensure_within_directory(safe_dir, Path(f"{safe_stem}.{safe_ext}"))

        source_resolved = source_path.expanduser().resolve() if source_path else None
        same_as_source = source_resolved is not None and candidate == source_resolved

        if not candidate.exists() and not same_as_source:
            return candidate

        if policy == ConflictPolicy.OVERWRITE and not same_as_source:
            return candidate

        if policy == ConflictPolicy.SKIP and candidate.exists():
            raise SecurityValidationError(f"目标文件已存在且策略为跳过：{candidate.name}")

        # ConflictPolicy.RENAME 或与源文件同路径时自动编号
        for index in range(1, 10000):
            numbered = cls.ensure_within_directory(
                safe_dir, Path(f"{safe_stem} ({index}).{safe_ext}")
            )
            if not numbered.exists() and (source_resolved is None or numbered != source_resolved):
                return numbered
        raise SecurityValidationError("无法为输出文件分配唯一文件名（重名数量过多）")

    @classmethod
    def resolve_output_dir_path(
        cls,
        output_dir: Path,
        base_stem: str,
        policy: ConflictPolicy = ConflictPolicy.RENAME,
    ) -> Path:
        """为解压输出生成安全的最终目录路径，防止覆盖已有目录。"""
        safe_dir = cls.validate_output_dir(output_dir)
        safe_stem = cls.sanitize_filename(base_stem)
        candidate = cls.ensure_within_directory(safe_dir, Path(safe_stem))

        if not candidate.exists():
            return candidate
        if policy == ConflictPolicy.OVERWRITE:
            if candidate.is_dir():
                shutil.rmtree(candidate)
            else:
                candidate.unlink()
            return candidate
        if policy == ConflictPolicy.SKIP:
            raise SecurityValidationError(f"目标输出目录已存在且策略为跳过：{candidate.name}")
        for index in range(1, 10000):
            numbered = cls.ensure_within_directory(safe_dir, Path(f"{safe_stem} ({index})"))
            if not numbered.exists():
                return numbered
        raise SecurityValidationError("无法为解压输出分配唯一目录名")

    @classmethod
    @contextlib.contextmanager
    def isolated_temp_dir(cls, prefix: str = "uc_job_") -> Iterator[Path]:
        """创建受控临时工作目录，退出时无论成功或异常均自动彻底清理。"""
        temp_path = Path(tempfile.mkdtemp(prefix=prefix))
        try:
            yield temp_path
        finally:
            shutil.rmtree(temp_path, ignore_errors=True)

    @classmethod
    def build_safe_command(cls, executable: str, args: list[str]) -> list[str]:
        """构建安全的外部命令参数列表，禁止空字符注入与 shell 拼接。"""
        if not executable or "\x00" in executable:
            raise SecurityValidationError("外部工具路径无效")
        cmd = [executable]
        for arg in args:
            if "\x00" in arg:
                raise SecurityValidationError("外部命令参数包含非法空字符")
            cmd.append(arg)
        return cmd
