"""核心调度层：模型、异常、格式检测、安全校验、插件基类、注册表与任务调度。"""

from .detector import FormatDetector
from .dispatcher import ConversionDispatcher
from .exceptions import (
    ConversionError,
    DuplicateTaskError,
    FormatDetectionError,
    OutputValidationError,
    SecurityValidationError,
    TaskCancelledError,
    UnsupportedConversionError,
)
from .models import (
    ConflictPolicy,
    ConversionPath,
    ConversionRequest,
    ConversionResult,
    FileFormatInfo,
    ParameterSpec,
    TaskRecord,
    TaskStatus,
)
from .plugin_base import ConverterPlugin, ProgressCallback
from .registry import PluginRegistry
from .security import SecurityGuard
from .task_manager import TaskManager

__all__ = [
    "ConflictPolicy",
    "ConversionDispatcher",
    "ConversionError",
    "ConversionPath",
    "ConversionRequest",
    "ConversionResult",
    "ConverterPlugin",
    "DuplicateTaskError",
    "FileFormatInfo",
    "FormatDetectionError",
    "FormatDetector",
    "OutputValidationError",
    "ParameterSpec",
    "PluginRegistry",
    "ProgressCallback",
    "SecurityGuard",
    "SecurityValidationError",
    "TaskCancelledError",
    "TaskManager",
    "TaskRecord",
    "TaskStatus",
    "UnsupportedConversionError",
]
