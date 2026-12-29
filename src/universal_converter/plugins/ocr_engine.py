"""离线 OCR 文字识别引擎（基于 PaddleOCR PP-OCRv4 ONNX / RapidOCR + PyMuPDF + python-docx）。

支持：
- 图片 OCR（PNG/JPG/WEBP/BMP/TIFF/HEIC/AVIF → TXT / DOCX）
- 扫描版 PDF OCR（PDF → TXT / DOCX / 可搜索 PDF 透明文字层）
- 中文、英文、中英文混合识别，保留页面与空间位置顺序
- 本地模型目录检测、离线运行与逐页进度上报
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

import docx
import numpy as np
import pymupdf
from PIL import Image, ImageOps

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.logging_config import get_app_data_dir
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

logger = logging.getLogger(__name__)

_RAPIDOCR_AVAILABLE = False
_RAPIDOCR_ERROR = ""
try:
    from rapidocr_onnxruntime import RapidOCR

    _RAPIDOCR_AVAILABLE = True
except Exception as exc:
    _RAPIDOCR_ERROR = str(exc)


class OcrEnginePlugin(ConverterPlugin):
    """基于 PaddleOCR PP-OCRv4 (ONNX) 的本地离线 OCR 插件。"""

    _IMAGE_INPUTS = frozenset({"png", "jpg", "jpeg", "webp", "bmp", "tiff", "tif", "heic", "heif", "avif"})

    def __init__(self, model_dir: Path | None = None) -> None:
        self._model_dir = model_dir or (get_app_data_dir() / "models" / "ocr")
        self._model_dir.mkdir(parents=True, exist_ok=True)
        self._engine_lock = threading.Lock()
        self._ocr_instance: Any = None

    @property
    def plugin_id(self) -> str:
        return "ocr_engine"

    @property
    def display_name(self) -> str:
        return "PaddleOCR 离线识别引擎（图片 / 扫描 PDF → TXT / DOCX / 可搜索 PDF）"

    @property
    def category(self) -> str:
        return "ocr"

    @property
    def priority(self) -> int:
        return 25

    @property
    def supported_input_formats(self) -> set[str]:
        return set(self._IMAGE_INPUTS) | {"pdf"}

    @property
    def supported_output_formats(self) -> set[str]:
        return {"txt", "docx", "pdf"}

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        avail, _ = self.is_available()
        if not avail:
            return False
        if src in self._IMAGE_INPUTS:
            return dst in {"txt", "docx"}
        if src == "pdf":
            return dst in {"txt", "docx", "pdf"}
        return False

    def check_model_status(self) -> dict[str, Any]:
        """检查本地模型目录与 RapidOCR 内置 PP-OCRv4 模型就绪状态。"""
        local_onnx = list(self._model_dir.glob("*.onnx"))
        if not _RAPIDOCR_AVAILABLE:
            return {
                "available": False,
                "offline_ready": False,
                "model_dir": str(self._model_dir),
                "local_models": [p.name for p in local_onnx],
                "message": f"未安装 rapidocr-onnxruntime：{_RAPIDOCR_ERROR}（请先安装或下载 OCR 模型）",
            }
        return {
            "available": True,
            "offline_ready": True,
            "model_dir": str(self._model_dir),
            "local_models": [p.name for p in local_onnx] or ["bundled:ch_PP-OCRv4_det/rec/cls"],
            "message": "PaddleOCR PP-OCRv4 ONNX 离线模型已就绪（支持中文、英文、中英混合）",
        }

    def is_available(self) -> tuple[bool, str]:
        status = self.check_model_status()
        return bool(status["available"]), str(status["message"])

    def _get_engine(self) -> Any:
        if not _RAPIDOCR_AVAILABLE:
            raise ConversionError(f"OCR 引擎不可用：{_RAPIDOCR_ERROR}")
        with self._engine_lock:
            if self._ocr_instance is None:
                # 优先检查用户本地模型目录中是否放置了自定义 det/rec/cls ONNX 模型
                det = next(self._model_dir.glob("*det*.onnx"), None)
                rec = next(self._model_dir.glob("*rec*.onnx"), None)
                cls = next(self._model_dir.glob("*cls*.onnx"), None)
                kwargs: dict[str, Any] = {}
                if det and rec:
                    kwargs["det_model_path"] = str(det)
                    kwargs["rec_model_path"] = str(rec)
                    if cls:
                        kwargs["cls_model_path"] = str(cls)
                self._ocr_instance = RapidOCR(**kwargs)
            return self._ocr_instance

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                "ocr_lang",
                "识别语言",
                "choice",
                "ch_en",
                "支持中英文混合、中文、英文",
                choices=("ch_en", "ch", "en"),
            ),
            ParameterSpec("dpi", "PDF 渲染 DPI", "int", 200, "扫描 PDF 转图像识别分辨率", 100, 400),
            ParameterSpec("pages", "识别页码", "str", "all", "例如 'all' 或 '1-3'"),
        ]

    def _recognize_pil_image(self, pil_img: Image.Image) -> list[dict[str, Any]]:
        """对单张 PIL 图像执行 OCR，返回按空间位置排序的文本块列表。"""
        engine = self._get_engine()
        rgb = pil_img.convert("RGB")
        img_np = np.array(rgb)
        try:
            raw_results, _ = engine(img_np)
        except Exception as exc:
            logger.exception("OCR 推理异常")
            raise ConversionError(f"OCR 文字识别失败：{exc}") from exc

        blocks: list[dict[str, Any]] = []
        for item in raw_results or []:
            box, text, score = item[0], str(item[1]).strip(), float(item[2])
            if not text:
                continue
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            blocks.append(
                {
                    "text": text,
                    "score": score,
                    "bbox": (min(xs), min(ys), max(xs), max(ys)),
                }
            )

        # 按行（y 坐标近似分组）再按从左到右排序，保留自然阅读顺序
        blocks.sort(key=lambda b: (round(b["bbox"][1] / 12.0), b["bbox"][0]))
        return blocks

    @staticmethod
    def _write_txt(pages_blocks: list[tuple[int, list[dict[str, Any]]]], output_path: Path) -> None:
        sections: list[str] = []
        for page_num, blocks in pages_blocks:
            lines = [b["text"] for b in blocks]
            body = "\n".join(lines) if lines else "（本页未识别到文字）"
            sections.append(f"=== 第 {page_num} 页 ===\n{body}")
        output_path.write_text("\n\n".join(sections) + "\n", encoding="utf-8")

    @staticmethod
    def _write_docx(
        pages_blocks: list[tuple[int, list[dict[str, Any]]]],
        output_path: Path,
        source_name: str,
    ) -> None:
        wdoc = docx.Document()
        wdoc.add_heading(f"OCR 识别结果：{source_name}", level=1)
        for idx, (page_num, blocks) in enumerate(pages_blocks):
            if idx > 0:
                wdoc.add_page_break()
            wdoc.add_heading(f"第 {page_num} 页", level=2)
            if not blocks:
                wdoc.add_paragraph("（本页未识别到文字）")
            else:
                for b in blocks:
                    wdoc.add_paragraph(b["text"])
        wdoc.save(str(output_path))

    def _build_searchable_pdf(
        self,
        src_pdf_path: Path,
        output_path: Path,
        dpi: int,
        password: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        """对扫描版 PDF 逐页 OCR，并在原图对应坐标处叠加不可见可检索文字层。"""
        doc = pymupdf.open(src_pdf_path)
        try:
            if doc.is_encrypted:
                if not password or not doc.authenticate(password):
                    raise ConversionError("扫描 PDF 已加密，请提供正确密码。")
            total = len(doc)
            for page_idx in range(total):
                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()
                if progress_callback:
                    progress_callback(
                        10 + int((page_idx / max(1, total)) * 85),
                        f"正在生成第 {page_idx + 1}/{total} 页可搜索文字层...",
                    )
                page = doc[page_idx]
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                blocks = self._recognize_pil_image(pil_img)

                scale_x = page.rect.width / max(1, pix.width)
                scale_y = page.rect.height / max(1, pix.height)

                for b in blocks:
                    x0, y0, x1, y1 = b["bbox"]
                    pdf_x = x0 * scale_x
                    pdf_y = y1 * scale_y
                    box_h = max(6.0, (y1 - y0) * scale_y)
                    # render_mode=3 为 PDF 标准不可见可选中文字层
                    page.insert_text(
                        (pdf_x, pdf_y),
                        b["text"],
                        fontsize=min(36.0, box_h * 0.85),
                        fontname="china-ss",
                        render_mode=3,
                    )

            doc.save(output_path, deflate=True, garbage=3)
        finally:
            doc.close()

        if progress_callback:
            progress_callback(100, "可搜索 PDF 生成完成")
        return [output_path]

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src_fmt = (request.source_format or request.input_path.suffix.lstrip(".")).lower()
        dst_fmt = request.target_format.strip().lower().lstrip(".")
        dpi = int(request.options.get("dpi", 200))
        password = str(request.options.get("password", ""))
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if src_fmt == "pdf" and dst_fmt == "pdf":
            return self._build_searchable_pdf(
                request.input_path, output_path, dpi, password, progress_callback, cancel_event
            )

        pages_blocks: list[tuple[int, list[dict[str, Any]]]] = []
        if src_fmt == "pdf":
            doc = pymupdf.open(request.input_path)
            try:
                if doc.is_encrypted:
                    if not password or not doc.authenticate(password):
                        raise ConversionError("PDF 已加密，请提供正确密码后执行 OCR。")
                total = len(doc)
                for page_idx in range(total):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    if progress_callback:
                        progress_callback(
                            10 + int((page_idx / max(1, total)) * 80),
                            f"正在 OCR 识别第 {page_idx + 1}/{total} 页...",
                        )
                    pix = doc[page_idx].get_pixmap(dpi=dpi, alpha=False)
                    pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    blocks = self._recognize_pil_image(pil_img)
                    pages_blocks.append((page_idx + 1, blocks))
            finally:
                doc.close()
        else:
            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()
            if progress_callback:
                progress_callback(25, "正在执行图片 OCR 识别...")
            with Image.open(request.input_path) as opened:
                img = ImageOps.exif_transpose(opened)
                img.load()
            blocks = self._recognize_pil_image(img)
            pages_blocks.append((1, blocks))

        if progress_callback:
            progress_callback(92, f"正在导出 OCR 结果为 {dst_fmt.upper()}...")

        if dst_fmt == "txt":
            self._write_txt(pages_blocks, output_path)
        elif dst_fmt == "docx":
            self._write_docx(pages_blocks, output_path, request.input_path.name)
        else:
            raise ConversionError(f"OCR 引擎不支持导出格式：{dst_fmt.upper()}")

        if progress_callback:
            progress_callback(100, "OCR 识别完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "OCR 输出文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "txt":
            output_path.read_text(encoding="utf-8")
            return True, "OCR TXT 校验通过"
        if exp == "docx":
            with output_path.open("rb") as fh:
                if fh.read(2) != b"PK":
                    return False, "OCR DOCX 文件头无效"
            return True, "OCR DOCX 校验通过"
        if exp == "pdf":
            with output_path.open("rb") as fh:
                if not fh.read(5).startswith(b"%PDF-"):
                    return False, "可搜索 PDF 文件头无效"
            return True, "可搜索 PDF 校验通过"
        return True, "校验通过"
