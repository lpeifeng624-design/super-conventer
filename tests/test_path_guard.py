"""路径边界、冲突命名、临时目录清理与参数安全校验单元测试。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from universal_converter.core.exceptions import SecurityValidationError
from universal_converter.core.models import ConflictPolicy
from universal_converter.core.security import SecurityGuard


def test_path_boundary_blocked(tmp_path: Path) -> None:
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    outside = Path(os.path.relpath(tmp_path / "outside.txt", sandbox))
    with pytest.raises(SecurityValidationError):
        SecurityGuard.ensure_within_directory(sandbox, outside)


def test_normalize_format_rejects_invalid_chars() -> None:
    assert SecurityGuard.normalize_format(".PNG ") == "png"
    with pytest.raises(SecurityValidationError):
        SecurityGuard.normalize_format("bad format!")
    with pytest.raises(SecurityValidationError):
        SecurityGuard.normalize_format("png;invalid")


def test_conflict_policies(tmp_path: Path) -> None:
    existing = tmp_path / "demo.jpg"
    existing.write_bytes(b"old")

    renamed = SecurityGuard.resolve_output_path(tmp_path, "demo", "jpg", ConflictPolicy.RENAME)
    assert renamed.name == "demo (1).jpg"

    overwritten = SecurityGuard.resolve_output_path(tmp_path, "demo", "jpg", ConflictPolicy.OVERWRITE)
    assert overwritten == existing

    with pytest.raises(SecurityValidationError):
        SecurityGuard.resolve_output_path(tmp_path, "demo", "jpg", ConflictPolicy.SKIP)


def test_isolated_temp_dir_cleans_up_on_error() -> None:
    captured: Path | None = None
    with pytest.raises(RuntimeError):
        with SecurityGuard.isolated_temp_dir() as temp_dir:
            captured = temp_dir
            (temp_dir / "temp_data.tmp").write_text("temp", encoding="utf-8")
            assert temp_dir.exists()
            raise RuntimeError("simulated error")
    assert captured is not None
    assert not captured.exists()


def test_build_safe_command_blocks_null_char() -> None:
    cmd = SecurityGuard.build_safe_command("ffmpeg", ["-i", "a.mp4", "b.mp3"])
    assert cmd == ["ffmpeg", "-i", "a.mp4", "b.mp3"]
    with pytest.raises(SecurityValidationError):
        SecurityGuard.build_safe_command("ffmpeg", ["-i", "bad" + chr(0) + "name"])
