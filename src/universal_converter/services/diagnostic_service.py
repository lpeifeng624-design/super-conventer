"""可审查诊断包导出服务：汇总系统环境、外部工具检测、插件状态、最近失败任务与脱敏日志，绝不包含用户转换文件与密码。"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.runtime_env import get_runtime_environment
from universal_converter.services.history_service import HistoryService

_SENSITIVE_RE = re.compile(r"(?i)(password|passwd|secret|token|api_key)\s*[:=]\s*([^\s,;'\"]+)")


def _sanitize_text(text: str) -> str:
    return _SENSITIVE_RE.sub(r"\1=***", text)


class DiagnosticService:
    """生成可供用户提前审查并确认导出的本地诊断报告包。"""

    @staticmethod
    def build_preview(
        *,
        registry: PluginRegistry,
        history_service: HistoryService,
        log_dir: Path,
        max_log_lines: int = 200,
    ) -> dict[str, Any]:
        """构建诊断包内容摘要，供用户在导出前审查确认。"""
        env = get_runtime_environment()
        tools = [asdict(st) for st in ExternalToolManager.get_dependency_center_report()]
        plugins = registry.get_capability_summary()

        recent_entries = history_service.list_entries(limit=50)
        failed_tasks = [
            {
                "task_id": e.task_id,
                "source_format": e.source_format,
                "target_format": e.target_format,
                "status": e.status,
                "elapsed_seconds": e.elapsed_seconds,
                "message": _sanitize_text(e.message),
                "created_at": e.created_at,
            }
            for e in recent_entries
            if e.status in {"failed", "cancelled"}
        ][:20]

        log_tail = ""
        main_log = log_dir / "universal_converter.log"
        if main_log.exists():
            lines = main_log.read_text(encoding="utf-8", errors="replace").splitlines()
            log_tail = _sanitize_text("\n".join(lines[-max_log_lines:]))

        crash_logs = sorted(log_dir.glob("crash_*.log")) if log_dir.exists() else []

        return {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "privacy_notice": "本诊断包仅包含运行环境、引擎版本、失败任务错误摘要与脱敏日志，不包含任何用户文档内容、原始文件或密码。",
            "environment": {
                "app_name": env.app_name,
                "version": env.version,
                "build_date": env.build_date,
                "channel": env.channel,
                "is_frozen": env.is_frozen,
                "is_portable": env.is_portable,
                "os": env.os_name,
                "arch": env.arch,
                "python": env.python_version,
            },
            "external_tools": tools,
            "plugins": plugins,
            "recent_failed_tasks": failed_tasks,
            "log_tail": log_tail,
            "crash_log_files": [p.name for p in crash_logs[-5:]],
        }

    @classmethod
    def export_bundle(
        cls,
        output_zip: Path,
        *,
        registry: PluginRegistry,
        history_service: HistoryService,
        log_dir: Path,
    ) -> Path:
        """导出 ZIP 诊断包至用户指定位置。"""
        preview = cls.build_preview(
            registry=registry,
            history_service=history_service,
            log_dir=log_dir,
        )
        target = Path(output_zip).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "system_info.json",
                json.dumps(
                    {
                        "generated_at": preview["generated_at"],
                        "privacy_notice": preview["privacy_notice"],
                        "environment": preview["environment"],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
            zf.writestr(
                "external_tools_report.json",
                json.dumps(preview["external_tools"], ensure_ascii=False, indent=2),
            )
            zf.writestr(
                "plugins_report.json",
                json.dumps(preview["plugins"], ensure_ascii=False, indent=2),
            )
            zf.writestr(
                "recent_failed_tasks.json",
                json.dumps(preview["recent_failed_tasks"], ensure_ascii=False, indent=2),
            )
            zf.writestr("recent_log_tail.txt", preview["log_tail"] or "(暂无运行日志)")
            if log_dir.exists():
                for crash_file in sorted(log_dir.glob("crash_*.log"))[-5:]:
                    zf.writestr(
                        f"crashes/{crash_file.name}",
                        _sanitize_text(crash_file.read_text(encoding="utf-8", errors="replace")),
                    )
        return target
