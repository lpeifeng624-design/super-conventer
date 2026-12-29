"""失败自动诊断引擎测试：覆盖全部 13 类标准错误码与 TaskManager 实时诊断集成。"""

from __future__ import annotations

import errno
import subprocess
from pathlib import Path

from universal_converter.core.diagnostics import DiagnosticErrorCode, classify_error_code, diagnose_exception
from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import (
    ConversionError,
    FormatDetectionError,
    OutputValidationError,
    UnsupportedConversionError,
)
from universal_converter.core.models import ConversionRequest, TaskStatus
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins

SAMPLES = Path(__file__).resolve().parent / "samples"


def test_all_13_diagnostic_error_codes_classified() -> None:
    cases = [
        (FileNotFoundError("文件不存在: a.png"), DiagnosticErrorCode.INPUT_FILE_NOT_FOUND),
        (FormatDetectionError("无法识别文件头"), DiagnosticErrorCode.INVALID_INPUT_FORMAT),
        (UnsupportedConversionError("mp3", "stl", "无有效路径"), DiagnosticErrorCode.UNSUPPORTED_CONVERSION),
        (UnsupportedConversionError("fbx", "glb", "未安装 Blender"), DiagnosticErrorCode.ENGINE_NOT_INSTALLED),
        (ConversionError("外部工具版本不兼容 version mismatch"), DiagnosticErrorCode.ENGINE_VERSION_MISMATCH),
        (PermissionError("Permission denied"), DiagnosticErrorCode.PERMISSION_DENIED),
        (OSError(errno.ENOSPC, "No space left on device"), DiagnosticErrorCode.DISK_SPACE_INSUFFICIENT),
        (MemoryError("out of memory"), DiagnosticErrorCode.MEMORY_LIMIT_EXCEEDED),
        (subprocess.TimeoutExpired(cmd=["ffmpeg"], timeout=30), DiagnosticErrorCode.CONVERSION_TIMEOUT),
        (subprocess.CalledProcessError(returncode=139, cmd=["soffice"]), DiagnosticErrorCode.ENGINE_CRASHED),
        (OutputValidationError("输出文件为空"), DiagnosticErrorCode.OUTPUT_VALIDATION_FAILED),
        (ConversionError("可能产生元数据丢失", code="DATA_LOSS_WARNING"), DiagnosticErrorCode.DATA_LOSS_WARNING),
        (RuntimeError("unexpected glitch"), DiagnosticErrorCode.UNKNOWN_ERROR),
    ]
    seen: set[DiagnosticErrorCode] = set()
    for exc, expected in cases:
        actual = classify_error_code(exc)
        assert actual == expected, f"{exc!r} -> {actual} != {expected}"
        diag = diagnose_exception(exc, input_path="test.bin", source_format="bin", target_format="pdf")
        assert diag.error_code == expected.value
        assert len(diag.user_suggestions) >= 1
        seen.add(actual)
    assert len(seen) == 13


def test_task_manager_records_structured_diagnosis(tmp_path: Path) -> None:
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    dispatcher = ConversionDispatcher(reg)
    tm = TaskManager(dispatcher, max_workers=2)

    try:
        # 1. Missing file -> INPUT_FILE_NOT_FOUND
        rec_missing = tm.submit(ConversionRequest(
            input_path=tmp_path / "does_not_exist.png",
            target_format="jpg",
            output_dir=tmp_path,
        ))
        # 2. Unsupported conversion -> UNSUPPORTED_CONVERSION
        rec_unsup = tm.submit(ConversionRequest(
            input_path=SAMPLES / "media" / "sample.wav",
            target_format="stl",
            output_dir=tmp_path,
        ))
        # 3. Empty 0-byte file -> INVALID_INPUT_FORMAT
        rec_empty = tm.submit(ConversionRequest(
            input_path=SAMPLES / "edge" / "empty_0bytes.png",
            target_format="jpg",
            output_dir=tmp_path,
        ))
        tm.wait_for_all(timeout=15)

        assert rec_missing.status == TaskStatus.FAILED
        assert rec_missing.result.error_code == "INPUT_FILE_NOT_FOUND"
        assert "diagnosis" in rec_missing.result.quality_report

        assert rec_unsup.status == TaskStatus.FAILED
        assert rec_unsup.result.error_code == "UNSUPPORTED_CONVERSION"

        assert rec_empty.status == TaskStatus.FAILED
        assert rec_empty.result.error_code == "INVALID_INPUT_FORMAT"

        diags = tm.list_diagnostics()
        assert len(diags) == 3
    finally:
        tm.shutdown(wait=True)
