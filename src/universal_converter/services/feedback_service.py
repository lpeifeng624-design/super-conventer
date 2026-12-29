"""用户反馈与隐私脱敏诊断服务：默认不上传原始文件/个人路径/密码，提交前强制生成预览载荷，并提供可选遥测开关（默认关闭）。"""

from __future__ import annotations

import json
import platform
import re
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from universal_converter import __version__

FEEDBACK_CATEGORIES = (
    "bug",
    "feature",
    "conversion_failure",
    "ui_issue",
    "general",
)

# 隐私脱敏正则：屏蔽 Windows/Linux/macOS 用户路径、邮箱、密码/Token 键值对
_REDACT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+"), r"<USER_HOME>"),
    (re.compile(r"/home/[^/\s\"']+"), "/<USER_HOME>"),
    (re.compile(r"/Users/[^/\s\"']+"), "/<USER_HOME>"),
    (re.compile(r"/working_dir/[^/\s\"']+"), "/<WORKSPACE>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<REDACTED_EMAIL>"),
    (re.compile(r"(?i)(password|passwd|pwd|token|secret|api_key)\s*[:=]\s*\S+"), r"\1=<REDACTED>"),
]


def sanitize_diagnostic_text(text: str) -> str:
    """对日志或用户输入文本执行隐私脱敏，移除个人目录、邮箱与凭据。"""
    cleaned = text
    for pattern, repl in _REDACT_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


@dataclass
class TelemetryPreferences:
    """可选匿名统计偏好（严格默认关闭，绝不采集文件内容或个人路径）。"""

    enabled: bool = False
    allow_crash_summary: bool = False
    allow_feature_counts: bool = False
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FeedbackDraft:
    """用户提交前的脱敏反馈预览载荷。"""

    category: str
    title: str
    description: str
    app_version: str = __version__
    include_diagnostics: bool = False
    diagnostics: dict[str, Any] = field(default_factory=dict)
    raw_files_attached: bool = False  # 强制恒为 False，绝不附加原始文件
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class FeedbackService:
    """客户端反馈预览构建、隐私脱敏与提交服务。"""

    def __init__(self, prefs_path: Path | str | None = None) -> None:
        self._prefs_path = Path(prefs_path).expanduser().resolve() if prefs_path else None
        self._prefs = TelemetryPreferences()
        if self._prefs_path and self._prefs_path.exists():
            try:
                data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
                self._prefs = TelemetryPreferences(**data)
            except Exception:
                pass

    def get_telemetry_prefs(self) -> TelemetryPreferences:
        return self._prefs

    def set_telemetry_prefs(
        self,
        *,
        enabled: bool,
        allow_crash_summary: bool = False,
        allow_feature_counts: bool = False,
    ) -> TelemetryPreferences:
        self._prefs = TelemetryPreferences(
            enabled=bool(enabled),
            allow_crash_summary=bool(enabled and allow_crash_summary),
            allow_feature_counts=bool(enabled and allow_feature_counts),
            updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        if self._prefs_path:
            self._prefs_path.parent.mkdir(parents=True, exist_ok=True)
            self._prefs_path.write_text(json.dumps(self._prefs.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return self._prefs

    def build_preview(
        self,
        *,
        category: str,
        title: str,
        description: str,
        include_diagnostics: bool = False,
        error_code: str = "",
        engine_versions: dict[str, str] | None = None,
        raw_log_snippet: str = "",
    ) -> FeedbackDraft:
        """生成提交前供用户审阅的完整脱敏载荷，绝不包含原始文件或未脱敏路径。"""
        if category not in FEEDBACK_CATEGORIES:
            raise ValueError(f"不支持的反馈分类：{category}")
        if not title.strip() or not description.strip():
            raise ValueError("反馈标题和详细说明不能为空")

        diag: dict[str, Any] = {}
        if include_diagnostics:
            diag = {
                "app_version": __version__,
                "os": f"{platform.system()} {platform.release()}",
                "python_version": platform.python_version(),
                "error_code": error_code.strip(),
                "engine_versions": dict(engine_versions or {}),
                "sanitized_log": sanitize_diagnostic_text(raw_log_snippet[:4000]),
            }

        return FeedbackDraft(
            category=category,
            title=sanitize_diagnostic_text(title.strip()),
            description=sanitize_diagnostic_text(description.strip()),
            include_diagnostics=include_diagnostics,
            diagnostics=diag,
            raw_files_attached=False,
        )

    @staticmethod
    def submit_to_server(
        draft: FeedbackDraft,
        *,
        endpoint_url: str,
        allow_localhost_http: bool = False,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """向反馈服务提交用户已预览确认的脱敏反馈（默认强制 HTTPS）。"""
        url = endpoint_url.strip()
        is_local = url.startswith("http://127.0.0.1") or url.startswith("http://localhost")
        if not url.startswith("https://") and not (allow_localhost_http and is_local):
            raise ValueError("安全策略限制：反馈提交接口必须使用 HTTPS 协议")

        body = json.dumps(draft.to_dict(), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": f"UniversalConverter/{__version__}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))
