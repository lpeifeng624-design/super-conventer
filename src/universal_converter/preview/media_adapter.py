"""音视频预览适配器：基于 FFprobe 提取时长/分辨率/编码/音轨元数据，基于 FFmpeg 提取视频关键帧与截图（默认安全软件解码回退）。"""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload

_AUDIO_EXTS = frozenset({"mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "alac"})
_VIDEO_EXTS = frozenset({"mp4", "mkv", "mov", "avi", "wmv", "webm", "flv", "mpeg", "mpg", "ts", "m4v", "3gp"})


class MediaPreviewAdapter(PreviewAdapter):
    adapter_id = "media_preview"
    display_name = "音视频预览适配器 (FFmpeg / FFprobe)"
    supported_extensions = _AUDIO_EXTS | _VIDEO_EXTS

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in self.supported_extensions

    @staticmethod
    def _probe(file_path: Path) -> dict[str, Any]:
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise RuntimeError("未检测到 FFprobe，无法解析音视频元数据")
        proc = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(file_path)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(f"FFprobe 无法解析该媒体文件（可能已损坏）：{proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        is_video = ext in _VIDEO_EXTS
        data = self._probe(file_path)
        fmt_info = data.get("format", {})
        streams = data.get("streams", [])
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]

        attrs: dict[str, Any] = {
            "media_kind": "video" if (is_video or v_streams) else "audio",
            "duration_sec": round(float(fmt_info.get("duration") or 0.0), 3),
            "bit_rate": int(fmt_info.get("bit_rate") or 0),
            "format_name": fmt_info.get("format_name", ext),
            "video_streams": len(v_streams),
            "audio_streams": len(a_streams),
            "decode_mode": "software_fallback_safe",
        }
        if v_streams:
            vs = v_streams[0]
            attrs.update(
                {
                    "width": int(vs.get("width") or 0),
                    "height": int(vs.get("height") or 0),
                    "video_codec": vs.get("codec_name", ""),
                    "fps": vs.get("r_frame_rate", ""),
                }
            )
        if a_streams:
            aus = a_streams[0]
            attrs.update(
                {
                    "audio_codec": aus.get("codec_name", ""),
                    "sample_rate": int(aus.get("sample_rate") or 0),
                    "channels": int(aus.get("channels") or 0),
                }
            )

        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="media",
            editable=True,
            is_exact_layout=True,
            page_count=1,
            attributes=attrs,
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
            return PreviewPayload(False, "media", self.adapter_id, error_message="预览已取消", cancelled=True)

        meta = self.get_preview_metadata(file_path)
        timestamp = float(opts.get("timestamp_sec", 0.5))
        duration = float(meta.attributes.get("duration_sec", 0.0))
        if duration > 0 and timestamp >= duration:
            timestamp = max(0.0, duration * 0.25)

        img_bytes: bytes | None = None
        ffmpeg = shutil.which("ffmpeg")
        if meta.attributes.get("media_kind") == "video" and ffmpeg:
            cmd = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{timestamp:.3f}",
                "-i",
                str(file_path),
                "-frames:v",
                "1",
                "-vf",
                "scale='min(960,iw)':-2",
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "pipe:1",
            ]
            proc = subprocess.run(cmd, capture_output=True, timeout=20)
            if proc.returncode == 0 and proc.stdout:
                img_bytes = proc.stdout

        summary_lines = [
            f"媒体类型：{meta.attributes.get('media_kind')}",
            f"时长：{meta.attributes.get('duration_sec')} 秒",
            f"视频流：{meta.attributes.get('video_streams')}（{meta.attributes.get('width', 0)}x{meta.attributes.get('height', 0)}, {meta.attributes.get('video_codec', '-')}）",
            f"音频流：{meta.attributes.get('audio_streams')}（{meta.attributes.get('audio_codec', '-')}, {meta.attributes.get('sample_rate', 0)} Hz）",
        ]
        return PreviewPayload(
            success=True,
            preview_mode="media",
            adapter_id=self.adapter_id,
            title=file_path.name,
            image_bytes=img_bytes,
            image_format="PNG",
            text_content="\n".join(summary_lines),
            metadata=meta,
            structured_data={
                "timestamp_sec": timestamp,
                "has_keyframe_image": img_bytes is not None,
                **meta.attributes,
            },
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        return None
