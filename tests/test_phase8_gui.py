"""第八阶段 GUI 冒烟测试（offscreen 模式）：验证主窗口 24 页面完整加载、工作流编辑器、对比中心与自动化调度页。"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.main_window import MainWindow

SAMPLES_DIR = Path(__file__).resolve().parent / "samples"


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_phase8_main_window_24_pages_and_interactions(qapp: QApplication, tmp_path: Path) -> None:
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    dispatcher = ConversionDispatcher(registry)
    settings = SettingsService(config_path=tmp_path / "settings.json")
    history = HistoryService(db_path=tmp_path / "history.db")
    task_mgr = TaskManager(dispatcher=dispatcher, max_workers=2, history_service=history)

    win = MainWindow(
        registry=registry,
        dispatcher=dispatcher,
        task_manager=task_mgr,
        settings_service=settings,
        history_service=history,
    )
    try:
        # 1. 验证主窗口共有 24 个页面，包含第八阶段新增 3 个页面
        assert win.stack.count() >= 24
        for key in ("workflow", "comparison", "automation"):
            win.navigate_to(key)
            assert key in win._page_index

        # 2. 工作流页面：校验当前默认模板、缩放与 6 模板列表
        assert win.workflow_page._tpl_list.count() == 6
        assert win.workflow_page._validate_current() is True
        win.workflow_page._zoom_in()
        win.workflow_page._zoom_out()

        # 3. 文件对比页面：真实对比 PNG -> WEBP
        png = SAMPLES_DIR / "images" / "sample_alpha.png"
        conv = dispatcher.convert(ConversionRequest(input_path=png, output_dir=tmp_path, target_format="webp"))
        assert conv.success
        win.comparison_page._src_edit.setText(str(png))
        win.comparison_page._dst_edit.setText(str(conv.output_files[0]))
        rep = win.comparison_page.run_compare()
        assert rep is not None
        assert win.comparison_page._metrics_table.rowCount() >= 4

        # 4. 自动化页面：安全关闭无异常
        win.automation_page.shutdown()
    finally:
        win.close()
        task_mgr.shutdown(wait=True)
