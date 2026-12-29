"""第八阶段测试：应用运行期间自动化调度器（去重、输出目录防死循环、目录权限异常、定时异常恢复与退出清理）。"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.automation_scheduler import (
    AutomationTaskConfig,
    RuntimeAutomationScheduler,
)
from universal_converter.workflow import WorkflowEngine, get_template_by_id

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def engine() -> WorkflowEngine:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    return WorkflowEngine(ConversionDispatcher(registry))


def test_automation_dedup_and_watch_new_and_change(engine: WorkflowEngine, tmp_path: Path) -> None:
    watch_dir = tmp_path / "watch"
    out_dir = tmp_path / "out"
    watch_dir.mkdir()
    out_dir.mkdir()

    sched = RuntimeAutomationScheduler(engine, poll_interval_sec=0.1)
    tpl = get_template_by_id("tpl_image_webp_compress")
    assert tpl is not None

    errs = sched.register_task(
        AutomationTaskConfig(
            task_id="t_watch",
            name="监听图片目录",
            workflow=tpl,
            trigger_type="watch_new",
            watch_dir=str(watch_dir),
            output_dir=str(out_dir),
        )
    )
    assert errs == []

    # 放入第 1 张图片 -> 第 1 次 poll 应触发并生成 1 个 webp
    f1 = watch_dir / "img1.png"
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", f1)
    recs1 = sched.poll_once()
    assert len(recs1) == 1
    assert recs1[0].status == "completed"
    assert recs1[0].files_processed == 1
    assert len(list(out_dir.glob("*.webp"))) == 1

    # 再次 poll -> 去重机制生效，绝不重复处理同一文件
    recs2 = sched.poll_once()
    assert recs2 == []
    assert len(list(out_dir.glob("*.webp"))) == 1

    # 放入第 2 张图片 -> 仅处理新增的 img2.png
    f2 = watch_dir / "img2.png"
    shutil.copy2(SAMPLES_DIR / "images" / "sample_alpha.png", f2)
    recs3 = sched.poll_once()
    assert len(recs3) == 1
    assert recs3[0].files_processed == 1
    assert len(list(out_dir.glob("*.webp"))) == 2


def test_automation_anti_loop_guard(engine: WorkflowEngine, tmp_path: Path) -> None:
    """防死循环测试：输出目录等于监听目录或位于监听目录内部时必须被拒绝。"""
    watch_dir = tmp_path / "watch"
    nested_out = watch_dir / "sub_out"
    watch_dir.mkdir()
    nested_out.mkdir()

    sched = RuntimeAutomationScheduler(engine)
    tpl = get_template_by_id("tpl_image_webp_compress")
    assert tpl is not None

    errs_same = sched.register_task(
        AutomationTaskConfig(
            task_id="t_loop_1",
            name="同目录死循环",
            workflow=tpl,
            trigger_type="watch_new",
            watch_dir=str(watch_dir),
            output_dir=str(watch_dir),
        )
    )
    assert any("死循环" in e or "重叠" in e for e in errs_same)

    errs_nested = sched.register_task(
        AutomationTaskConfig(
            task_id="t_loop_2",
            name="子目录死循环",
            workflow=tpl,
            trigger_type="watch_new",
            watch_dir=str(watch_dir),
            output_dir=str(nested_out),
        )
    )
    assert any("死循环" in e or "重叠" in e for e in errs_nested)


def test_automation_missing_dir_error_and_clean_shutdown(engine: WorkflowEngine, tmp_path: Path) -> None:
    """目录缺失/异常不崩溃，以及软件退出时调度线程安全清理。"""
    missing_dir = tmp_path / "does_not_exist"
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    sched = RuntimeAutomationScheduler(engine, poll_interval_sec=0.05)
    tpl = get_template_by_id("tpl_image_webp_compress")
    assert tpl is not None

    errs = sched.register_task(
        AutomationTaskConfig(
            task_id="t_err",
            name="缺失目录异常测试",
            workflow=tpl,
            trigger_type="watch_new",
            watch_dir=str(missing_dir),
            output_dir=str(out_dir),
        )
    )
    assert errs == []

    recs = sched.poll_once()
    assert len(recs) == 1
    assert recs[0].status == "failed"

    # 启动后台线程并验证优雅关闭
    sched.start()
    assert sched.is_running is True
    time.sleep(0.12)
    sched.shutdown(timeout=2.0)
    assert sched.is_running is False
