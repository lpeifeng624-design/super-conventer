"""统一转换调度中心：格式识别、路径规划（含桥接）、执行、输出校验与落盘。"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections import deque
from pathlib import Path

from .detector import FormatDetector
from .exceptions import (
    ConversionError,
    FormatDetectionError,
    OutputValidationError,
    TaskCancelledError,
    UnsupportedConversionError,
)
from .models import (
    ConversionPath,
    ConversionRequest,
    ConversionResult,
    ConversionStep,
    FileFormatInfo,
)
from .plugin_base import ProgressCallback
from .registry import PluginRegistry
from .runtime_env import check_disk_space
from .security import SecurityGuard

logger = logging.getLogger(__name__)


def _path_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    return path.stat().st_size


class ConversionDispatcher:
    """统一转换调度中心，负责把控转换全生命周期。"""

    MAX_BRIDGE_HOPS = 2

    def __init__(self, registry: PluginRegistry) -> None:
        self.registry = registry

    def inspect_file(self, file_path: Path) -> FileFormatInfo:
        """检测文件或目录真实格式。"""
        return FormatDetector.detect(file_path)

    def get_available_targets(self, source_format: str) -> list[str]:
        """获取某源格式所有可用的转换目标（包含直连与允许的 2 跳桥接目标）。"""
        src = FormatDetector.canonicalize_format(SecurityGuard.normalize_format(source_format))
        direct = set(self.registry.get_supported_targets(src))
        graph = self.registry.get_conversion_graph()

        # 广度优先发现最多 2 跳的桥接目标
        reachable = set(direct)
        for mid in list(direct):
            for dst in graph.get(mid, {}):
                if dst != src:
                    reachable.add(dst)
        return sorted(reachable)

    def plan_path(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
        preferred_plugin_id: str | None = None,
    ) -> ConversionPath:
        """为源格式 -> 目标格式规划最佳转换路径，无路径时明确报错。"""
        src = SecurityGuard.normalize_format(source_format)
        dst = SecurityGuard.normalize_format(target_format)
        src_canonical = FormatDetector.canonicalize_format(src)

        # 1. 优先直连路径（支持显式指定引擎，如 OCR 模式）
        direct_plugins = self.registry.find_direct_plugins(src, dst)
        if preferred_plugin_id:
            preferred = [pl for pl in direct_plugins if pl.plugin_id == preferred_plugin_id]
            if preferred:
                direct_plugins = preferred
        if direct_plugins:
            plugin = direct_plugins[0]
            warnings = plugin.get_quality_warnings(src, dst, input_path)
            return ConversionPath(
                source_format=src,
                target_format=dst,
                steps=(
                    ConversionStep(
                        source_format=src,
                        target_format=dst,
                        plugin_id=plugin.plugin_id,
                        plugin_name=plugin.display_name,
                    ),
                ),
                warnings=tuple(warnings),
            )

        # 2. 有界 BFS 桥接路径搜索（最多 MAX_BRIDGE_HOPS 跳）
        graph = self.registry.get_conversion_graph()
        queue: deque[tuple[str, list[ConversionStep]]] = deque([(src_canonical, [])])
        visited: set[str] = {src_canonical}

        while queue:
            current_fmt, steps = queue.popleft()
            if len(steps) >= self.MAX_BRIDGE_HOPS:
                continue
            for next_fmt, plugin in graph.get(current_fmt, {}).items():
                if next_fmt == current_fmt:
                    continue
                next_step = ConversionStep(
                    source_format=current_fmt,
                    target_format=next_fmt,
                    plugin_id=plugin.plugin_id,
                    plugin_name=plugin.display_name,
                )
                new_steps = [*steps, next_step]
                if next_fmt == dst:
                    warnings: list[str] = [
                        f"无直连引擎，将通过中间格式桥接转换（{' → '.join([s.source_format.upper() for s in new_steps] + [dst.upper()])}），可能存在一定排版或质量损失。"
                    ]
                    for step in new_steps:
                        step_plugin = self.registry.get_plugin(step.plugin_id)
                        if step_plugin:
                            warnings.extend(
                                step_plugin.get_quality_warnings(step.source_format, step.target_format)
                            )
                    return ConversionPath(
                        source_format=src,
                        target_format=dst,
                        steps=tuple(new_steps),
                        warnings=tuple(dict.fromkeys(warnings)),
                    )
                if next_fmt not in visited:
                    visited.add(next_fmt)
                    queue.append((next_fmt, new_steps))

        raise UnsupportedConversionError(
            src,
            dst,
            reason="当前已安装的转换插件不支持此格式组合，系统不会通过修改文件扩展名伪造结果。",
        )

    def convert(
        self,
        request: ConversionRequest,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ConversionResult:
        """执行完整转换流水线：检测 -> 规划 -> 隔离执行 -> 输出验证 -> 原子落盘。"""
        start_time = time.perf_counter()
        warnings: list[str] = []

        def emit(percent: int, message: str) -> None:
            if progress_callback:
                progress_callback(max(0, min(100, int(percent))), message)

        def check_cancel() -> None:
            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()

        target_format = SecurityGuard.normalize_format(request.target_format)
        allow_dir_input = target_format in {"zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz"}
        input_path = SecurityGuard.validate_input_path(request.input_path, allow_dir=allow_dir_input)
        input_size = _path_size_bytes(input_path)
        output_dir = SecurityGuard.validate_output_dir(request.output_dir)
        min_free = max(input_size * 2, 10 * 1024 * 1024)
        ok_space, free_bytes = check_disk_space(output_dir, required_bytes=min_free)
        if not ok_space:
            raise ConversionError(
                f"目标磁盘剩余空间不足（剩余 {free_bytes / (1024 * 1024):.1f} MB，至少需要 {min_free / (1024 * 1024):.1f} MB）。"
            )

        emit(5, "正在识别文件真实格式...")
        check_cancel()

        try:
            format_info = self.inspect_file(input_path)
            source_format = format_info.detected_format
            if format_info.warning:
                warnings.append(format_info.warning)
        except FormatDetectionError:
            if allow_dir_input:
                source_format = "any"
            else:
                raise

        emit(12, f"已识别源格式 {source_format.upper()}，正在匹配转换引擎...")
        check_cancel()

        preferred_engine = request.options.get("engine")
        if not preferred_engine and str(request.options.get("operation", "")).startswith("ocr"):
            preferred_engine = "ocr_engine"
        plan = self.plan_path(
            source_format,
            target_format,
            input_path=input_path,
            preferred_plugin_id=str(preferred_engine) if preferred_engine else None,
        )
        warnings.extend(plan.warnings)

        plugin_chain = [step.plugin_id for step in plan.steps]
        if request.output_name:
            base_stem = request.output_name
        elif input_path.name.lower().endswith(".tar.gz"):
            base_stem = input_path.name[:-7]
        else:
            base_stem = input_path.name if input_path.is_dir() else input_path.stem

        final_outputs: list[Path] = []
        quality_report: dict[str, object] = {}
        with SecurityGuard.isolated_temp_dir(prefix="uc_convert_") as temp_dir:
            current_input = input_path
            total_steps = len(plan.steps)

            for idx, step in enumerate(plan.steps):
                check_cancel()
                plugin = self.registry.get_plugin(step.plugin_id)
                if plugin is None:
                    raise ConversionError(f"调度失败：找不到插件 {step.plugin_id}")

                step_options = plugin.validate_options(request.options)
                safe_stem = SecurityGuard.sanitize_filename(base_stem)
                if step.target_format == "folder":
                    step_temp_out = temp_dir / f"step_{idx}_{safe_stem}"
                else:
                    step_temp_out = temp_dir / f"step_{idx}_{safe_stem}.{step.target_format}"

                step_start_pct = 15 + int((idx / total_steps) * 70)
                step_span_pct = int(70 / total_steps)

                def step_progress(p: int, msg: str, _start: int = step_start_pct, _span: int = step_span_pct) -> None:
                    mapped = _start + int((max(0, min(100, p)) / 100.0) * _span)
                    emit(mapped, msg)

                step_request = ConversionRequest(
                    input_path=current_input,
                    source_format=step.source_format,
                    target_format=step.target_format,
                    output_dir=temp_dir,
                    output_name=safe_stem,
                    options=step_options,
                    conflict_policy=request.conflict_policy,
                    extra_inputs=request.extra_inputs if idx == 0 else [],
                    task_type=request.task_type,
                    priority=request.priority,
                )

                logger.info(
                    "执行转换步骤 %d/%d: %s (%s -> %s) 使用插件 %s",
                    idx + 1,
                    total_steps,
                    current_input.name,
                    step.source_format,
                    step.target_format,
                    plugin.plugin_id,
                )

                produced_files = plugin.convert(
                    step_request,
                    step_temp_out,
                    progress_callback=step_progress,
                    cancel_event=cancel_event,
                )
                check_cancel()
                if isinstance(step_options.get("_quality_report"), dict):
                    quality_report.update(step_options["_quality_report"])

                if not produced_files:
                    raise OutputValidationError(f"插件 {plugin.display_name} 未生成任何输出文件")

                # 每一步输出均执行真实校验
                emit(88 if idx == total_steps - 1 else step_start_pct + step_span_pct, "正在校验输出文件完整性...")
                for produced in produced_files:
                    valid, reason = plugin.validate_output(produced, step.target_format)
                    if not valid:
                        raise OutputValidationError(
                            f"输出文件校验失败（{produced.name}）：{reason}"
                        )

                if idx < total_steps - 1:
                    current_input = produced_files[0]
                else:
                    # 最终步骤：按冲突策略安全落盘至目标目录
                    emit(94, "正在保存转换结果...")
                    for out_idx, produced in enumerate(produced_files):
                        stem = base_stem if len(produced_files) == 1 else f"{base_stem}_{out_idx + 1}"
                        if produced.is_dir():
                            final_path = SecurityGuard.resolve_output_dir_path(
                                output_dir=output_dir,
                                base_stem=stem,
                                policy=request.conflict_policy,
                            )
                            shutil.move(str(produced), str(final_path))
                            final_outputs.append(final_path)
                        else:
                            if produced.name.lower().endswith(".tar.gz"):
                                ext = "tar.gz"
                            elif ".part" in produced.name.lower():
                                # 分卷压缩保留原始分卷名
                                ext = produced.suffix.lstrip(".") or "part"
                                stem = produced.stem
                            else:
                                ext = produced.suffix.lstrip(".") or step.target_format
                            final_path = SecurityGuard.resolve_output_path(
                                output_dir=output_dir,
                                base_stem=stem,
                                target_ext=ext,
                                policy=request.conflict_policy,
                                source_path=input_path,
                            )
                            shutil.move(str(produced), str(final_path))
                            final_outputs.append(final_path)

        output_total_size = sum(_path_size_bytes(p) for p in final_outputs)
        elapsed = round(time.perf_counter() - start_time, 3)
        emit(100, "转换完成")

        return ConversionResult(
            success=True,
            input_path=input_path,
            source_format=source_format,
            target_format=target_format,
            output_files=final_outputs,
            plugin_chain=plugin_chain,
            input_size_bytes=input_size,
            output_size_bytes=output_total_size,
            elapsed_seconds=elapsed,
            warnings=list(dict.fromkeys(warnings)),
            quality_report=quality_report,
        )
