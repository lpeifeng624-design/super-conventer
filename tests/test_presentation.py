"""第三阶段：演示文稿转换引擎真实文件自动化测试。"""

from __future__ import annotations

from pathlib import Path

import pymupdf
from pptx import Presentation

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.presentation_engine import PresentationEnginePlugin


def _build_sample_pptx(path: Path, slide_titles: list[str] | None = None) -> Path:
    prs = Presentation()
    titles = slide_titles or ["第一页：项目愿景", "第二页：架构设计", "第三页：交付计划"]
    for idx, title in enumerate(titles, start=1):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = f"这是第 {idx} 页的正文要点内容。"
    prs.save(path)
    return path


def test_pptx_to_pdf_images_html_odp_and_pdf_to_pptx(dispatcher, tmp_path: Path) -> None:
    src = _build_sample_pptx(tmp_path / "deck.pptx")
    out_dir = tmp_path / "out"

    # 检查 PPTX 元信息
    info = PresentationEnginePlugin.inspect_pptx(src)
    assert info["slide_count"] == 3
    assert "项目愿景" in info["titles"][0]

    # PPTX -> PDF
    res_pdf = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="pdf"))
    assert res_pdf.success and res_pdf.primary_output
    with pymupdf.open(res_pdf.primary_output) as pdf:
        assert len(pdf) == 3

    # PPTX -> PNG (指定前两页)
    res_png = dispatcher.convert(
        ConversionRequest(
            input_path=src,
            output_dir=out_dir / "pngs",
            target_format="png",
            options={"pages": "1-2", "dpi": 120},
        )
    )
    assert res_png.success and len(res_png.output_files) == 2

    # PPTX -> JPG
    res_jpg = dispatcher.convert(
        ConversionRequest(
            input_path=src,
            output_dir=out_dir / "jpgs",
            target_format="jpg",
            options={"pages": "1", "dpi": 120, "quality": 85},
        )
    )
    assert res_jpg.success and len(res_jpg.output_files) == 1

    # PPTX -> HTML
    res_html = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="html"))
    assert res_html.success and res_html.primary_output
    html_text = res_html.primary_output.read_text(encoding="utf-8")
    assert "第一页：项目愿景" in html_text and "第三页：交付计划" in html_text

    # PPTX -> ODP -> PPTX
    res_odp = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="odp"))
    assert res_odp.success and res_odp.primary_output
    res_odp_back = dispatcher.convert(
        ConversionRequest(
            input_path=res_odp.primary_output,
            output_dir=out_dir,
            target_format="pptx",
            output_name="from_odp.pptx",
        )
    )
    assert res_odp_back.success and res_odp_back.primary_output
    assert len(Presentation(res_odp_back.primary_output).slides) == 3

    # PDF -> PPTX (editable 模式 + image_background 模式)
    res_p2p_edit = dispatcher.convert(
        ConversionRequest(
            input_path=res_pdf.primary_output,
            output_dir=out_dir,
            target_format="pptx",
            output_name="pdf_editable.pptx",
            options={"pdf_to_pptx_mode": "editable"},
        )
    )
    assert res_p2p_edit.success and res_p2p_edit.primary_output
    assert len(Presentation(res_p2p_edit.primary_output).slides) == 3
    assert any("排版" in w or "位置" in w or "还原" in w for w in res_p2p_edit.warnings)

    res_p2p_bg = dispatcher.convert(
        ConversionRequest(
            input_path=res_pdf.primary_output,
            output_dir=out_dir,
            target_format="pptx",
            output_name="pdf_bg.pptx",
            options={"pdf_to_pptx_mode": "image_background", "dpi": 120},
        )
    )
    assert res_p2p_bg.success and res_p2p_bg.primary_output
    assert len(Presentation(res_p2p_bg.primary_output).slides) == 3


def test_pptx_merge_split_and_extract(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    d1 = _build_sample_pptx(tmp_path / "d1.pptx", ["封面 A", "内容 A"])
    d2 = _build_sample_pptx(tmp_path / "d2.pptx", ["内容 B"])

    # 合并 PPTX
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=d1,
            extra_inputs=[d2],
            output_dir=out_dir,
            target_format="pptx",
            output_name="merged.pptx",
            options={"operation": "merge"},
        )
    )
    assert res_merge.success and res_merge.primary_output
    assert len(Presentation(res_merge.primary_output).slides) == 3

    # 拆分 PPTX
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=res_merge.primary_output,
            output_dir=out_dir / "split",
            target_format="pptx",
            options={"operation": "split"},
        )
    )
    assert res_split.success and len(res_split.output_files) == 3

    # 提取指定页
    res_extract = dispatcher.convert(
        ConversionRequest(
            input_path=res_merge.primary_output,
            output_dir=out_dir,
            target_format="pptx",
            output_name="extracted.pptx",
            options={"operation": "extract", "pages": "1,3"},
        )
    )
    assert res_extract.success and res_extract.primary_output
    assert len(Presentation(res_extract.primary_output).slides) == 2
