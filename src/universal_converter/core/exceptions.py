"""统一异常体系。"""

from __future__ import annotations


class ConversionError(Exception):
    """所有转换相关错误的基类。"""

    def __init__(self, message: str, *, code: str = "CONVERSION_ERROR") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class FormatDetectionError(ConversionError):
    """无法识别文件真实格式或文件已损坏。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="FORMAT_DETECTION_ERROR")


class UnsupportedConversionError(ConversionError):
    """不存在合理的格式转换路径。"""

    def __init__(self, source_format: str, target_format: str, reason: str = "") -> None:
        detail = f"：{reason}" if reason else ""
        msg = f"暂不支持将 {source_format.upper()} 转换为 {target_format.upper()}{detail}"
        super().__init__(msg, code="UNSUPPORTED_CONVERSION")
        self.source_format = source_format
        self.target_format = target_format


class SecurityValidationError(ConversionError):
    """文件路径、压缩成员或用户输入参数未通过安全校验。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="SECURITY_VALIDATION_ERROR")


class OutputValidationError(ConversionError):
    """转换输出文件未通过完整性或格式签名校验。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="OUTPUT_VALIDATION_ERROR")


class TaskCancelledError(ConversionError):
    """任务已被用户主动取消。"""

    def __init__(self, message: str = "任务已被用户取消") -> None:
        super().__init__(message, code="TASK_CANCELLED")


class DuplicateTaskError(ConversionError):
    """相同输入、目标格式与输出目录的活动任务已存在。"""

    def __init__(self, message: str = "队列中已存在相同的待处理或运行中任务") -> None:
        super().__init__(message, code="DUPLICATE_TASK")
