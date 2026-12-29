"""全能图片转换与高级处理引擎：基于 Pillow + pillow-heif + pillow-avif-plugin + ReportLab。

支持格式：JPG/JPEG, PNG, WEBP, AVIF, BMP, GIF, TIFF/TIF, ICO, HEIC/HEIF 及单图/多图转 PDF。
支持高级处理：压缩控制、尺寸/比例缩放、旋转、翻转、裁剪、DPI 调整、色彩模式转换、
多帧 GIF/多页 TIFF 帧选择与全帧导出、EXIF 自动纠偏及元数据读取。
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

from PIL import ExifTags, Image, ImageOps, ImageSequence, UnidentifiedImageError
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

logger = logging.getLogger(__name__)

# 防范超大解压炸弹（约 1.78 亿像素上限）
Image.MAX_IMAGE_PIXELS = 178_956_970

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# 动态检测 HEIC / AVIF 编解码支持
_HEIF_AVAILABLE = False
try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    _HEIF_AVAILABLE = True
except Exception:
    _HEIF_AVAILABLE = False

_AVIF_AVAILABLE = False
try:
    import pillow_avif  # noqa: F401

    _AVIF_AVAILABLE = True
except Exception:
    _AVIF_AVAILABLE = False

_PIL_FORMAT_MAP: dict[str, str] = {
    "png": "PNG",
    "jpg": "JPEG",
    "jpeg": "JPEG",
    "webp": "WEBP",
    "bmp": "BMP",
    "gif": "GIF",
    "tiff": "TIFF",
    "tif": "TIFF",
    "ico": "ICO",
    "heic": "HEIF",
    "heif": "HEIF",
    "avif": "AVIF",
    "pdf": "PDF",
}

_ALPHA_CAPABLE_FORMATS = frozenset({"png", "webp", "gif", "tiff", "tif", "ico", "avif", "heic", "heif"})


class PillowImagePlugin(ConverterPlugin):
    """全能本地图片转换与高级处理插件。"""

    _BASE_FORMATS = frozenset({"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "tif", "ico"})

    @property
    def plugin_id(self) -> str:
        return "pillow_image"

    @property
    def display_name(self) -> str:
        extras = []
        if _HEIF_AVAILABLE:
            extras.append("HEIC")
        if _AVIF_AVAILABLE:
            extras.append("AVIF")
        extra_str = f"/{'/'.join(extras)}" if extras else ""
        return f"Pillow 图片引擎（PNG/JPG/WEBP/BMP/GIF/TIFF/ICO{extra_str} → PDF）"

    @property
    def category(self) -> str:
        return "image"

    @property
    def priority(self) -> int:
        return 10

    @property
    def supported_input_formats(self) -> set[str]:
        fmts = set(self._BASE_FORMATS)
        if _HEIF_AVAILABLE:
            fmts.update({"heic", "heif"})
        if _AVIF_AVAILABLE:
            fmts.add("avif")
        return fmts

    @property
    def supported_output_formats(self) -> set[str]:
        fmts = set(self._BASE_FORMATS) | {"pdf"}
        if _HEIF_AVAILABLE:
            fmts.update({"heic", "heif"})
        if _AVIF_AVAILABLE:
            fmts.add("avif")
        return fmts

    @staticmethod
    def codec_capabilities() -> dict[str, bool]:
        """返回运行环境编解码器支持状态。"""
        return {
            "heic": _HEIF_AVAILABLE,
            "avif": _AVIF_AVAILABLE,
            "base_raster": True,
        }

    def is_available(self) -> tuple[bool, str]:
        caps = []
        caps.append("HEIC就绪" if _HEIF_AVAILABLE else "HEIC未安装pillow-heif")
        caps.append("AVIF就绪" if _AVIF_AVAILABLE else "AVIF未安装pillow-avif-plugin")
        return True, f"Pillow 已就绪（{', '.join(caps)}）"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("quality", "压缩质量 (1-100)", "int", 90, "适用于 JPG/WEBP/AVIF/HEIC", 1, 100),
            ParameterSpec("png_compress_level", "PNG 压缩等级 (0-9)", "int", 6, "0 无压缩，9 最高压缩", 0, 9),
            ParameterSpec("lossless", "WEBP 无损模式", "bool", False, "仅目标格式为 WEBP 时生效"),
            ParameterSpec("width", "自定义宽度 (px)", "int", 0, "0 表示不指定", 0, 16384),
            ParameterSpec("height", "自定义高度 (px)", "int", 0, "0 表示不指定", 0, 16384),
            ParameterSpec("scale_percent", "缩放比例 (%)", "int", 100, "10~400，100 为原始大小", 10, 400),
            ParameterSpec("keep_aspect_ratio", "保持原始比例", "bool", True, "调整尺寸时是否锁定宽高比"),
            ParameterSpec("max_width", "最大宽度 (px)", "int", 0, "0 为不限制", 0, 16384),
            ParameterSpec("max_height", "最大高度 (px)", "int", 0, "0 为不限制", 0, 16384),
            ParameterSpec("rotate", "旋转角度", "int", 0, "顺时针旋转角度（-360~360）", -360, 360),
            ParameterSpec("flip_horizontal", "水平翻转", "bool", False),
            ParameterSpec("flip_vertical", "垂直翻转", "bool", False),
            ParameterSpec("dpi", "输出 DPI", "int", 0, "0 表示保留原值，常用 72/150/300", 0, 1200),
            ParameterSpec(
                "color_mode",
                "色彩模式",
                "choice",
                "original",
                choices=("original", "RGB", "RGBA", "L", "CMYK"),
            ),
            ParameterSpec("background_color", "透明背景填充色", "str", "#FFFFFF", "转 JPG/BMP 时透明背景合成色"),
            ParameterSpec("frame_index", "GIF/TIFF 帧索引", "int", 0, "从 0 开始选择导出帧", 0, 10000),
            ParameterSpec("export_all_frames", "导出全部帧/多页", "bool", False, "多页 TIFF 或 GIF 拆分为多张图"),
            ParameterSpec("pdf_page_size", "PDF 页面尺寸", "choice", "A4", choices=("A4", "Letter", "original", "custom")),
            ParameterSpec("pdf_margin_mm", "PDF 页边距 (mm)", "float", 10.0, min_value=0.0, max_value=100.0),
        ]

    def validate_options(self, options: dict[str, Any]) -> dict[str, Any]:
        cleaned: dict[str, Any] = {}

        def _int_opt(key: str, default: int, lo: int, hi: int) -> int:
            raw = options.get(key, default)
            try:
                val = int(raw)
            except (TypeError, ValueError) as exc:
                raise SecurityValidationError(f"参数 {key} 必须为整数：{raw!r}") from exc
            if not lo <= val <= hi:
                raise SecurityValidationError(f"参数 {key} 超出安全范围（{lo}~{hi}）：{val}")
            return val

        cleaned["quality"] = _int_opt("quality", 90, 1, 100)
        cleaned["png_compress_level"] = _int_opt("png_compress_level", 6, 0, 9)
        cleaned["lossless"] = bool(options.get("lossless", False))
        cleaned["width"] = _int_opt("width", 0, 0, 16384)
        cleaned["height"] = _int_opt("height", 0, 0, 16384)
        cleaned["scale_percent"] = _int_opt("scale_percent", 100, 10, 400)
        cleaned["keep_aspect_ratio"] = bool(options.get("keep_aspect_ratio", True))
        cleaned["max_width"] = _int_opt("max_width", 0, 0, 16384)
        cleaned["max_height"] = _int_opt("max_height", 0, 0, 16384)
        cleaned["rotate"] = _int_opt("rotate", 0, -360, 360)
        cleaned["flip_horizontal"] = bool(options.get("flip_horizontal", False))
        cleaned["flip_vertical"] = bool(options.get("flip_vertical", False))
        cleaned["dpi"] = _int_opt("dpi", 0, 0, 1200)
        cleaned["frame_index"] = _int_opt("frame_index", 0, 0, 10000)
        cleaned["export_all_frames"] = bool(options.get("export_all_frames", False))

        color_mode = str(options.get("color_mode", "original")).strip()
        if color_mode not in {"original", "RGB", "RGBA", "L", "CMYK"}:
            raise SecurityValidationError(f"不支持的色彩模式：{color_mode!r}")
        cleaned["color_mode"] = color_mode

        bg_color = str(options.get("background_color", "#FFFFFF")).strip()
        if not _HEX_COLOR_RE.match(bg_color):
            raise SecurityValidationError(f"背景色必须为 #RRGGBB 格式：{bg_color!r}")
        cleaned["background_color"] = bg_color.upper()

        crop = options.get("crop")
        if crop is not None:
            if not isinstance(crop, (list, tuple)) or len(crop) != 4:
                raise SecurityValidationError("裁剪参数 crop 必须为 (left, top, right, bottom) 四元组")
            left, top, right, bottom = [int(v) for v in crop]
            if left < 0 or top < 0 or right <= left or bottom <= top:
                raise SecurityValidationError(f"裁剪区域坐标非法：{crop}")
            cleaned["crop"] = (left, top, right, bottom)
        else:
            cleaned["crop"] = None

        page_size = str(options.get("pdf_page_size", "A4")).strip()
        if page_size not in {"A4", "Letter", "original", "custom"}:
            raise SecurityValidationError(f"不支持的 PDF 页面尺寸：{page_size!r}")
        cleaned["pdf_page_size"] = page_size

        try:
            margin_mm = float(options.get("pdf_margin_mm", 10.0))
        except (TypeError, ValueError) as exc:
            raise SecurityValidationError("pdf_margin_mm 必须为数字") from exc
        if not 0.0 <= margin_mm <= 100.0:
            raise SecurityValidationError("pdf_margin_mm 必须在 0~100 mm 之间")
        cleaned["pdf_margin_mm"] = margin_mm

        cleaned["pdf_page_width_mm"] = float(options.get("pdf_page_width_mm", 210.0))
        cleaned["pdf_page_height_mm"] = float(options.get("pdf_page_height_mm", 297.0))
        return cleaned

    @staticmethod
    def inspect_image_metadata(file_path: Path) -> dict[str, Any]:
        """读取图片基础信息与 EXIF 元数据，用于 UI 预览与诊断。"""
        with Image.open(file_path) as img:
            dpi = img.info.get("dpi", (72, 72))
            if isinstance(dpi, (list, tuple)) and len(dpi) >= 2:
                dpi_val = (round(float(dpi[0]), 1), round(float(dpi[1]), 1))
            else:
                dpi_val = (72.0, 72.0)

            exif_summary: dict[str, str] = {}
            try:
                raw_exif = img.getexif()
                if raw_exif:
                    for tag_id, val in list(raw_exif.items())[:12]:
                        tag_name = str(ExifTags.TAGS.get(tag_id, tag_id))
                        exif_summary[tag_name] = str(val)[:80]
            except Exception:
                pass

            return {
                "filename": file_path.name,
                "format": (img.format or "").upper(),
                "width": img.width,
                "height": img.height,
                "mode": img.mode,
                "has_alpha": PillowImagePlugin._image_has_alpha(img),
                "n_frames": getattr(img, "n_frames", 1),
                "dpi": dpi_val,
                "file_size_bytes": file_path.stat().st_size,
                "exif": exif_summary,
            }

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        warnings: list[str] = []
        dst = target_format.strip().lower().lstrip(".")
        if dst in {"jpg", "jpeg", "bmp"} and input_path and input_path.exists():
            try:
                with Image.open(input_path) as img:
                    if self._image_has_alpha(img):
                        warnings.append(
                            f"目标格式 {dst.upper()} 不支持透明通道，已自动将透明区域合成到背景色上。"
                        )
            except Exception:
                pass
        if dst == "ico":
            warnings.append("ICO 图标格式会自动生成标准图标尺寸（最大 256×256）。")
        return warnings

    def detect_format(self, file_path: Path) -> str | None:
        try:
            with Image.open(file_path) as img:
                fmt = (img.format or "").upper()
                reverse = {
                    "PNG": "png",
                    "JPEG": "jpg",
                    "WEBP": "webp",
                    "BMP": "bmp",
                    "GIF": "gif",
                    "TIFF": "tiff",
                    "ICO": "ico",
                    "HEIF": "heic",
                    "AVIF": "avif",
                }
                return reverse.get(fmt)
        except Exception:
            return None

    @staticmethod
    def _image_has_alpha(img: Image.Image) -> bool:
        if img.mode in {"RGBA", "LA", "PA"}:
            return True
        if img.mode == "P" and "transparency" in img.info:
            return True
        return False

    @staticmethod
    def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
        return (
            int(hex_color[1:3], 16),
            int(hex_color[3:5], 16),
            int(hex_color[5:7], 16),
        )

    def _apply_transforms(self, img: Image.Image, opts: dict[str, Any]) -> Image.Image:
        """依次执行裁剪、翻转、旋转、尺寸/比例缩放与色彩模式转换。"""
        out = img

        # 1. 裁剪
        if opts["crop"] is not None:
            l, t, r, b = opts["crop"]
            r = min(r, out.width)
            b = min(b, out.height)
            if r > l and b > t:
                out = out.crop((l, t, r, b))

        # 2. 翻转
        if opts["flip_horizontal"]:
            out = ImageOps.mirror(out)
        if opts["flip_vertical"]:
            out = ImageOps.flip(out)

        # 3. 旋转（Pillow rotate 为逆时针，故取负值实现顺时针直觉）
        if opts["rotate"] % 360 != 0:
            out = out.rotate(-opts["rotate"], expand=True, resample=Image.Resampling.BICUBIC)

        # 4. 缩放比例
        if opts["scale_percent"] != 100:
            ratio = opts["scale_percent"] / 100.0
            nw = max(1, int(round(out.width * ratio)))
            nh = max(1, int(round(out.height * ratio)))
            out = out.resize((nw, nh), Image.Resampling.LANCZOS)

        # 5. 自定义宽高
        req_w, req_h = opts["width"], opts["height"]
        if req_w > 0 or req_h > 0:
            if opts["keep_aspect_ratio"]:
                if req_w > 0 and req_h > 0:
                    out = out.copy()
                    out.thumbnail((req_w, req_h), Image.Resampling.LANCZOS)
                elif req_w > 0:
                    nh = max(1, int(round(out.height * (req_w / out.width))))
                    out = out.resize((req_w, nh), Image.Resampling.LANCZOS)
                else:
                    nw = max(1, int(round(out.width * (req_h / out.height))))
                    out = out.resize((nw, req_h), Image.Resampling.LANCZOS)
            else:
                nw = req_w if req_w > 0 else out.width
                nh = req_h if req_h > 0 else out.height
                out = out.resize((nw, nh), Image.Resampling.LANCZOS)

        # 6. 最大宽高限制（仅缩小不放大）
        max_w, max_h = opts["max_width"], opts["max_height"]
        if max_w > 0 or max_h > 0:
            tw = max_w if max_w > 0 else out.width
            th = max_h if max_h > 0 else out.height
            if out.width > tw or out.height > th:
                out = out.copy()
                out.thumbnail((tw, th), Image.Resampling.LANCZOS)

        # 7. 用户指定色彩模式
        if opts["color_mode"] != "original" and out.mode != opts["color_mode"]:
            out = out.convert(opts["color_mode"])

        return out

    def _prepare_mode_for_target(
        self, img: Image.Image, target_fmt: str, bg_hex: str
    ) -> Image.Image:
        if target_fmt in {"jpg", "jpeg", "bmp", "pdf"}:
            if self._image_has_alpha(img):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, self._hex_to_rgb(bg_hex))
                bg.paste(rgba, mask=rgba.getchannel("A"))
                return bg
            if img.mode not in {"RGB", "L"}:
                return img.convert("RGB")
            return img

        if target_fmt in _ALPHA_CAPABLE_FORMATS:
            if self._image_has_alpha(img) and img.mode != "RGBA":
                return img.convert("RGBA")
            if img.mode not in {"RGB", "RGBA", "L", "LA", "CMYK"}:
                return img.convert("RGB")
        return img

    def _save_single_image(
        self, img: Image.Image, out_path: Path, target_fmt: str, opts: dict[str, Any]
    ) -> None:
        pil_fmt = _PIL_FORMAT_MAP[target_fmt]
        prepared = self._prepare_mode_for_target(img, target_fmt, opts["background_color"])
        save_kwargs: dict[str, Any] = {}

        if opts["dpi"] > 0:
            save_kwargs["dpi"] = (opts["dpi"], opts["dpi"])

        if pil_fmt == "JPEG":
            if prepared.mode != "RGB":
                prepared = prepared.convert("RGB")
            save_kwargs["quality"] = opts["quality"]
            save_kwargs["optimize"] = True
            save_kwargs["subsampling"] = 0 if opts["quality"] >= 90 else 2
        elif pil_fmt == "PNG":
            save_kwargs["optimize"] = True
            save_kwargs["compress_level"] = opts["png_compress_level"]
        elif pil_fmt == "WEBP":
            save_kwargs["quality"] = opts["quality"]
            save_kwargs["lossless"] = opts["lossless"]
            save_kwargs["method"] = 4
        elif pil_fmt in {"AVIF", "HEIF"}:
            save_kwargs["quality"] = opts["quality"]
        elif pil_fmt == "ICO":
            max_side = min(256, max(prepared.width, prepared.height))
            if prepared.width > 256 or prepared.height > 256:
                prepared = prepared.copy()
                prepared.thumbnail((256, 256), Image.Resampling.LANCZOS)
            sizes = [(s, s) for s in (256, 128, 64, 48, 32, 16) if s <= max_side] or [(32, 32)]
            save_kwargs["sizes"] = sizes
        elif pil_fmt == "GIF":
            if self._image_has_alpha(prepared):
                rgba = prepared.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (*self._hex_to_rgb(opts["background_color"]), 255))
                prepared = Image.alpha_composite(bg, rgba).convert("RGB")
            elif prepared.mode != "RGB":
                prepared = prepared.convert("RGB")
            prepared = prepared.quantize(colors=256, method=Image.Quantize.MEDIANCUT)
        elif pil_fmt == "TIFF":
            save_kwargs["compression"] = "tiff_lzw"

        out_path.parent.mkdir(parents=True, exist_ok=True)
        prepared.save(out_path, format=pil_fmt, **save_kwargs)

    def _convert_images_to_pdf(
        self,
        image_paths: list[Path],
        output_path: Path,
        opts: dict[str, Any],
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        """单张或多张图片合并为高质量居中排版 PDF（支持 A4 / Letter / 原始尺寸 / 自定义边距）。"""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        c = rl_canvas.Canvas(str(output_path))
        margin_pt = opts["pdf_margin_mm"] * mm
        total = len(image_paths)

        for idx, img_path in enumerate(image_paths):
            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()
            if progress_callback:
                progress_callback(15 + int((idx / max(1, total)) * 75), f"正在合成第 {idx + 1}/{total} 张图片到 PDF...")

            try:
                with Image.open(img_path) as opened:
                    img = ImageOps.exif_transpose(opened)
                    img.load()
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
                raise ConversionError(f"无法读取图片 {img_path.name}：{exc}") from exc

            img = self._apply_transforms(img, opts)
            img = self._prepare_mode_for_target(img, "pdf", opts["background_color"])

            dpi_val = opts["dpi"] if opts["dpi"] > 0 else 96
            if opts["pdf_page_size"] == "A4":
                page_w, page_h = A4
            elif opts["pdf_page_size"] == "Letter":
                page_w, page_h = LETTER
            elif opts["pdf_page_size"] == "custom":
                page_w = max(50.0, opts["pdf_page_width_mm"] * mm)
                page_h = max(50.0, opts["pdf_page_height_mm"] * mm)
            else:
                page_w = img.width * (72.0 / dpi_val) + 2 * margin_pt
                page_h = img.height * (72.0 / dpi_val) + 2 * margin_pt

            c.setPageSize((page_w, page_h))
            avail_w = max(10.0, page_w - 2 * margin_pt)
            avail_h = max(10.0, page_h - 2 * margin_pt)

            scale = min(avail_w / img.width, avail_h / img.height)
            draw_w = img.width * scale
            draw_h = img.height * scale
            x = (page_w - draw_w) / 2.0
            y = (page_h - draw_h) / 2.0

            c.drawImage(ImageReader(img), x, y, width=draw_w, height=draw_h, preserveAspectRatio=True)
            c.showPage()

        c.save()
        if progress_callback:
            progress_callback(100, "图片转 PDF 完成")
        return [output_path]

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        def emit(pct: int, msg: str) -> None:
            if progress_callback:
                progress_callback(pct, msg)

        def check_cancel() -> None:
            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()

        target_fmt = request.target_format.strip().lower().lstrip(".")
        if target_fmt not in self.supported_output_formats:
            raise ConversionError(f"当前运行环境不支持输出图片格式：{target_fmt.upper()}")

        opts = self.validate_options(request.options)
        check_cancel()

        # 图片转 PDF（支持单图或多图合并）
        if target_fmt == "pdf":
            all_inputs = [request.input_path, *request.extra_inputs]
            return self._convert_images_to_pdf(all_inputs, output_path, opts, progress_callback, cancel_event)

        emit(15, "正在读取源图像...")
        try:
            with Image.open(request.input_path) as opened:
                n_frames = getattr(opened, "n_frames", 1)
                if n_frames > 1 and opts["export_all_frames"]:
                    frames: list[Image.Image] = []
                    for frame in ImageSequence.Iterator(opened):
                        check_cancel()
                        f_copy = ImageOps.exif_transpose(frame.copy())
                        frames.append(f_copy)
                else:
                    frame_idx = min(opts["frame_index"], max(0, n_frames - 1))
                    if n_frames > 1:
                        opened.seek(frame_idx)
                    single = ImageOps.exif_transpose(opened.copy())
                    single.load()
                    frames = [single]
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise ConversionError(f"无法读取或解析源图像（{request.input_path.name}）：{exc}") from exc

        check_cancel()
        produced: list[Path] = []
        total_frames = len(frames)

        for idx, frame_img in enumerate(frames):
            check_cancel()
            emit(30 + int((idx / max(1, total_frames)) * 55), f"正在处理与编码第 {idx + 1}/{total_frames} 帧...")
            transformed = self._apply_transforms(frame_img, opts)
            frame_out = (
                output_path
                if total_frames == 1
                else output_path.with_name(f"{output_path.stem}_frame_{idx + 1}.{target_fmt}")
            )
            try:
                self._save_single_image(transformed, frame_out, target_fmt, opts)
            except OSError as exc:
                raise ConversionError(f"保存 {target_fmt.upper()} 图像失败：{exc}") from exc
            produced.append(frame_out)

        emit(100, "图片转换完成")
        return produced

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists():
            return False, "输出文件不存在"
        if output_path.stat().st_size == 0:
            return False, "输出文件为空（0 字节）"

        exp = expected_format.strip().lower().lstrip(".")
        if exp == "pdf":
            with output_path.open("rb") as fh:
                if not fh.read(5).startswith(b"%PDF-"):
                    return False, "输出文件不是有效的 PDF 文件头"
            return True, "PDF 校验通过"

        expected_pil = _PIL_FORMAT_MAP.get(exp)
        if not expected_pil:
            return False, f"未知的预期图片格式：{expected_format}"

        try:
            with Image.open(output_path) as check_img:
                actual_format = (check_img.format or "").upper()
                width, height = check_img.size
                check_img.verify()
        except Exception as exc:
            return False, f"输出图片损坏或无法解码：{exc}"

        if actual_format != expected_pil:
            return False, f"真实格式不匹配：期望 {expected_pil}，实际为 {actual_format}"
        if width <= 0 or height <= 0:
            return False, f"输出图片尺寸非法：{width}x{height}"
        return True, f"校验通过（{actual_format}, {width}x{height}）"
