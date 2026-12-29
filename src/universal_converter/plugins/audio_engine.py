"""音频转换与高级处理引擎（FFmpeg + FFprobe + Mutagen）。

支持格式：MP3, WAV, FLAC, AAC, M4A, OGG, OPUS, WMA, AIFF, ALAC。
高级能力：比特率/采样率/声道/音量调整、裁剪、合并、分割、元数据与 ID3 标签读写。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import mutagen

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

from .ffmpeg_runner import FFmpegRunner

AUDIO_FORMATS = frozenset({"mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "alac"})
LOSSLESS_AUDIO = frozenset({"wav", "flac", "aiff", "alac"})
LOSSY_AUDIO = AUDIO_FORMATS - LOSSLESS_AUDIO

_DEFAULT_CODEC_MAP: dict[str, str] = {
    "mp3": "libmp3lame",
    "wav": "pcm_s16le",
    "flac": "flac",
    "aac": "aac",
    "m4a": "aac",
    "ogg": "libvorbis",
    "opus": "libopus",
    "wma": "wmav2",
    "aiff": "pcm_s16be",
    "alac": "alac",
}

_FORMAT_MUXER_MAP: dict[str, str] = {
    "aac": "adts",
    "m4a": "ipod",
    "alac": "ipod",
    "wma": "asf",
    "aiff": "aiff",
}


class AudioEnginePlugin(ConverterPlugin):
    """音频格式互转与高级编辑处理插件。"""

    @property
    def plugin_id(self) -> str:
        return "audio_engine"

    @property
    def display_name(self) -> str:
        return "音频转换引擎（FFmpeg：MP3/WAV/FLAC/AAC/M4A/OGG/OPUS/WMA/AIFF/ALAC）"

    @property
    def category(self) -> str:
        return "audio"

    @property
    def priority(self) -> int:
        return 12

    @property
    def supported_input_formats(self) -> set[str]:
        return set(AUDIO_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(AUDIO_FORMATS)

    def is_available(self) -> tuple[bool, str]:
        return FFmpegRunner.is_available()

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in AUDIO_FORMATS or dst not in AUDIO_FORMATS:
            return False
        ok, _ = self.is_available()
        return ok

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("bitrate", "比特率", "choice", "192k", choices=("64k", "96k", "128k", "192k", "256k", "320k")),
            ParameterSpec("sample_rate", "采样率 (Hz)", "choice", 0, choices=(0, 22050, 44100, 48000, 96000)),
            ParameterSpec("channels", "声道数", "choice", 0, choices=(0, 1, 2)),
            ParameterSpec("volume_db", "音量增益 (dB)", "float", 0.0, min_value=-30.0, max_value=30.0),
            ParameterSpec("start_time", "起始时间 (秒或 HH:MM:SS)", "str", ""),
            ParameterSpec("end_time", "结束时间 (秒或 HH:MM:SS)", "str", ""),
        ]

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        warnings: list[str] = []
        if src in LOSSLESS_AUDIO and dst in LOSSY_AUDIO:
            warnings.append(f"无损音频 {src.upper()} 转为有损格式 {dst.upper()} 会产生不可逆的高频细节与动态损失。")
        elif src in LOSSY_AUDIO and dst in LOSSLESS_AUDIO:
            warnings.append(f"有损音频 {src.upper()} 转为无损格式 {dst.upper()} 仅改变封装/编码方式，无法恢复原始已丢失的音质。")
        return warnings

    @staticmethod
    def read_metadata(file_path: Path) -> dict[str, Any]:
        """综合 FFprobe 与 Mutagen 读取音频技术参数与 ID3/Vorbis 标签。"""
        info = FFmpegRunner.probe(file_path)
        tags = dict(info.tags)
        try:
            mf = mutagen.File(str(file_path), easy=True)
            if mf is not None:
                for k, v in mf.items():
                    tags[str(k).lower()] = ", ".join(str(x) for x in v) if isinstance(v, list) else str(v)
        except Exception:
            pass
        return {
            "filename": file_path.name,
            "file_size_bytes": info.file_size_bytes,
            "container": info.container_format,
            "duration_seconds": info.duration_seconds,
            "codec": info.audio_codec,
            "sample_rate": info.sample_rate,
            "channels": info.channels,
            "bitrate_kbps": round((info.audio_bitrate_bps or info.bitrate_bps) / 1000.0, 1),
            "tags": tags,
        }

    @staticmethod
    def write_tags(file_path: Path, tags: dict[str, str]) -> dict[str, str]:
        """使用 Mutagen 编辑音频标签（支持 MP3 ID3、FLAC、OGG、M4A 等）。"""
        mf = mutagen.File(str(file_path), easy=True)
        if mf is None:
            raise ConversionError(f"当前音频格式不支持标签写入：{file_path.name}")
        for key, val in tags.items():
            if val is not None:
                mf[key.lower()] = str(val)
        mf.save()
        return {k: ", ".join(v) if isinstance(v, list) else str(v) for k, v in mf.items()}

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
            raise ConversionError(f"音频引擎不支持 {src_ext.upper()} -> {dst_ext.upper()}。")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        op = str(request.options.get("operation", "convert")).strip().lower()
        probe_info = FFmpegRunner.probe(request.input_path)
        if not probe_info.has_audio:
            raise ConversionError(f"输入文件不含有效音频流：{request.input_path.name}")

        if op == "merge":
            return self._merge_audio(request, output_path, dst_ext, progress_callback, cancel_event)
        if op == "split":
            return self._split_audio(request, output_path, dst_ext, probe_info.duration_seconds, progress_callback, cancel_event)

        args: list[str] = []
        start_time = str(request.options.get("start_time", "")).strip()
        end_time = str(request.options.get("end_time", "")).strip()
        if start_time:
            args.extend(["-ss", start_time])
        args.extend(["-i", str(request.input_path)])
        if end_time:
            args.extend(["-to", end_time])

        args.extend(["-vn"])
        args.extend(self._build_audio_encode_args(dst_ext, request.options))

        # 写入用户传入的元数据标签
        tags = request.options.get("tags")
        if isinstance(tags, dict):
            for tk, tv in tags.items():
                if tv is not None:
                    args.extend(["-metadata", f"{tk}={tv}"])

        actual_out = output_path
        if dst_ext == "alac":
            args.extend(["-f", "ipod"])
        elif dst_ext in _FORMAT_MUXER_MAP:
            args.extend(["-f", _FORMAT_MUXER_MAP[dst_ext]])

        args.append(str(actual_out))
        FFmpegRunner.run(
            args,
            duration_seconds=probe_info.duration_seconds,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        if progress_callback:
            progress_callback(100, "音频转换完成")
        return [actual_out]

    def _build_audio_encode_args(self, dst_ext: str, options: dict[str, Any]) -> list[str]:
        codec = str(options.get("audio_codec") or _DEFAULT_CODEC_MAP.get(dst_ext, "aac"))
        args: list[str] = ["-c:a", codec]

        if dst_ext in LOSSY_AUDIO:
            bitrate = str(options.get("bitrate", "192k")).strip()
            if bitrate:
                args.extend(["-b:a", bitrate])

        sample_rate = int(options.get("sample_rate") or 0)
        if sample_rate > 0:
            args.extend(["-ar", str(sample_rate)])
        elif dst_ext == "opus":
            args.extend(["-ar", "48000"])

        channels = int(options.get("channels") or 0)
        if channels in {1, 2}:
            args.extend(["-ac", str(channels)])

        volume_db = float(options.get("volume_db") or 0.0)
        if abs(volume_db) > 0.01:
            args.extend(["-af", f"volume={volume_db:+.1f}dB"])

        return args

    def _merge_audio(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        inputs = [request.input_path, *request.extra_inputs]
        if len(inputs) < 2:
            raise SecurityValidationError("音频合并至少需要 2 个音频文件。")
        total_dur = sum(FFmpegRunner.probe(p).duration_seconds for p in inputs)

        args: list[str] = []
        for p in inputs:
            args.extend(["-i", str(p)])
        filter_inputs = "".join(f"[{i}:a]" for i in range(len(inputs)))
        args.extend(["-filter_complex", f"{filter_inputs}concat=n={len(inputs)}:v=0:a=1[aout]", "-map", "[aout]"])
        args.extend(self._build_audio_encode_args(dst_ext, request.options))
        if dst_ext in _FORMAT_MUXER_MAP:
            args.extend(["-f", _FORMAT_MUXER_MAP[dst_ext]])
        args.append(str(output_path))

        FFmpegRunner.run(
            args,
            duration_seconds=total_dur,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        return [output_path]

    def _split_audio(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        duration: float,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        seg_sec = max(1, int(request.options.get("segment_seconds", 30)))
        pattern = output_path.with_name(f"{output_path.stem}_part_%03d.{dst_ext}")
        args = [
            "-i",
            str(request.input_path),
            "-vn",
            *self._build_audio_encode_args(dst_ext, request.options),
            "-f",
            "segment",
            "-segment_time",
            str(seg_sec),
            "-reset_timestamps",
            "1",
            str(pattern),
        ]
        FFmpegRunner.run(
            args,
            duration_seconds=duration,
            progress_callback=progress_callback,
            cancel_event=cancel_event,
        )
        raw_parts = sorted(output_path.parent.glob(f"{output_path.stem}_part_*.{dst_ext}"))
        produced: list[Path] = []
        for part in raw_parts:
            ok, _ = self.validate_output(part, dst_ext)
            if ok:
                produced.append(part)
            else:
                part.unlink(missing_ok=True)
        if not produced:
            raise ConversionError("音频分割未生成任何有效片段文件。")
        return produced

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出音频文件不存在或为空"
        try:
            info = FFmpegRunner.probe(output_path)
            if not info.has_audio:
                return False, "输出文件不包含有效音频流"
            if info.duration_seconds <= 0:
                return False, "输出音频时长为 0"
            return True, f"音频校验通过（{info.audio_codec}, {info.duration_seconds:.2f}s）"
        except Exception as exc:
            return False, f"FFprobe 音频校验失败：{exc}"
