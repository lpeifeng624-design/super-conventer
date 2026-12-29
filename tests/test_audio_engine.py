"""第四阶段音频转换与高级处理引擎真实文件自动化测试。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, TaskType
from universal_converter.plugins.audio_engine import AudioEnginePlugin
from universal_converter.plugins.ffmpeg_runner import FFmpegRunner

FFMPEG_OK = ExternalToolManager.check_ffmpeg().available and ExternalToolManager.check_ffprobe().available
pytestmark = pytest.mark.skipif(not FFMPEG_OK, reason="当前环境未安装 FFmpeg/FFprobe")


def _synth_audio(path: Path, duration: float = 1.6, freq: int = 440, extra_args: list[str] | None = None) -> Path:
    ffmpeg = ExternalToolManager.check_ffmpeg().executable_path
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq}:sample_rate=44100:duration={duration}",
        "-ac",
        "2",
    ]
    if extra_args:
        cmd.extend(extra_args)
    cmd.append(str(path))
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert proc.returncode == 0
    assert path.exists() and path.stat().st_size > 0
    return path


@pytest.fixture(scope="module")
def sample_audios(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("audio_samples")
    wav = _synth_audio(d / "tone.wav", duration=2.0, freq=440)
    wav2 = _synth_audio(d / "tone2.wav", duration=1.5, freq=660)
    mp3 = _synth_audio(d / "clip.mp3", duration=1.5, freq=520, extra_args=["-c:a", "libmp3lame", "-b:a", "192k"])
    flac = _synth_audio(d / "lossless.flac", duration=1.5, freq=330, extra_args=["-c:a", "flac"])
    m4a = _synth_audio(d / "voice.m4a", duration=1.5, freq=480, extra_args=["-c:a", "aac", "-b:a", "128k"])
    ogg = _synth_audio(d / "track.ogg", duration=1.5, freq=500, extra_args=["-c:a", "libvorbis"])
    opus = _synth_audio(d / "chat.opus", duration=1.5, freq=600, extra_args=["-c:a", "libopus"])
    aiff = _synth_audio(d / "studio.aiff", duration=1.2, freq=440, extra_args=["-c:a", "pcm_s16be"])
    return {
        "wav": wav,
        "wav2": wav2,
        "mp3": mp3,
        "flac": flac,
        "m4a": m4a,
        "ogg": ogg,
        "opus": opus,
        "aiff": aiff,
    }


def test_audio_core_conversions_and_quality_warnings(app_context, sample_audios: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # WAV -> MP3 (自定义比特率/采样率/声道)
    res_mp3 = dispatcher.convert(
        ConversionRequest(
            input_path=sample_audios["wav"],
            target_format="mp3",
            output_dir=out_dir,
            options={"bitrate": "192k", "sample_rate": 48000, "channels": 1},
        )
    )
    assert res_mp3.success and res_mp3.primary_output is not None
    info = FFmpegRunner.probe(res_mp3.primary_output)
    assert info.has_audio and info.audio_codec == "mp3"
    assert info.sample_rate == 48000
    assert info.channels == 1
    assert 1.5 <= info.duration <= 2.4

    # MP3 -> WAV
    res_wav = dispatcher.convert(
        ConversionRequest(input_path=sample_audios["mp3"], target_format="wav", output_dir=out_dir)
    )
    assert res_wav.success and res_wav.primary_output is not None
    assert FFmpegRunner.probe(res_wav.primary_output).audio_codec.startswith("pcm_")

    # FLAC -> MP3 (无损转有损应提示音质损失)
    res_flac_mp3 = dispatcher.convert(
        ConversionRequest(input_path=sample_audios["flac"], target_format="mp3", output_dir=out_dir)
    )
    assert res_flac_mp3.success
    assert any("无损" in w and "有损" in w for w in res_flac_mp3.warnings)

    # MP3 -> FLAC (有损转无损不得宣称恢复原始音质，必须明确警示)
    res_mp3_flac = dispatcher.convert(
        ConversionRequest(input_path=sample_audios["mp3"], target_format="flac", output_dir=out_dir)
    )
    assert res_mp3_flac.success and res_mp3_flac.primary_output is not None
    assert FFmpegRunner.probe(res_mp3_flac.primary_output).audio_codec == "flac"
    assert any("无法恢复" in w for w in res_mp3_flac.warnings)

    # M4A / OGG / OPUS -> MP3, AIFF -> WAV
    for key, target in [("m4a", "mp3"), ("ogg", "mp3"), ("opus", "mp3"), ("aiff", "wav")]:
        res = dispatcher.convert(
            ConversionRequest(
                input_path=sample_audios[key],
                target_format=target,
                output_dir=out_dir,
                output_name=f"from_{key}",
            )
        )
        assert res.success and res.primary_output is not None
        probed = FFmpegRunner.probe(res.primary_output)
        assert probed.has_audio and probed.duration > 0.8


def test_audio_trim_merge_split_and_tags(app_context, sample_audios: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. 音频裁剪 + 音量调整
    res_trim = dispatcher.convert(
        ConversionRequest(
            input_path=sample_audios["wav"],
            target_format="mp3",
            output_dir=out_dir,
            output_name="trimmed_audio",
            options={"start_time": 0.2, "end_time": 1.2, "volume_db": 3.0},
        )
    )
    assert res_trim.success and res_trim.primary_output is not None
    trim_info = FFmpegRunner.probe(res_trim.primary_output)
    assert 0.7 <= trim_info.duration <= 1.3

    # 2. 音频合并（2.0s + 1.5s ≈ 3.5s）
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=sample_audios["wav"],
            extra_inputs=[sample_audios["wav2"]],
            target_format="wav",
            output_dir=out_dir,
            output_name="merged_audio",
            options={"operation": "merge"},
        )
    )
    assert res_merge.success and res_merge.primary_output is not None
    merge_info = FFmpegRunner.probe(res_merge.primary_output)
    assert 3.0 <= merge_info.duration <= 4.0

    # 3. 音频分割（2.0s 按 1.0s 分段 -> >= 2 段）
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=sample_audios["wav"],
            target_format="mp3",
            output_dir=out_dir,
            output_name="split_audio",
            options={"operation": "split", "segment_seconds": 1},
        )
    )
    assert res_split.success and len(res_split.output_files) >= 2

    # 4. 元数据读取与 ID3 标签写入
    mp3_file = res_trim.primary_output
    AudioEnginePlugin.write_tags(mp3_file, {"title": "测试曲目", "artist": "Universal Converter", "album": "Phase 4"})
    meta = AudioEnginePlugin.read_metadata(mp3_file)
    assert meta["tags"].get("title") == "测试曲目"
    assert meta["tags"].get("artist") == "Universal Converter"
    assert meta["tags"].get("album") == "Phase 4"


def test_audio_task_manager_classification(app_context, sample_audios: dict[str, Path]) -> None:
    task_manager = app_context["task_manager"]
    out_dir = app_context["output_dir"]

    rec = task_manager.submit(
        ConversionRequest(
            input_path=sample_audios["wav"],
            target_format="mp3",
            output_dir=out_dir,
            output_name="tm_audio",
        )
    )
    assert rec.task_type == TaskType.MEDIA_PROCESSING
    task_manager.wait_for_all(timeout=30)
    done = task_manager.get_task(rec.task_id)
    assert done is not None and done.result is not None and done.result.success
