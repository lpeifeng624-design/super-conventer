"""第八阶段测试：智能文件识别中心（SmartFileInspector）与离线动态转换推荐（SmartRecommendationService）。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.recommendation_service import SmartRecommendationService
from universal_converter.services.smart_inspector import SMART_CATEGORIES, SmartFileInspector

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def dispatcher() -> ConversionDispatcher:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    return ConversionDispatcher(registry)


@pytest.fixture(scope="module")
def inspector() -> SmartFileInspector:
    return SmartFileInspector()


@pytest.fixture(scope="module")
def recommender(dispatcher: ConversionDispatcher, inspector: SmartFileInspector) -> SmartRecommendationService:
    return SmartRecommendationService(dispatcher=dispatcher, inspector=inspector)


def test_smart_inspector_multidimensional_and_deep_attributes(inspector: SmartFileInspector) -> None:
    # 1. PNG 图片深度属性
    png = SAMPLES_DIR / "images" / "sample_alpha.png"
    p_png = inspector.inspect(png)
    assert p_png.detected_format == "png"
    assert p_png.smart_category == "图片"
    assert p_png.attributes["width"] > 0
    assert p_png.attributes["height"] > 0
    assert p_png.attributes["has_alpha"] is True
    assert p_png.extension_mismatch is False

    # 2. PDF 深度属性
    pdf = SAMPLES_DIR / "pdf" / "sample_text.pdf"
    p_pdf = inspector.inspect(pdf)
    assert p_pdf.detected_format == "pdf"
    assert p_pdf.smart_category == "PDF"
    assert p_pdf.attributes["page_count"] >= 1
    assert isinstance(p_pdf.attributes["is_encrypted"], bool)

    # 3. DOCX 深度属性
    docx = SAMPLES_DIR / "office" / "sample.docx"
    p_docx = inspector.inspect(docx)
    assert p_docx.detected_format == "docx"
    assert p_docx.smart_category == "办公文档"
    assert p_docx.attributes["paragraph_count"] >= 1

    # 4. WAV 音频深度属性
    wav = SAMPLES_DIR / "media" / "sample.wav"
    p_wav = inspector.inspect(wav)
    assert p_wav.detected_format == "wav"
    assert p_wav.smart_category == "音频"
    assert p_wav.attributes.get("duration_sec", 0) > 0

    # 5. MP4 视频深度属性
    mp4 = SAMPLES_DIR / "media" / "sample.mp4"
    p_mp4 = inspector.inspect(mp4)
    assert p_mp4.detected_format == "mp4"
    assert p_mp4.smart_category == "视频"
    assert p_mp4.attributes.get("width", 0) > 0

    # 6. ZIP 压缩包深度属性
    z = SAMPLES_DIR / "archives" / "sample.zip"
    p_zip = inspector.inspect(z)
    assert p_zip.detected_format == "zip"
    assert p_zip.smart_category == "压缩包"
    assert p_zip.attributes["file_count"] >= 1

    # 7. 3D OBJ 模型深度属性
    obj = SAMPLES_DIR / "pro" / "sample.obj"
    p_obj = inspector.inspect(obj)
    assert p_obj.detected_format == "obj"
    assert p_obj.smart_category == "3D模型"
    assert p_obj.attributes["vertex_count"] >= 8
    assert p_obj.attributes["face_count"] >= 12


def test_smart_inspector_disguised_extension_and_unknown_file(inspector: SmartFileInspector, tmp_path: Path) -> None:
    # 伪装扩展名：把真实 PNG 改名为 .jpg
    fake_jpg = tmp_path / "disguised.jpg"
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", fake_jpg)
    p_fake = inspector.inspect(fake_jpg)
    assert p_fake.detected_format == "png"
    assert p_fake.declared_extension == "jpg"
    assert p_fake.extension_mismatch is True
    assert p_fake.smart_category == "图片"

    # 未知随机二进制文件：必须归类为"未知文件"，不强行猜格式
    unknown = tmp_path / "mystery.xyzbin"
    unknown.write_bytes(b"\x01\x02\x99\xfe\x10\x20\x30\x40\x55\xaa\x00\xff" * 8)
    p_unk = inspector.inspect(unknown)
    assert p_unk.smart_category == "未知文件"
    assert p_unk.is_unknown is True
    assert p_unk.smart_category in SMART_CATEGORIES


def test_smart_recommendations_key_formats(recommender: SmartRecommendationService, tmp_path: Path) -> None:
    # 1. PNG -> 应推荐 JPG / WEBP，且均为真实可用引擎，绝不虚构预估体积/耗时
    png_profile, png_recs = recommender.recommend(SAMPLES_DIR / "images" / "sample_alpha.png")
    png_targets = {r.target_format for r in png_recs}
    assert png_profile.detected_format == "png"
    assert "jpg" in png_targets
    assert "webp" in png_targets
    for r in png_recs:
        assert r.engine_id
        assert r.estimated_output_size_note is None
        assert r.estimated_time_note is None

    # 2. WAV -> 应推荐 MP3 / FLAC
    wav_profile, wav_recs = recommender.recommend(SAMPLES_DIR / "media" / "sample.wav")
    wav_targets = {r.target_format for r in wav_recs}
    assert wav_profile.detected_format == "wav"
    assert "mp3" in wav_targets
    assert "flac" in wav_targets

    # 3. DOCX -> 应推荐 PDF
    docx_profile, docx_recs = recommender.recommend(SAMPLES_DIR / "office" / "sample.docx")
    docx_targets = {r.target_format for r in docx_recs}
    assert docx_profile.detected_format == "docx"
    assert "pdf" in docx_targets

    # 4. MOV -> 应推荐 MP4（利用 ffmpeg 从 sample.mp4 生成真实 .mov 样本测试）
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        mov_path = tmp_path / "sample.mov"
        proc = subprocess.run(
            [ffmpeg, "-y", "-i", str(SAMPLES_DIR / "media" / "sample.mp4"), "-c", "copy", str(mov_path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0 and mov_path.exists()
        mov_profile, mov_recs = recommender.recommend(mov_path)
        mov_targets = {r.target_format for r in mov_recs}
        assert mov_profile.smart_category == "视频"
        assert "mp4" in mov_targets

    # 5. 未知文件 -> 推荐列表必须为空（不强行推荐转换）
    unknown = tmp_path / "unknown.binx"
    unknown.write_bytes(b"\xde\xad\xbe\xef" * 16)
    unk_profile, unk_recs = recommender.recommend(unknown)
    assert unk_profile.is_unknown is True
    assert unk_recs == []
