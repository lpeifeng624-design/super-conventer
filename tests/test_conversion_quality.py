"""转换质量评估系统测试：验证图片 SSIM/PSNR/Alpha、PDF/DOCX、音视频 FFprobe、3D 包围盒、字体、结构化数据与负向失败检测。"""

from __future__ import annotations

from pathlib import Path

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.quality_evaluator import ConversionQualityEvaluator

SAMPLES = Path(__file__).resolve().parent / "samples"


def _make_dispatcher() -> ConversionDispatcher:
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    return ConversionDispatcher(reg)


def test_image_lossless_and_lossy_quality_metrics(tmp_path: Path) -> None:
    dispatcher = _make_dispatcher()
    evaluator = ConversionQualityEvaluator()
    src = SAMPLES / "images" / "sample_alpha.png"

    # 1. 无损 PNG -> TIFF（应保留 Alpha 且 SSIM/PSNR 极高）
    res_lossless = dispatcher.convert(ConversionRequest(input_path=src, target_format="tiff", output_dir=tmp_path))
    qr_lossless = evaluator.evaluate(src, res_lossless.primary_output, "png", "tiff", elapsed_seconds=res_lossless.elapsed_seconds)
    assert qr_lossless.status == "passed"
    assert qr_lossless.domain_metrics["ssim"] >= 0.999
    assert qr_lossless.domain_metrics["psnr_db"] >= 90.0
    assert qr_lossless.domain_metrics["dst_has_alpha"] is True

    # 2. 有损 PNG -> JPG（记录透明通道属性降级，且 SSIM/PSNR 达标）
    res_jpg = dispatcher.convert(ConversionRequest(input_path=src, target_format="jpg", output_dir=tmp_path))
    qr_jpg = evaluator.evaluate(src, res_jpg.primary_output, "png", "jpg", elapsed_seconds=res_jpg.elapsed_seconds)
    assert qr_jpg.status == "passed"
    assert qr_jpg.domain_metrics["ssim"] >= 0.90
    assert any("透明通道" in item for item in qr_jpg.attribute_losses)


def test_pdf_audio_video_3d_font_data_quality(tmp_path: Path) -> None:
    dispatcher = _make_dispatcher()
    evaluator = ConversionQualityEvaluator()

    # PDF -> TXT
    pdf_src = SAMPLES / "pdf" / "sample_text.pdf"
    res_txt = dispatcher.convert(ConversionRequest(input_path=pdf_src, target_format="txt", output_dir=tmp_path))
    qr_txt = evaluator.evaluate(pdf_src, res_txt.primary_output, "pdf", "txt")
    assert qr_txt.status == "passed"
    assert qr_txt.domain_metrics["text_length"] > 30
    assert qr_txt.domain_metrics["garbled_ratio"] == 0.0

    # WAV -> MP3
    wav_src = SAMPLES / "media" / "sample.wav"
    res_mp3 = dispatcher.convert(ConversionRequest(input_path=wav_src, target_format="mp3", output_dir=tmp_path))
    qr_mp3 = evaluator.evaluate(wav_src, res_mp3.primary_output, "wav", "mp3")
    assert qr_mp3.status == "passed"
    assert qr_mp3.domain_metrics["duration_delta_sec"] <= 0.35

    # MP4 -> MKV
    mp4_src = SAMPLES / "media" / "sample.mp4"
    res_mkv = dispatcher.convert(ConversionRequest(input_path=mp4_src, target_format="mkv", output_dir=tmp_path))
    qr_mkv = evaluator.evaluate(mp4_src, res_mkv.primary_output, "mp4", "mkv")
    assert qr_mkv.status == "passed"
    assert qr_mkv.domain_metrics["width"] == 320
    assert qr_mkv.domain_metrics["height"] == 240

    # OBJ -> STL (explicitly records STL material/UV loss)
    obj_src = SAMPLES / "pro" / "sample.obj"
    res_stl = dispatcher.convert(ConversionRequest(input_path=obj_src, target_format="stl", output_dir=tmp_path))
    qr_stl = evaluator.evaluate(obj_src, res_stl.primary_output, "obj", "stl")
    assert qr_stl.status == "passed"
    assert qr_stl.domain_metrics["faces_match"] is True
    assert qr_stl.domain_metrics["bbox_max_rel_diff"] < 0.01
    assert any("STL" in item for item in qr_stl.attribute_losses)

    # TTF -> WOFF2
    ttf_src = SAMPLES / "pro" / "sample.ttf"
    if ttf_src.exists():
        res_w2 = dispatcher.convert(ConversionRequest(input_path=ttf_src, target_format="woff2", output_dir=tmp_path))
        qr_w2 = evaluator.evaluate(ttf_src, res_w2.primary_output, "ttf", "woff2")
        assert qr_w2.status == "passed"
        assert qr_w2.domain_metrics["glyph_count_match"] is True

    # JSON -> Parquet
    json_src = SAMPLES / "pro" / "sample.json"
    res_pq = dispatcher.convert(ConversionRequest(input_path=json_src, target_format="parquet", output_dir=tmp_path))
    qr_pq = evaluator.evaluate(json_src, res_pq.primary_output, "json", "parquet")
    assert qr_pq.status == "passed"
    assert qr_pq.domain_metrics["rows"] == 3


def test_quality_evaluator_detects_empty_and_corrupt_outputs(tmp_path: Path) -> None:
    evaluator = ConversionQualityEvaluator()
    src = SAMPLES / "images" / "sample.jpg"

    empty_out = tmp_path / "empty.png"
    empty_out.write_bytes(b"")
    qr_empty = evaluator.evaluate(src, empty_out, "jpg", "png")
    assert qr_empty.status == "failed"
    assert qr_empty.score == 0.0

    corrupt_out = tmp_path / "corrupt.png"
    corrupt_out.write_bytes(b"NOT_A_REAL_PNG_FILE_BYTES")
    qr_corrupt = evaluator.evaluate(src, corrupt_out, "jpg", "png")
    assert qr_corrupt.status == "failed"
    assert len(qr_corrupt.failures) >= 1
