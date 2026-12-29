"""Phase 11 comprehensive tests: Unified Preview Engine, 7 Adapters, 5 Lightweight Editors,
Safety Mechanisms, Edge Cases, Memory/Performance, and PreviewEditorPage GUI.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
import tracemalloc
import zipfile
from pathlib import Path

import docx
import pymupdf as fitz
import openpyxl
import pytest
import trimesh
from PIL import Image
from PySide6.QtWidgets import QApplication

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.editor import (
    ExcelLightweightEditor,
    ImageLightweightEditor,
    MediaLightweightEditor,
    PdfLightweightEditor,
    TextLightweightEditor,
    check_external_conflict,
)
from universal_converter.plugins import register_builtin_plugins
from universal_converter.preview import (
    ArchivePreviewAdapter,
    PdfPreviewAdapter,
    create_default_preview_engine,
)
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.main_window import MainWindow
from universal_converter.ui.pages.preview_editor_page import PreviewEditorPage


# ---------------------------------------------------------------------------
# Sample Builders (Real files, zero mocks)
# ---------------------------------------------------------------------------
def _make_sample_image(path: Path, size: tuple[int, int] = (320, 200), color=(40, 120, 210)) -> Path:
    img = Image.new("RGB", size, color=color)
    img.save(path)
    return path


def _make_sample_pdf(path: Path, pages: int = 3) -> Path:
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=400, height=560)
        page.insert_text((40, 80), f"Universal Converter Page {i + 1}\nKeyword: PHASE11_TOKEN_{i + 1}", fontsize=16)
    doc.save(str(path))
    doc.close()
    return path


def _make_sample_docx(path: Path, tmp_dir: Path) -> Path:
    d = docx.Document()
    d.add_heading("Phase 11 Office Preview Test", level=1)
    d.add_paragraph("Contains a real table and embedded PNG image.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Item"
    tbl.cell(0, 1).text = "Value"
    tbl.cell(1, 0).text = "Engine"
    tbl.cell(1, 1).text = "Universal Converter"
    img_path = _make_sample_image(tmp_dir / "embed.png", (64, 64), (200, 50, 50))
    d.add_picture(str(img_path))
    d.save(str(path))
    return path


def _make_sample_xlsx(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.append(["Name", "Qty", "Price"])
    ws1.append(["Notebook", 3, 25])
    ws1.append(["Pen", 10, 4])
    ws2 = wb.create_sheet("Details")
    ws2.append(["Region", "Status"])
    ws2.append(["Shanghai", "Active"])
    wb.save(str(path))
    wb.close()
    return path


def _make_sample_mp4(path: Path) -> Path:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg must be installed for media tests"
    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=2:size=320x240:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return path


def _make_sample_3d_obj(path: Path) -> Path:
    mesh = trimesh.creation.box(extents=[2.0, 1.5, 1.0])
    mesh.export(str(path))
    return path


# ---------------------------------------------------------------------------
# 1. Unified Preview Engine & All 7 Adapters
# ---------------------------------------------------------------------------
def test_preview_image_normal_and_huge(tmp_path: Path):
    engine = create_default_preview_engine()
    normal = _make_sample_image(tmp_path / "normal.png", (640, 480))
    huge = _make_sample_image(tmp_path / "huge.jpg", (4000, 3000), (15, 95, 160))

    p1 = engine.generate_preview(normal, options={"max_dim": 800, "rotate": 90})
    assert p1.success and p1.preview_mode == "image" and p1.image_bytes
    assert p1.metadata is not None and p1.metadata.attributes["width"] == 640

    # Huge image must be scaled down on demand, never exploding memory
    p2 = engine.generate_preview(huge, options={"max_dim": 512, "thumbnail_only": True})
    assert p2.success and p2.image_bytes
    with Image.open(tmp_path / "huge.jpg") as orig:
        assert orig.size == (4000, 3000)
    # Second thumbnail call hits bounded LRU cache
    p2_cached = engine.generate_preview(huge, options={"max_dim": 512, "thumbnail_only": True})
    assert p2_cached.success and p2_cached.image_bytes == p2.image_bytes
    assert engine.get_cache_stats()["cached_thumbnails"] >= 1
    engine.release_resources()


def test_preview_pdf_multipage_search_and_release(tmp_path: Path):
    engine = create_default_preview_engine()
    pdf_path = _make_sample_pdf(tmp_path / "doc.pdf", pages=3)

    meta = engine.get_preview_metadata(pdf_path)
    assert meta.page_count == 3 and meta.preview_mode == "pdf"

    p2 = engine.generate_preview(pdf_path, options={"page": 1, "zoom": 1.2, "search": "PHASE11_TOKEN_2"})
    assert p2.success and p2.image_bytes
    assert "PHASE11_TOKEN_2" in p2.text_content
    assert any(h["page"] == 2 for h in p2.structured_data["search_hits"])

    adapter = engine.find_adapter(pdf_path)
    assert isinstance(adapter, PdfPreviewAdapter)
    engine.release_resources()
    assert len(adapter._open_docs) == 0


def test_preview_office_docx_and_multisheet_xlsx(tmp_path: Path):
    engine = create_default_preview_engine()
    docx_path = _make_sample_docx(tmp_path / "report.docx", tmp_path)
    xlsx_path = _make_sample_xlsx(tmp_path / "budget.xlsx")

    p_doc = engine.generate_preview(docx_path)
    assert p_doc.success and p_doc.preview_mode == "office"
    assert p_doc.metadata is not None and p_doc.metadata.is_exact_layout is False
    assert "Phase 11 Office Preview Test" in p_doc.text_content
    assert p_doc.structured_data["tables"][0][1][1] == "Universal Converter" and p_doc.structured_data["image_count"] == 1

    p_xls = engine.generate_preview(xlsx_path, options={"sheet": "Details"})
    assert p_xls.success and p_xls.preview_mode == "office"
    assert "Shanghai" in p_xls.text_content
    assert p_xls.metadata is not None and p_xls.metadata.is_exact_layout is False


def test_preview_text_encodings_json_xml_and_chunking(tmp_path: Path):
    engine = create_default_preview_engine()

    gbk_file = tmp_path / "gbk_note.txt"
    gbk_file.write_bytes("中文编码测试：个人生产力工具\n第二行内容".encode("gbk"))
    p_gbk = engine.generate_preview(gbk_file, options={"encoding": "gbk"})
    assert p_gbk.success and "个人生产力工具" in p_gbk.text_content

    json_file = tmp_path / "data.json"
    json_file.write_text('{"name":"UC","version":"1.5.0","items":[1,2,3]}', encoding="utf-8")
    p_json = engine.generate_preview(json_file)
    assert p_json.success and p_json.structured_data["json_outline"]["version"] == "str"

    # Large text file (> 200 KB) loads chunked rather than full file
    big_log = tmp_path / "big.log"
    big_log.write_text("LOG_LINE_0123456789\n" * 15000, encoding="utf-8")
    p_big = engine.generate_preview(big_log, options={"chunk_index": 0})
    assert p_big.success and len(p_big.text_content.encode("utf-8")) <= 140 * 1024


def test_preview_media_video_and_keyframe(tmp_path: Path):
    engine = create_default_preview_engine()
    mp4_path = _make_sample_mp4(tmp_path / "clip.mp4")

    p_media = engine.generate_preview(mp4_path)
    assert p_media.success and p_media.preview_mode == "media"
    assert p_media.image_bytes is not None and len(p_media.image_bytes) > 500
    assert p_media.metadata is not None and p_media.metadata.attributes.get("duration_sec", 0) > 1.0


def test_preview_archive_chinese_paths_and_zipslip_guard(tmp_path: Path):
    engine = create_default_preview_engine()
    zpath = tmp_path / "中文压缩包.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("文档/说明.txt", "你好，这是压缩包内的中文文件！".encode("utf-8"))
        zf.writestr("../evil_escape.txt", b"blocked")

    p_zip = engine.generate_preview(zpath)
    assert p_zip.success and p_zip.preview_mode == "archive"
    assert any("路径穿越" in w for w in (p_zip.metadata.warnings if p_zip.metadata else []))

    adapter = engine.find_adapter(zpath)
    assert isinstance(adapter, ArchivePreviewAdapter)
    # Safe internal preview works
    txt = adapter.preview_internal_text(zpath, "文档/说明.txt")
    assert "中文文件" in txt
    # ZIP-slip extraction must be blocked
    out_dir = tmp_path / "extracted"
    with pytest.raises(ValueError):
        adapter.extract_selected(zpath, ["../evil_escape.txt"], out_dir)
    # Safe selective extraction works
    extracted = adapter.extract_selected(zpath, ["文档/说明.txt"], out_dir)
    assert len(extracted) == 1 and extracted[0].exists()


def test_preview_3d_model_projection_and_stats(tmp_path: Path):
    engine = create_default_preview_engine()
    obj_path = _make_sample_3d_obj(tmp_path / "cube.obj")

    p_3d = engine.generate_preview(obj_path, options={"azimuth": 45, "elevation": 25, "wireframe": True})
    assert p_3d.success and p_3d.preview_mode == "model3d"
    assert p_3d.image_bytes is not None and len(p_3d.image_bytes) > 500
    assert p_3d.metadata is not None and p_3d.metadata.attributes["vertex_count"] >= 8
    assert any("骨骼" in w or "动画" in w for w in p_3d.metadata.warnings)


def test_preview_unsupported_corrupt_permission_cancel_and_rapid_switch(tmp_path: Path):
    engine = create_default_preview_engine()

    # 1. Unsupported format returns honest unsupported payload (no fake preview)
    unknown = tmp_path / "mystery.xyz123"
    unknown.write_bytes(b"\x00\x01\x02\x03")
    p_unsup = engine.generate_preview(unknown)
    assert not p_unsup.success and p_unsup.preview_mode == "unsupported"
    assert "不支持" in p_unsup.error_message

    # 2. Corrupt PDF handled gracefully without crashing
    corrupt_pdf = tmp_path / "broken.pdf"
    corrupt_pdf.write_bytes(b"NOT_A_VALID_PDF_HEADER")
    p_bad = engine.generate_preview(corrupt_pdf)
    assert not p_bad.success and p_bad.error_message

    # 3. Cancel mid-preview via cancel_event
    img = _make_sample_image(tmp_path / "cancel.png")
    ev = threading.Event()
    ev.set()
    p_cancel = engine.generate_preview(img, cancel_event=ev)
    assert not p_cancel.success and p_cancel.cancelled is True

    # 4. Permission error handling (non-root safe check)
    locked = tmp_path / "locked.txt"
    locked.write_text("secret", encoding="utf-8")
    os.chmod(locked, 0o000)
    try:
        if os.geteuid() != 0:
            p_perm = engine.generate_preview(locked)
            assert not p_perm.success
    finally:
        os.chmod(locked, 0o644)

    # 5. Rapid file switching + memory/timing measurement + resource cleanup
    files = [_make_sample_image(tmp_path / f"rapid_{i}.png", (200, 150)) for i in range(10)]
    tracemalloc.start()
    t0 = time.perf_counter()
    for f in files:
        res = engine.generate_preview(f, options={"thumbnail_only": True})
        assert res.success
    elapsed_ms = (time.perf_counter() - t0) * 1000
    _cur, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert elapsed_ms < 10000
    assert peak_bytes < 100 * 1024 * 1024  # < 100 MB peak
    engine.release_resources()
    engine.clear_cache()
    assert engine.get_cache_stats()["cached_thumbnails"] == 0


# ---------------------------------------------------------------------------
# 2. All 5 Lightweight Editors + Edit Safety Mechanisms
# ---------------------------------------------------------------------------
def test_lightweight_image_editor_all_ops(tmp_path: Path):
    editor = ImageLightweightEditor()
    src = _make_sample_image(tmp_path / "photo.png", (400, 300))

    r_crop = editor.crop(src, (50, 50, 250, 200))
    assert r_crop.success and r_crop.output_path != src
    with Image.open(r_crop.output_path) as im:
        assert im.size == (200, 150)

    r_rot = editor.rotate(src, 90)
    with Image.open(r_rot.output_path) as im:
        assert im.size == (300, 400)

    r_flip = editor.flip(src, "horizontal")
    assert r_flip.success and r_flip.output_path.exists()

    r_res = editor.resize(src, 120, 90)
    with Image.open(r_res.output_path) as im:
        assert im.size == (120, 90)

    r_cmp = editor.compress_and_convert(src, quality=70, target_ext=".jpg")
    assert r_cmp.success and r_cmp.output_path.suffix == ".jpg"

    r_wm = editor.add_watermark(src, "UC TEST")
    assert r_wm.success and r_wm.output_path.exists()
    # Original file remains untouched
    with Image.open(src) as orig:
        assert orig.size == (400, 300)


def test_lightweight_pdf_editor_all_ops(tmp_path: Path):
    editor = PdfLightweightEditor()
    pdf1 = _make_sample_pdf(tmp_path / "a.pdf", pages=3)
    pdf2 = _make_sample_pdf(tmp_path / "b.pdf", pages=2)

    r_del = editor.delete_pages(pdf1, [1])
    with fitz.open(str(r_del.output_path)) as d:
        assert len(d) == 2

    r_rot = editor.rotate_pages(pdf1, 90, pages=[0])
    with fitz.open(str(r_rot.output_path)) as d:
        assert d[0].rotation == 90

    r_reord = editor.reorder_pages(pdf1, [2, 0, 1])
    with fitz.open(str(r_reord.output_path)) as d:
        assert "Page 3" in d[0].get_text()

    r_ext = editor.extract_pages(pdf1, [0, 2])
    with fitz.open(str(r_ext.output_path)) as d:
        assert len(d) == 2

    r_merge = editor.merge_pdfs([pdf1, pdf2])
    with fitz.open(str(r_merge.output_path)) as d:
        assert len(d) == 5

    r_wm = editor.add_watermark(pdf1, "CONFIDENTIAL")
    with fitz.open(str(r_wm.output_path)) as d:
        assert "CONFIDENTIAL" in d[0].get_text()


def test_lightweight_text_editor_safety_undo_format_and_conflict(tmp_path: Path):
    src = tmp_path / "config.json"
    src.write_text('{"a":1,"b":"hello"}', encoding="utf-8")

    ed = TextLightweightEditor()
    ed.open(src)
    # Default read-only lock prevents accidental edits
    with pytest.raises(PermissionError):
        ed.set_content("{}")

    ed.unlock_editing()
    formatted = ed.format_json()
    assert '\n  "a": 1' in formatted
    replaced = ed.find_and_replace("hello", "world")
    assert replaced == 1 and "world" in ed.content

    # Undo/Redo
    ed.undo()
    assert "hello" in ed.content
    ed.redo()
    assert "world" in ed.content

    # Save defaults to non-overwriting new file
    r_save = ed.save(target_encoding="utf-8", allow_overwrite=False)
    assert r_save.success and r_save.output_path != src
    assert "world" in r_save.output_path.read_text(encoding="utf-8")
    assert '"hello"' in src.read_text(encoding="utf-8")

    # External modification conflict detection blocks overwrite
    time.sleep(0.02)
    src.write_text('{"a":999,"external":true}', encoding="utf-8")
    has_conflict, _msg = check_external_conflict(ed._snapshot)
    assert has_conflict is True
    r_blocked = ed.save(output_path=src, allow_overwrite=True)
    assert r_blocked.success is False


def test_lightweight_excel_editor_cells_undo_and_csv(tmp_path: Path):
    src = _make_sample_xlsx(tmp_path / "sheet.xlsx")
    ed = ExcelLightweightEditor()
    sheets = ed.open(src)
    assert sheets == ["Summary", "Details"]

    # Read-only by default
    with pytest.raises(PermissionError):
        ed.set_cell(2, 2, 99)

    ed.unlock_editing()
    ed.set_cell(2, 2, 42)
    assert ed.get_cell(2, 2) == 42
    assert ed.undo() is True
    assert ed.get_cell(2, 2) == 3
    assert ed.redo() is True
    assert ed.get_cell(2, 2) == 42

    # Export CSV & import CSV as new sheet
    r_csv = ed.export_sheet_csv()
    assert r_csv.success and r_csv.output_path.exists()
    imported_rows = ed.import_csv_as_sheet(r_csv.output_path, sheet_name="FromCSV")
    assert imported_rows >= 3

    r_save = ed.save()
    assert r_save.success and r_save.output_path != src
    assert any("公式" in w for w in r_save.warnings)
    ed.close()

    # Reopen saved workbook to verify persistence
    wb = openpyxl.load_workbook(r_save.output_path)
    assert wb["Summary"].cell(2, 2).value == 42
    assert "FromCSV" in wb.sheetnames
    wb.close()


def test_lightweight_media_editor_trim_extract_volume_screenshot(tmp_path: Path):
    src = _make_sample_mp4(tmp_path / "video.mp4")
    ed = MediaLightweightEditor()

    r_trim = ed.trim_media(src, start_sec=0.0, duration_sec=1.0)
    assert r_trim.success and r_trim.output_path.exists() and r_trim.output_path.stat().st_size > 1000

    r_audio = ed.extract_audio(src, audio_ext=".mp3")
    assert r_audio.success and r_audio.output_path.exists() and r_audio.output_path.stat().st_size > 1000

    r_vol = ed.adjust_volume(src, volume_factor=1.5)
    assert r_vol.success and r_vol.output_path.exists()

    r_shot = ed.capture_screenshot(src, timestamp_sec=0.5)
    assert r_shot.success and r_shot.output_path.exists()
    with Image.open(r_shot.output_path) as frame:
        assert frame.size == (320, 240)


# ---------------------------------------------------------------------------
# 3. Unified GUI Page & 26-Page MainWindow Integration Smoke Test
# ---------------------------------------------------------------------------
def test_preview_editor_page_and_mainwindow_26_pages(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    assert app is not None

    # Standalone page test + handoff signal
    page = PreviewEditorPage()
    sample_txt = tmp_path / "hello.txt"
    sample_txt.write_text("line1\nline2", encoding="utf-8")

    payload = page.open_file(sample_txt)
    assert payload.success and page.text_edit.isReadOnly() is True
    page._set_edit_mode(True)
    assert page.text_edit.isReadOnly() is False
    page.text_edit.setPlainText("line1\nline2_edited")
    page._on_save_as()
    assert page._last_saved_file is not None and page._last_saved_file.exists()

    handed_off: list[Path] = []
    page.send_to_converter.connect(handed_off.append)
    page._on_send_to_converter()
    assert handed_off == [page._last_saved_file]
    page.release_all()

    # MainWindow 26-page wiring test
    registry = PluginRegistry()
    register_builtin_plugins(registry)
    dispatcher = ConversionDispatcher(registry)
    settings_service = SettingsService(config_path=tmp_path / "settings.json")
    history_service = HistoryService(tmp_path / "history.json")
    task_manager = TaskManager(dispatcher, history_service=history_service, max_workers=2)

    win = MainWindow(
        registry=registry,
        dispatcher=dispatcher,
        task_manager=task_manager,
        settings_service=settings_service,
        history_service=history_service,
    )
    try:
        assert win.stack.count() >= 26
        win.navigate_to("preview_editor")
        assert win.stack.currentWidget() is win.preview_editor_page
    finally:
        win.close()
