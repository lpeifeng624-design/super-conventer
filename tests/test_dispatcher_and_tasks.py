"""转换调度中心、异步任务队列、故障隔离、防重复提交与历史持久化测试。"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from universal_converter.core.exceptions import (
    DuplicateTaskError,
    TaskCancelledError,
    UnsupportedConversionError,
)
from universal_converter.core.models import ConversionRequest, TaskStatus


def test_unsupported_conversion_rejected_explicitly(app_context, sample_images: dict[str, Path]) -> None:
    """不存在转换路径时必须明确报错，绝不通过改后缀伪造。"""
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    with pytest.raises(UnsupportedConversionError):
        dispatcher.convert(
            ConversionRequest(
                input_path=sample_images["png"],
                target_format="mp4",
                output_dir=out_dir,
            )
        )
    assert list(out_dir.iterdir()) == []


def test_batch_fault_isolation_and_history_persistence(app_context, sample_images: dict[str, Path]) -> None:
    """批次中夹杂损坏文件时，仅该文件失败，其余正常文件必须全部成功并写入 SQLite 历史。"""
    task_manager = app_context["task_manager"]
    history_service = app_context["history_service"]
    out_dir = app_context["output_dir"]

    requests = [
        ConversionRequest(input_path=sample_images["png"], target_format="webp", output_dir=out_dir),
        ConversionRequest(input_path=sample_images["corrupt"], target_format="jpg", output_dir=out_dir),
        ConversionRequest(input_path=sample_images["jpg"], target_format="png", output_dir=out_dir),
    ]
    submitted, rejected = task_manager.submit_batch(requests)
    assert len(submitted) == 3
    assert len(rejected) == 0

    task_manager.wait_for_all(timeout=15)

    statuses = {t.input_path.name: t.status for t in task_manager.list_tasks()}
    assert statuses["alpha_logo.png"] == TaskStatus.COMPLETED
    assert statuses["photo.jpg"] == TaskStatus.COMPLETED
    assert statuses["corrupt.png"] == TaskStatus.FAILED

    history = history_service.list_entries()
    assert len(history) == 3
    assert sum(1 for h in history if h.status == "completed") == 2
    assert sum(1 for h in history if h.status == "failed") == 1


def test_duplicate_active_task_blocked(app_context, sample_images: dict[str, Path]) -> None:
    """并发场景下相同输入/目标/输出目录的活动任务不可重复提交。"""
    task_manager = app_context["task_manager"]
    out_dir = app_context["output_dir"]

    req = ConversionRequest(input_path=sample_images["png"], target_format="jpg", output_dir=out_dir)
    # 模拟一个已登记的活动指纹来确定性测试防重逻辑
    fp = task_manager.build_fingerprint(req)
    task_manager._active_fingerprints[fp] = "fake_active_id"
    try:
        with pytest.raises(DuplicateTaskError):
            task_manager.submit(req)
    finally:
        task_manager._active_fingerprints.pop(fp, None)


def test_cancellation_token_aborts_conversion(app_context, sample_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    cancel_event = threading.Event()
    cancel_event.set()
    with pytest.raises(TaskCancelledError):
        dispatcher.convert(
            ConversionRequest(input_path=sample_images["png"], target_format="webp", output_dir=out_dir),
            cancel_event=cancel_event,
        )
