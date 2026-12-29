"""第五阶段通用文件工具中心自动化测试：魔数识别、流式哈希、编码检测、重复查找与预览式批量重命名。"""

from __future__ import annotations

from pathlib import Path

from universal_converter.core.models import ConflictPolicy
from universal_converter.services.file_tools_service import FileToolsService


def test_file_tools_inspect_hash_duplicates_and_rename(tmp_path: Path, sample_images: dict[str, Path]) -> None:
    # 1. 魔数识别与后缀不一致检测（伪装成 .jpg 的真实 PNG）
    disguised = sample_images["disguised"]
    report = FileToolsService.inspect_file_full(disguised)
    assert report["detected_format"] == "PNG"
    assert report["extension_mismatch"] is True
    assert len(report["md5"]) == 32
    assert len(report["sha256"]) == 64
    assert report["integrity_ok"] is True

    # 2. 中文文本编码检测
    gbk_file = tmp_path / "cn_gbk.txt"
    gbk_file.write_bytes("通用文件格式转换平台编码检测测试内容\n" * 30 if False else ("通用文件格式转换平台编码检测测试内容\n" * 30).encode("gb18030"))
    enc = FileToolsService.detect_encoding(gbk_file)
    assert enc["is_binary"] is False and enc["encoding"] != "binary"

    # 3. 重复文件检测（内容完全相同的两份文件）
    dup_dir = tmp_path / "dup_check"
    dup_dir.mkdir()
    dup_a = dup_dir / "copy_a.txt"
    dup_b = dup_dir / "copy_b.txt"
    unique_c = dup_dir / "unique_c.txt"
    dup_a.write_text("Duplicate Payload 2026", encoding="utf-8")
    dup_b.write_text("Duplicate Payload 2026", encoding="utf-8")
    unique_c.write_text("Different Content", encoding="utf-8")
    groups = FileToolsService.find_duplicates([dup_dir])
    assert len(groups) == 1
    assert {p.name for p in groups[0]} == {"copy_a.txt", "copy_b.txt"}

    # 4. 预览式批量重命名与防覆盖冲突处理
    f1 = tmp_path / "report_old_1.txt"
    f2 = tmp_path / "report_old_2.txt"
    existing = tmp_path / "v2_report_new_1.txt"
    f1.write_text("one", encoding="utf-8")
    f2.write_text("two", encoding="utf-8")
    existing.write_text("keep_me", encoding="utf-8")

    plans = FileToolsService.preview_batch_rename(
        [f1, f2],
        find_text="old",
        replace_text="new",
        prefix="v2_",
        conflict_policy=ConflictPolicy.RENAME,
    )
    assert plans[0].conflict is True and plans[0].status == "renamed_conflict"
    assert plans[1].conflict is False and plans[1].target.name == "v2_report_new_2.txt"

    done = FileToolsService.execute_batch_rename(plans)
    assert len(done) == 2
    assert existing.read_text(encoding="utf-8") == "keep_me"  # 原已有文件绝不被覆盖
    assert (tmp_path / "v2_report_new_2.txt").exists()
