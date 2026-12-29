"""SVG 矢量图栅格化与转 PDF 插件（基于 CairoSVG + Pillow）。"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any

from PIL import Image

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

_CAIROSVG_AVAILABLE = False
_CAIROSVG_ERROR = ""
try:
    import cairosvg

    _CAIROSVG_AVAILABLE = True
except Exception as exc:
    _CAIROSVG_ERROR = str(exc)


class SvgRasterPlugin(ConverterPlugin):
    """将 SVG 矢量图按指定尺寸与缩放倍率高质量栅格化为 PNG / JPG / WEBP 或转为 PDF。"""

    @property
    def plugin_id(self) -> str:
        return "svg_cairo"

    @property
    def display_name(self) -> str:
        return "CairoSVG 矢量渲染引擎（SVG → PNG/JPG/WEBP/PDF）"

    @property
    def category(self) -> str:
        return "image"

    @property
    def priority(self) -> int:
        return 12

    @property
    def supported_input_formats(self) -> set[str]:
        return {"svg"}

    @property
    def supported_output_formats(self) -> set[str]:
        return {"png", "jpg", "jpeg", "webp", "pdf"}

    def is_available(self) -> tuple[bool, str]:
        if _CAIROSVG_AVAILABLE:
            return True, "CairoSVG 已就绪"
        return False, f"CairoSVG 不可用：{_CAIROSVG_ERROR}"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("scale", "渲染缩放倍率", "float", 1.0, "默认 1.0，支持 0.1~10.0 倍超采样", 0.1, 10.0),
            ParameterSpec("width", "输出宽度 (px)", "int", 0, "0 表示按 SVG 原始宽度", 0, 16384),
            ParameterSpec("height", "输出高度 (px)", "int", 0, "0 表示按 SVG 原始高度", 0, 16384),
            ParameterSpec("quality", "压缩质量 (1-100)", "int", 90, "适用于 JPG / WEBP", 1, 100),
            ParameterSpec("background_color", "背景填充色", "str", "#FFFFFF", "转 JPG 时使用的背景色"),
        ]

    def validate_options(self, options: dict[str, Any]) -> dict[str, Any]:
        scale = float(options.get("scale", 1.0))
        if not 0.1 <= scale <= 10.0:
            raise SecurityValidationError(f"SVG 缩放倍率必须在 0.1~10.0 之间：{scale}")
        width = int(options.get("width", 0))
        height = int(options.get("height", 0))
        if not (0 <= width <= 16384 and 0 <= height <= 16384):
            raise SecurityValidationError("SVG 输出尺寸超出安全上限（0~16384）")
        quality = int(options.get("quality", 90))
        if not 1 <= quality <= 100:
            raise SecurityValidationError("quality 必须在 1~100 之间")
        bg = str(options.get("background_color", "#FFFFFF")).strip().upper()
        return {
            "scale": scale,
            "width": width,
            "height": height,
            "quality": quality,
            "background_color": bg,
        }

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        if not _CAIROSVG_AVAILABLE:
            raise ConversionError(f"SVG 渲染引擎不可用：{_CAIROSVG_ERROR}")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        opts = self.validate_options(request.options)
        target_fmt = request.target_format.strip().lower().lstrip(".")
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if progress_callback:
            progress_callback(20, "正在解析与栅格化 SVG 矢量图...")

        render_kwargs: dict[str, Any] = {"url": str(request.input_path), "scale": opts["scale"]}
        if opts["width"] > 0:
            render_kwargs["output_width"] = opts["width"]
        if opts["height"] > 0:
            render_kwargs["output_height"] = opts["height"]

        try:
            if target_fmt == "pdf":
                cairosvg.svg2pdf(write_to=str(output_path), **render_kwargs)
                if progress_callback:
                    progress_callback(100, "SVG 转 PDF 完成")
                return [output_path]

            png_bytes = cairosvg.svg2png(**render_kwargs)
        except Exception as exc:
            raise ConversionError(f"SVG 渲染失败（{request.input_path.name}）：{exc}") from exc

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if progress_callback:
            progress_callback(70, f"正在编码为 {target_fmt.upper()}...")

        if target_fmt == "png":
            output_path.write_bytes(png_bytes)
        else:
            with Image.open(io.BytesIO(png_bytes)) as img:
                if target_fmt in {"jpg", "jpeg"}:
                    rgba = img.convert("RGBA")
                    bg_hex = opts["background_color"]
                    rgb = (int(bg_hex[1:3], 16), int(bg_hex[3:5], 16), int(bg_hex[5:7], 16))
                    bg = Image.new("RGB", rgba.size, rgb)
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    bg.save(output_path, format="JPEG", quality=opts["quality"], optimize=True)
                elif target_fmt == "webp":
                    img.save(output_path, format="WEBP", quality=opts["quality"], method=4)

        if progress_callback:
            progress_callback(100, "SVG 转换完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "SVG 转换输出文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "pdf":
            with output_path.open("rb") as fh:
                return (fh.read(5).startswith(b"%PDF-"), "PDF 文件头校验")
        expected_pil = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP"}.get(exp)
        try:
            with Image.open(output_path) as im:
                fmt = (im.format or "").upper()
                im.verify()
            if fmt != expected_pil:
                return False, f"格式不匹配：期望 {expected_pil}，实际 {fmt}"
            return True, f"校验通过（{fmt}）"
        except Exception as exc:
            return False, f"输出图片损坏：{exc}"
