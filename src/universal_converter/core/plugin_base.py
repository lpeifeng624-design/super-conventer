"""统一转换引擎插件抽象基类（含第五阶段统一元数据描述符）。"""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .models import ConversionRequest, ParameterSpec

ProgressCallback = Callable[[int, str], None]


class ConverterPlugin(ABC):
    """所有格式转换引擎必须继承并实现的统一接口。"""

    @property
    @abstractmethod
    def plugin_id(self) -> str:
        """全局唯一插件标识符，例如 'pillow_image'。"""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """面向用户展示的引擎名称。"""

    @property
    @abstractmethod
    def category(self) -> str:
        """所属功能分类：image / document / pdf / spreadsheet / presentation / text / audio / video / archive / model3d / ebook / font / pro_data。"""

    @property
    def plugin_version(self) -> str:
        """插件版本号。"""
        return "1.0.0"

    @property
    def priority(self) -> int:
        """调度优先级，数值越小越优先被选中。"""
        return 100

    @property
    @abstractmethod
    def supported_input_formats(self) -> set[str]:
        """支持的输入格式集合（小写无点号）。"""

    @property
    @abstractmethod
    def supported_output_formats(self) -> set[str]:
        """支持的输出格式集合（小写无点号）。"""

    @property
    def capabilities(self) -> tuple[str, ...]:
        """插件支持的细分能力清单。"""
        return ("format_conversion",)

    @property
    def dependencies(self) -> tuple[str, ...]:
        """插件依赖的第三方库或外部工具名称。"""
        return ()

    @property
    def min_dependency_versions(self) -> dict[str, str]:
        """关键依赖的最低版本要求。"""
        return {}

    @property
    def platform_limits(self) -> str:
        """平台兼容性说明。"""
        return "跨平台（Windows / Linux / macOS）"

    @property
    def quality_limits(self) -> str:
        """已知转换质量限制或属性损失说明。"""
        return ""

    @property
    def supports_batch(self) -> bool:
        return True

    @property
    def supports_progress(self) -> bool:
        return True

    @property
    def supports_cancel(self) -> bool:
        return True

    def is_available(self) -> tuple[bool, str]:
        """检查引擎依赖或外部二进制是否就绪。"""
        return True, "就绪"

    def get_descriptor(self) -> dict[str, Any]:
        """返回统一插件注册元数据描述符。"""
        available, reason = self.is_available()
        return {
            "plugin_id": self.plugin_id,
            "display_name": self.display_name,
            "plugin_version": self.plugin_version,
            "category": self.category,
            "priority": self.priority,
            "available": available,
            "status_reason": reason,
            "inputs": sorted(self.supported_input_formats),
            "outputs": sorted(self.supported_output_formats),
            "capabilities": list(self.capabilities),
            "dependencies": list(self.dependencies),
            "min_dependency_versions": dict(self.min_dependency_versions),
            "platform_limits": self.platform_limits,
            "quality_limits": self.quality_limits,
            "supports_batch": self.supports_batch,
            "supports_progress": self.supports_progress,
            "supports_cancel": self.supports_cancel,
        }

    def can_convert(self, source_format: str, target_format: str) -> bool:
        """判断当前插件是否支持指定源格式到目标格式的转换。"""
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in self.supported_input_formats:
            return False
        if dst not in self.supported_output_formats:
            return False
        available, _ = self.is_available()
        return available

    def get_parameter_specs(self) -> list[ParameterSpec]:
        """返回插件支持的可配置参数元数据列表。"""
        return []

    def validate_options(self, options: dict[str, Any]) -> dict[str, Any]:
        """校验并规范化用户传入的转换参数，返回清洗后的参数字典。"""
        return dict(options)

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        """返回潜在有损转换或属性丢失提示。"""
        return []

    def detect_format(self, file_path: Path) -> str | None:
        """可选的深度格式检测（如验证图片/PDF 结构完整性）。"""
        return None

    @abstractmethod
    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        """执行真实转换并返回生成文件列表（支持一对多输出）。"""

    @abstractmethod
    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        """独立验证输出文件是否完整、非空且与目标格式一致。"""
