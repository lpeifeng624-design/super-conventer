# 转换引擎插件接口规范（Plugin Interface Specification）

本文档定义 Universal Converter 转换插件的统一契约。所有转换引擎（图片、文档、PDF、表格、演示文稿、文本数据、音视频、压缩包、3D 模型）必须继承 `universal_converter.core.plugin_base.ConverterPlugin`。

---

## 1. 抽象基类契约

定义位置：`src/universal_converter/core/plugin_base.py`

```python
class ConverterPlugin(ABC):
    @property
    @abstractmethod
    def plugin_id(self) -> str: ...

    @property
    @abstractmethod
    def display_name(self) -> str: ...

    @property
    @abstractmethod
    def category(self) -> str: ...

    @property
    def priority(self) -> int:
        return 100  # 数值越小优先级越高

    @property
    @abstractmethod
    def supported_input_formats(self) -> set[str]: ...

    @property
    @abstractmethod
    def supported_output_formats(self) -> set[str]: ...

    def is_available(self) -> tuple[bool, str]: ...
    def can_convert(self, source_format: str, target_format: str) -> bool: ...
    def get_parameter_specs(self) -> list[ParameterSpec]: ...
    def get_quality_warnings(self, source_format: str, target_format: str, input_path: Path | None = None) -> list[str]: ...
    def validate_options(self, options: dict[str, Any]) -> dict[str, Any]: ...
    def detect_format(self, file_path: Path) -> str | None: ...

    @abstractmethod
    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]: ...

    @abstractmethod
    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]: ...
```

---

## 2. 必须遵守的 8 项核心能力

| 能力 | 对应方法/属性 | 约束要求 |
|---|---|---|
| **支持的输入格式** | `supported_input_formats` | 统一小写无点号格式名（如 `{"png", "jpg", "jpeg", "webp"}`） |
| **支持的输出格式** | `supported_output_formats` | 统一小写无点号格式名；若某些输入输出组合不支持，必须覆写 `can_convert()` 显式排除 |
| **格式检测** | `detect_format(file_path)` | 辅助核心 `FormatDetector` 进行深度格式验证（如验证图像可读、PDF 可打开） |
| **转换执行** | `convert(...)` | 必须执行真实编解码或内容转换；严禁通过 `shutil.copy` + 改后缀伪造转换；返回实际产出文件列表（支持一对多） |
| **参数配置** | `get_parameter_specs()` + `validate_options()` | 声明可配置参数（类型、默认值、范围、说明），并在执行前强校验防止非法值 |
| **转换进度** | `progress_callback(percent, message)` | 在关键阶段上报 0–100 整数进度与中文状态文本；长耗时任务需定期检查 `cancel_event.is_set()` 并抛出 `TaskCancelledError` |
| **错误处理** | `ConversionError` 及其子类 | 将底层库异常封装为清晰、可读的业务异常，不得吞掉错误或静默失败 |
| **输出文件验证** | `validate_output(output_path, expected_format)` | 独立重新打开/解析生成文件，校验非空、真实格式与目标一致，失败时返回 `(False, reason)` |

---

## 3. 安全与外部工具调用规范

1. **禁止 `shell=True`**：调用 FFmpeg、LibreOffice、ImageMagick、Pandoc、7z、Blender 等外部程序时，必须使用 `SecurityGuard.build_safe_command()` 传递参数列表，严禁字符串拼接命令。
2. **输入隔离与路径安全**：输出文件必须先写入调度中心提供的临时目录，通过 `validate_output()` 后由调度中心原子移动到最终目标目录。
3. **防资源耗尽**：图片引擎必须限制最大像素数（防 Decompression Bomb），压缩包引擎必须校验每个成员解压后的相对路径不得越界（防 Zip Slip）。
4. **有损/属性丢失透明披露**：通过 `get_quality_warnings()` 告知调度中心和 UI 可能的属性损失（如透明通道合成、3D 材质不支持、动画仅保留首帧等）。

---

## 4. 新建插件最小示例

```python
from pathlib import Path
from universal_converter.core.plugin_base import ConverterPlugin

class MyFormatPlugin(ConverterPlugin):
    @property
    def plugin_id(self) -> str:
        return "my_engine"

    @property
    def display_name(self) -> str:
        return "示例转换引擎"

    @property
    def category(self) -> str:
        return "text"

    @property
    def supported_input_formats(self) -> set[str]:
        return {"json"}

    @property
    def supported_output_formats(self) -> set[str]:
        return {"yaml"}

    def convert(self, request, output_path, progress_callback=None, cancel_event=None):
        # 真实解析与序列化逻辑
        ...
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        # 重新解析输出文件验证有效性
        ...
        return True, "校验通过"
```

在 `src/universal_converter/plugins/__init__.py` 的 `register_builtin_plugins(registry)` 中调用 `registry.register(MyFormatPlugin())` 即可自动接入调度中心与 GUI。
