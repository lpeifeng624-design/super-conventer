"""视频转换与高级处理引擎（FFmpeg + FFprobe）。

支持视频容器：MP4, MKV, MOV, AVI, WMV, WebM, FLV, MPEG, MPG, TS, M4V, 3GP。
明确区分无损封装转换（stream copy）与重新编码，防止宽高比拉伸；
支持视频压缩、裁剪、分割、合并、旋转、分辨率/帧率调整、音频提取、封面/截图提取与元信息探测。
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Any

from PIL import Image

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard

from .audio_engine import _DEFAULT_CODEC_MAP as AUDIO_CODEC_MAP
from .audio_engine import _FORMAT_MUXER_MAP as AUDIO_MUXER_MAP
from .ffmpeg_runner import FFmpegRunner, MediaInfo

VIDEO_FORMATS = frozenset({"mp4", "mkv", "mov", "avi", "wmv", "webm", "flv", "mpeg", "mpg", "ts", "m4v", "3gp"})
EXTRACT_AUDIO_TARGETS = frozenset({"mp3", "wav", "aac", "flac", "m4a", "ogg", "opus"})
SNAPSHOT_TARGETS = frozenset({"png", "jpg", "jpeg"})

# 容器对既有编码的 stream copy 兼容白名单
_CONTAINER_COMPATIBLE_VCODECS: dict[str, set[str]] = {
    "mp4": {"h264", "hevc", "mpeg4"},
    "m4v": {"h264", "hevc", "mpeg4"},
    "mov": {"h264", "hevc", "prores", "mpeg4"},
    "mkv": {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "mpeg2video"},
    "webm": {"vp8", "vp9", "av1"},
    "ts": {"h264", "hevc", "mpeg2video"},
}
_CONTAINER_COMPATIBLE_ACODECS: dict[str, set[str]] = {
    "mp4": {"aac", "mp3", "ac3"},
    "m4v": {"aac", "mp3"},
    "mov": {"aac", "mp3", "pcm_s16le", "alac"},
    "mkv": {"aac", "mp3", "opus", "vorbis", "flac", "ac3", "pcm_s16le"},
    "webm": {"opus", "vorbis"},
    "ts": {"aac", "mp3", "ac3"},
}

_QUALITY_CRF: dict[str, int] = {
    "high": 18,
    "standard": 23,
    "compact": 28,
}

_CONTAINER_DEFAULT_CODECS: dict[str, tuple[str, str]] = {
    "mp4": ("libx264", "aac"),
    "mkv": ("libx264", "aac"),
    "mov": ("libx264", "aac"),
    "m4v": ("libx264", "aac"),
    "avi": ("libx264", "libmp3lame"),
    "wmv": ("wmv2", "wmav2"),
    "webm": ("libvpx-vp9", "libopus"),
    "flv": ("libx264", "aac"),
    "mpeg": ("mpeg2video", "mp2"),
    "mpg": ("mpeg2video", "mp2"),
    "ts": ("libx264", "aac"),
    "3gp": ("libx264", "aac"),
}


class VideoEnginePlugin(ConverterPlugin):
    """视频格式转换、压缩、剪辑、提取音频与截图引擎插件。"""

    @property
    def plugin_id(self) -> str:
        return "video_engine"

    @property
    def display_name(self) -> str:
        return "视频处理引擎（FFmpeg：MP4/MKV/MOV/AVI/WMV/WebM/FLV/TS/3GP + 音频提取）"

    @property
    def category(self) -> str:
        return "video"

    @property
    def priority(self) -> int:
        return 12

    @property
    def supported_input_formats(self) -> set[str]:
        return set(VIDEO_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(VIDEO_FORMATS | EXTRACT_AUDIO_TARGETS | SNAPSHOT_TARGETS)

    def is_available(self) -> tuple[bool, str]:
        return FFmpegRunner.is_available()

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in VIDEO_FORMATS:
            return False
        if dst not in (VIDEO_FORMATS | EXTRACT_AUDIO_TARGETS | SNAPSHOT_TARGETS):
            return False
        ok, _ = self.is_available()
        return ok

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("video_codec", "视频编码", "choice", "auto", choices=("auto", "h264", "h265", "vp9", "av1")),
            ParameterSpec(
                "resolution",
                "分辨率",
                "choice",
                "original",
                choices=("original", "3840x2160", "2560x1440", "1920x1080", "1280x720", "854x480"),
            ),
            ParameterSpec("quality_preset", "视频质量", "choice", "standard", choices=("high", "standard", "compact")),
            ParameterSpec("crf", "CRF 质量因子", "int", 0, min_value=0, max_value=51),
            ParameterSpec("fps", "帧率 (FPS)", "choice", "original", choices=("original", "24", "25", "30", "50", "60")),
            ParameterSpec("stream_copy", "优先无损封装（兼容时）", "bool", True),
        ]

    @staticmethod
    def probe_video(file_path: Path) -> MediaInfo:
        """读取视频完整元信息。"""
        return FFmpegRunner.probe(file_path)

    @staticmethod
    def extract_first_frame_bytes(file_path: Path, width: int = 360) -> bytes:
        """提取视频首帧 JPEG 字节流供桌面 UI 预览封面。"""
        ff = ExternalToolManager.check_ffmpeg()
        if not ff.available:
            return b""
        cmd = SecurityGuard.build_safe_command(
            ff.executable_path,
            [
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                "0.2",
                "-i",
                str(file_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale={width}:-2",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ],
        )
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=10, check=False)
            return proc.stdout if proc.returncode == 0 else b""
        except Exception:
            return b""

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src_ext = (request.source_format or request.input_path.suffix).strip().lower().lstrip(".")
        dst_ext = request.target_format.strip().lower().lstrip(".")
        if not self.can_convert(src_ext, dst_ext):
            raise ConversionError(f"视频引擎不支持 {src_ext.upper()} -> {dst_ext.upper()}。")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        info = FFmpegRunner.probe(request.input_path)
        op = str(request.options.get("operation", "convert")).strip().lower()

        if dst_ext in SNAPSHOT_TARGETS or op in {"screenshot", "extract_cover"}:
            return self._extract_snapshot(request, output_path, info, progress_callback, cancel_event)
        if dst_ext in EXTRACT_AUDIO_TARGETS or op == "extract_audio":
            return self._extract_audio(request, output_path, dst_ext, info, progress_callback, cancel_event)
        if op == "merge":
            return self._merge_videos(request, output_path, dst_ext, progress_callback, cancel_event)
        if op == "split":
            return self._split_video(request, output_path, dst_ext, info, progress_callback, cancel_event)

        return self._transcode_or_remux(request, output_path, dst_ext, info, progress_callback, cancel_event)

    def _can_stream_copy(self, info: MediaInfo, dst_ext: str, options: dict[str, Any]) -> bool:
        if not bool(options.get("stream_copy", False)):
            return False
        # 任何画面滤镜、分辨率/帧率/质量/裁剪/旋转修改都必须重新编码
        if str(options.get("video_codec", "auto")).lower() not in {"auto", ""}:
            return False
        if str(options.get("resolution", "original")).lower() not in {"original", ""}:
            return False
        if options.get("width") or options.get("height"):
            return False
        if str(options.get("fps", "original")).lower() not in {"original", ""}:
            return False
        if int(options.get("rotate_angle") or options.get("rotate") or 0) != 0:
            return False
        if int(options.get("crf") or 0) > 0 or str(options.get("video_bitrate", "")).strip():
            return False
        if str(options.get("operation", "convert")).lower() in {"compress", "trim", "rotate"}:
            return False
        if str(options.get("start_time", "")).strip() or str(options.get("end_time", "")).strip():
            return False

        v_ok = info.video_codec in _CONTAINER_COMPATIBLE_VCODECS.get(dst_ext, set())
        a_ok = (not info.has_audio) or (info.audio_codec in _CONTAINER_COMPATIBLE_ACODECS.get(dst_ext, set()))
        return v_ok and a_ok

    def _resolve_video_encoder(self, dst_ext: str, requested_codec: str) -> str:
        req = requested_codec.strip().lower()
        available = FFmpegRunner.get_available_encoders()
        if req == "h264":
            return "libx264"
        if req in {"h265", "hevc"}:
            if "libx265" not in available:
                raise ConversionError("当前环境 FFmpeg 未启用 libx265 (HEVC) 编码器。")
            return "libx265"
        if req == "vp9":
            if "libvpx-vp9" not in available:
                raise ConversionError("当前环境 FFmpeg 未启用 libvpx-vp9 编码器。")
            return "libvpx-vp9"
        if req == "av1":
            if "libsvtav1" in available:
                return "libsvtav1"
            if "libaom-av1" in available:
                return "libaom-av1"
            raise ConversionError("当前环境 FFmpeg 未启用 AV1 编码器。")
        return _CONTAINER_DEFAULT_CODECS.get(dst_ext, ("libx264", "aac"))[0]

    def _build_video_filters(self, options: dict[str, Any]) -> list[str]:
        filters: list[str] = []
        rotate = int(options.get("rotate_angle") or options.get("rotate") or 0) % 360
        if rotate == 90:
            filters.append("transpose=1")
        elif rotate == 180:
            filters.append("transpose=1,transpose=1")
        elif rotate == 270:
            filters.append("transpose=2")

        res = str(options.get("resolution", "original")).strip().lower()
        req_w = int(options.get("width") or 0)
        req_h = int(options.get("height") or 0)
        if res and res != "original" and "x" in res:
            w_str, h_str = res.split("x", 1)
            w, h = int(w_str), int(h_str)
            if w <= 0 or h <= 0:
                raise SecurityValidationError(f"无效的目标分辨率：{res}")
            # 保持原始宽高比，绝不拉伸，同时保证偶数像素尺寸
            filters.append(
                f"scale='min({w},iw)':'min({h},ih)':force_original_aspect_ratio=decrease,"
                "scale=trunc(iw/2)*2:trunc(ih/2)*2"
            )
        elif req_w > 0 and req_h > 0:
            filters.append(
                f"scale='min({req_w},iw)':'min({req_h},ih)':force_original_aspect_ratio=decrease,"
                "scale=trunc(iw/2)*2:trunc(ih/2)*2"
            )
        elif req_w > 0:
            filters.append(f"scale={req_w}:-2")
        elif req_h > 0:
            filters.append(f"scale=-2:{req_h}")
        return filters

    def _transcode_or_remux(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        info: MediaInfo,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        opts = request.options
        args: list[str] = []
        start_time = str(opts.get("start_time", "")).strip()
        end_time = str(opts.get("end_time", "")).strip()
        if start_time:
            args.extend(["-ss", start_time])
        args.extend(["-i", str(request.input_path)])
        if end_time:
            args.extend(["-to", end_time])

        if self._can_stream_copy(info, dst_ext, opts):
            args.extend(["-c", "copy"])
            if dst_ext in {"mp4", "mov", "m4v"}:
                args.extend(["-movflags", "+faststart"])
        else:
            v_enc = self._resolve_video_encoder(dst_ext, str(opts.get("video_codec", "auto")))
            a_enc = str(opts.get("audio_codec") or _CONTAINER_DEFAULT_CODECS.get(dst_ext, ("libx264", "aac"))[1])
            args.extend(["-c:v", v_enc])

            if v_enc in {"libx264", "libx265"}:
                args.extend(["-pix_fmt", "yuv420p", "-preset", str(opts.get("preset", "medium"))])
                crf = int(opts.get("crf") or 0)
                if crf <= 0:
                    preset_key = str(opts.get("quality_preset", "standard")).lower()
                    if str(opts.get("operation", "")).lower() == "compress" and preset_key == "standard":
                        preset_key = "compact"
                    crf = _QUALITY_CRF.get(preset_key, 23)
                v_br = str(opts.get("video_bitrate", "")).strip()
                if v_br:
                    args.extend(["-b:v", v_br])
                else:
                    args.extend(["-crf", str(crf)])
            elif v_enc == "libvpx-vp9":
                crf = int(opts.get("crf") or 32)
                args.extend(["-crf", str(crf), "-b:v", "0", "-deadline", "good", "-cpu-used", "4"])
            elif v_enc in {"libsvtav1", "libaom-av1"}:
                crf = int(opts.get("crf") or 34)
                args.extend(["-crf", str(crf)])

            filters = self._build_video_filters(opts)
            if filters:
                args.extend(["-vf", ",".join(filters)])

            fps = str(opts.get("fps", "original")).strip().lower()
            if fps and fps != "original":
                args.extend(["-r", fps])

            if info.has_audio:
                args.extend(["-c:a", a_enc])
                a_br = str(opts.get("audio_bitrate", "128k")).strip()
                if a_enc not in {"flac", "pcm_s16le", "alac"} and a_br:
                    args.extend(["-b:a", a_br])
                if dst_ext == "3gp":
                    args.extend(["-ar", "44100", "-ac", "1"])
            else:
                args.append("-an")

            if dst_ext in {"mp4", "mov", "m4v"}:
                args.extend(["-movflags", "+faststart"])

        args.append(str(output_path))
        FFmpegRunner.run(
            args,
            duration_seconds=info.duration_seconds,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        if progress_callback:
            progress_callback(100, "视频处理完成")
        return [output_path]

    def _extract_audio(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        info: MediaInfo,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        if not info.has_audio:
            raise ConversionError(f"视频文件不含音轨，无法提取音频：{request.input_path.name}")
        codec = AUDIO_CODEC_MAP.get(dst_ext, "aac")
        args = ["-i", str(request.input_path), "-vn", "-c:a", codec]
        bitrate = str(request.options.get("bitrate", "192k")).strip()
        if dst_ext not in {"wav", "flac"} and bitrate:
            args.extend(["-b:a", bitrate])
        if dst_ext in AUDIO_MUXER_MAP:
            args.extend(["-f", AUDIO_MUXER_MAP[dst_ext]])
        args.append(str(output_path))
        FFmpegRunner.run(
            args,
            duration_seconds=info.duration_seconds,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        if progress_callback:
            progress_callback(100, "视频音频提取完成")
        return [output_path]

    def _extract_snapshot(
        self,
        request: ConversionRequest,
        output_path: Path,
        info: MediaInfo,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        ts = str(request.options.get("timestamp", "00:00:00.5")).strip()
        args = [
            "-ss",
            ts,
            "-i",
            str(request.input_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(output_path),
        ]
        FFmpegRunner.run(
            args,
            duration_seconds=1.0,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        if progress_callback:
            progress_callback(100, "视频截图导出完成")
        return [output_path]

    def _merge_videos(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        inputs = [request.input_path, *request.extra_inputs]
        if len(inputs) < 2:
            raise SecurityValidationError("视频合并至少需要 2 个视频文件。")
        infos = [FFmpegRunner.probe(p) for p in inputs]
        total_dur = sum(i.duration_seconds for i in infos)
        target_w = infos[0].width or 1280
        target_h = infos[0].height or 720
        has_all_audio = all(i.has_audio for i in infos)

        args: list[str] = []
        for p in inputs:
            args.extend(["-i", str(p)])

        filter_parts: list[str] = []
        concat_streams: list[str] = []
        for idx in range(len(inputs)):
            filter_parts.append(
                f"[{idx}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1[v{idx}]"
            )
            if has_all_audio:
                concat_streams.append(f"[v{idx}][{idx}:a]")
            else:
                concat_streams.append(f"[v{idx}]")

        if has_all_audio:
            filter_parts.append(f"{''.join(concat_streams)}concat=n={len(inputs)}:v=1:a=1[vout][aout]")
            args.extend(["-filter_complex", ";".join(filter_parts), "-map", "[vout]", "-map", "[aout]"])
        else:
            filter_parts.append(f"{''.join(concat_streams)}concat=n={len(inputs)}:v=1:a=0[vout]")
            args.extend(["-filter_complex", ";".join(filter_parts), "-map", "[vout]"])

        v_enc, a_enc = _CONTAINER_DEFAULT_CODECS.get(dst_ext, ("libx264", "aac"))
        args.extend(["-c:v", v_enc, "-pix_fmt", "yuv420p"])
        if has_all_audio:
            args.extend(["-c:a", a_enc])
        args.append(str(output_path))

        FFmpegRunner.run(
            args,
            duration_seconds=total_dur,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        return [output_path]

    def _split_video(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        info: MediaInfo,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        seg_sec = max(1, int(request.options.get("segment_seconds", 10)))
        pattern = output_path.with_name(f"{output_path.stem}_part_%03d.{dst_ext}")
        v_enc, a_enc = _CONTAINER_DEFAULT_CODECS.get(dst_ext, ("libx264", "aac"))
        args = [
            "-i",
            str(request.input_path),
            "-c:v",
            v_enc,
            "-pix_fmt",
            "yuv420p",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{seg_sec})",
        ]
        if info.has_audio:
            args.extend(["-c:a", a_enc])
        args.extend(
            [
                "-f",
                "segment",
                "-segment_time",
                str(seg_sec),
                "-reset_timestamps",
                "1",
                str(pattern),
            ]
        )
        FFmpegRunner.run(
            args,
            duration_seconds=info.duration_seconds,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        produced = sorted(output_path.parent.glob(f"{output_path.stem}_part_*.{dst_ext}"))
        if not produced:
            raise ConversionError("视频分割未生成任何片段文件。")
        return produced

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出媒体文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp in SNAPSHOT_TARGETS:
            try:
                with Image.open(output_path) as img:
                    img.verify()
                return True, f"视频截图校验通过（{exp.upper()}）"
            except Exception as exc:
                return False, f"截图文件损坏：{exc}"
        try:
            info = FFmpegRunner.probe(output_path)
            if exp in EXTRACT_AUDIO_TARGETS:
                if not info.has_audio or info.duration_seconds <= 0:
                    return False, "提取的音频缺少有效音轨或时长为 0"
                return True, f"提取音频校验通过（{info.audio_codec}, {info.duration_seconds:.2f}s）"
            if not info.has_video or info.width <= 0 or info.height <= 0:
                return False, "输出视频缺少有效视频流"
            return True, f"视频校验通过（{info.video_codec}, {info.width}×{info.height}, {info.duration_seconds:.2f}s）"
        except Exception as exc:
            return False, f"FFprobe 视频校验失败：{exc}"
