"""第三阶段：Word 文档转换引擎真实文件自动化测试。"""

from __future__ import annotations

import io
from pathlib import Path

import docx
import pymupdf
from PIL import Image

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.word_engine import WordDocumentPlugin


def _build_rich_docx(path: Path) -> Path:
    """构建包含标题、加粗斜体、表格、内嵌图片的真实 DOCX 样本。"""
    doc = docx.Document()
    doc.core_properties.title = "Universal Converter 测试文档"
    doc.core_properties.author = "Architect"
    doc.add_heading("第一章 项目概述", level=1)
    p = doc.add_paragraph("这是一段包含 ")
    r1 = p.add_run("加粗关键字")
    r1.bold = True
    p.add_run(" 与 ")
    r2 = p.add_run("斜体说明")
    r2.italic = True
    p.add_run(" 的正文内容。")

    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "模块"
    table.cell(0, 1).text = "状态"
    table.cell(1, 0).text = "Word引擎"
    table.cell(1, 1).text = "已就绪"

    img_buf = io.BytesIO()
    Image.new("RGB", (64, 48), color=(30, 120, 210)).save(img_buf, format="PNG")
    img_buf.seek(0)
    doc.add_picture(img_buf)

    doc.add_heading("第二章 详细说明", level=1)
    doc.add_paragraph("第二章节的正文段落，用于验证文档拆分与合并。")
    doc.save(path)
    return path


def test_docx_to_pdf_txt_html_md_odt_rtf(dispatcher, tmp_path: Path) -> None:
    src = _build_rich_docx(tmp_path / "sample.docx")
    out_dir = tmp_path / "out"

    # DOCX -> PDF
    res_pdf = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="pdf"))
    assert res_pdf.success and res_pdf.primary_output and res_pdf.primary_output.exists()
    with pymupdf.open(res_pdf.primary_output) as pdf:
        assert len(pdf) >= 1
        assert "项目概述" in pdf[0].get_text("text")

    # DOCX -> TXT
    res_txt = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="txt"))
    assert res_txt.success and res_txt.primary_output
    txt_content = res_txt.primary_output.read_text(encoding="utf-8")
    assert "第一章 项目概述" in txt_content and "Word引擎" in txt_content

    # DOCX -> HTML
    res_html = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="html"))
    assert res_html.success and res_html.primary_output
    assert "项目概述" in res_html.primary_output.read_text(encoding="utf-8", errors="ignore")

    # DOCX -> MD
    res_md = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="md"))
    assert res_md.success and res_md.primary_output
    md_content = res_md.primary_output.read_text(encoding="utf-8")
    assert "# 第一章 项目概述" in md_content

    # DOCX -> ODT -> DOCX
    res_odt = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="odt"))
    assert res_odt.success and res_odt.primary_output and res_odt.primary_output.stat().st_size > 100
    res_odt_back = dispatcher.convert(
        ConversionRequest(input_path=res_odt.primary_output, output_dir=out_dir, target_format="docx", output_name="from_odt.docx")
    )
    assert res_odt_back.success and res_odt_back.primary_output
    back_doc = docx.Document(res_odt_back.primary_output)
    assert any("项目概述" in p.text for p in back_doc.paragraphs)

    # DOCX -> RTF -> DOCX
    res_rtf = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="rtf"))
    assert res_rtf.success and res_rtf.primary_output and res_rtf.primary_output.stat().st_size > 50
    res_rtf_back = dispatcher.convert(
        ConversionRequest(input_path=res_rtf.primary_output, output_dir=out_dir, target_format="docx", output_name="from_rtf.docx")
    )
    assert res_rtf_back.success and res_rtf_back.primary_output


def test_md_html_txt_to_docx_and_html_sanitization(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    # MD -> DOCX & MD -> PDF
    md_file = tmp_path / "notes.md"
    md_file.write_text("# 产品规划\n\n- 特性一\n- 特性二\n\n**重点内容**说明。\n", encoding="utf-8")
    res_md_docx = dispatcher.convert(ConversionRequest(input_path=md_file, output_dir=out_dir, target_format="docx"))
    assert res_md_docx.success and res_md_docx.primary_output
    d1 = docx.Document(res_md_docx.primary_output)
    assert any("产品规划" in p.text for p in d1.paragraphs)

    res_md_pdf = dispatcher.convert(ConversionRequest(input_path=md_file, output_dir=out_dir, target_format="pdf"))
    assert res_md_pdf.success and res_md_pdf.primary_output

    # HTML -> DOCX & HTML -> PDF (含 script 净化验证)
    html_file = tmp_path / "page.html"
    html_file.write_text(
        "<html><body><h1>安全标题</h1><script>alert('xss')</script><p onclick='evil()'>安全正文</p></body></html>",
        encoding="utf-8",
    )
    res_h_docx = dispatcher.convert(ConversionRequest(input_path=html_file, output_dir=out_dir, target_format="docx"))
    assert res_h_docx.success and res_h_docx.primary_output
    d2 = docx.Document(res_h_docx.primary_output)
    full_text = "\n".join(p.text for p in d2.paragraphs)
    assert "安全标题" in full_text and "安全正文" in full_text
    assert "alert('xss')" not in full_text

    res_h_pdf = dispatcher.convert(ConversionRequest(input_path=html_file, output_dir=out_dir, target_format="pdf"))
    assert res_h_pdf.success and res_h_pdf.primary_output

    # TXT (GBK 编码) -> DOCX
    txt_file = tmp_path / "gbk_note.txt"
    txt_file.write_bytes("中文 GBK 编码段落第一行\n第二行正文".encode("gbk"))
    res_t_docx = dispatcher.convert(ConversionRequest(input_path=txt_file, output_dir=out_dir, target_format="docx"))
    assert res_t_docx.success and res_t_docx.primary_output
    d3 = docx.Document(res_t_docx.primary_output)
    assert any("中文 GBK 编码" in p.text for p in d3.paragraphs)


def test_word_advanced_merge_split_extract_images_and_metadata(dispatcher, tmp_path: Path) -> None:
    doc1 = _build_rich_docx(tmp_path / "part1.docx")
    doc2 = tmp_path / "part2.docx"
    d2 = docx.Document()
    d2.add_heading("附录内容", level=1)
    d2.add_paragraph("这是第二份文档的独有段落。")
    d2.save(doc2)
    out_dir = tmp_path / "out"

    # 元数据与字数统计
    meta = WordDocumentPlugin.inspect_docx_metadata(doc1)
    assert meta["title"] == "Universal Converter 测试文档"
    assert meta["table_count"] == 1
    assert meta["image_count"] == 1
    assert meta["word_count"] > 10

    # 合并 DOCX
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=doc1,
            extra_inputs=[doc2],
            output_dir=out_dir,
            target_format="docx",
            output_name="merged.docx",
            options={"operation": "merge"},
        )
    )
    assert res_merge.success and res_merge.primary_output
    merged = docx.Document(res_merge.primary_output)
    merged_text = "\n".join(p.text for p in merged.paragraphs)
    assert "第一章 项目概述" in merged_text and "第二份文档的独有段落" in merged_text

    # 拆分 DOCX（按一级标题拆为 2 份）
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=doc1,
            output_dir=out_dir / "split",
            target_format="docx",
            options={"operation": "split"},
        )
    )
    assert res_split.success and len(res_split.output_files) == 2

    # 提取内嵌图片
    res_imgs = dispatcher.convert(
        ConversionRequest(
            input_path=doc1,
            output_dir=out_dir / "imgs",
            target_format="docx",
            options={"operation": "extract_images"},
        )
    )
    assert res_imgs.success and len(res_imgs.output_files) == 1
    assert res_imgs.output_files[0].exists()
