"""第四阶段视频转换、压缩、裁剪、音轨提取与截帧引擎真实文件自动化测试。"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest
from PIL import Image

from universal_converter.core.exceptions import TaskCancelledError
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.ffmpeg_runner import FFmpegRunner
from universal_converter.plugins.video_engine import VideoEnginePlugin

FFMPEG_OK = ExternalToolManager.check_ffmpeg().available and ExternalToolManager.check_ffprobe().available
pytestmark = pytest.mark.skipif(not FFMPEG_OK, reason="当前环境未安装 FFmpeg/FFprobe")


def _synth_video(path: Path, duration: float = 2.0, width: int = 320, height: int = 240, fps: int = 24) -> Path:
    ffmpeg = ExternalToolManager.check_ffmpeg().executable_path
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=duration={duration}:size={width}x{height}:rate={fps}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:sample_rate=44100:duration={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert proc.returncode == 0
    assert path.exists() and path.stat().st_size > 0
    return path


@pytest.fixture(scope="module")
def sample_videos(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("video_samples")
    mp4 = _synth_video(d / "clip.mp4", duration=2.0, width=320, height=240, fps=24)
    mp4_b = _synth_video(d / "clip_b.mp4", duration=1.5, width=320, height=240, fps=24)
    mov = _synth_video(d / "camera.mov", duration=1.5, width=320, height=240, fps=24)
    mkv = _synth_video(d / "movie.mkv", duration=1.5, width=320, height=240, fps=24)
    return {"mp4": mp4, "mp4_b": mp4_b, "mov": mov, "mkv": mkv}


def test_video_container_remux_and_reencode(app_context, sample_videos: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # MOV -> MP4（同编码优先无损封装 stream copy）
    res_mov = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mov"],
            target_format="mp4",
            output_dir=out_dir,
            output_name="from_mov",
        )
    )
    assert res_mov.success and res_mov.primary_output is not None
    info_mov = FFmpegRunner.probe(res_mov.primary_output)
    assert info_mov.has_video and info_mov.has_audio
    assert info_mov.width == 320 and info_mov.height == 240

    # MKV -> MP4
    res_mkv = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mkv"],
            target_format="mp4",
            output_dir=out_dir,
            output_name="from_mkv",
        )
    )
    assert res_mkv.success and res_mkv.primary_output is not None
    assert FFmpegRunner.probe(res_mkv.primary_output).has_video

    # MP4 -> MKV
    res_to_mkv = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="mkv",
            output_dir=out_dir,
            output_name="to_mkv",
        )
    )
    assert res_to_mkv.success and res_to_mkv.primary_output is not None
    assert FFmpegRunner.probe(res_to_mkv.primary_output).video_codec == "h264"

    # MP4 -> WebM（强制重编码为 VP9 + Opus）
    res_webm = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="webm",
            output_dir=out_dir,
            output_name="to_webm",
            options={"crf": 36},
        )
    )
    assert res_webm.success and res_webm.primary_output is not None
    webm_info = FFmpegRunner.probe(res_webm.primary_output)
    assert webm_info.has_video and webm_info.video_codec in {"vp9", "vp8"}


def test_video_resize_fps_rotate_trim_and_compress(app_context, sample_videos: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 分辨率等比缩放 + 帧率修改 + 裁剪 + CRF 压缩
    res = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="mp4",
            output_dir=out_dir,
            output_name="resized_trimmed",
            options={
                "stream_copy": False,
                "width": 160,
                "fps": 15.0,
                "crf": 30,
                "start_time": 0.2,
                "end_time": 1.2,
            },
        )
    )
    assert res.success and res.primary_output is not None
    info = FFmpegRunner.probe(res.primary_output)
    assert info.width == 160 and info.height == 120  # 320x240 等比缩放至 160x120
    assert 14.0 <= info.fps <= 16.0
    assert 0.7 <= info.duration <= 1.3

    # 视频旋转 90 度（宽高互换：320x240 -> 240x320）
    res_rot = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="mp4",
            output_dir=out_dir,
            output_name="rotated_90",
            options={"stream_copy": False, "rotate": 90},
        )
    )
    assert res_rot.success and res_rot.primary_output is not None
    rot_info = FFmpegRunner.probe(res_rot.primary_output)
    assert rot_info.width == 240 and rot_info.height == 320


def test_video_extract_audio_screenshot_merge_split_and_preview(app_context, sample_videos: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. 视频提取音频 MP3 & WAV
    res_mp3 = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="mp3",
            output_dir=out_dir,
            output_name="extracted_track",
        )
    )
    assert res_mp3.success and res_mp3.primary_output is not None
    mp3_info = FFmpegRunner.probe(res_mp3.primary_output)
    assert mp3_info.has_audio and not mp3_info.has_video and mp3_info.audio_codec == "mp3"

    # 2. 视频截帧 PNG（封面图）
    res_png = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="png",
            output_dir=out_dir,
            output_name="video_cover",
            options={"screenshot_time": 0.5},
        )
    )
    assert res_png.success and res_png.primary_output is not None
    with Image.open(res_png.primary_output) as img:
        assert img.size == (320, 240)

    # 3. 视频合并（2.0s + 1.5s ≈ 3.5s）
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            extra_inputs=[sample_videos["mp4_b"]],
            target_format="mp4",
            output_dir=out_dir,
            output_name="merged_video",
            options={"operation": "merge"},
        )
    )
    assert res_merge.success and res_merge.primary_output is not None
    assert 3.0 <= FFmpegRunner.probe(res_merge.primary_output).duration <= 4.2

    # 4. 视频分割
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=sample_videos["mp4"],
            target_format="mp4",
            output_dir=out_dir,
            output_name="split_video",
            options={"operation": "split", "segment_seconds": 1},
        )
    )
    assert res_split.success and len(res_split.output_files) >= 1

    # 5. 首帧缩略图预览字节提取
    frame_bytes = VideoEnginePlugin.extract_first_frame_bytes(sample_videos["mp4"])
    assert frame_bytes is not None and len(frame_bytes) > 100


def test_video_cancellation_stops_cleanly(app_context, sample_videos: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]
    cancel_event = threading.Event()
    cancel_event.set()
    with pytest.raises(TaskCancelledError):
        dispatcher.convert(
            ConversionRequest(
                input_path=sample_videos["mp4"],
                target_format="webm",
                output_dir=out_dir,
                output_name="cancelled_job",
            ),
            cancel_event=cancel_event,
        )
