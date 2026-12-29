"""FFmpeg / FFprobe 安全进程管理模块：探测媒体流、实时进度与速度解析、取消与超时清理。"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.plugin_base import ProgressCallback
from universal_converter.core.security import SecurityGuard

logger = logging.getLogger(__name__)

_TIME_RE = re.compile(r"out_time_us=(\d+)")
_SPEED_RE = re.compile(r"speed=\s*([0-9.]+x)")


@dataclass
class MediaInfo:
    """FFprobe 解析出的音视频媒体元信息。"""

    file_path: Path
    file_size_bytes: int
    container_format: str
    duration_seconds: float
    bitrate_bps: int
    has_video: bool = False
    has_audio: bool = False
    video_codec: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    audio_codec: str = ""
    sample_rate: int = 0
    channels: int = 0
    audio_bitrate_bps: int = 0
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.duration_seconds

    @property
    def resolution_label(self) -> str:
        return f"{self.width}×{self.height}" if self.width and self.height else "无视频轨"


class FFmpegRunner:
    """安全封装 FFmpeg / FFprobe 子进程执行、进度回调与进程终止清理。"""

    _encoder_cache: set[str] | None = None

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        ff = ExternalToolManager.check_ffmpeg()
        fp = ExternalToolManager.check_ffprobe()
        if ff.available and fp.available:
            return True, f"{ff.version}"
        missing = [t.display_name for t in (ff, fp) if not t.available]
        return False, f"缺少外部工具：{', '.join(missing)}"

    @classmethod
    def get_available_encoders(cls) -> set[str]:
        """缓存检测本机 FFmpeg 已编译支持的编码器集合。"""
        if cls._encoder_cache is not None:
            return cls._encoder_cache
        ff = ExternalToolManager.check_ffmpeg()
        if not ff.available:
            return set()
        try:
            proc = subprocess.run(
                [ff.executable_path, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            encoders: set[str] = set()
            for line in (proc.stdout or "").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and len(parts[0]) == 6:
                    encoders.add(parts[1])
            cls._encoder_cache = encoders
            return encoders
        except Exception:
            return set()

    @classmethod
    def probe(cls, file_path: Path, timeout: int = 20) -> MediaInfo:
        """通过 FFprobe 读取容器、时长、码率及音视频流详细信息。"""
        fp = ExternalToolManager.check_ffprobe()
        if not fp.available:
            raise ConversionError("未检测到 FFprobe，无法解析音视频文件信息。")

        cmd = SecurityGuard.build_safe_command(
            fp.executable_path,
            [
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
        )
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(f"FFprobe 解析超时（>{timeout}s）：{file_path.name}") from exc

        if proc.returncode != 0 or not proc.stdout.strip():
            raise ConversionError(f"无法读取媒体文件信息（可能已损坏或非音视频文件）：{file_path.name}")

        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise ConversionError(f"FFprobe 输出解析失败：{exc}") from exc

        fmt = data.get("format") or {}
        streams: list[dict[str, Any]] = data.get("streams") or []

        duration = float(fmt.get("duration") or 0.0)
        bitrate = int(float(fmt.get("bit_rate") or 0))
        container = str(fmt.get("format_name") or file_path.suffix.lstrip("."))
        tags = {str(k).lower(): str(v) for k, v in (fmt.get("tags") or {}).items()}

        v_stream = next((s for s in streams if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic", 0) == 0), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

        fps = 0.0
        width = 0
        height = 0
        v_codec = ""
        if v_stream:
            v_codec = str(v_stream.get("codec_name") or "")
            width = int(v_stream.get("width") or 0)
            height = int(v_stream.get("height") or 0)
            raw_fps = str(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "0/1")
            if "/" in raw_fps:
                num, den = raw_fps.split("/", 1)
                if float(den) > 0:
                    fps = round(float(num) / float(den), 3)
            else:
                fps = round(float(raw_fps or 0), 3)

        a_codec = ""
        sample_rate = 0
        channels = 0
        a_bitrate = 0
        if a_stream:
            a_codec = str(a_stream.get("codec_name") or "")
            sample_rate = int(a_stream.get("sample_rate") or 0)
            channels = int(a_stream.get("channels") or 0)
            a_bitrate = int(float(a_stream.get("bit_rate") or 0))
            if not duration and a_stream.get("duration"):
                duration = float(a_stream["duration"])

        return MediaInfo(
            file_path=file_path,
            file_size_bytes=file_path.stat().st_size if file_path.exists() else 0,
            container_format=container,
            duration_seconds=round(duration, 3),
            bitrate_bps=bitrate,
            has_video=v_stream is not None,
            has_audio=a_stream is not None,
            video_codec=v_codec,
            width=width,
            height=height,
            fps=fps,
            audio_codec=a_codec,
            sample_rate=sample_rate,
            channels=channels,
            audio_bitrate_bps=a_bitrate,
            tags=tags,
        )

    @classmethod
    def run(
        cls,
        args: list[str],
        *,
        duration_seconds: float = 0.0,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        timeout_seconds: int = 1800,
    ) -> str:
        """安全执行 FFmpeg，实时解析进度与速度，支持取消与超时清理。"""
        ff = ExternalToolManager.check_ffmpeg()
        if not ff.available:
            raise ConversionError("未检测到 FFmpeg，无法执行音视频处理。")

        full_args = ["-hide_banner", "-y", "-nostdin", "-progress", "pipe:1", "-loglevel", "error", *args]
        cmd = SecurityGuard.build_safe_command(ff.executable_path, full_args)
        logger.info("启动 FFmpeg 任务：%s", " ".join(cmd[:12]))

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        stderr_lines: list[str] = []

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            for line in proc.stderr:
                stderr_lines.append(line.rstrip())

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        start_ts = time.monotonic()
        last_speed = ""
        last_pct = 5

        try:
            assert proc.stdout is not None
            while True:
                if cancel_event and cancel_event.is_set():
                    cls._terminate_process(proc)
                    raise TaskCancelledError("音视频任务已取消，已清理 FFmpeg 子进程。")

                if time.monotonic() - start_ts > timeout_seconds:
                    cls._terminate_process(proc)
                    raise ConversionError(f"FFmpeg 执行超时（超过 {timeout_seconds} 秒），已强制中止。")

                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                    continue

                stripped = line.strip()
                m_speed = _SPEED_RE.search(stripped)
                if m_speed:
                    last_speed = m_speed.group(1)

                m_time = _TIME_RE.search(stripped)
                if m_time and duration_seconds > 0:
                    cur_sec = int(m_time.group(1)) / 1_000_000.0
                    pct = min(98, max(5, int((cur_sec / duration_seconds) * 95)))
                    if pct != last_pct and progress_callback:
                        last_pct = pct
                        spd_text = f"（速度 {last_speed}）" if last_speed else ""
                        progress_callback(pct, f"FFmpeg 转码中 {pct}%{spd_text}")
                elif stripped == "progress=end" and progress_callback:
                    progress_callback(99, "FFmpeg 封装完成，正在校验输出...")

            ret = proc.wait(timeout=10)
        except TaskCancelledError:
            raise
        except ConversionError:
            raise
        except Exception as exc:
            cls._terminate_process(proc)
            raise ConversionError(f"FFmpeg 执行异常：{exc}") from exc
        finally:
            err_thread.join(timeout=2)

        stderr_text = "\n".join(stderr_lines[-20:]).strip()
        if ret != 0:
            logger.error("FFmpeg 失败 (code=%d): %s", ret, stderr_text)
            raise ConversionError(f"FFmpeg 处理失败（退出码 {ret}）：{stderr_text or '未知错误'}")

        return stderr_text

    @staticmethod
    def _terminate_process(proc: subprocess.Popen[str]) -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=2)
            except Exception:
                pass
