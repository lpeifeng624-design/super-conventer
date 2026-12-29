"""批量转换规则方案服务：内置规则模板、自定义规则 JSON 导入导出、转换前预检（不兼容预警）与批量报告导出。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConflictPolicy, ConversionRequest


@dataclass
class BatchRulePreset:
    """批量转换规则预设。"""

    rule_id: str
    name: str
    description: str
    source_formats: list[str]  # ["*"] 表示匹配任意可转换源格式
    target_format: str
    options: dict[str, Any] = field(default_factory=dict)
    conflict_policy: str = "rename"
    builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BatchRulePreset:
        return cls(
            rule_id=str(data.get("rule_id") or f"custom_{int(datetime.now().timestamp())}"),
            name=str(data.get("name") or "未命名规则"),
            description=str(data.get("description") or ""),
            source_formats=[str(s).lower().lstrip(".") for s in data.get("source_formats", ["*"])],
            target_format=str(data.get("target_format") or "pdf").lower().lstrip("."),
            options=dict(data.get("options") or {}),
            conflict_policy=str(data.get("conflict_policy") or "rename"),
            builtin=bool(data.get("builtin", False)),
        )


@dataclass
class PreflightResult:
    """批量转换前预检结果（单文件隔离预警）。"""

    compatible: list[tuple[Path, str]] = field(default_factory=list)
    incompatible: list[tuple[Path, str, str]] = field(default_factory=list)  # (path, detected_fmt, reason)


BUILTIN_PRESETS: tuple[BatchRulePreset, ...] = (
    BatchRulePreset(
        rule_id="png_to_webp_web",
        name="网页图片压缩（PNG/JPG → WEBP）",
        description="将 PNG/JPG 批量转为高压缩率 WEBP（质量 85%），适合网页发布。",
        source_formats=["png", "jpg", "jpeg", "bmp", "tiff"],
        target_format="webp",
        options={"quality": 85},
        conflict_policy="rename",
        builtin=True,
    ),
    BatchRulePreset(
        rule_id="wav_to_mp3_192k",
        name="无损音频转便携（WAV/FLAC → MP3）",
        description="将 WAV/FLAC 批量转码为 192kbps MP3 音频。",
        source_formats=["wav", "flac", "aiff"],
        target_format="mp3",
        options={"bitrate": "192k"},
        conflict_policy="rename",
        builtin=True,
    ),
    BatchRulePreset(
        rule_id="docx_to_pdf_office",
        name="办公文档归档（DOCX/PPTX/XLSX → PDF）",
        description="将常见 Office 文档统一转换为定版 PDF 便于分发存档。",
        source_formats=["docx", "doc", "odt", "rtf", "pptx", "xlsx"],
        target_format="pdf",
        options={},
        conflict_policy="rename",
        builtin=True,
    ),
    BatchRulePreset(
        rule_id="images_to_jpg_standard",
        name="通用图片统一（多格式 → JPG）",
        description="将多种图片格式统一转为 90% 质量 JPG，透明背景自动白底合成。",
        source_formats=["png", "webp", "bmp", "tiff", "avif", "heic"],
        target_format="jpg",
        options={"quality": 90},
        conflict_policy="rename",
        builtin=True,
    ),
    BatchRulePreset(
        rule_id="data_to_parquet",
        name="数据表列式存储（CSV/JSON → Parquet）",
        description="将 CSV/JSON 数据集批量转为高效压缩的 Apache Parquet 格式。",
        source_formats=["csv", "tsv", "json"],
        target_format="parquet",
        options={},
        conflict_policy="rename",
        builtin=True,
    ),
)


class BatchRulesService:
    """管理批量转换规则预设、JSON 导入导出与预检。"""

    def __init__(self, rules_file: Path | None = None) -> None:
        self._rules_file = rules_file
        self._custom_rules: dict[str, BatchRulePreset] = {}
        if self._rules_file and self._rules_file.exists():
            self.load_custom_rules()

    def list_presets(self) -> list[BatchRulePreset]:
        return [*BUILTIN_PRESETS, *self._custom_rules.values()]

    def get_preset(self, rule_id: str) -> BatchRulePreset | None:
        for p in BUILTIN_PRESETS:
            if p.rule_id == rule_id:
                return p
        return self._custom_rules.get(rule_id)

    def save_custom_rule(self, rule: BatchRulePreset) -> BatchRulePreset:
        rule.builtin = False
        self._custom_rules[rule.rule_id] = rule
        self._persist()
        return rule

    def delete_custom_rule(self, rule_id: str) -> bool:
        removed = self._custom_rules.pop(rule_id, None) is not None
        if removed:
            self._persist()
        return removed

    def _persist(self) -> None:
        if not self._rules_file:
            return
        self._rules_file.parent.mkdir(parents=True, exist_ok=True)
        payload = [r.to_dict() for r in self._custom_rules.values()]
        self._rules_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_custom_rules(self) -> int:
        if not self._rules_file or not self._rules_file.exists():
            return 0
        try:
            raw = json.loads(self._rules_file.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    if isinstance(item, dict):
                        rule = BatchRulePreset.from_dict(item)
                        rule.builtin = False
                        self._custom_rules[rule.rule_id] = rule
            return len(self._custom_rules)
        except Exception:
            return 0

    def export_rules_json(self, target_path: Path, *, include_builtin: bool = False) -> Path:
        rules = self.list_presets() if include_builtin else list(self._custom_rules.values())
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(
            json.dumps([r.to_dict() for r in rules], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target_path

    def import_rules_json(self, source_path: Path) -> int:
        raw = json.loads(source_path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("规则 JSON 必须为数组格式")
        count = 0
        for item in raw:
            if isinstance(item, dict):
                rule = BatchRulePreset.from_dict(item)
                rule.builtin = False
                self._custom_rules[rule.rule_id] = rule
                count += 1
        self._persist()
        return count

    @staticmethod
    def preflight_check(
        dispatcher: ConversionDispatcher,
        files: list[Path],
        target_format: str,
        *,
        allowed_sources: list[str] | None = None,
    ) -> PreflightResult:
        """在提交批量任务前逐一预检，明确分离可转换文件与不兼容文件（单文件隔离）。"""
        res = PreflightResult()
        target = target_format.strip().lower().lstrip(".")
        allowed = {s.lower().lstrip(".") for s in (allowed_sources or ["*"])}
        match_all = "*" in allowed

        for path in files:
            try:
                info = dispatcher.inspect_file(path)
                sfmt = info.detected_format
            except ConversionError as exc:
                res.incompatible.append((path, "unknown", exc.message))
                continue

            if not match_all and sfmt not in allowed:
                res.incompatible.append((path, sfmt, f"当前规则仅匹配 {', '.join(sorted(allowed)).upper()}，已跳过"))
                continue

            try:
                dispatcher.plan_path(sfmt, target, input_path=path)
                res.compatible.append((path, sfmt))
            except ConversionError as exc:
                res.incompatible.append((path, sfmt, exc.message))

        return res

    @staticmethod
    def build_requests(
        compatible: list[tuple[Path, str]],
        target_format: str,
        output_dir: Path,
        *,
        options: dict[str, Any] | None = None,
        conflict_policy: ConflictPolicy = ConflictPolicy.RENAME,
    ) -> list[ConversionRequest]:
        return [
            ConversionRequest(
                input_path=p,
                source_format=sfmt,
                target_format=target_format,
                output_dir=output_dir,
                options=dict(options or {}),
                conflict_policy=conflict_policy,
            )
            for p, sfmt in compatible
        ]
