"""第八阶段测试：转换前后多模态文件对比服务 + 安全自动归档与回滚服务。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.archive_organizer import ArchiveOrganizer
from universal_converter.services.comparison_service import FileComparisonService

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def dispatcher() -> ConversionDispatcher:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    return ConversionDispatcher(registry)


def test_file_comparison_multimodal(dispatcher: ConversionDispatcher, tmp_path: Path) -> None:
    comp = FileComparisonService()
    preview_dir = tmp_path / "previews"

    # 1. 图片对比（PNG -> WEBP + 差异热力图 & 叠加图）
    png = SAMPLES_DIR / "images" / "sample_alpha.png"
    res_img = dispatcher.convert(ConversionRequest(input_path=png, output_dir=tmp_path, target_format="webp"))
    assert res_img.success
    rep_img = comp.compare(png, res_img.output_files[0], preview_dir=preview_dir)
    assert rep_img.metrics["psnr_db"] > 20.0
    assert Path(rep_img.diff_image_path).exists()
    assert Path(rep_img.overlay_image_path).exists()

    # 2. PDF 与 DOCX 对比（DOCX -> PDF + 首页渲染 + 文本相似度）
    docx = SAMPLES_DIR / "office" / "sample.docx"
    res_pdf = dispatcher.convert(ConversionRequest(input_path=docx, output_dir=tmp_path, target_format="pdf"))
    assert res_pdf.success
    rep_doc = comp.compare(docx, res_pdf.output_files[0], preview_dir=preview_dir)
    assert rep_doc.metrics["target_page_count"] >= 1
    assert rep_doc.metrics["text_similarity"] > 0.5
    assert Path(rep_doc.target_preview_path).exists()

    # 3. 音频对比（WAV -> MP3 + 时长差）
    wav = SAMPLES_DIR / "media" / "sample.wav"
    res_aud = dispatcher.convert(ConversionRequest(input_path=wav, output_dir=tmp_path, target_format="mp3"))
    assert res_aud.success
    rep_aud = comp.compare(wav, res_aud.output_files[0])
    assert rep_aud.metrics["duration_diff_sec"] < 0.3

    # 4. 3D 模型对比（OBJ -> STL + 顶点数/面片/边界盒）
    obj = SAMPLES_DIR / "pro" / "sample.obj"
    res_3d = dispatcher.convert(ConversionRequest(input_path=obj, output_dir=tmp_path, target_format="stl"))
    assert res_3d.success
    rep_3d = comp.compare(obj, res_3d.output_files[0])
    assert rep_3d.metrics["source_face_count"] >= 12
    assert rep_3d.metrics["target_face_count"] >= 12
    assert rep_3d.metrics["source_extents"] is not None


def test_archive_organizer_safety_conflict_and_rollback(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    f1 = src_dir / "photo_01.png"
    f2 = src_dir / "report_01.docx"
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", f1)
    shutil.copy2(SAMPLES_DIR / "office" / "sample.docx", f2)

    archive_root = tmp_path / "archive"
    log_dir = tmp_path / "logs"
    org = ArchiveOrganizer(log_dir=log_dir)

    # 1. 未显式 confirm_move 禁止移动原文件
    with pytest.raises(ValueError, match="confirm_move"):
        org.organize([f1], archive_root, mode="by_category", operation="move")

    # 2. 默认安全复制并按分类归档
    log1 = org.organize([f1, f2], archive_root, mode="by_category", operation="copy")
    assert log1.completed_count == 2
    assert f1.exists() and f2.exists()  # 原文件完好
    assert (archive_root / "图片" / "photo_01.png").exists()
    assert (archive_root / "办公文档" / "report_01.docx").exists()

    # 3. 再次归档同名文件：绝不覆盖，自动递增命名 photo_01 (1).png
    log2 = org.organize([f1], archive_root, mode="by_category", operation="copy")
    assert log2.completed_count == 1
    assert Path(log2.entries[0].dest_path).name == "photo_01 (1).png"
    assert (archive_root / "图片" / "photo_01.png").exists()

    # 4. 回滚 log2：仅删除副本，原文件与 log1 文件不受影响
    rb = org.rollback(log2)
    assert rb["restored"] == 1
    assert not (archive_root / "图片" / "photo_01 (1).png").exists()
    assert (archive_root / "图片" / "photo_01.png").exists()

    # 5. 显式确认移动 + 回滚恢复原位
    f3 = src_dir / "move_me.png"
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", f3)
    log3 = org.organize([f3], archive_root, mode="by_date", operation="move", confirm_move=True)
    assert log3.completed_count == 1
    assert not f3.exists()
    assert Path(log3.entries[0].dest_path).exists()

    rb3 = org.rollback(log3)
    assert rb3["restored"] == 1
    assert f3.exists()
    assert not Path(log3.entries[0].dest_path).exists()
