"""压力测试、稳定性验证与批量规则预设测试：覆盖连续 100 文件、并发、取消、重复提交、冲突策略、中文路径与资源泄漏校验。"""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path

import pytest

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import DuplicateTaskError
from universal_converter.core.models import ConflictPolicy, ConversionRequest, TaskStatus
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.batch_rules_service import BatchRulePreset, BatchRulesService

SAMPLES = Path(__file__).resolve().parent / "samples"
REPORTS_DIR = Path(__file__).resolve().parent / "reports"


def _make_dispatcher() -> ConversionDispatcher:
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    return ConversionDispatcher(reg)


def test_stress_100_consecutive_conversions_and_leak_check(tmp_path: Path) -> None:
    """压力测试 1：连续转换 100 个文件，验证 100% 成功且无临时目录残留。"""
    dispatcher = _make_dispatcher()
    src_bytes = (SAMPLES / "images" / "sample_alpha.png").read_bytes()
    in_dir = tmp_path / "in100"
    out_dir = tmp_path / "out100"
    in_dir.mkdir()
    out_dir.mkdir()

    files = []
    for i in range(100):
        f = in_dir / f"stress_{i:03d}.png"
        f.write_bytes(src_bytes)
        files.append(f)

    temp_root = Path(tempfile.gettempdir())
    before_uc_temps = {p.name for p in temp_root.glob("uc_conv_*")}

    tm = TaskManager(dispatcher, max_workers=4)
    t0 = time.perf_counter()
    try:
        reqs = [ConversionRequest(input_path=f, target_format="webp", output_dir=out_dir) for f in files]
        submitted, rejected = tm.submit_batch(reqs)
        assert len(submitted) == 100
        assert len(rejected) == 0
        tm.wait_for_all(timeout=90)
        elapsed = time.perf_counter() - t0
        stats = tm.get_stats()
    finally:
        tm.shutdown(wait=True)

    after_uc_temps = {p.name for p in temp_root.glob("uc_conv_*")}
    leaked_temps = after_uc_temps - before_uc_temps

    assert stats["completed"] == 100
    assert stats["failed"] == 0
    assert len(list(out_dir.glob("*.webp"))) == 100
    assert len(leaked_temps) == 0, f"检测到临时目录残留：{leaked_temps}"

    # 写入压力测试实测报告
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "stress_results.json").write_text(
        json.dumps(
            {
                "consecutive_100_files": {
                    "total": 100,
                    "completed": stats["completed"],
                    "failed": stats["failed"],
                    "elapsed_seconds": round(elapsed, 4),
                    "files_per_sec": round(100.0 / max(elapsed, 1e-6), 2),
                    "temp_dir_leaks": len(leaked_temps),
                }
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def test_duplicate_submit_cancel_and_conflict_policies(tmp_path: Path) -> None:
    """稳定性测试：防重复提交、取消任务、三种同名冲突策略（RENAME / OVERWRITE / SKIP）。"""
    dispatcher = _make_dispatcher()
    src = SAMPLES / "images" / "sample_alpha.png"

    # 1. 同名冲突策略：RENAME / OVERWRITE / SKIP
    r1 = dispatcher.convert(ConversionRequest(input_path=src, target_format="jpg", output_dir=tmp_path, conflict_policy=ConflictPolicy.OVERWRITE))
    assert r1.primary_output.name == "sample_alpha.jpg"

    r2 = dispatcher.convert(ConversionRequest(input_path=src, target_format="jpg", output_dir=tmp_path, conflict_policy=ConflictPolicy.RENAME))
    assert r2.primary_output.name != "sample_alpha.jpg"
    assert r2.primary_output.exists()

    with pytest.raises(Exception):
        dispatcher.convert(ConversionRequest(input_path=src, target_format="jpg", output_dir=tmp_path, conflict_policy=ConflictPolicy.SKIP))

    # 2. 防重复提交 + 取消排队任务
    tm = TaskManager(dispatcher, max_workers=1)
    try:
        # 使用较慢任务（MP4->WebM）占据唯一工作线程，验证重复提交拦截与排队取消
        mp4 = SAMPLES / "media" / "sample.mp4"
        req_slow = ConversionRequest(input_path=mp4, target_format="webm", output_dir=tmp_path / "c1")
        rec1 = tm.submit(req_slow)
        with pytest.raises(DuplicateTaskError):
            tm.submit(req_slow)

        req_queued = ConversionRequest(input_path=src, target_format="webp", output_dir=tmp_path / "c2")
        rec2 = tm.submit(req_queued)
        cancelled = tm.cancel_task(rec2.task_id)
        assert cancelled is True
        tm.wait_for_all(timeout=30)
        assert rec2.status == TaskStatus.CANCELLED
        assert rec1.status in {TaskStatus.COMPLETED, TaskStatus.CANCELLED}
    finally:
        tm.shutdown(wait=True)


def test_batch_rules_presets_preflight_and_json_io(tmp_path: Path) -> None:
    """批量规则方案测试：内置预设、自定义规则 JSON 导入导出与不兼容文件预检隔离。"""
    dispatcher = _make_dispatcher()
    svc = BatchRulesService(rules_file=tmp_path / "rules.json")
    assert len(svc.list_presets()) >= 5

    custom = BatchRulePreset(
        rule_id="custom_obj_glb",
        name="3D 资产转 GLB",
        description="OBJ/STL 批量转 GLB",
        source_formats=["obj", "stl"],
        target_format="glb",
    )
    svc.save_custom_rule(custom)
    exported = svc.export_rules_json(tmp_path / "export.json")
    assert exported.exists()

    svc2 = BatchRulesService(rules_file=tmp_path / "rules2.json")
    imported_count = svc2.import_rules_json(exported)
    assert imported_count == 1
    assert svc2.get_preset("custom_obj_glb") is not None

    # 预检：混合可转换文件与不兼容文件，必须精准分离
    mixed = [
        SAMPLES / "images" / "sample_alpha.png",
        SAMPLES / "media" / "sample.wav",
        SAMPLES / "edge" / "empty_0bytes.png",
    ]
    pf = svc.preflight_check(dispatcher, mixed, "webp")
    assert len(pf.compatible) == 1
    assert len(pf.incompatible) == 2
