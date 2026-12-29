"""PDF 基础处理与格式转换引擎（基于 PyMuPDF + pypdf + pdf2docx + pdfplumber + openpyxl）。

支持：
- PDF 结构识别（原生文本 PDF / 扫描图片 PDF / 混合型 PDF）与元数据读写
- 基础处理：合并、拆分、按页提取、删页、旋转、重排、压缩、AES-256 加密、合法密码解密
- 格式转换：PDF → PNG/JPG/WEBP/TXT/HTML/DOCX/XLSX，TXT → PDF
"""

from __future__ import annotations

import html as html_mod
import io
import logging
import threading
from pathlib import Path
from typing import Any

import openpyxl
import pdfplumber
import pymupdf
from pdf2docx import Converter as Pdf2DocxConverter
from PIL import Image
from pypdf import PdfReader, PdfWriter

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

logger = logging.getLogger(__name__)


def parse_page_spec(spec: str, total_pages: int) -> list[int]:
    """解析 1-based 页码字符串（如 '1,3-5' 或 'all'）为 0-based 去重有序索引列表。"""
    if total_pages <= 0:
        raise SecurityValidationError("PDF 页数为 0，无法处理")
    cleaned = (spec or "all").strip().lower()
    if cleaned in {"", "all", "*"}:
        return list(range(total_pages))

    indices: list[int] = []
    seen: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            bounds = part.split("-", 1)
            try:
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
            except ValueError as exc:
                raise SecurityValidationError(f"非法页码范围：{part!r}") from exc
            if start < 1 or end < start or end > total_pages:
                raise SecurityValidationError(f"页码范围超出文档总页数（1~{total_pages}）：{part}")
            for p in range(start - 1, end):
                if p not in seen:
                    seen.add(p)
                    indices.append(p)
        else:
            try:
                num = int(part)
            except ValueError as exc:
                raise SecurityValidationError(f"非法页码：{part!r}") from exc
            if not 1 <= num <= total_pages:
                raise SecurityValidationError(f"页码超出范围（1~{total_pages}）：{num}")
            idx = num - 1
            if idx not in seen:
                seen.add(idx)
                indices.append(idx)

    if not indices:
        raise SecurityValidationError("未选择任何有效页码")
    return indices


class PdfEnginePlugin(ConverterPlugin):
    """全能本地 PDF 处理与格式转换插件。"""

    @property
    def plugin_id(self) -> str:
        return "pdf_engine"

    @property
    def display_name(self) -> str:
        return "PDF 全能引擎（PyMuPDF / pypdf / pdf2docx / pdfplumber）"

    @property
    def category(self) -> str:
        return "pdf"

    @property
    def priority(self) -> int:
        return 15

    @property
    def supported_input_formats(self) -> set[str]:
        return {"pdf", "txt"}

    @property
    def supported_output_formats(self) -> set[str]:
        return {"pdf", "png", "jpg", "jpeg", "webp", "txt", "html", "docx", "xlsx"}

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src == "txt":
            return dst == "pdf"
        if src == "pdf":
            return dst in self.supported_output_formats
        return False

    def is_available(self) -> tuple[bool, str]:
        return True, "PyMuPDF / pypdf / pdf2docx / pdfplumber 已就绪"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("pages", "页码选择", "str", "all", "例如 'all' 或 '1,3-5'"),
            ParameterSpec("dpi", "渲染 DPI", "int", 150, "PDF 转图片分辨率（72~600）", 72, 600),
            ParameterSpec("quality", "图片压缩质量", "int", 90, "适用于 JPG / WEBP", 1, 100),
            ParameterSpec(
                "operation",
                "PDF 工具操作",
                "choice",
                "convert",
                choices=(
                    "convert",
                    "merge",
                    "split",
                    "extract",
                    "delete",
                    "rotate",
                    "reorder",
                    "compress",
                    "encrypt",
                    "decrypt",
                    "metadata",
                ),
            ),
            ParameterSpec("password", "PDF 密码", "str", "", "打开加密 PDF 或解密时提供"),
        ]

    @staticmethod
    def analyze_pdf(file_path: Path, password: str = "") -> dict[str, Any]:
        """分析 PDF 基础信息、加密状态、元数据，并明确区分原生文本/扫描件/混合型 PDF。"""
        try:
            doc = pymupdf.open(file_path)
        except Exception as exc:
            raise ConversionError(f"无法打开 PDF 文件（可能已损坏）：{exc}") from exc

        try:
            is_encrypted = bool(doc.is_encrypted)
            if is_encrypted:
                if password:
                    if not doc.authenticate(password):
                        raise ConversionError("提供的 PDF 密码不正确，无法解密读取。")
                else:
                    return {
                        "filename": file_path.name,
                        "page_count": 0,
                        "is_encrypted": True,
                        "pdf_type": "encrypted",
                        "pdf_type_label": "加密 PDF（需提供密码）",
                        "metadata": {},
                        "file_size_bytes": file_path.stat().st_size,
                    }

            page_count = len(doc)
            text_pages = 0
            image_only_pages = 0
            sample_limit = min(page_count, 20)

            for i in range(sample_limit):
                page = doc[i]
                txt = page.get_text("text").strip()
                imgs = page.get_images(full=False)
                if len(txt) >= 15:
                    text_pages += 1
                elif imgs:
                    image_only_pages += 1

            if page_count == 0:
                pdf_type, label = "empty", "空白 PDF"
            elif text_pages == sample_limit:
                pdf_type, label = "native_text", "原生文本 PDF"
            elif text_pages == 0 and image_only_pages > 0:
                pdf_type, label = "scanned_image", "扫描图片 PDF（建议使用 OCR）"
            else:
                pdf_type, label = "hybrid", "混合型 PDF（含文本与图片）"

            meta = {k: str(v or "") for k, v in (doc.metadata or {}).items()}
            return {
                "filename": file_path.name,
                "page_count": page_count,
                "is_encrypted": is_encrypted,
                "pdf_type": pdf_type,
                "pdf_type_label": label,
                "metadata": meta,
                "file_size_bytes": file_path.stat().st_size,
            }
        finally:
            doc.close()

    @staticmethod
    def render_page_png_bytes(
        file_path: Path, page_index: int = 0, dpi: int = 96, password: str = ""
    ) -> bytes:
        """渲染 PDF 指定页为 PNG 字节（供 UI 预览与缩略图使用）。"""
        doc = pymupdf.open(file_path)
        try:
            if doc.is_encrypted and password:
                doc.authenticate(password)
            if doc.is_encrypted:
                raise ConversionError("PDF 已加密，无法预览")
            if not 0 <= page_index < len(doc):
                raise ConversionError(f"页码超出范围：{page_index + 1}")
            pix = doc[page_index].get_pixmap(dpi=dpi, alpha=False)
            return pix.tobytes("png")
        finally:
            doc.close()

    def _open_pdf_authenticated(self, file_path: Path, password: str = "") -> pymupdf.Document:
        try:
            doc = pymupdf.open(file_path)
        except Exception as exc:
            raise ConversionError(f"PDF 文件损坏或格式非法（{file_path.name}）：{exc}") from exc
        if doc.is_encrypted:
            if not password or not doc.authenticate(password):
                doc.close()
                raise ConversionError(
                    f"PDF「{file_path.name}」受密码保护，请提供正确的访问密码。"
                )
        return doc

    def _pdf_to_images(
        self,
        request: ConversionRequest,
        output_path: Path,
        target_fmt: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        dpi = int(request.options.get("dpi", 150))
        if not 72 <= dpi <= 600:
            raise SecurityValidationError(f"DPI 必须在 72~600 之间：{dpi}")
        quality = int(request.options.get("quality", 90))
        password = str(request.options.get("password", ""))
        pages_spec = str(request.options.get("pages", "all"))

        doc = self._open_pdf_authenticated(request.input_path, password)
        produced: list[Path] = []
        try:
            page_indices = parse_page_spec(pages_spec, len(doc))
            total = len(page_indices)
            output_path.parent.mkdir(parents=True, exist_ok=True)

            for seq, page_idx in enumerate(page_indices):
                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()
                if progress_callback:
                    progress_callback(
                        15 + int((seq / max(1, total)) * 80),
                        f"正在渲染第 {page_idx + 1} 页（{seq + 1}/{total}）...",
                    )
                pix = doc[page_idx].get_pixmap(dpi=dpi, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

                out_file = (
                    output_path
                    if total == 1
                    else output_path.with_name(f"{output_path.stem}_p{page_idx + 1}.{target_fmt}")
                )
                if target_fmt == "png":
                    img.save(out_file, format="PNG", optimize=True)
                elif target_fmt in {"jpg", "jpeg"}:
                    img.save(out_file, format="JPEG", quality=quality, optimize=True)
                elif target_fmt == "webp":
                    img.save(out_file, format="WEBP", quality=quality, method=4)
                produced.append(out_file)
        finally:
            doc.close()

        if progress_callback:
            progress_callback(100, f"已导出 {len(produced)} 张图片")
        return produced

    def _pdf_to_txt(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        password = str(request.options.get("password", ""))
        pages_spec = str(request.options.get("pages", "all"))
        doc = self._open_pdf_authenticated(request.input_path, password)
        try:
            page_indices = parse_page_spec(pages_spec, len(doc))
            chunks: list[str] = []
            for seq, page_idx in enumerate(page_indices):
                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()
                if progress_callback:
                    progress_callback(15 + int((seq / max(1, len(page_indices))) * 75), f"正在提取第 {page_idx + 1} 页文本...")
                text = doc[page_idx].get_text("text").strip()
                chunks.append(f"=== 第 {page_idx + 1} 页 ===\n{text}")
        finally:
            doc.close()

        content = "\n\n".join(chunks).strip() + "\n"
        output_path.write_text(content, encoding="utf-8")
        if progress_callback:
            progress_callback(100, "PDF 文本提取完成")
        return [output_path]

    def _pdf_to_html(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        password = str(request.options.get("password", ""))
        pages_spec = str(request.options.get("pages", "all"))
        doc = self._open_pdf_authenticated(request.input_path, password)
        try:
            page_indices = parse_page_spec(pages_spec, len(doc))
            sections: list[str] = []
            for seq, page_idx in enumerate(page_indices):
                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()
                if progress_callback:
                    progress_callback(15 + int((seq / max(1, len(page_indices))) * 75), f"正在导出第 {page_idx + 1} 页 HTML...")
                sections.append(f"<section data-page='{page_idx + 1}'>\n{doc[page_idx].get_text('html')}\n</section>")
        finally:
            doc.close()

        doc_html = (
            "<!DOCTYPE html>\n<html lang='zh-CN'>\n<head><meta charset='utf-8'>"
            f"<title>{html_mod.escape(request.input_path.stem)}</title></head>\n<body>\n"
            + "\n<hr/>\n".join(sections)
            + "\n</body>\n</html>\n"
        )
        output_path.write_text(doc_html, encoding="utf-8")
        if progress_callback:
            progress_callback(100, "PDF 转 HTML 完成")
        return [output_path]

    def _pdf_to_docx(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        password = str(request.options.get("password", ""))
        analysis = self.analyze_pdf(request.input_path, password=password)
        if analysis["pdf_type"] == "scanned_image":
            if bool(request.options.get("ocr_fallback", False)):
                from universal_converter.plugins.ocr_engine import OcrEnginePlugin

                if progress_callback:
                    progress_callback(15, "检测到扫描版 PDF，正在自动调用本地 OCR 引擎识别文字...")
                ocr_plugin = OcrEnginePlugin()
                ocr_req = ConversionRequest(
                    input_path=request.input_path,
                    output_dir=output_path.parent,
                    source_format="pdf",
                    target_format="docx",
                    output_name=output_path.stem,
                    options={"ocr_mode": True, **request.options},
                )
                ocr_outputs = ocr_plugin.convert(ocr_req, output_path, progress_callback, cancel_event)
                request.options["_pdf_docx_warnings"] = [
                    "源文件为扫描版 PDF，已通过第二阶段本地 OCR 引擎识别生成 DOCX，可能存在一定排版偏差与识别误差。"
                ]
                return ocr_outputs
            raise ConversionError(
                "检测到此文件为扫描图片 PDF（无原生文本层），直接转 DOCX 无法还原可编辑文字。"
                "请在 PDF 工具箱中使用「OCR 文字识别 → 导出 DOCX」功能，或勾选扫描件自动 OCR 回退。"
            )
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()
        if progress_callback:
            progress_callback(25, "正在通过 pdf2docx 解析排版并生成 DOCX...")

        cv = Pdf2DocxConverter(str(request.input_path), password=password or None)
        try:
            cv.convert(str(output_path))
        except Exception as exc:
            raise ConversionError(f"PDF 转 DOCX 失败：{exc}") from exc
        finally:
            cv.close()

        if progress_callback:
            progress_callback(100, "PDF 转 DOCX 完成")
        return [output_path]

    def _pdf_to_xlsx(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        password = str(request.options.get("password", ""))
        analysis = self.analyze_pdf(request.input_path, password=password)
        if analysis["pdf_type"] == "scanned_image":
            raise ConversionError(
                "检测到此文件为扫描图片 PDF，不含结构化表格层，不能伪装为 Excel 转换。"
            )

        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        table_count = 0

        try:
            with pdfplumber.open(request.input_path, password=password or None) as pdf:
                total = len(pdf.pages)
                for p_idx, page in enumerate(pdf.pages):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    if progress_callback:
                        progress_callback(20 + int((p_idx / max(1, total)) * 70), f"正在提取第 {p_idx + 1} 页表格...")
                    tables = page.extract_tables() or []
                    for t_idx, table in enumerate(tables):
                        if not table:
                            continue
                        table_count += 1
                        ws = wb.create_sheet(title=f"P{p_idx + 1}_Table{t_idx + 1}"[:31])
                        for row in table:
                            ws.append([("" if cell is None else str(cell).strip()) for cell in row])
        except Exception as exc:
            raise ConversionError(f"提取 PDF 表格失败：{exc}") from exc

        if table_count == 0:
            raise ConversionError(
                "未在该 PDF 中检测到可结构化提取的表格数据，为保证数据真实性已中止导出 Excel。"
            )

        wb.save(output_path)
        if progress_callback:
            progress_callback(100, f"成功提取 {table_count} 张表格至 Excel")
        return [output_path]

    def _txt_to_pdf(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
    ) -> list[Path]:
        if progress_callback:
            progress_callback(25, "正在读取文本并排版为 PDF...")
        try:
            raw_text = request.input_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raw_text = request.input_path.read_text(encoding="gbk", errors="replace")

        doc = pymupdf.open()
        margin = 54.0
        page_w, page_h = 595.0, 842.0  # A4
        font_size = 11.0
        line_h = 16.5
        max_lines_per_page = int((page_h - 2 * margin) // line_h)

        # 按宽度折行
        wrapped_lines: list[str] = []
        max_chars = 68
        for para in raw_text.splitlines():
            if not para:
                wrapped_lines.append("")
                continue
            while len(para) > max_chars:
                wrapped_lines.append(para[:max_chars])
                para = para[max_chars:]
            wrapped_lines.append(para)

        if not wrapped_lines:
            wrapped_lines = [""]

        for start in range(0, len(wrapped_lines), max_lines_per_page):
            page = doc.new_page(width=page_w, height=page_h)
            chunk = wrapped_lines[start : start + max_lines_per_page]
            y = margin + font_size
            for line in chunk:
                page.insert_text(
                    (margin, y),
                    line,
                    fontsize=font_size,
                    fontname="china-ss",
                )
                y += line_h

        doc.save(output_path, deflate=True)
        doc.close()
        if progress_callback:
            progress_callback(100, "TXT 转 PDF 完成")
        return [output_path]

    def _pdf_operations(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        op = str(request.options.get("operation", "compress")).strip().lower()
        password = str(request.options.get("password", ""))
        pages_spec = str(request.options.get("pages", "all"))

        if op == "merge":
            inputs = [request.input_path, *request.extra_inputs]
            if len(inputs) < 2:
                raise ConversionError("PDF 合并至少需要 2 个 PDF 文件。")
            merged = pymupdf.open()
            try:
                for idx, p in enumerate(inputs):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    if progress_callback:
                        progress_callback(15 + int((idx / len(inputs)) * 75), f"正在合并第 {idx + 1}/{len(inputs)} 个 PDF...")
                    src_doc = self._open_pdf_authenticated(p, password)
                    try:
                        merged.insert_pdf(src_doc)
                    finally:
                        src_doc.close()
                merged.save(output_path, deflate=True, garbage=3)
            finally:
                merged.close()
            if progress_callback:
                progress_callback(100, f"已合并 {len(inputs)} 个 PDF")
            return [output_path]

        if op == "split":
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            produced: list[Path] = []
            try:
                indices = parse_page_spec(pages_spec, len(src_doc))
                for seq, idx in enumerate(indices):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    if progress_callback:
                        progress_callback(15 + int((seq / len(indices)) * 80), f"正在拆分第 {idx + 1} 页...")
                    single = pymupdf.open()
                    single.insert_pdf(src_doc, from_page=idx, to_page=idx)
                    out_p = output_path.with_name(f"{output_path.stem}_page_{idx + 1}.pdf")
                    single.save(out_p, deflate=True)
                    single.close()
                    produced.append(out_p)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, f"已拆分为 {len(produced)} 个单页 PDF")
            return produced

        if op == "extract":
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                indices = parse_page_spec(pages_spec, len(src_doc))
                out_doc = pymupdf.open()
                for idx in indices:
                    out_doc.insert_pdf(src_doc, from_page=idx, to_page=idx)
                out_doc.save(output_path, deflate=True, garbage=3)
                out_doc.close()
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, f"已提取 {len(indices)} 页")
            return [output_path]

        if op == "delete":
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                to_delete = set(parse_page_spec(pages_spec, len(src_doc)))
                keep = [i for i in range(len(src_doc)) if i not in to_delete]
                if not keep:
                    raise ConversionError("不能删除 PDF 的全部页面，至少需保留 1 页。")
                src_doc.select(keep)
                src_doc.save(output_path, deflate=True, garbage=4)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, f"已删除 {len(to_delete)} 页")
            return [output_path]

        if op == "rotate":
            angle = int(request.options.get("rotate_angle", 90))
            if angle % 90 != 0:
                raise SecurityValidationError("PDF 页面旋转角度必须为 90 的倍数")
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                indices = parse_page_spec(pages_spec, len(src_doc))
                for idx in indices:
                    page = src_doc[idx]
                    page.set_rotation((page.rotation + angle) % 360)
                src_doc.save(output_path, deflate=True)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, f"已旋转 {len(indices)} 页（{angle}°）")
            return [output_path]

        if op == "reorder":
            raw_order = request.options.get("page_order")
            if not isinstance(raw_order, list) or not raw_order:
                raise SecurityValidationError("重排操作必须提供非空的 1-based 页码列表 page_order")
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                total = len(src_doc)
                zero_order = [int(p) - 1 for p in raw_order]
                if any(i < 0 or i >= total for i in zero_order):
                    raise SecurityValidationError(f"重排页码超出范围（1~{total}）")
                src_doc.select(zero_order)
                src_doc.save(output_path, deflate=True, garbage=3)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, "PDF 页面重排完成")
            return [output_path]

        if op == "compress":
            img_quality = int(request.options.get("image_quality", 70))
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                if progress_callback:
                    progress_callback(30, "正在清理冗余对象并压缩嵌入图像...")
                # 适度重压缩超大内嵌位图
                seen_xrefs: set[int] = set()
                for page in src_doc:
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    for img_info in page.get_images(full=True):
                        xref = img_info[0]
                        if xref in seen_xrefs:
                            continue
                        seen_xrefs.add(xref)
                        try:
                            base = src_doc.extract_image(xref)
                            if not base or not base.get("image"):
                                continue
                            with Image.open(io.BytesIO(base["image"])) as pil_img:
                                if pil_img.mode not in {"RGB", "L"}:
                                    pil_img = pil_img.convert("RGB")
                                buf = io.BytesIO()
                                pil_img.save(buf, format="JPEG", quality=img_quality, optimize=True)
                                if len(buf.getvalue()) < len(base["image"]):
                                    page.replace_image(xref, stream=buf.getvalue())
                        except Exception:
                            continue
                src_doc.save(output_path, garbage=4, deflate=True, clean=True)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, "PDF 压缩完成")
            return [output_path]

        if op == "encrypt":
            user_pw = str(request.options.get("user_password", "")).strip()
            owner_pw = str(request.options.get("owner_password", "")).strip() or user_pw
            if not user_pw:
                raise SecurityValidationError("PDF 加密必须提供非空的用户密码 user_password")
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                src_doc.save(
                    output_path,
                    encryption=pymupdf.PDF_ENCRYPT_AES_256,
                    user_pw=user_pw,
                    owner_pw=owner_pw,
                    deflate=True,
                )
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, "PDF AES-256 加密完成")
            return [output_path]

        if op == "decrypt":
            if not password:
                raise SecurityValidationError("PDF 解密必须提供合法访问密码 password")
            src_doc = pymupdf.open(request.input_path)
            try:
                if not src_doc.is_encrypted:
                    raise ConversionError("该 PDF 未加密，无需解密。")
                if not src_doc.authenticate(password):
                    raise ConversionError("密码验证失败，无法解密该 PDF。")
                src_doc.save(
                    output_path,
                    encryption=pymupdf.PDF_ENCRYPT_NONE,
                    deflate=True,
                )
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, "PDF 解密完成")
            return [output_path]

        if op == "metadata":
            src_doc = self._open_pdf_authenticated(request.input_path, password)
            try:
                current = dict(src_doc.metadata or {})
                for key in ("title", "author", "subject", "keywords", "creator"):
                    if key in request.options and request.options[key] is not None:
                        current[key] = str(request.options[key])
                src_doc.set_metadata(current)
                src_doc.save(output_path, deflate=True)
            finally:
                src_doc.close()
            if progress_callback:
                progress_callback(100, "PDF 元数据更新完成")
            return [output_path]

        raise ConversionError(f"不支持的 PDF 操作类型：{op}")

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src_fmt = (request.source_format or request.input_path.suffix.lstrip(".")).lower()
        dst_fmt = request.target_format.strip().lower().lstrip(".")

        if src_fmt == "txt" and dst_fmt == "pdf":
            return self._txt_to_pdf(request, output_path, progress_callback)
        if src_fmt == "pdf":
            if dst_fmt in {"png", "jpg", "jpeg", "webp"}:
                return self._pdf_to_images(request, output_path, dst_fmt, progress_callback, cancel_event)
            if dst_fmt == "txt":
                return self._pdf_to_txt(request, output_path, progress_callback, cancel_event)
            if dst_fmt == "html":
                return self._pdf_to_html(request, output_path, progress_callback, cancel_event)
            if dst_fmt == "docx":
                return self._pdf_to_docx(request, output_path, progress_callback, cancel_event)
            if dst_fmt == "xlsx":
                return self._pdf_to_xlsx(request, output_path, progress_callback, cancel_event)
            if dst_fmt == "pdf":
                return self._pdf_operations(request, output_path, progress_callback, cancel_event)

        raise ConversionError(f"PDF 引擎不支持 {src_fmt.upper()} → {dst_fmt.upper()}")

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "pdf":
            with output_path.open("rb") as fh:
                if not fh.read(5).startswith(b"%PDF-"):
                    return False, "输出不是合法 PDF 文件"
            return True, "PDF 校验通过"
        if exp in {"png", "jpg", "jpeg", "webp"}:
            try:
                with Image.open(output_path) as im:
                    im.verify()
                return True, "图片校验通过"
            except Exception as exc:
                return False, f"导出图片损坏：{exc}"
        if exp in {"txt", "html"}:
            output_path.read_text(encoding="utf-8")
            return True, f"{exp.upper()} 文本校验通过"
        if exp == "docx":
            with output_path.open("rb") as fh:
                if not fh.read(2) == b"PK":
                    return False, "输出 DOCX 文件头无效"
            return True, "DOCX 校验通过"
        if exp == "xlsx":
            wb = openpyxl.load_workbook(output_path, read_only=True)
            sheets = len(wb.sheetnames)
            wb.close()
            if sheets == 0:
                return False, "输出 Excel 无工作表"
            return True, f"XLSX 校验通过（{sheets} 个工作表）"
        return True, "校验通过"
