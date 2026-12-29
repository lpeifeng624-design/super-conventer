"""测试报告与失败诊断中心服务及页面集成测试。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtWidgets import QApplication

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.history_service import HistoryService
from universal_converter.services.report_center_service import ReportCenterService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.main_window import MainWindow

REPORTS_DIR = Path(__file__).resolve().parent / "reports"


def _ensure_qapp() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_report_center_service_filter_and_exports(tmp_path: Path) -> None:
    svc = ReportCenterService(reports_dir=REPORTS_DIR)
    metrics = svc.get_summary_metrics()
    assert metrics["positive_total"] >= 70
    assert metrics["tested_format_count"] >= 40

    pdf_rows = svc.filter_matrix_records(format_query="pdf")
    assert len(pdf_rows) >= 5

    blocked = svc.filter_matrix_records(status="expected_blocked")
    assert len(blocked) >= 5

    html_out = svc.export_html(tmp_path / "report.html")
    csv_out = svc.export_csv(tmp_path / "report.csv")
    json_out = svc.export_json(tmp_path / "report.json")

    assert html_out.exists() and "Universal Converter" in html_out.read_text(encoding="utf-8")
    assert csv_out.exists() and "case_id" in csv_out.read_text(encoding="utf-8-sig")
    parsed = json.loads(json_out.read_text(encoding="utf-8"))
    assert parsed["summary"]["positive_total"] == metrics["positive_total"]


def test_main_window_21_pages_including_report_center(tmp_path: Path) -> None:
    _ensure_qapp()
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    dispatcher = ConversionDispatcher(reg)
    settings_svc = SettingsService(config_path=tmp_path / "settings.json")
    history_svc = HistoryService(db_path=tmp_path / "history.db")
    tm = TaskManager(dispatcher, max_workers=2, history_service=history_svc)

    win = MainWindow(
        registry=reg,
        dispatcher=dispatcher,
        task_manager=tm,
        settings_service=settings_svc,
        history_service=history_svc,
    )
    try:
        assert win.stack.count() >= 21
        win.navigate_to("report_center")
        assert win.report_center_page.matrix_table.rowCount() >= 70
        assert win.report_center_page.diag_table.rowCount() >= 5
        win.navigate_to("batch")
        win.batch_page.apply_selected_preset()
    finally:
        win.close()
        tm.shutdown(wait=True)
