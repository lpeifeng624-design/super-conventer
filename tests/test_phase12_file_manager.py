"""Phase 12 comprehensive tests: Local SQLite+FTS5 File Index, Full-Text & Syntax Search,
Virtual Classification, 3-Tier Duplicate Detection & Safe Undo Deletion, Plan-First Organizer
with Rollback, File Relations, Storage Space Analysis, Security/Edge Cases, and 27-Page GUI.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import docx
import openpyxl
import pptx
import pymupdf
import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.file_manager import (
    ClassificationRule,
    DuplicateDetector,
    FileIndexDatabase,
    FileRelationAnalyzer,
    FileSearchService,
    LocalFileIndexer,
    LocalRecycleBin,
    OrganizationRule,
    SmartFileClassifier,
    SmartFileOrganizer,
    StorageAnalyzer,
    is_network_path,
    is_system_protected_path,
)
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.main_window import MainWindow
from universal_converter.ui.pages.file_manager_page import FileManagerPage


def _build_rich_corpus(root: Path) -> dict[str, Path]:
    docs = root / "Documents"
    imgs = root / "Images"
    data = root / "Data"
    ignored = root / "node_modules"
    for d in (docs, imgs, data, ignored):
        d.mkdir(parents=True, exist_ok=True)

    # 1. PDF with Chinese & English searchable text
    pdf_p = docs / "年度合同_2026.pdf"
    d = pymupdf.open()
    pg = d.new_page()
    pg.insert_text((40, 80), "Annual Service Contract AlphaToken99\nSigned 2026", fontsize=14)
    d.save(str(pdf_p))
    d.close()

    # 2. DOCX
    docx_p = docs / "项目方案 [终版].docx"
    wd = docx.Document()
    wd.add_heading("Universal Converter 架构方案", 1)
    wd.add_paragraph("本文件包含关键字：量子本地索引引擎 BetaDocxToken")
    wd.save(str(docx_p))

    # 3. XLSX
    xlsx_p = docs / "财务预算.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["项目", "金额", "备注"])
    ws.append(["服务器", 12000, "GammaSheetToken"])
    wb.save(str(xlsx_p))
    wb.close()

    # 4. PPTX
    pptx_p = docs / "汇报演示.pptx"
    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Phase 12 Slide DeltaPptxToken"
    prs.save(str(pptx_p))

    # 5. TXT, MD, HTML, CSV, JSON, XML
    txt_p = docs / "会议纪要.txt"
    txt_p.write_text("讨论内容：本地搜索与合同归档规则 EpsilonTxtToken", encoding="utf-8")

    md_p = docs / "notes.md"
    md_p.write_text("# 个人知识库\n\n支持 Markdown 全文检索 ZetaMdToken", encoding="utf-8")

    html_p = docs / "page.html"
    html_p.write_text("<html><title>Portal</title><body><p>EtaHtmlToken 正文</p></body></html>", encoding="utf-8")

    csv_p = data / "records.csv"
    csv_p.write_text("id,name\n1,ThetaCsvToken\n", encoding="utf-8")

    json_p = data / "config.json"
    json_p.write_text('{"module":"file_manager","marker":"IotaJsonToken"}', encoding="utf-8")

    xml_p = data / "manifest.xml"
    xml_p.write_text("<root><item>KappaXmlToken</item></root>", encoding="utf-8")

    # 6. Images (same-stem pair with PDF + similar image)
    img_p = imgs / "年度合同_2026.png"
    Image.new("RGB", (120, 80), (40, 120, 200)).save(img_p)

    # 7. Ignored directory & excluded extension
    (ignored / "skip.txt").write_text("ShouldNotBeIndexed", encoding="utf-8")
    (docs / "temp.bak").write_text("ExcludedExtToken", encoding="utf-8")

    # 8. Empty file & corrupt PDF
    empty_p = data / "empty.txt"
    empty_p.write_bytes(b"")
    corrupt_pdf = docs / "broken.pdf"
    corrupt_pdf.write_bytes(b"NOT_A_PDF")

    return {
        "pdf": pdf_p,
        "docx": docx_p,
        "xlsx": xlsx_p,
        "pptx": pptx_p,
        "txt": txt_p,
        "md": md_p,
        "html": html_p,
        "csv": csv_p,
        "json": json_p,
        "xml": xml_p,
        "img": img_p,
        "empty": empty_p,
        "corrupt_pdf": corrupt_pdf,
    }


def test_index_fulltext_search_syntax_and_like_fallback(tmp_path: Path):
    corpus_root = tmp_path / "workspace"
    files = _build_rich_corpus(corpus_root)
    db = FileIndexDatabase(tmp_path / "index.db")
    assert db.fts5_enabled is True

    indexer = LocalFileIndexer(db)
    stats = indexer.index_directory(
        corpus_root,
        excluded_dirs=["node_modules"],
        excluded_exts=["bak"],
    )
    assert stats.files_discovered == 13
    assert stats.files_added_or_updated == 13

    search = FileSearchService(db)
    # Verify every full-text format is genuinely searchable
    for token in (
        "AlphaToken99",
        "BetaDocxToken",
        "GammaSheetToken",
        "DeltaPptxToken",
        "EpsilonTxtToken",
        "ZetaMdToken",
        "EtaHtmlToken",
        "ThetaCsvToken",
        "IotaJsonToken",
        "KappaXmlToken",
    ):
        hits = search.search(token)
        assert len(hits) >= 1, f"Failed to find full-text token {token}"
        assert hits[0].snippet

    # Chinese content search & syntax combinations
    assert len(search.search("量子本地索引引擎")) == 1
    assert len(search.search("type:pdf AlphaToken99")) == 1
    assert len(search.search("type:image")) == 1
    assert len(search.search("ext:docx name:方案")) == 1
    assert len(search.search("path:Documents modified:7d")) >= 5
    assert len(search.search("size:>500B ext:pdf")) == 1
    assert len(search.search("size:>1KB ext:docx")) == 1
    assert len(search.search("ShouldNotBeIndexed")) == 0
    assert len(search.search("ExcludedExtToken")) == 0

    # Verify LIKE fallback when FTS5 is disabled
    db_fallback = FileIndexDatabase(tmp_path / "fallback.db", force_disable_fts5=True)
    assert db_fallback.fts5_enabled is False
    LocalFileIndexer(db_fallback).index_directory(corpus_root, excluded_dirs=["node_modules"], excluded_exts=["bak"])
    fb_hits = FileSearchService(db_fallback).search("AlphaToken99")
    assert len(fb_hits) == 1 and fb_hits[0].match_source == "content"


def test_incremental_modify_delete_pause_backup_and_wipe(tmp_path: Path):
    root = tmp_path / "inc"
    root.mkdir()
    f1 = root / "a.txt"
    f2 = root / "b.txt"
    f1.write_text("initial_a", encoding="utf-8")
    f2.write_text("initial_b", encoding="utf-8")

    db = FileIndexDatabase(tmp_path / "inc.db")
    indexer = LocalFileIndexer(db)

    # First scan
    s1 = indexer.index_directory(root)
    assert s1.files_added_or_updated == 2 and s1.files_skipped_unchanged == 0

    # Second scan without changes => 100% incremental skip
    s2 = indexer.index_directory(root)
    assert s2.files_added_or_updated == 0 and s2.files_skipped_unchanged == 2

    # Modify f1 and delete f2 => incremental detects both
    time.sleep(0.02)
    f1.write_text("updated_content_xyz", encoding="utf-8")
    f2.unlink()
    s3 = indexer.index_directory(root)
    assert s3.files_added_or_updated == 1 and s3.files_removed_deleted == 1
    search = FileSearchService(db)
    assert len(search.search("updated_content_xyz")) == 1
    assert len(search.search("initial_b")) == 0

    # Backup & restore + wipe
    bak = tmp_path / "backup.db"
    db.backup_database(bak)
    assert bak.exists()
    db.wipe_all_data()
    assert db.get_stats()["total_files"] == 0
    db.restore_database(bak)
    assert db.get_stats()["total_files"] == 1

    # Pause/resume background thread smoke check
    indexer.pause()
    assert indexer.is_paused is True
    indexer.resume()
    assert indexer.is_paused is False

    # Clear directory index
    removed = db.clear_directory_index(root)
    assert removed == 1 and db.get_stats()["total_files"] == 0


def test_edge_cases_long_path_large_file_symlink_loop_permission_and_network(tmp_path: Path):
    root = tmp_path / "edge"
    root.mkdir()

    # Deep / long path
    deep = root / ("sub_" + "a" * 35) / ("sub_" + "b" * 35) / ("sub_" + "c" * 35)
    deep.mkdir(parents=True)
    long_file = deep / "超长路径测试文件_特殊字符@#$.txt"
    long_file.write_text("LongPathSuccessToken", encoding="utf-8")

    # Large file (2.5 MB)
    large_file = root / "large_blob.bin"
    large_file.write_bytes(b"X" * (2_500_000))

    # Symlink loop pointing back to root (must not infinite-loop!)
    loop_link = root / "loop_to_root"
    os.symlink(root, loop_link)

    # Restricted permission directory
    secret_dir = root / "no_access"
    secret_dir.mkdir()
    (secret_dir / "hidden.txt").write_text("nope", encoding="utf-8")
    os.chmod(secret_dir, 0o000)

    db = FileIndexDatabase(tmp_path / "edge.db")
    indexer = LocalFileIndexer(db)
    try:
        stats = indexer.index_directory(root)
        assert stats.files_discovered >= 2
        hits = FileSearchService(db).search("LongPathSuccessToken")
        assert len(hits) == 1
    finally:
        os.chmod(secret_dir, 0o755)

    # Network path guard
    assert is_network_path(Path("\\\\192.168.1.10\\share")) is True
    assert is_system_protected_path(Path("/etc/passwd")) is True


def test_virtual_classification_and_custom_tags(tmp_path: Path):
    root = tmp_path / "cls"
    _build_rich_corpus(root)
    db = FileIndexDatabase(tmp_path / "cls.db")
    LocalFileIndexer(db).index_directory(root, excluded_dirs=["node_modules"], excluded_exts=["bak"])

    classifier = SmartFileClassifier(db)
    tree = classifier.get_default_category_tree()
    assert tree["Documents"]["count"] >= 7
    assert tree["Images"]["count"] == 1
    assert tree["Data"]["count"] >= 3

    rule = ClassificationRule(name="合同关键词规则", tag="重点合同", name_keywords=["合同"])
    preview = classifier.preview_rules([rule])
    assert preview[0]["matched_count"] == 2  # PDF + PNG with 合同 in name
    saved = classifier.apply_virtual_tags([rule])
    assert saved == 2
    assert "重点合同" in db.get_tags_for_file(str((root / "Documents" / "年度合同_2026.pdf").resolve()))


def test_three_tier_duplicates_similar_images_and_safe_undo_delete(tmp_path: Path):
    root = tmp_path / "dups"
    root.mkdir()
    payload = b"IDENTICAL_CONTENT_BLOCK_" * 500
    f_a = root / "report_original.txt"
    f_b = root / "different_name_copy.txt"
    f_c = root / "report_original_diff_content.txt"
    f_a.write_bytes(payload)
    f_b.write_bytes(payload)
    f_c.write_bytes(b"DIFFERENT_CONTENT_" * 500)

    # Two visually similar (but byte-different) images
    img1 = root / "pic1.png"
    img2 = root / "pic2.png"
    im1 = Image.new("RGB", (64, 64), (50, 100, 180))
    im2 = Image.new("RGB", (64, 64), (52, 101, 182))
    im1.save(img1)
    im2.save(img2)

    db = FileIndexDatabase(tmp_path / "dups.db")
    LocalFileIndexer(db).index_directory(root)
    rbin = LocalRecycleBin(tmp_path / "recycle_bin")
    det = DuplicateDetector(db, recycle_bin=rbin)

    report = det.detect_exact_duplicates(verify_bytes=True)
    assert len(report.groups) == 1
    grp = report.groups[0]
    assert grp.byte_verified is True
    assert {Path(p).name for p in grp.files} == {"report_original.txt", "different_name_copy.txt"}
    assert report.total_reclaimable_bytes == len(payload)

    # Similar images are strictly separated from exact duplicates
    sim_pairs = det.find_similar_images([img1, img2])
    assert len(sim_pairs) == 1 and "非完全重复" in sim_pairs[0].note

    # Safety Rule 6: refusing to delete all copies
    with pytest.raises(ValueError):
        det.delete_duplicate_files(grp, grp.files)

    # Safety Rule 8: permanent delete requires explicit confirm_irreversible=True
    with pytest.raises(PermissionError):
        det.delete_duplicate_files(grp, [str(f_b)], permanent=True, confirm_irreversible=False)

    # Default reversible trash-first delete + undo restore
    res = det.delete_duplicate_files(grp, [str(f_b)])
    assert res["reversible"] is True
    assert not f_b.exists() and f_a.exists()
    undo_id = res["deleted"][0]["undo_id"]
    restored = det.undo_delete(undo_id)
    assert restored.exists() and restored.read_bytes() == payload


def test_smart_organizer_plan_execute_and_rollback(tmp_path: Path):
    dl = tmp_path / "Downloads"
    dl.mkdir()
    pdf_src = dl / "invoice.pdf"
    pdf_src.write_bytes(b"%PDF-1.4 dummy")
    img_src = dl / "photo.png"
    Image.new("RGB", (32, 32), (10, 20, 30)).save(img_src)

    db = FileIndexDatabase(tmp_path / "org.db")
    LocalFileIndexer(db).index_directory(dl)
    organizer = SmartFileOrganizer(db)

    out_docs = tmp_path / "Organized" / "Documents"
    out_imgs = tmp_path / "Organized" / "Images"
    rules = [
        OrganizationRule("下载PDF归入Documents", out_docs, mode="flat", source_dir_contains="Downloads", extensions=["pdf"]),
        OrganizationRule("图片按年月分类", out_imgs, mode="by_year_month", categories=["Images"]),
    ]

    plan = organizer.generate_plan(rules)
    assert len(plan) == 2
    assert all(item.status == "待确认" for item in plan)
    # Dry-run never moves files
    assert pdf_src.exists() and img_src.exists()

    # Unconfirmed execution must be blocked
    with pytest.raises(PermissionError):
        organizer.execute_plan(plan, confirmed=False)

    # Confirmed execution moves files & logs batch
    exec_res = organizer.execute_plan(plan, confirmed=True, conflict_policy="rename")
    assert len(exec_res["succeeded"]) == 2
    assert not pdf_src.exists() and (out_docs / "invoice.pdf").exists()

    # Rollback restores both files to original paths
    rb = organizer.rollback_batch(str(exec_res["batch_id"]))
    assert rb["restored"] == 2 and pdf_src.exists() and img_src.exists()


def test_relations_storage_and_27_page_gui_integration(tmp_path: Path):
    root = tmp_path / "rel"
    files = _build_rich_corpus(root)
    # Create an exact duplicate so same_hash triggers
    dup_txt = root / "Documents" / "会议纪要_副本.txt"
    dup_txt.write_bytes(files["txt"].read_bytes())

    db = FileIndexDatabase(tmp_path / "rel.db")
    LocalFileIndexer(db).index_directory(root, compute_hash=True, excluded_dirs=["node_modules"], excluded_exts=["bak"])

    rel = FileRelationAnalyzer(db).analyze(files["pdf"])
    assert any(Path(p).name == "年度合同_2026.png" for p in rel["same_stem_different_format"])
    assert len(rel["same_folder"]) >= 4

    rel_txt = FileRelationAnalyzer(db).analyze(files["txt"])
    assert any(Path(p).name == "会议纪要_副本.txt" for p in rel_txt["same_hash"])

    storage = StorageAnalyzer(db).analyze(large_file_min_bytes=100, cache_dirs=[tmp_path / "no_cache"])
    assert storage["total_files"] >= 14
    assert storage["total_bytes"] > 0
    assert len(storage["by_category"]) >= 3
    assert storage["duplicate_groups"] >= 1

    # GUI smoke test + 27-page MainWindow handoff
    app = QApplication.instance() or QApplication([])
    assert app is not None

    page = FileManagerPage(db=db)
    page.search_input.setText("AlphaToken99")
    hits = page.run_search()
    assert len(hits) == 1 and page.results_table.rowCount() == 1
    page.refresh_categories()
    assert page.category_table.rowCount() == 10
    page.run_duplicate_scan()
    page.run_storage_analysis()

    registry = PluginRegistry()
    register_builtin_plugins(registry)
    dispatcher = ConversionDispatcher(registry)
    settings_service = SettingsService(config_path=tmp_path / "settings.json")
    history_service = HistoryService(tmp_path / "history.db")
    task_manager = TaskManager(dispatcher, history_service=history_service, max_workers=2)
    win = MainWindow(
        registry=registry,
        dispatcher=dispatcher,
        task_manager=task_manager,
        settings_service=settings_service,
        history_service=history_service,
    )
    try:
        assert win.stack.count() == 27
        win.navigate_to("file_manager")
        assert win.stack.currentWidget() is win.file_manager_page
    finally:
        win.close()
