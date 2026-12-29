"""结构化转换失败自动诊断引擎：统一 13 类标准错误码、引擎定位、可重试判定与可操作修复建议。"""

from __future__ import annotations

import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from .exceptions import (
    ConversionError,
    FormatDetectionError,
    OutputValidationError,
    SecurityValidationError,
    UnsupportedConversionError,
)


class DiagnosticErrorCode(str, Enum):
    """第七阶段统一 13 类结构化诊断错误码。"""

    INPUT_FILE_NOT_FOUND = "INPUT_FILE_NOT_FOUND"
    INVALID_INPUT_FORMAT = "INVALID_INPUT_FORMAT"
    UNSUPPORTED_CONVERSION = "UNSUPPORTED_CONVERSION"
    ENGINE_NOT_INSTALLED = "ENGINE_NOT_INSTALLED"
    ENGINE_VERSION_MISMATCH = "ENGINE_VERSION_MISMATCH"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    DISK_SPACE_INSUFFICIENT = "DISK_SPACE_INSUFFICIENT"
    MEMORY_LIMIT_EXCEEDED = "MEMORY_LIMIT_EXCEEDED"
    CONVERSION_TIMEOUT = "CONVERSION_TIMEOUT"
    ENGINE_CRASHED = "ENGINE_CRASHED"
    OUTPUT_VALIDATION_FAILED = "OUTPUT_VALIDATION_FAILED"
    DATA_LOSS_WARNING = "DATA_LOSS_WARNING"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"


_DIAGNOSIS_CATALOG: dict[DiagnosticErrorCode, tuple[str, bool, list[str]]] = {
    DiagnosticErrorCode.INPUT_FILE_NOT_FOUND: (
        "输入文件不存在",
        False,
        ["检查源文件是否已被移动、重命名或删除。", "重新选择文件后再次提交任务。"],
    ),
    DiagnosticErrorCode.INVALID_INPUT_FORMAT: (
        "输入文件格式损坏或无法识别",
        False,
        ["确认文件扩展名与真实文件头一致，未将其他格式直接改名。", "使用原软件尝试打开该文件，排除文件截断或加密损坏。"],
    ),
    DiagnosticErrorCode.UNSUPPORTED_CONVERSION: (
        "不支持的格式转换组合",
        False,
        ["查看《格式兼容性矩阵》确认当前格式组合是否存在有效转换路径。", "尝试先转换为通用中间格式（如 PDF、PNG、WAV 或 JSON）。"],
    ),
    DiagnosticErrorCode.ENGINE_NOT_INSTALLED: (
        "外部转换引擎或依赖未安装",
        True,
        ["打开「引擎与依赖管理」页面检查缺失组件（如 LibreOffice、FFmpeg、Blender、Calibre）。", "安装对应工具并在「设置中心」配置可执行文件路径后重试。"],
    ),
    DiagnosticErrorCode.ENGINE_VERSION_MISMATCH: (
        "转换引擎版本不兼容",
        True,
        ["检查外部工具版本是否满足最低要求。", "升级对应工具或切换至兼容版本后重试。"],
    ),
    DiagnosticErrorCode.PERMISSION_DENIED: (
        "文件或目录访问权限不足",
        True,
        ["确认输入文件未被其他程序独占锁定。", "将输出目录切换至当前用户有写入权限的文件夹（如文档或桌面目录）。"],
    ),
    DiagnosticErrorCode.DISK_SPACE_INSUFFICIENT: (
        "磁盘剩余空间不足",
        True,
        ["清理目标输出盘或系统临时目录空间，确保至少预留源文件 3 倍以上容量。", "在「设置中心」更换剩余空间充足的输出目录。"],
    ),
    DiagnosticErrorCode.MEMORY_LIMIT_EXCEEDED: (
        "内存不足或超大文件触发限制",
        True,
        ["在「设置中心」降低最大并发线程数与音视频并发数。", "拆分超大文件或关闭占用高内存的其他程序后重试。"],
    ),
    DiagnosticErrorCode.CONVERSION_TIMEOUT: (
        "转换处理超时",
        True,
        ["文件体积较大或复杂度高，建议单独转换而非高并发批量执行。", "检查外部引擎进程是否卡死后重新提交。"],
    ),
    DiagnosticErrorCode.ENGINE_CRASHED: (
        "外部转换引擎异常崩溃退出",
        True,
        ["检查输入文件是否包含异常字体、损坏流或超大分辨率。", "打开「设置中心」导出诊断日志包，核对外部工具 stderr 详情。"],
    ),
    DiagnosticErrorCode.OUTPUT_VALIDATION_FAILED: (
        "输出文件质量或完整性校验未通过",
        True,
        ["转换虽已生成文件，但未通过文件头、非空或解析完整性校验。", "尝试调整转换参数（如提高质量/DPI 或切换目标格式）后重试。"],
    ),
    DiagnosticErrorCode.DATA_LOSS_WARNING: (
        "存在元数据或属性降级风险",
        False,
        ["目标格式原生不支持源文件的部分特性（如透明通道、EXIF、材质/UV 或公式）。", "如需完整保留属性，请改选支持对应特性的目标格式。"],
    ),
    DiagnosticErrorCode.UNKNOWN_ERROR: (
        "未知转换异常",
        True,
        ["请重试一次以排除临时环境波动。", "如持续复现，请在「设置中心」导出诊断包以定位具体堆栈。"],
    ),
}


@dataclass
class FailureDiagnosis:
    """结构化失败诊断记录。"""

    error_code: str
    category_zh: str
    engine_id: str
    source_format: str
    target_format: str
    input_path: str
    key_message: str
    retryable: bool
    user_suggestions: list[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_error_code(exc: BaseException) -> DiagnosticErrorCode:
    """根据异常类型、错误码与关键信息精准归类到 13 类标准诊断码。"""
    msg = str(exc)
    low = msg.lower()

    if isinstance(exc, FileNotFoundError) or "不存在" in msg or "no such file" in low:
        if any(k in low for k in ("ffmpeg", "soffice", "libreoffice", "blender", "calibre", "pandoc", "unrar", "7z", "assimp")):
            return DiagnosticErrorCode.ENGINE_NOT_INSTALLED
        return DiagnosticErrorCode.INPUT_FILE_NOT_FOUND

    if isinstance(exc, UnsupportedConversionError):
        if any(k in msg for k in ("未安装", "缺失", "不可用", "需要安装", "Blender", "Calibre", "LibreOffice", "FFmpeg", "unrar")):
            return DiagnosticErrorCode.ENGINE_NOT_INSTALLED
        return DiagnosticErrorCode.UNSUPPORTED_CONVERSION

    if isinstance(exc, FormatDetectionError):
        return DiagnosticErrorCode.INVALID_INPUT_FORMAT

    if isinstance(exc, OutputValidationError):
        return DiagnosticErrorCode.OUTPUT_VALIDATION_FAILED

    if isinstance(exc, PermissionError) or "permission denied" in low or "权限不足" in msg or "访问被拒绝" in msg:
        return DiagnosticErrorCode.PERMISSION_DENIED

    if isinstance(exc, MemoryError) or "out of memory" in low or "memoryerror" in low or "内存不足" in msg:
        return DiagnosticErrorCode.MEMORY_LIMIT_EXCEEDED

    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) or "timeout" in low or "超时" in msg:
        return DiagnosticErrorCode.CONVERSION_TIMEOUT

    if isinstance(exc, ConversionError):
        code = (exc.code or "").upper()
        if code in {c.value for c in DiagnosticErrorCode}:
            return DiagnosticErrorCode(code)
        if code == "DISK_SPACE_ERROR" or "磁盘空间" in msg or "no space left" in low or "space" in low and "insufficient" in low:
            return DiagnosticErrorCode.DISK_SPACE_INSUFFICIENT
        if code in {"FORMAT_DETECTION_ERROR"} or any(k in msg for k in ("损坏", "空文件", "0 字节", "无法识别", "加密", "密码错误")):
            return DiagnosticErrorCode.INVALID_INPUT_FORMAT
        if any(k in msg for k in ("版本不兼容", "version mismatch", "unsupported version")):
            return DiagnosticErrorCode.ENGINE_VERSION_MISMATCH
        if any(k in msg for k in ("未安装", "未找到", "缺失依赖", "不可用", "请先安装")):
            return DiagnosticErrorCode.ENGINE_NOT_INSTALLED
        if any(k in msg for k in ("崩溃", "退出码", "returncode", "segfault", "exit status")):
            return DiagnosticErrorCode.ENGINE_CRASHED
        if isinstance(exc, SecurityValidationError):
            return DiagnosticErrorCode.INVALID_INPUT_FORMAT

    if isinstance(exc, OSError):
        if getattr(exc, "errno", None) == 28 or "no space left" in low:
            return DiagnosticErrorCode.DISK_SPACE_INSUFFICIENT
        if getattr(exc, "errno", None) in (13, 1):
            return DiagnosticErrorCode.PERMISSION_DENIED

    if isinstance(exc, subprocess.CalledProcessError):
        return DiagnosticErrorCode.ENGINE_CRASHED

    if "version mismatch" in low or "版本不兼容" in msg:
        return DiagnosticErrorCode.ENGINE_VERSION_MISMATCH
    if "data loss" in low or "数据丢失" in msg:
        return DiagnosticErrorCode.DATA_LOSS_WARNING

    return DiagnosticErrorCode.UNKNOWN_ERROR


def diagnose_exception(
    exc: BaseException,
    *,
    input_path: Path | str = "",
    source_format: str = "",
    target_format: str = "",
    engine_id: str = "",
) -> FailureDiagnosis:
    """将任意异常转换为结构化的 FailureDiagnosis 实例。"""
    code = classify_error_code(exc)
    category_zh, retryable, suggestions = _DIAGNOSIS_CATALOG[code]
    raw_msg = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
    key_message = " ".join(str(raw_msg).splitlines()[:2]).strip()[:300]
    return FailureDiagnosis(
        error_code=code.value,
        category_zh=category_zh,
        engine_id=engine_id or "dispatcher",
        source_format=source_format.lower(),
        target_format=target_format.lower(),
        input_path=str(input_path),
        key_message=key_message,
        retryable=retryable,
        user_suggestions=list(suggestions),
    )
