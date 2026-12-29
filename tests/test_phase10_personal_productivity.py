"""第十阶段专项测试：个人生产力版稳定性、智能路径推荐、5级质量验证、自动归档策略、文件工具箱、文件夹监听稳定性与超时清理。"""

from __future__ import annotations

import os
import threading
import time
import zipfile
from pathlib import Path

from PIL import Image

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskStatus
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.archive_organizer import build_output_destination
from universal_converter.services.automation_scheduler import (
    AutomationTaskConfig,
    RuntimeAutomationScheduler,
)
from universal_converter.services.file_tools_service import FileToolsService
from universal_converter.services.history_service import HistoryService
from universal_converter.services.quality_evaluator import (
    QUALITY_LABEL_FAILED,
    QUALITY_LABEL_PARTIAL,
    QUALITY_LABEL_PASSED,
    QUALITY_LABEL_PASSED_WITH_LOSS,
    QUALITY_LABEL_UNVERIFIABLE,
    QualityReport,
    classify_quality_label,
)
from universal_converter.services.recommendation_service import SmartRecommendationService
from universal_converter.services.settings_service import SettingsService
from universal_converter.services.smart_inspector import SmartFileInspector
from universal_converter.workflow.engine import WorkflowEngine
from universal_converter.workflow.templates import get_builtin_templates


def _make_dispatcher() -> ConversionDispatcher:
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    return ConversionDispatcher(reg)


def test_mixed_import_and_unified_path_recommendation(tmp_path: Path):
    dispatcher = _make_dispatcher()
    inspector = SmartFileInspector()
    rec_svc = SmartRecommendationService(dispatcher, inspector=inspector)

    # 创建真实混合文件：PNG、CSV、ZIP、TXT
    img_p = tmp_path / "photo.png"
    Image.new("RGBA", (32, 32), (10, 120, 200, 180)).save(img_p)

    csv_p = tmp_path / "table.csv"
    csv_p.write_text("name,score\nAlice,95\nBob,88\n", encoding="utf-8")

    zip_p = tmp_path / "pack.zip"
    with zipfile.ZipFile(zip_p, "w") as zf:
        zf.writestr("hello.txt", "world")

    txt_p = tmp_path / "note.txt"
    txt_p.write_text("hello universal converter", encoding="utf-8")

    # 混合自动识别
    profiles = [inspector.inspect(p) for p in (img_p, csv_p, zip_p, txt_p)]
    detected = {pr.detected_format for pr in profiles}
    assert "png" in detected
    assert "csv" in detected
    assert "zip" in detected
    assert "txt" in detected

    # 直连路径评估 PNG -> WEBP
    plan_ok = rec_svc.evaluate_conversion_path(img_p, "webp")
    assert plan_ok.supported is True
    assert plan_ok.is_intermediate is False
    assert plan_ok.steps == ["PNG → WEBP"]
    assert len(plan_ok.engines) >= 1
    assert len(plan_ok.pre_checks) >= 2

    # 相同格式拒绝
    plan_same = rec_svc.evaluate_conversion_path(img_p, "png")
    assert plan_same.supported is False

    # 无合理路径拒绝
    plan_bad = rec_svc.evaluate_conversion_path(txt_p, "glb")
    assert plan_bad.supported is False


def test_quality_evaluator_5_level_chinese_labels():
    base = dict(source_path="a.png", output_path="b.webp", source_format="png", target_format="webp", score=95.0)
    assert classify_quality_label(QualityReport(**base, status="passed", metric_coverage="full")) == QUALITY_LABEL_PASSED
    assert (
        classify_quality_label(QualityReport(**base, status="passed", metric_coverage="full", attribute_losses=["alpha"]))
        == QUALITY_LABEL_PASSED_WITH_LOSS
    )
    assert (
        classify_quality_label(QualityReport(**base, status="partial", metric_coverage="partial"))
        == QUALITY_LABEL_PARTIAL
    )
    assert (
        classify_quality_label(QualityReport(**base, status="failed", metric_coverage="full", failures=["corrupt"]))
        == QUALITY_LABEL_FAILED
    )
    # 核心诚实约束：无法自动验证的结果绝不能标记为通过
    assert (
        classify_quality_label(QualityReport(**base, status="passed", metric_coverage="universal_only"))
        == QUALITY_LABEL_UNVERIFIABLE
    )


def test_auto_archive_strategies_naming_rules_and_collision_safety(tmp_path: Path):
    src = tmp_path / "sample.png"
    src.write_bytes(b"png-bytes")
    out_root = tmp_path / "out"

    # 1. 按类型分类
    p_cat = build_output_destination(src, "webp", output_strategy="by_category", custom_dir=out_root, category="image")
    assert p_cat.parent.name == "Images"
    assert p_cat.name == "sample.webp"

    # 2. 重名防覆盖
    p_cat.write_bytes(b"existing")
    p_cat_2 = build_output_destination(src, "webp", output_strategy="by_category", custom_dir=out_root, category="image")
    assert p_cat_2 != p_cat
    assert "(1)" in p_cat_2.name

    # 3. 按日期分类 + 日期前缀
    p_date = build_output_destination(
        src, "jpg", output_strategy="by_date", custom_dir=out_root, naming_rule="date_prefix", date_str="2026-12-28"
    )
    assert p_date.parent.name == "2026-12-28"
    assert p_date.name == "2026-12-28_sample.jpg"

    # 4. 按任务分类 + 自定义前缀
    p_task = build_output_destination(
        src, "png", output_strategy="by_task", custom_dir=out_root, task_name="我的图片任务", naming_rule="custom_prefix", custom_prefix="bak_"
    )
    assert p_task.parent.name == "我的图片任务"
    assert p_task.name == "bak_sample.png"

    # 5. 原文件目录同扩展名绝不覆盖源文件
    p_same = build_output_destination(src, "png", output_strategy="source_dir")
    assert p_same.resolve() != src.resolve()

    # 6. 自动子目录 + 序号
    p_sub = build_output_destination(src, "webp", output_strategy="auto_subdir", naming_rule="sequence", sequence_index=7)
    assert p_sub.parent.name == "Converted"
    assert p_sub.name == "007_sample.webp"


def test_file_tools_folder_stats_batch_encoding_and_large_file_hash(tmp_path: Path):
    # 文件夹统计
    sub = tmp_path / "docs"
    sub.mkdir()
    gbk_file = sub / "legacy.txt"
    gbk_file.write_bytes("你好，世界！这是一个编码测试文本。".encode("gbk"))
    big_file = tmp_path / "large.bin"
    big_file.write_bytes(b"A" * (5 * 1024 * 1024))  # 5 MB 流式哈希测试

    stats = FileToolsService.folder_size_stats(tmp_path)
    assert stats["file_count"] == 2
    assert stats["dir_count"] == 1
    assert stats["total_bytes"] >= 5 * 1024 * 1024
    assert "bin" in stats["top_extensions_bytes"]

    # 流式哈希
    hashes = FileToolsService.compute_hashes(big_file)
    assert len(hashes["md5"]) == 32
    assert len(hashes["sha256"]) == 64

    # 批量编码转换（不覆盖原文件）
    enc_out = tmp_path / "utf8_out"
    res = FileToolsService.batch_convert_encoding([gbk_file], target_encoding="utf-8", output_dir=enc_out)
    assert len(res) == 1
    assert res[0]["success"] is True
    out_p = Path(res[0]["output"])
    assert out_p.exists()
    assert out_p.resolve() != gbk_file.resolve()
    assert "你好" in out_p.read_text(encoding="utf-8")


def test_task_manager_timeout_cancel_and_temp_cleanup(tmp_path: Path):
    # 过期临时文件清理
    old_tmp = tmp_path / "expired.tmp"
    fresh_tmp = tmp_path / "fresh.tmp"
    old_tmp.write_bytes(b"old")
    fresh_tmp.write_bytes(b"fresh")
    old_time = time.time() - 48 * 3600
    os.utime(old_tmp, (old_time, old_time))

    removed = TaskManager.cleanup_expired_temp_files(tmp_path, max_age_hours=24.0)
    assert removed == 1
    assert not old_tmp.exists()
    assert fresh_tmp.exists()

    # 超时机制测试（使用慢速模拟转换函数）
    class _SlowDispatcher:
        def convert(self, request, progress_callback=None, cancel_event=None):
            for _ in range(40):
                if cancel_event and cancel_event.is_set():
                    break
                time.sleep(0.05)
            raise TimeoutError("should be cancelled by timeout")

    src = tmp_path / "slow.png"
    src.write_bytes(b"data")
    tm = TaskManager(dispatcher=_SlowDispatcher(), max_workers=1, task_timeout_seconds=0.15)  # type: ignore[arg-type]
    try:
        rec = tm.submit(ConversionRequest(input_path=src, target_format="webp", output_dir=tmp_path / "out"))
        tm.wait_for_all(timeout=5.0)
        done = tm.get_task(rec.task_id)
        assert done is not None
        assert done.status in (TaskStatus.FAILED, TaskStatus.CANCELLED)
    finally:
        tm.shutdown(wait=True)


def test_folder_watcher_filters_partial_download_and_stability(tmp_path: Path):
    dispatcher = _make_dispatcher()
    engine = WorkflowEngine(dispatcher)
    tpl = get_builtin_templates()[0]

    watch_dir = tmp_path / "watch"
    out_dir = tmp_path / "watch_out"
    watch_dir.mkdir()
    out_dir.mkdir()

    sched = RuntimeAutomationScheduler(engine, poll_interval_sec=0.05)
    cfg = AutomationTaskConfig(
        task_id="watch_test_1",
        name="下载目录稳定性测试",
        workflow=tpl,
        trigger_type="watch_new",
        watch_dir=str(watch_dir),
        output_dir=str(out_dir),
        include_extensions=["png"],
        stability_wait_seconds=0.15,
    )
    errs = sched.register_task(cfg)
    assert errs == []

    # 1. 临时下载中文件必须忽略
    part = watch_dir / "downloading.png.part"
    part.write_bytes(b"incomplete")
    # 2. 非允许扩展名必须忽略
    ignored_txt = watch_dir / "ignore.txt"
    ignored_txt.write_text("skip me", encoding="utf-8")
    # 3. 目标 PNG 文件
    good_png = watch_dir / "ready.png"
    Image.new("RGB", (24, 24), (20, 100, 220)).save(good_png)

    # 第一次扫描：进入稳定性等待，不提前处理
    r1 = sched._poll_watch_task(cfg)
    assert r1 is None

    # 等待超过稳定窗口后再次扫描：正式处理一次
    time.sleep(0.20)
    r2 = sched._poll_watch_task(cfg)
    assert r2 is not None
    assert r2.files_processed == 1

    # 再次扫描：严禁重复处理同一文件
    r3 = sched._poll_watch_task(cfg)
    assert r3 is None
    sched.shutdown()


def test_main_window_has_bottom_status_bar(tmp_path: Path):
    from PySide6.QtWidgets import QApplication
    from universal_converter.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    disp = ConversionDispatcher(reg)
    settings = SettingsService(config_path=tmp_path / "settings.json")
    hist = HistoryService(db_path=tmp_path / "history.db")
    tm = TaskManager(dispatcher=disp, history_service=hist, max_workers=2)
    win = MainWindow(
        registry=reg,
        dispatcher=disp,
        task_manager=tm,
        settings_service=settings,
        history_service=hist,
    )
    try:
        assert "本地优先" in win.status_bar_label.text()
        assert win.stack.count() >= 25
    finally:
        win.close()
        app.processEvents()
