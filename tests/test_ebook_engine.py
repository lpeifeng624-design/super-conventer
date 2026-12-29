"""第五阶段电子书转换引擎真实文件自动化测试。"""

from __future__ import annotations

import zipfile
from pathlib import Path

import docx
import pymupdf
import pytest

from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.ebook_engine import EbookEnginePlugin


@pytest.fixture(scope="module")
def sample_ebooks(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("ebook_samples")

    # 1. DOCX 样本（含中文标题和段落）
    docx_p = d / "novel.docx"
    doc = docx.Document()
    doc.add_heading("第一章 启程", level=1)
    doc.add_paragraph("这是一本包含中文内容与章节结构的电子书测试文档。")
    doc.add_heading("第二章 探索", level=1)
    doc.add_paragraph("Universal Converter 电子书转换测试第二章正文。")
    doc.save(str(docx_p))

    # 2. HTML 样本
    html_p = d / "article.html"
    html_p.write_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>中文电子书</title></head>"
        "<body><h1>序言</h1><p>这是一篇 HTML 转 EPUB 的真实测试样本。</p></body></html>",
        encoding="utf-8",
    )

    # 3. Markdown 样本
    md_p = d / "guide.md"
    md_p.write_text("# 技术手册\n\n这是 Markdown 转 EPUB 的测试段落。\n", encoding="utf-8")

    # 4. FB2 样本
    fb2_p = d / "story.fb2"
    fb2_p.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
        "<description><title-info><book-title>FB2 科幻短篇</book-title>"
        "<author><first-name>测试</first-name><last-name>作者</last-name></author>"
        "</title-info></description>"
        "<body><section><title><p>第一章</p></title><p>星际航行开始。</p></section></body>"
        "</FictionBook>",
        encoding="utf-8",
    )

    # 5. PDF 样本
    pdf_p = d / "book.pdf"
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_text((72, 72), "Chapter 1: PDF to EPUB Test Content", fontsize=14)
    pdf.save(str(pdf_p))
    pdf.close()

    return {"docx": docx_p, "html": html_p, "md": md_p, "fb2": fb2_p, "pdf": pdf_p}


def test_ebook_conversions_metadata_and_warnings(app_context, sample_ebooks: dict[str, Path]) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("ebook_engine") is None:
        registry.register(EbookEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. DOCX -> EPUB（验证章节与中文元数据）
    res_epub = dispatcher.convert(
        ConversionRequest(
            input_path=sample_ebooks["docx"],
            target_format="epub",
            output_dir=out_dir,
            output_name="novel_book",
            options={"book_title": "中文测试小说", "book_author": "测试作家"},
        )
    )
    assert res_epub.success and res_epub.primary_output is not None
    epub_file = res_epub.primary_output

    meta = EbookEnginePlugin.inspect_ebook(epub_file)
    assert meta["title"] == "中文测试小说"
    assert meta["author"] == "测试作家"
    assert meta["chapter_count"] >= 2
    assert meta["drm_protected"] is False

    # 2. EPUB -> TXT / HTML / DOCX / PDF
    for target in ("txt", "html", "docx", "pdf"):
        res = dispatcher.convert(
            ConversionRequest(
                input_path=epub_file,
                target_format=target,
                output_dir=out_dir,
                output_name=f"from_epub_{target}",
            )
        )
        assert res.success and res.primary_output is not None
        if target == "txt":
            txt = res.primary_output.read_text(encoding="utf-8")
            assert "启程" in txt and "探索" in txt

    # 3. HTML / MD / FB2 -> EPUB
    for src_key in ("html", "md", "fb2"):
        res = dispatcher.convert(
            ConversionRequest(
                input_path=sample_ebooks[src_key],
                target_format="epub",
                output_dir=out_dir,
                output_name=f"from_{src_key}",
            )
        )
        assert res.success and res.primary_output is not None
        assert EbookEnginePlugin.inspect_ebook(res.primary_output)["chapter_count"] >= 1

    # 4. PDF -> EPUB（必须携带排版质量提示）
    res_pdf_epub = dispatcher.convert(
        ConversionRequest(
            input_path=sample_ebooks["pdf"],
            target_format="epub",
            output_dir=out_dir,
            output_name="from_pdf",
        )
    )
    assert res_pdf_epub.success and res_pdf_epub.primary_output is not None
    assert any("固定版面" in w or "排版" in w for w in res_pdf_epub.warnings)


def test_ebook_drm_protection_blocked_and_mobi_notice(app_context, tmp_path: Path) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("ebook_engine") is None:
        registry.register(EbookEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 受 DRM 保护的 EPUB 必须拒绝转换
    drm_epub = tmp_path / "drm_protected.epub"
    with zipfile.ZipFile(drm_epub, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/rights.xml", "<rights><drm>protected</drm></rights>")

    info = EbookEnginePlugin.inspect_ebook(drm_epub)
    assert info["drm_protected"] is True

    with pytest.raises(ConversionError) as exc_info:
        dispatcher.convert(ConversionRequest(input_path=drm_epub, target_format="txt", output_dir=out_dir))
    assert "DRM" in exc_info.value.message

    # MOBI 未安装 Calibre 时明确提示
    fake_mobi = tmp_path / "sample.mobi"
    fake_mobi.write_bytes(b"\x00" * 60 + b"BOOKMOBI" + b"\x00" * 32)
    with pytest.raises(ConversionError) as exc_mobi:
        dispatcher.convert(ConversionRequest(input_path=fake_mobi, target_format="epub", output_dir=out_dir))
    assert "Calibre" in exc_mobi.value.message
