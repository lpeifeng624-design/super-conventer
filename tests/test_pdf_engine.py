"""第三模块：PDF 引擎与 LibreOffice DOCX→PDF 全功能真实文件自动化测试。"""

from __future__ import annotations

from pathlib import Path

import docx
import openpyxl
import pymupdf
import pytest
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.pdf_engine import PdfEnginePlugin


@pytest.fixture()
def sample_pdfs(tmp_path: Path) -> dict[str, Path]:
    src = tmp_path / "pdfs"
    src.mkdir()

    # 1. 原生 3 页文本 PDF
    native_pdf = src / "native_3pages.pdf"
    doc = pymupdf.open()
    for i in range(1, 4):
        page = doc.new_page()
        page.insert_text((72, 90), f"Universal Converter Page {i} - Native Text Content", fontsize=14)
    doc.set_metadata({"title": "Original Title", "author": "QA Bot"})
    doc.save(native_pdf)
    doc.close()

    # 2. 第二个 2 页 PDF（用于合并）
    second_pdf = src / "part2.pdf"
    doc2 = pymupdf.open()
    for i in range(1, 3):
        p = doc2.new_page()
        p.insert_text((72, 90), f"Part Two Page {i}", fontsize=14)
    doc2.save(second_pdf)
    doc2.close()

    # 3. 扫描图片 PDF（无文本层，仅嵌入图片）
    scanned_pdf = src / "scanned_only.pdf"
    img_path = src / "scan_img.png"
    Image.new("RGB", (600, 800), (240, 240, 240)).save(img_path, format="PNG")
    sdoc = pymupdf.open()
    spage = sdoc.new_page(width=595, height=842)
    spage.insert_image(pymupdf.Rect(50, 50, 545, 792), filename=str(img_path))
    sdoc.save(scanned_pdf)
    sdoc.close()

    # 4. 含结构化表格的 PDF（用于 PDF -> XLSX）
    table_pdf = src / "financial_table.pdf"
    rl_doc = SimpleDocTemplate(str(table_pdf), pagesize=A4)
    data = [
        ["Item", "Qty", "Price"],
        ["Widget A", "10", "19.99"],
        ["Widget B", "25", "49.50"],
    ]
    tbl = Table(data)
    tbl.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 1, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ]
        )
    )
    rl_doc.build([tbl])

    # 5. 损坏 PDF
    corrupt_pdf = src / "broken.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.7\nCORRUPT_BINARY_STREAM_INVALID")

    # 6. TXT 文本
    txt_file = src / "notes.txt"
    txt_file.write_text("Universal Converter 测试文本\nSecond line of text.", encoding="utf-8")

    # 7. DOCX 文档
    docx_file = src / "report.docx"
    wdoc = docx.Document()
    wdoc.add_heading("Universal Converter Report", level=1)
    wdoc.add_paragraph("Verified DOCX to PDF conversion via LibreOffice headless.")
    wdoc.save(docx_file)

    return {
        "native": native_pdf,
        "second": second_pdf,
        "scanned": scanned_pdf,
        "table": table_pdf,
        "corrupt": corrupt_pdf,
        "txt": txt_file,
        "docx": docx_file,
    }


def test_pdf_structure_classification(sample_pdfs: dict[str, Path]) -> None:
    native_info = PdfEnginePlugin.analyze_pdf(sample_pdfs["native"])
    assert native_info["pdf_type"] == "native_text"
    assert native_info["page_count"] == 3

    scanned_info = PdfEnginePlugin.analyze_pdf(sample_pdfs["scanned"])
    assert scanned_info["pdf_type"] == "scanned_image"
    assert scanned_info["page_count"] == 1


def test_pdf_basic_operations(app_context, sample_pdfs: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. 合并 (3 + 2 = 5 页)
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            extra_inputs=[sample_pdfs["second"]],
            target_format="pdf",
            output_dir=out_dir,
            output_name="merged",
            options={"operation": "merge"},
        )
    )
    assert res_merge.primary_output is not None
    with pymupdf.open(res_merge.primary_output) as d:
        assert len(d) == 5

    # 2. 拆分 (3 页 -> 3 个单页 PDF)
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="split_out",
            options={"operation": "split", "pages": "all"},
        )
    )
    assert len(res_split.output_files) == 3

    # 3. 提取指定页 (1,3 -> 2 页)
    res_extract = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="extracted",
            options={"operation": "extract", "pages": "1,3"},
        )
    )
    with pymupdf.open(res_extract.primary_output) as d:
        assert len(d) == 2

    # 4. 删除第 2 页 (3 - 1 = 2 页)
    res_del = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="deleted",
            options={"operation": "delete", "pages": "2"},
        )
    )
    with pymupdf.open(res_del.primary_output) as d:
        assert len(d) == 2

    # 5. 旋转第 1 页 90 度
    res_rot = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="rotated",
            options={"operation": "rotate", "pages": "1", "rotate_angle": 90},
        )
    )
    with pymupdf.open(res_rot.primary_output) as d:
        assert d[0].rotation == 90
        assert d[1].rotation == 0

    # 6. 重排页面 [3, 1, 2]
    res_re = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="reordered",
            options={"operation": "reorder", "page_order": [3, 1, 2]},
        )
    )
    with pymupdf.open(res_re.primary_output) as d:
        assert "Page 3" in d[0].get_text()
        assert "Page 1" in d[1].get_text()

    # 7. 压缩
    res_comp = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["scanned"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="compressed",
            options={"operation": "compress", "image_quality": 65},
        )
    )
    assert res_comp.primary_output is not None and res_comp.primary_output.stat().st_size > 0

    # 8. 加密与解密
    res_enc = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="encrypted",
            options={"operation": "encrypt", "user_password": "secret123"},
        )
    )
    enc_path = res_enc.primary_output
    assert enc_path is not None
    assert PdfEnginePlugin.analyze_pdf(enc_path)["is_encrypted"] is True

    # 错误密码必须被拒绝
    with pytest.raises(ConversionError):
        dispatcher.convert(
            ConversionRequest(
                input_path=enc_path,
                target_format="pdf",
                output_dir=out_dir,
                output_name="wrong_dec",
                options={"operation": "decrypt", "password": "wrong"},
            )
        )

    # 正确密码解密成功
    res_dec = dispatcher.convert(
        ConversionRequest(
            input_path=enc_path,
            target_format="pdf",
            output_dir=out_dir,
            output_name="decrypted",
            options={"operation": "decrypt", "password": "secret123"},
        )
    )
    assert PdfEnginePlugin.analyze_pdf(res_dec.primary_output)["is_encrypted"] is False

    # 9. 元数据更新
    res_meta = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="meta_updated",
            options={"operation": "metadata", "title": "New Title 2026", "author": "Architect"},
        )
    )
    meta = PdfEnginePlugin.analyze_pdf(res_meta.primary_output)["metadata"]
    assert meta["title"] == "New Title 2026"
    assert meta["author"] == "Architect"


def test_pdf_format_conversions(app_context, sample_pdfs: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # PDF -> PNG (选 1,3 页，120 DPI)
    res_png = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="png",
            output_dir=out_dir,
            options={"pages": "1,3", "dpi": 120},
        )
    )
    assert len(res_png.output_files) == 2
    with Image.open(res_png.output_files[0]) as im:
        assert im.format == "PNG"

    # PDF -> JPG (全部页)
    res_jpg = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="jpg",
            output_dir=out_dir,
            options={"pages": "all", "dpi": 100, "quality": 85},
        )
    )
    assert len(res_jpg.output_files) == 3

    # PDF -> TXT
    res_txt = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="txt",
            output_dir=out_dir,
        )
    )
    txt_content = res_txt.primary_output.read_text(encoding="utf-8")
    assert "Native Text Content" in txt_content

    # PDF -> HTML
    res_html = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="html",
            output_dir=out_dir,
        )
    )
    assert "<html" in res_html.primary_output.read_text(encoding="utf-8").lower()

    # 原生 PDF -> DOCX 成功
    res_docx = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["native"],
            target_format="docx",
            output_dir=out_dir,
        )
    )
    parsed_docx = docx.Document(str(res_docx.primary_output))
    assert any("Native Text Content" in p.text for p in parsed_docx.paragraphs)

    # 扫描 PDF 直接转 DOCX 必须明确拦截，拒绝伪造
    with pytest.raises(ConversionError, match="扫描图片 PDF"):
        dispatcher.convert(
            ConversionRequest(
                input_path=sample_pdfs["scanned"],
                target_format="docx",
                output_dir=out_dir,
            )
        )

    # 表格型 PDF -> XLSX 成功
    res_xlsx = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["table"],
            target_format="xlsx",
            output_dir=out_dir,
        )
    )
    wb = openpyxl.load_workbook(res_xlsx.primary_output)
    ws = wb.active
    assert ws["A1"].value == "Item"
    assert ws["A2"].value == "Widget A"
    wb.close()

    # TXT -> PDF
    res_txt_pdf = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["txt"],
            target_format="pdf",
            output_dir=out_dir,
        )
    )
    with pymupdf.open(res_txt_pdf.primary_output) as d:
        assert len(d) >= 1

    # DOCX -> PDF (LibreOffice)
    res_doc_pdf = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pdfs["docx"],
            target_format="pdf",
            output_dir=out_dir,
        )
    )
    with pymupdf.open(res_doc_pdf.primary_output) as d:
        assert len(d) >= 1
        assert "Universal Converter Report" in d[0].get_text()


def test_corrupt_pdf_handled_safely(app_context, sample_pdfs: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]
    with pytest.raises(ConversionError):
        dispatcher.convert(
            ConversionRequest(
                input_path=sample_pdfs["corrupt"],
                target_format="txt",
                output_dir=out_dir,
            )
        )
