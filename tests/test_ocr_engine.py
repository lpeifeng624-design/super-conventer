"""第四模块：离线 OCR 引擎（图片 OCR + 扫描版 PDF OCR + 可搜索 PDF）真实文件测试。"""

from __future__ import annotations

from pathlib import Path

import docx
import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.ocr_engine import OcrEnginePlugin


def _render_text_image(path: Path, lines: list[str]) -> Path:
    """生成清晰的高对比度测试文本图片（支持英文与数字/中文）。"""
    img = Image.new("RGB", (640, 220), "white")
    draw = ImageDraw.Draw(img)
    font = None
    for candidate in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(candidate).exists():
            try:
                font = ImageFont.truetype(candidate, 32)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()

    y = 40
    for line in lines:
        draw.text((36, y), line, fill="black", font=font)
        y += 58
    img.save(path, format="PNG")
    return path


@pytest.fixture()
def ocr_samples(tmp_path: Path) -> dict[str, Path]:
    src = tmp_path / "ocr_samples"
    src.mkdir()

    img_path = _render_text_image(
        src / "invoice_scan.png",
        ["UNIVERSAL CONVERTER", "INVOICE 2026-12-27"],
    )

    # 生成真正的纯扫描图片 PDF（无原生文本层）
    scanned_pdf = src / "scanned_doc.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=400)
    page.insert_image(pymupdf.Rect(20, 20, 575, 240), filename=str(img_path))
    doc.save(scanned_pdf)
    doc.close()

    return {"image": img_path, "scanned_pdf": scanned_pdf}


def test_ocr_model_status_check() -> None:
    plugin = OcrEnginePlugin()
    status = plugin.check_model_status()
    assert status["available"] is True
    assert status["offline_ready"] is True
    assert Path(status["model_dir"]).exists()


def test_image_ocr_to_txt_and_docx(app_context, ocr_samples: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    res_txt = dispatcher.convert(
        ConversionRequest(
            input_path=ocr_samples["image"],
            target_format="txt",
            output_dir=out_dir,
            options={"ocr_lang": "ch_en"},
        )
    )
    assert res_txt.success is True
    txt = res_txt.primary_output.read_text(encoding="utf-8").upper()
    assert "UNIVERSAL" in txt or "CONVERTER" in txt or "2026" in txt

    res_docx = dispatcher.convert(
        ConversionRequest(
            input_path=ocr_samples["image"],
            target_format="docx",
            output_dir=out_dir,
            options={"ocr_lang": "ch_en"},
        )
    )
    assert res_docx.success is True
    wdoc = docx.Document(str(res_docx.primary_output))
    full_text = "\n".join(p.text for p in wdoc.paragraphs).upper()
    assert "UNIVERSAL" in full_text or "CONVERTER" in full_text or "2026" in full_text


def test_scanned_pdf_ocr_txt_docx_and_searchable_pdf(
    app_context, ocr_samples: dict[str, Path]
) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 先确认原扫描 PDF 不含原生文本
    with pymupdf.open(ocr_samples["scanned_pdf"]) as orig:
        assert orig[0].get_text().strip() == ""

    # 1. 扫描 PDF OCR -> TXT
    res_txt = dispatcher.convert(
        ConversionRequest(
            input_path=ocr_samples["scanned_pdf"],
            target_format="txt",
            output_dir=out_dir,
            options={"operation": "ocr", "dpi": 200},
        )
    )
    txt = res_txt.primary_output.read_text(encoding="utf-8").upper()
    assert "UNIVERSAL" in txt or "INVOICE" in txt or "2026" in txt

    # 2. 扫描 PDF OCR -> DOCX
    res_docx = dispatcher.convert(
        ConversionRequest(
            input_path=ocr_samples["scanned_pdf"],
            target_format="docx",
            output_dir=out_dir,
            options={"operation": "ocr", "dpi": 200},
        )
    )
    assert res_docx.primary_output is not None and res_docx.primary_output.exists()

    # 3. 扫描 PDF OCR -> 可搜索 PDF（叠加不可见可选中文字层）
    res_searchable = dispatcher.convert(
        ConversionRequest(
            input_path=ocr_samples["scanned_pdf"],
            target_format="pdf",
            output_dir=out_dir,
            output_name="searchable_out",
            options={"operation": "ocr_searchable", "dpi": 200},
        )
    )
    assert res_searchable.primary_output is not None
    with pymupdf.open(res_searchable.primary_output) as sdoc:
        extracted = sdoc[0].get_text().upper()
        assert "UNIVERSAL" in extracted or "INVOICE" in extracted or "2026" in extracted
