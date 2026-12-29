"""PySide6 主窗口无头集成测试：全 13 页面导航、办公/表格/演示/文本专页预览与转换、混合批量与主题切换。"""

from __future__ import annotations

import os
import time
from pathlib import Path

import docx
import openpyxl
import pymupdf
from PIL import Image
from pptx import Presentation
from PySide6.QtWidgets import QApplication

from universal_converter.core.models import ConversionRequest, TaskStatus
from universal_converter.ui.main_window import MainWindow

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _get_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _pump_until(app: QApplication, condition, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if condition():
            return
        time.sleep(0.04)


def test_main_window_end_to_end_conversion(app_context, sample_images: dict[str, Path]) -> None:
    app = _get_qapp()
    window = MainWindow(
        registry=app_context["registry"],
        dispatcher=app_context["dispatcher"],
        task_manager=app_context["task_manager"],
        settings_service=app_context["settings_service"],
        history_service=app_context["history_service"],
    )
    window.show()
    app.processEvents()

    # 1. 验证全部 20 个侧边栏页面均可正常切换
    for key in (
        "home",
        "image",
        "pdf",
        "document",
        "spreadsheet",
        "presentation",
        "text_data",
        "media",
        "archive",
        "model3d",
        "ebook",
        "font",
        "pro_data",
        "file_tools",
        "converter",
        "batch",
        "dependencies",
        "tasks",
        "history",
        "settings",
        "home",
    ):
        window.navigate_to(key)
        app.processEvents()

    # 2. 验证浅色/深色主题切换
    assert app_context["settings_service"].settings.theme == "light"
    window.toggle_theme()
    app.processEvents()
    assert app_context["settings_service"].settings.theme == "dark"
    window.toggle_theme()
    app.processEvents()
    assert app_context["settings_service"].settings.theme == "light"

    # 3. 首页拖拽识别 + 真实转换
    window.home_page.load_files([sample_images["png"]], preferred_target="webp")
    app.processEvents()
    assert "PNG" in window.home_page.detected_badge.text()
    assert window.home_page.convert_btn.isEnabled()

    submitted = window.home_page.start_conversion()
    assert len(submitted) == 1
    app_context["task_manager"].wait_for_all(timeout=15)
    _pump_until(
        app,
        lambda: window.home_page.task_table.rowCount() >= 1
        and window.home_page.task_table.item(0, 3) is not None
        and window.home_page.task_table.item(0, 3).text() == "已完成",
    )
    assert window.home_page.task_table.item(0, 3).text() == "已完成"

    out_files = list(app_context["output_dir"].glob("*.webp"))
    assert len(out_files) == 1
    with Image.open(out_files[0]) as img:
        assert img.format == "WEBP"

    # 4. 图片专页：加载图片、检查元数据、转换并核验体积对比徽章更新
    window.navigate_to("image")
    window.image_page.load_images([sample_images["png"], sample_images["jpg"]])
    app.processEvents()
    assert "160×100" in window.image_page.info_label.text()
    window.image_page.merge_to_single_pdf()
    app_context["task_manager"].wait_for_all(timeout=15)
    _pump_until(app, lambda: "KB →" in window.image_page.compare_badge.text())
    assert "KB →" in window.image_page.compare_badge.text()

    # 5. PDF 专页：加载真实 PDF、验证缩略图渲染与原生文本识别
    work_dir = sample_images["png"].parent
    sample_pdf = work_dir / "gui_demo.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "GUI Preview PDF Page 1", fontsize=14)
    doc.save(sample_pdf)
    doc.close()

    window.navigate_to("pdf")
    window.pdf_page.load_pdfs([sample_pdf])
    app.processEvents()
    assert window.pdf_page.thumb_list.count() == 1
    assert "原生文本" in window.pdf_page.type_badge.text()

    # 6. 第三阶段四大办公与数据专页：文档、表格、演示文稿、文本数据预览与提交
    sample_docx = work_dir / "gui_doc.docx"
    d = docx.Document()
    d.add_heading("GUI 测试文档", level=1)
    d.add_paragraph("正文内容测试。")
    d.save(sample_docx)
    window.navigate_to("document")
    window.document_page.load_documents([sample_docx])
    app.processEvents()
    assert "字数" in window.document_page.meta_label.text()

    sample_xlsx = work_dir / "gui_sheet.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "指标"
    wb.active.append(["名称", "数值"])
    wb.active.append(["营收", 100])
    wb.save(sample_xlsx)
    window.navigate_to("spreadsheet")
    window.spreadsheet_page.load_spreadsheets([sample_xlsx])
    app.processEvents()
    assert window.spreadsheet_page.preview_table.rowCount() >= 2

    sample_pptx = work_dir / "gui_deck.pptx"
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "GUI 幻灯片标题"
    prs.save(sample_pptx)
    window.navigate_to("presentation")
    window.presentation_page.load_presentations([sample_pptx])
    app.processEvents()
    assert window.presentation_page.outline_list.count() == 1

    sample_json = work_dir / "gui_data.json"
    sample_json.write_text('[{"k":"v"}]', encoding="utf-8")
    window.navigate_to("text_data")
    window.text_data_page.load_files([sample_json])
    app.processEvents()
    assert "语法正常" in window.text_data_page.meta_label.text()

    # 6.5 第四阶段专页：压缩工具中心 ZIP 预览与音视频中心检测
    import zipfile as _zf
    sample_zip = work_dir / "gui_bundle.zip"
    with _zf.ZipFile(sample_zip, "w", compression=_zf.ZIP_DEFLATED) as zf:
        zf.writestr("hello.txt", "Universal Converter GUI Archive Preview" * 10)
    window.navigate_to("archive")
    window.archive_page.load_archive(sample_zip)
    app.processEvents()
    assert window.archive_page.preview_table.rowCount() == 1
    assert "压缩率" in window.archive_page.ratio_badge.text()

    window.navigate_to("media")
    app.processEvents()
    assert "FFmpeg" in window.media_page.engine_badge.text()

    # 6.8 第五阶段专页：3D 模型、电子书、字体、专业数据、文件工具箱与引擎依赖管理
    import trimesh as _tm
    sample_obj = work_dir / "gui_cube.obj"
    _tm.creation.box(extents=(1.0, 1.0, 1.0)).export(sample_obj)
    window.navigate_to("model3d")
    window.model3d_page.load_files([sample_obj])
    app.processEvents()
    assert "顶点数" in window.model3d_page.inspect_view.toPlainText()

    window.navigate_to("file_tools")
    rep = window.file_tools_page.inspect_file(sample_images["disguised"])
    app.processEvents()
    assert rep["extension_mismatch"] is True
    assert "PNG" in window.file_tools_page.report_view.toPlainText()

    window.navigate_to("dependencies")
    app.processEvents()
    assert window.dependencies_page.plugin_table.rowCount() >= 16
    assert window.dependencies_page.dep_table.rowCount() >= 10

    # 7. 批量处理页：混合文件夹导入与自动分类
    window.navigate_to("batch")
    added = window.batch_page.add_folder(work_dir)
    app.processEvents()
    assert added >= 7
    assert "图片" in window.batch_page.summary_label.text()

    # 8. 任务重试与统计检查
    bad_rec = app_context["task_manager"].submit(
        ConversionRequest(
            input_path=sample_images["corrupt"],
            target_format="jpg",
            output_dir=app_context["output_dir"],
        )
    )
    app_context["task_manager"].wait_for_all(timeout=10)
    assert app_context["task_manager"].get_task(bad_rec.task_id).status == TaskStatus.FAILED
    retried = app_context["task_manager"].retry_task(bad_rec.task_id)
    assert retried is not None
    app_context["task_manager"].wait_for_all(timeout=10)
    stats = app_context["task_manager"].get_stats()
    assert stats["completed"] >= 2

    window.close()
    app.processEvents()
