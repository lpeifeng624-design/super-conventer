"""核心领域数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any


class TaskStatus(str, Enum):
    """转换任务生命周期状态。"""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def label_zh(self) -> str:
        mapping = {
            TaskStatus.PENDING: "等待中",
            TaskStatus.RUNNING: "转换中",
            TaskStatus.COMPLETED: "已完成",
            TaskStatus.FAILED: "失败",
            TaskStatus.CANCELLED: "已取消",
        }
        return mapping[self]


class TaskType(str, Enum):
    """统一任务调度中心的任务分类。"""

    FORMAT_CONVERSION = "format_conversion"
    MEDIA_PROCESSING = "media_processing"
    ARCHIVE_COMPRESS = "archive_compress"
    ARCHIVE_EXTRACT = "archive_extract"

    @property
    def label_zh(self) -> str:
        mapping = {
            TaskType.FORMAT_CONVERSION: "格式转换",
            TaskType.MEDIA_PROCESSING: "音视频处理",
            TaskType.ARCHIVE_COMPRESS: "压缩归档",
            TaskType.ARCHIVE_EXTRACT: "安全解压",
        }
        return mapping[self]


class ConflictPolicy(str, Enum):
    """输出文件名冲突处理策略。"""

    RENAME = "rename"
    OVERWRITE = "overwrite"
    SKIP = "skip"

    @property
    def label_zh(self) -> str:
        mapping = {
            ConflictPolicy.RENAME: "自动重命名（保留原文件）",
            ConflictPolicy.OVERWRITE: "覆盖已有文件",
            ConflictPolicy.SKIP: "跳过并标记失败",
        }
        return mapping[self]


@dataclass(frozen=True)
class FileFormatInfo:
    """文件格式自动识别结果。"""

    file_path: Path
    detected_format: str
    declared_extension: str
    mime_type: str
    category: str
    file_size_bytes: int
    detection_method: str
    extension_mismatch: bool = False
    warning: str = ""

    @property
    def display_format(self) -> str:
        return self.detected_format.upper()


@dataclass(frozen=True)
class ParameterSpec:
    """插件可配置参数元数据定义。"""

    key: str
    label: str
    param_type: str  # "int" | "float" | "bool" | "choice" | "str"
    default: Any
    description: str = ""
    min_value: int | float | None = None
    max_value: int | float | None = None
    choices: tuple[Any, ...] = ()


@dataclass(frozen=True)
class ConversionStep:
    """转换路径中的单个步骤。"""

    source_format: str
    target_format: str
    plugin_id: str
    plugin_name: str


@dataclass(frozen=True)
class ConversionPath:
    """调度中心规划出的转换路径（支持直连或中间格式桥接）。"""

    source_format: str
    target_format: str
    steps: tuple[ConversionStep, ...]
    warnings: tuple[str, ...] = ()

    @property
    def is_direct(self) -> bool:
        return len(self.steps) == 1

    @property
    def route_summary(self) -> str:
        if not self.steps:
            return ""
        chain = [self.steps[0].source_format.upper()]
        for step in self.steps:
            chain.append(step.target_format.upper())
        return " → ".join(chain)


@dataclass
class ConversionRequest:
    """单次转换任务请求参数。"""

    input_path: Path
    target_format: str
    output_dir: Path
    source_format: str | None = None
    output_name: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    conflict_policy: ConflictPolicy = ConflictPolicy.RENAME
    extra_inputs: list[Path] = field(default_factory=list)
    task_type: TaskType | None = None
    priority: int = 5  # 1=高优先级, 5=普通, 9=低优先级


@dataclass
class ConversionResult:
    """转换执行最终结果。"""

    success: bool
    input_path: Path
    source_format: str
    target_format: str
    output_files: list[Path] = field(default_factory=list)
    plugin_chain: list[str] = field(default_factory=list)
    input_size_bytes: int = 0
    output_size_bytes: int = 0
    elapsed_seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    error_message: str = ""
    error_code: str = ""
    quality_report: dict[str, Any] = field(default_factory=dict)

    @property
    def primary_output(self) -> Path | None:
        return self.output_files[0] if self.output_files else None


@dataclass
class TaskRecord:
    """异步任务队列中的实时任务记录。"""

    task_id: str
    fingerprint: str
    input_path: Path
    source_format: str
    target_format: str
    output_dir: Path
    status: TaskStatus = TaskStatus.PENDING
    progress: int = 0
    message: str = "等待调度..."
    created_at: datetime = field(default_factory=datetime.now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: ConversionResult | None = None
    options: dict[str, Any] = field(default_factory=dict)
    task_type: TaskType = TaskType.FORMAT_CONVERSION
    priority: int = 5
