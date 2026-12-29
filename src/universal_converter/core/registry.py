"""插件注册中心：统一管理转换引擎并构建格式能力矩阵。"""

from __future__ import annotations

import logging
from collections import defaultdict

from .detector import FormatDetector
from .plugin_base import ConverterPlugin

logger = logging.getLogger(__name__)


class PluginRegistry:
    """管理所有已加载的转换插件，支持能力查询与优先级排序。"""

    def __init__(self) -> None:
        self._plugins: dict[str, ConverterPlugin] = {}
        self._graph_cache: dict[str, dict[str, ConverterPlugin]] | None = None

    def register(self, plugin: ConverterPlugin) -> None:
        """注册一个转换插件。"""
        pid = plugin.plugin_id
        if pid in self._plugins:
            logger.warning("插件 %s 已存在，将被新实例覆盖", pid)
        self._plugins[pid] = plugin
        self._graph_cache = None
        available, reason = plugin.is_available()
        logger.info(
            "已注册插件 %s (%s) | 状态=%s (%s) | 输入=%s | 输出=%s",
            pid,
            plugin.display_name,
            "可用" if available else "不可用",
            reason,
            sorted(plugin.supported_input_formats),
            sorted(plugin.supported_output_formats),
        )

    def unregister(self, plugin_id: str) -> None:
        """注销插件。"""
        self._plugins.pop(plugin_id, None)
        self._graph_cache = None

    def get_plugin(self, plugin_id: str) -> ConverterPlugin | None:
        """按 ID 获取插件。"""
        return self._plugins.get(plugin_id)

    def list_plugins(self) -> list[ConverterPlugin]:
        """返回按优先级排序的全部已注册插件。"""
        return sorted(self._plugins.values(), key=lambda p: (p.priority, p.plugin_id))

    def find_direct_plugins(self, source_format: str, target_format: str) -> list[ConverterPlugin]:
        """查找支持 source_format -> target_format 直连转换的可用插件列表。"""
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        src_canonical = FormatDetector.canonicalize_format(src)
        matched: list[ConverterPlugin] = []
        for plugin in self.list_plugins():
            if plugin.can_convert(src, dst) or plugin.can_convert(src_canonical, dst):
                matched.append(plugin)
        return matched

    def get_supported_targets(self, source_format: str) -> list[str]:
        """查询指定源格式所有真实可转换的目标格式（含可用直连插件支持的目标）。"""
        src = source_format.strip().lower().lstrip(".")
        src_canonical = FormatDetector.canonicalize_format(src)
        targets: set[str] = set()
        for plugin in self.list_plugins():
            available, _ = plugin.is_available()
            if not available:
                continue
            if src in plugin.supported_input_formats or src_canonical in plugin.supported_input_formats:
                for dst in plugin.supported_output_formats:
                    if plugin.can_convert(src, dst) or plugin.can_convert(src_canonical, dst):
                        targets.add(dst)
        return sorted(targets)

    def invalidate_cache(self) -> None:
        """清空转换能力图缓存（外部工具配置变更后调用）。"""
        self._graph_cache = None

    def get_conversion_graph(self) -> dict[str, dict[str, ConverterPlugin]]:
        """构建有向能力图（带内存缓存）：graph[src][dst] = 最优直连插件。"""
        if self._graph_cache is not None:
            return self._graph_cache
        graph: dict[str, dict[str, ConverterPlugin]] = defaultdict(dict)
        for plugin in self.list_plugins():
            available, _ = plugin.is_available()
            if not available:
                continue
            for src in plugin.supported_input_formats:
                for dst in plugin.supported_output_formats:
                    if dst in graph[src]:
                        continue
                    if plugin.can_convert(src, dst):
                        graph[src][dst] = plugin
        self._graph_cache = graph
        return graph

    def get_capability_summary(self) -> list[dict[str, object]]:
        """返回用于 UI 展示的统一插件能力与依赖概览列表。"""
        return [plugin.get_descriptor() for plugin in self.list_plugins()]
