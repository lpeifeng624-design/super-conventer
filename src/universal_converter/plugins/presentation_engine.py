"""PowerPoint 演示文稿转换与高级处理引擎（python-pptx + LibreOffice + PyMuPDF）。

支持格式：PPT, PPTX, PPS, PPSX, ODP, PDF ↔ PPTX, ODP, PDF, PNG, JPG, HTML。
高级处理：PPT 合并、PPT 拆分、指定页导出、PDF→PPTX（可编辑文本框模式 / 页面图片背景模式）、幻灯片信息预览。
"""

from __future__ import annotations

import html as html_mod
import io
import logging
import threading
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image
from pptx import Presentation
from pptx.util import Inches, Pt

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard

from .libreoffice_runner import LibreOfficeRunner
from .pdf_engine import parse_page_spec

logger = logging.getLogger(__name__)


class PresentationEnginePlugin(ConverterPlugin):
    """演示文稿全能转换与高级处理插件。"""

    _INPUTS = frozenset({"ppt", "pptx", "pps", "ppsx", "odp", "pdf"})
    _OUTPUTS = frozenset({"pptx", "odp", "pdf", "png", "jpg", "jpeg", "html"})

    @property
    def plugin_id(self) -> str:
        return "presentation_engine"

    @property
    def display_name(self) -> str:
        return "演示文稿引擎（PPT/PPTX/PPS/ODP/PDF ↔ PNG/JPG/HTML）"

    @property
    def category(self) -> str:
        return "presentation"

    @property
    def priority(self) -> int:
        return 14

    @property
    def supported_input_formats(self) -> set[str]:
        return set(self._INPUTS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(self._OUTPUTS)

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in self._INPUTS or dst not in self._OUTPUTS:
            return False
        if src == "pdf":
            return dst == "pptx"
        needs_lo = not (src == "pptx" and dst in {"pptx", "html"})
        if needs_lo:
            ok, _ = LibreOfficeRunner.is_available()
            return ok
        return True

    def is_available(self) -> tuple[bool, str]:
        lo_ok, lo_msg = LibreOfficeRunner.is_available()
        return True, f"python-pptx + {lo_msg}" if lo_ok else "python-pptx 已就绪（LibreOffice 未安装）"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("pages", "幻灯片页码", "str", "all", "例如 'all' 或 '1,3-5'"),
            ParameterSpec("dpi", "图片渲染 DPI", "int", 150, "PPT 转图片分辨率", 72, 400),
            ParameterSpec(
                "pdf_to_pptx_mode",
                "PDF 转 PPTX 模式",
                "choice",
                "editable",
                "editable 还原可编辑文本框；image_background 逐页高保真背景图（不可编辑）",
                choices=("editable", "image_background"),
            ),
            ParameterSpec(
                "operation",
                "PPT 高级操作",
                "choice",
                "convert",
                choices=("convert", "merge", "split", "extract"),
            ),
        ]

    def get_quality_warnings(
        self, source_format: str, target_format: str, input_path: Path | None = None
    ) -> list[str]:
        src = source_format.lower().lstrip(".")
        dst = target_format.lower().lstrip(".")
        warnings: list[str] = []
        if src in {"ppt", "pptx", "odp"} and dst in {"pdf", "png", "jpg", "jpeg", "html"}:
            warnings.append("目标格式为静态展示，原始幻灯片动画、切换特效及特殊嵌入对象可能无法完整保留。")
        if src == "pdf" and dst == "pptx":
            warnings.append("PDF 转 PPTX 会尽量还原文本与图像；若选择图片背景模式，幻灯片文字将不可直接编辑。")
        return warnings

    @staticmethod
    def inspect_pptx(file_path: Path) -> dict[str, Any]:
        """读取 PPTX 页数、尺寸比例与各页标题摘要。"""
        prs = Presentation(str(file_path))
        titles: list[str] = []
        for idx, slide in enumerate(prs.slides):
            title_text = ""
            if slide.shapes.title and slide.shapes.title.text:
                title_text = slide.shapes.title.text.strip()
            else:
                for shp in slide.shapes:
                    if shp.has_text_frame and shp.text_frame.text.strip():
                        title_text = shp.text_frame.text.strip().splitlines()[0][:60]
                        break
            titles.append(title_text or f"幻灯片 {idx + 1}")

        w_in = round(prs.slide_width / 914400.0, 2)
        h_in = round(prs.slide_height / 914400.0, 2)
        return {
            "filename": file_path.name,
            "slide_count": len(prs.slides),
            "width_inches": w_in,
            "height_inches": h_in,
            "titles": titles,
            "file_size_bytes": file_path.stat().st_size,
        }

    def _pptx_to_images(
        self,
        input_path: Path,
        output_path: Path,
        target_fmt: str,
        options: dict[str, Any],
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        dpi = int(options.get("dpi", 150))
        pages_spec = str(options.get("pages", "all"))
        quality = int(options.get("quality", 90))

        with SecurityGuard.isolated_temp_dir(prefix="uc_ppt_img_") as tmp:
            if progress_callback:
                progress_callback(20, "正在通过 LibreOffice 渲染演示文稿为中间 PDF...")
            mid_pdf = tmp / f"{input_path.stem}.pdf"
            LibreOfficeRunner.convert(input_path, "pdf", mid_pdf, cancel_event=cancel_event)

            doc = pymupdf.open(mid_pdf)
            produced: list[Path] = []
            try:
                indices = parse_page_spec(pages_spec, len(doc))
                for seq, idx in enumerate(indices):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    if progress_callback:
                        progress_callback(
                            45 + int((seq / max(1, len(indices))) * 50),
                            f"正在导出第 {idx + 1} 页幻灯片图片...",
                        )
                    pix = doc[idx].get_pixmap(dpi=dpi, alpha=False)
                    im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    out_file = (
                        output_path
                        if len(indices) == 1
                        else output_path.with_name(f"{output_path.stem}_slide_{idx + 1}.{target_fmt}")
                    )
                    if target_fmt == "png":
                        im.save(out_file, format="PNG", optimize=True)
                    else:
                        im.save(out_file, format="JPEG", quality=quality, optimize=True)
                    produced.append(out_file)
            finally:
                doc.close()
        if progress_callback:
            progress_callback(100, f"已导出 {len(produced)} 张幻灯片图片")
        return produced

    def _pdf_to_pptx(
        self,
        input_path: Path,
        output_path: Path,
        options: dict[str, Any],
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        mode = str(options.get("pdf_to_pptx_mode", "editable")).strip().lower()
        dpi = int(options.get("dpi", 150))
        pages_spec = str(options.get("pages", "all"))

        doc = pymupdf.open(input_path)
        try:
            indices = parse_page_spec(pages_spec, len(doc))
            prs = Presentation()
            first_rect = doc[indices[0]].rect
            prs.slide_width = Inches(first_rect.width / 72.0)
            prs.slide_height = Inches(first_rect.height / 72.0)
            blank_layout = prs.slide_layouts[6]

            for seq, idx in enumerate(indices):
                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()
                if progress_callback:
                    progress_callback(
                        15 + int((seq / max(1, len(indices))) * 80),
                        f"正在转换第 {idx + 1} 页至幻灯片（{mode} 模式）...",
                    )
                page = doc[idx]
                slide = prs.slides.add_slide(blank_layout)

                if mode == "image_background":
                    pix = page.get_pixmap(dpi=dpi, alpha=False)
                    img_stream = io.BytesIO(pix.tobytes("png"))
                    slide.shapes.add_picture(img_stream, 0, 0, width=prs.slide_width, height=prs.slide_height)
                else:
                    # 可编辑模式：按 PDF 原始坐标还原文本框
                    blocks = page.get_text("blocks")
                    for b in blocks:
                        x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], str(b[4]).strip()
                        if not text:
                            continue
                        left = Inches(max(0.0, x0 / 72.0))
                        top = Inches(max(0.0, y0 / 72.0))
                        width = Inches(max(0.5, (x1 - x0) / 72.0))
                        height = Inches(max(0.3, (y1 - y0) / 72.0))
                        tb = slide.shapes.add_textbox(left, top, width, height)
                        tf = tb.text_frame
                        tf.word_wrap = True
                        p = tf.paragraphs[0]
                        p.text = text
                        p.font.size = Pt(12)

            prs.save(str(output_path))
        finally:
            doc.close()

        if progress_callback:
            progress_callback(100, "PDF 转 PPTX 完成")
        return [output_path]

    @staticmethod
    def _pptx_to_html(input_path: Path, output_path: Path) -> list[Path]:
        prs = Presentation(str(input_path))
        slides_html: list[str] = []
        for idx, slide in enumerate(prs.slides, start=1):
            parts: list[str] = [f"<h2>幻灯片 {idx}</h2>"]
            for shp in slide.shapes:
                if shp.has_text_frame:
                    txt = shp.text_frame.text.strip()
                    if txt:
                        parts.append(f"<p>{html_mod.escape(txt).replace(chr(10), '<br/>')}</p>")
                if shp.has_table:
                    rows_html = []
                    for r in shp.table.rows:
                        tds = "".join(f"<td>{html_mod.escape(c.text.strip())}</td>" for c in r.cells)
                        rows_html.append(f"<tr>{tds}</tr>")
                    parts.append(f"<table>{''.join(rows_html)}</table>")
            slides_html.append(f"<section class='slide'>{''.join(parts)}</section>")

        doc_html = (
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            f"<title>{html_mod.escape(input_path.stem)}</title>"
            "<style>body{font-family:sans-serif;background:#f3f3f3;padding:24px;}"
            ".slide{background:#fff;border:1px solid #ddd;border-radius:10px;padding:24px;margin:0 auto 20px;max-width:920px;}"
            "table{border-collapse:collapse;width:100%;margin-top:12px;}td{border:1px solid #bbb;padding:6px 10px;}</style>"
            f"</head><body>{''.join(slides_html)}</body></html>"
        )
        output_path.write_text(doc_html, encoding="utf-8")
        return [output_path]

    @staticmethod
    def _copy_slide_content(src_slide, dst_prs: Presentation) -> None:
        slide = dst_prs.slides.add_slide(dst_prs.slide_layouts[6])
        for shp in src_slide.shapes:
            if shp.has_text_frame:
                tb = slide.shapes.add_textbox(shp.left, shp.top, shp.width, shp.height)
                tf = tb.text_frame
                tf.word_wrap = True
                for p_idx, p in enumerate(shp.text_frame.paragraphs):
                    dst_p = tf.paragraphs[0] if p_idx == 0 else tf.add_paragraph()
                    dst_p.text = p.text
            elif shp.has_table:
                src_tbl = shp.table
                rows, cols = len(src_tbl.rows), len(src_tbl.columns)
                dst_tbl = slide.shapes.add_table(rows, cols, shp.left, shp.top, shp.width, shp.height).table
                for r in range(rows):
                    for c in range(cols):
                        dst_tbl.cell(r, c).text = src_tbl.cell(r, c).text

    def _pptx_operations(self, request: ConversionRequest, output_path: Path, op: str) -> list[Path]:
        if op == "merge":
            inputs = [request.input_path, *request.extra_inputs]
            if len(inputs) < 2:
                raise ConversionError("PPT 合并至少需要 2 个 PPTX 文件。")
            first_prs = Presentation(str(inputs[0]))
            merged = Presentation()
            merged.slide_width = first_prs.slide_width
            merged.slide_height = first_prs.slide_height
            for path in inputs:
                src = Presentation(str(path))
                for slide in src.slides:
                    self._copy_slide_content(slide, merged)
            merged.save(str(output_path))
            return [output_path]

        src = Presentation(str(request.input_path))
        indices = parse_page_spec(str(request.options.get("pages", "all")), len(src.slides))

        if op == "split":
            produced: list[Path] = []
            for idx in indices:
                single = Presentation()
                single.slide_width = src.slide_width
                single.slide_height = src.slide_height
                self._copy_slide_content(src.slides[idx], single)
                part = output_path.with_name(f"{output_path.stem}_slide_{idx + 1}.pptx")
                single.save(str(part))
                produced.append(part)
            return produced

        if op == "extract":
            out_prs = Presentation()
            out_prs.slide_width = src.slide_width
            out_prs.slide_height = src.slide_height
            for idx in indices:
                self._copy_slide_content(src.slides[idx], out_prs)
            out_prs.save(str(output_path))
            return [output_path]

        raise ConversionError(f"不支持的 PPT 操作：{op}")

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        src_fmt = (request.source_format or request.input_path.suffix.lstrip(".")).lower()
        dst_fmt = request.target_format.strip().lower().lstrip(".")
        op = str(request.options.get("operation", "convert")).strip().lower()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if src_fmt == "pptx" and op in {"merge", "split", "extract"}:
            if progress_callback:
                progress_callback(40, f"正在执行 PPT {op} 操作...")
            res = self._pptx_operations(request, output_path, op)
            if progress_callback:
                progress_callback(100, "PPT 操作完成")
            return res

        if src_fmt == "pdf" and dst_fmt == "pptx":
            return self._pdf_to_pptx(request.input_path, output_path, request.options, progress_callback, cancel_event)

        if dst_fmt in {"png", "jpg", "jpeg"}:
            return self._pptx_to_images(
                request.input_path, output_path, dst_fmt, request.options, progress_callback, cancel_event
            )

        if src_fmt == "pptx" and dst_fmt == "html":
            if progress_callback:
                progress_callback(45, "正在将 PPTX 导出为 HTML...")
            res = self._pptx_to_html(request.input_path, output_path)
            if progress_callback:
                progress_callback(100, "PPTX → HTML 完成")
            return res

        # 其余 PPT/PPTX/PPS/PPSX/ODP ↔ PDF/PPTX/ODP 由 LibreOffice 执行
        if progress_callback:
            progress_callback(25, f"正在调用 LibreOffice 执行 {src_fmt.upper()} → {dst_fmt.upper()}...")
        LibreOfficeRunner.convert(request.input_path, dst_fmt, output_path, cancel_event=cancel_event)
        if progress_callback:
            progress_callback(100, f"{src_fmt.upper()} → {dst_fmt.upper()} 完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "pptx":
            prs = Presentation(str(output_path))
            return (len(prs.slides) > 0, f"PPTX 校验通过（{len(prs.slides)} 页）")
        if exp == "pdf":
            with output_path.open("rb") as fh:
                return (fh.read(5).startswith(b"%PDF-"), "PDF 文件头校验")
        if exp in {"png", "jpg", "jpeg"}:
            with Image.open(output_path) as im:
                im.verify()
            return True, "幻灯片图片校验通过"
        return True, f"{exp.upper()} 校验通过"
