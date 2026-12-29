"""文本与代码预览适配器：支持自动编码检测、编码切换、大文件分段加载、搜索、JSON 格式化与折叠树、XML 格式化及 Markdown 渲染。"""

from __future__ import annotations

import json
import threading
import xml.dom.minidom as minidom
from pathlib import Path
from typing import Any

import chardet
import markdown

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload

DEFAULT_CHUNK_BYTES = 128 * 1024  # 128 KB 分段加载，防止大文本 OOM


def _build_json_outline(obj: Any, *, max_depth: int = 3, depth: int = 0) -> Any:
    if depth >= max_depth:
        return f"<{type(obj).__name__}>"
    if isinstance(obj, dict):
        return {str(k): _build_json_outline(v, max_depth=max_depth, depth=depth + 1) for k, v in list(obj.items())[:50]}
    if isinstance(obj, list):
        return [f"Array({len(obj)} items)"] + [
            _build_json_outline(item, max_depth=max_depth, depth=depth + 1) for item in obj[:5]
        ]
    return type(obj).__name__


class TextPreviewAdapter(PreviewAdapter):
    adapter_id = "text_preview"
    display_name = "文本与代码预览适配器"
    supported_extensions = frozenset(
        {"txt", "md", "markdown", "json", "xml", "html", "htm", "css", "js", "ts", "py", "java", "c", "cpp", "h", "hpp", "sql", "yaml", "yml", "toml", "csv", "ini", "log"}
    )

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in self.supported_extensions

    @staticmethod
    def detect_encoding(file_path: Path, sample_size: int = 65536) -> tuple[str, float]:
        with file_path.open("rb") as fh:
            raw = fh.read(sample_size)
        if not raw:
            return "utf-8", 1.0
        if raw.startswith(b"\xef\xbb\xbf"):
            return "utf-8-sig", 1.0
        res = chardet.detect(raw)
        enc = res.get("encoding") or "utf-8"
        conf = round(float(res.get("confidence") or 0.0), 3)
        return enc, conf

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        size = file_path.stat().st_size
        enc, conf = self.detect_encoding(file_path)
        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=size,
            preview_mode="text",
            editable=True,
            is_exact_layout=True,
            page_count=max(1, (size + DEFAULT_CHUNK_BYTES - 1) // DEFAULT_CHUNK_BYTES),
            attributes={
                "encoding": enc,
                "encoding_confidence": conf,
                "language": ext,
                "is_large_file": size > DEFAULT_CHUNK_BYTES,
                "read_only_default": True,
            },
        )

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "text", self.adapter_id, error_message="预览已取消", cancelled=True)

        ext = file_path.suffix.lower().lstrip(".")
        size = file_path.stat().st_size
        detected_enc, conf = self.detect_encoding(file_path)
        encoding = str(opts.get("encoding") or detected_enc)
        offset = max(0, int(opts.get("offset", 0)))
        max_bytes = int(opts.get("max_bytes", DEFAULT_CHUNK_BYTES))
        pretty_format = bool(opts.get("pretty_format", False))
        search_q = str(opts.get("search", "")).strip()

        with file_path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read(max_bytes)

        text = chunk.decode(encoding, errors="replace")
        has_more = (offset + len(chunk)) < size
        html_content = ""
        structured: dict[str, Any] = {
            "encoding": encoding,
            "detected_encoding": detected_enc,
            "encoding_confidence": conf,
            "offset": offset,
            "bytes_loaded": len(chunk),
            "total_bytes": size,
            "has_more": has_more,
            "line_count": text.count("\n") + (1 if text else 0),
        }
        warnings: list[str] = []
        if has_more:
            warnings.append(f"大文件已分段加载（当前 {len(chunk)} / {size} 字节），可翻页查看后续内容。")

        if ext == "json" and not has_more:
            try:
                parsed = json.loads(text)
                structured["json_outline"] = _build_json_outline(parsed)
                if pretty_format:
                    text = json.dumps(parsed, ensure_ascii=False, indent=2)
            except Exception as exc:
                warnings.append(f"JSON 语法解析提示：{exc}")
        elif ext == "xml" and pretty_format and not has_more:
            try:
                dom = minidom.parseString(text.encode("utf-8"))
                text = dom.toprettyxml(indent="  ")
            except Exception as exc:
                warnings.append(f"XML 格式化提示：{exc}")
        elif ext in ("md", "markdown"):
            html_content = markdown.markdown(text, extensions=["tables", "fenced_code"])

        if search_q:
            matches = [i + 1 for i, line in enumerate(text.splitlines()) if search_q.lower() in line.lower()]
            structured["search_match_lines"] = matches[:200]
            structured["search_match_count"] = len(matches)

        meta = self.get_preview_metadata(file_path)
        return PreviewPayload(
            success=True,
            preview_mode="text",
            adapter_id=self.adapter_id,
            title=file_path.name,
            text_content=text,
            html_content=html_content,
            metadata=meta,
            structured_data=structured,
            warnings=warnings,
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        return None
