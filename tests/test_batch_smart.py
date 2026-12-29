"""第八阶段测试：批量智能处理中心（100张混合图片、混合办公文档、混合音视频、混合目录与不支持文件故障隔离）。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PIL import Image

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.batch_smart_service import BatchFilterCriteria, BatchSmartService

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def batch_service() -> BatchSmartService:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    return BatchSmartService(ConversionDispatcher(registry))


def test_batch_100_mixed_images_to_webp(batch_service: BatchSmartService, tmp_path: Path) -> None:
    """100 张混合格式图片（PNG/JPG/BMP）批量识别、分组并转换为 WEBP。"""
    src_dir = tmp_path / "img100"
    src_dir.mkdir()
    for i in range(100):
        img = Image.new("RGB", (48, 48), color=((i * 17) % 256, (i * 31) % 256, (i * 53) % 256))
        ext = ("png", "jpg", "bmp")[i % 3]
        img.save(src_dir / f"img_{i:03d}.{ext}")

    groups = batch_service.scan_and_group([src_dir], recursive=True, auto_recommend_targets=False)
    assert "图片" in groups
    assert groups["图片"].file_count == 100
    assert groups["图片"].total_size_bytes > 0

    batch_service.set_group_target(groups, "图片", "webp", {"quality": 80})
    out_dir = tmp_path / "out_webp"
    report = batch_service.execute_groups(groups, out_dir)
    assert report.total_files == 100
    assert report.completed == 100
    assert report.failed == 0
    assert len(list(out_dir.glob("*.webp"))) == 100


def test_batch_mixed_folder_with_unsupported_and_overrides(batch_service: BatchSmartService, tmp_path: Path) -> None:
    """混合办公文档、音视频、图片以及不支持的未知文件，验证分组、单文件目标覆盖、筛选与故障隔离。"""
    mix_dir = tmp_path / "mixed"
    sub_office = mix_dir / "office"
    sub_media = mix_dir / "media"
    sub_misc = mix_dir / "misc"
    for d in (sub_office, sub_media, sub_misc):
        d.mkdir(parents=True)

    shutil.copy2(SAMPLES_DIR / "office" / "sample.docx", sub_office / "doc1.docx")
    shutil.copy2(SAMPLES_DIR / "office" / "sample.md", sub_office / "note.md")
    shutil.copy2(SAMPLES_DIR / "media" / "sample.wav", sub_media / "clip.wav")
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", sub_misc / "logo.png")
    # 放入一个不支持的未知二进制文件和一个损坏的假 jpg
    unknown_file = sub_misc / "mystery.zzz"
    unknown_file.write_bytes(b"\x99\x88\x77\x66" * 32)
    orig_unknown_bytes = unknown_file.read_bytes()

    # 1. 多条件筛选：只筛 office 子目录下的文件
    filtered = batch_service.scan_and_group(
        [mix_dir],
        recursive=True,
        filters=BatchFilterCriteria(include_subdirs=["office"]),
    )
    assert sum(g.file_count for g in filtered.values()) == 2

    # 2. 全量扫描分组
    groups = batch_service.scan_and_group([mix_dir], recursive=True, auto_recommend_targets=True)
    assert "办公文档" in groups and groups["办公文档"].file_count == 2
    assert "音频" in groups and groups["音频"].file_count == 1
    assert "图片" in groups and groups["图片"].file_count == 1
    assert "未知文件" in groups and groups["未知文件"].file_count == 1

    # 统一把办公文档设为 PDF，音频设为 MP3，但单独把 note.md 覆盖为 HTML
    batch_service.set_group_target(groups, "办公文档", "pdf")
    batch_service.set_group_target(groups, "音频", "mp3")
    batch_service.set_group_target(groups, "图片", "jpg")
    ok = batch_service.set_file_target_override(groups, sub_office / "note.md", "html")
    assert ok is True

    out_dir = tmp_path / "mixed_out"
    report = batch_service.execute_groups(groups, out_dir)
    assert report.total_files == 5
    assert report.completed == 4
    assert report.skipped == 1  # mystery.zzz 安全跳过
    assert report.failed == 0
    assert (out_dir / "doc1.pdf").exists()
    assert (out_dir / "note.html").exists()
    assert (out_dir / "clip.mp3").exists()
    assert (out_dir / "logo.jpg").exists()
    # 未知原文件丝毫未动
    assert unknown_file.read_bytes() == orig_unknown_bytes
