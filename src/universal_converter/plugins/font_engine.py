"""字体格式解析、信息报告与合法合规转换引擎（基于 fontTools + brotli）。

支持格式：TTF、OTF、WOFF、WOFF2。
核心原则：
1. 严格保留字体 `name` 表中的版权（nameID=0）与许可（nameID=13/14）信息，绝不擅自删除。
2. 明确区分 TrueType 二次曲线（glyf）与 PostScript CFF 三次曲线（CFF/CFF2），绝不通过修改扩展名伪装跨轮廓转换。
3. 检测可变字体（fvar）与彩色字体（COLR/CBDT/sbix/SVG）并如实提示兼容性风险。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from fontTools.ttLib import TTFont

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.models import ConversionRequest
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

FONT_FORMATS = frozenset({"ttf", "otf", "woff", "woff2"})
_COLOR_TABLES = frozenset({"COLR", "CPAL", "CBDT", "CBLC", "sbix", "SVG "})


class FontEnginePlugin(ConverterPlugin):
    """字体格式检测、元数据/字符集报告与 WOFF/WOFF2/TTF/OTF 转换引擎。"""

    @property
    def plugin_id(self) -> str:
        return "font_engine"

    @property
    def display_name(self) -> str:
        return "字体处理引擎（fontTools：TTF / OTF / WOFF / WOFF2）"

    @property
    def plugin_version(self) -> str:
        return "1.0.0"

    @property
    def category(self) -> str:
        return "font"

    @property
    def priority(self) -> int:
        return 15

    @property
    def supported_input_formats(self) -> set[str]:
        return set(FONT_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(FONT_FORMATS)

    @property
    def capabilities(self) -> tuple[str, ...]:
        return ("format_conversion", "font_inspection", "charset_report", "table_validation")

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("fontTools", "brotli")

    @property
    def min_dependency_versions(self) -> dict[str, str]:
        return {"fontTools": "4.50", "brotli": "1.1"}

    @property
    def quality_limits(self) -> str:
        return (
            "字体格式转换不等于渲染与微调（Hinting）完全一致；可变字体、彩色字体及特殊 OpenType 表可能存在兼容性差异；"
            "TTF（glyf 二次曲线）与 OTF（CFF 三次曲线）轮廓数学模型不同，不通过改后缀伪造互转；绝不删除字体版权信息。"
        )

    def is_available(self) -> tuple[bool, str]:
        try:
            import brotli  # noqa: F401
            import fontTools  # noqa: F401
        except ImportError as exc:
            return False, f"缺少字体依赖：{exc}"
        return True, f"fontTools {fontTools.__version__} + brotli 已就绪"

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src == dst or src not in FONT_FORMATS or dst not in FONT_FORMATS:
            return False
        # 不允许直接伪造跨轮廓 TTF <-> OTF
        if {src, dst} == {"ttf", "otf"}:
            return False
        ok, _ = self.is_available()
        return ok

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        warnings = [
            "字体封装转换将完整保留原始版权与许可声明，但不同浏览器的渲染微调（Hinting）可能略有差异。"
        ]
        if input_path and input_path.exists():
            try:
                info = self.inspect_font(input_path)
                if info["is_variable"]:
                    warnings.append("检测到可变字体（fvar 表），部分旧版软件或 Web 环境可能不支持可变轴。")
                if info["is_color_font"]:
                    warnings.append("检测到彩色字体表（COLR/CBDT/sbix/SVG），目标环境兼容性请实际核验。")
            except Exception:
                pass
        return warnings

    @staticmethod
    def _get_name_record(font: TTFont, name_id: int) -> str:
        if "name" not in font:
            return ""
        name_tbl = font["name"]
        # 优先英文/中文 Unicode 平台记录
        for plat_id, enc_id in ((3, 1), (3, 10), (0, 3), (0, 4), (1, 0)):
            rec = name_tbl.getName(name_id, plat_id, enc_id)
            if rec is not None:
                try:
                    val = rec.toUnicode().strip()
                    if val:
                        return val
                except Exception:
                    continue
        for rec in name_tbl.names:
            if rec.nameID == name_id:
                try:
                    val = rec.toUnicode().strip()
                    if val:
                        return val
                except Exception:
                    continue
        return ""

    @classmethod
    def inspect_font(cls, file_path: Path) -> dict[str, Any]:
        """读取字体元数据、轮廓类型、字形与字符集统计、可变/彩色表特征。"""
        try:
            with TTFont(str(file_path)) as font:
                tables = sorted(font.keys())
                has_glyf = "glyf" in font
                has_cff = "CFF " in font or "CFF2" in font
                outline = "TrueType (glyf)" if has_glyf else ("OpenType CFF" if has_cff else "未知")
                flavor = font.flavor or ("ttf" if has_glyf else "otf")

                cmap = font.getBestCmap() or {}
                codepoints = set(cmap.keys())
                scripts: list[str] = []
                if any(0x0041 <= cp <= 0x007A for cp in codepoints):
                    scripts.append("拉丁字母 (Latin)")
                if any(0x4E00 <= cp <= 0x9FFF for cp in codepoints):
                    scripts.append("中日韩汉字 (CJK)")
                if any(0x0400 <= cp <= 0x04FF for cp in codepoints):
                    scripts.append("西里尔文 (Cyrillic)")
                if any(0x0370 <= cp <= 0x03FF for cp in codepoints):
                    scripts.append("希腊文 (Greek)")

                return {
                    "filename": file_path.name,
                    "file_size_bytes": file_path.stat().st_size,
                    "format": str(flavor).upper(),
                    "outline_type": outline,
                    "has_glyf": has_glyf,
                    "has_cff": has_cff,
                    "family_name": cls._get_name_record(font, 1) or file_path.stem,
                    "subfamily": cls._get_name_record(font, 2) or "Regular",
                    "full_name": cls._get_name_record(font, 4) or file_path.stem,
                    "version": cls._get_name_record(font, 5) or "未知",
                    "designer": cls._get_name_record(font, 9) or cls._get_name_record(font, 8) or "未知",
                    "copyright": cls._get_name_record(font, 0) or "未声明",
                    "license": cls._get_name_record(font, 13) or "未声明",
                    "glyph_count": len(font.getGlyphOrder()),
                    "unicode_char_count": len(codepoints),
                    "detected_scripts": scripts,
                    "table_count": len(tables),
                    "tables": tables,
                    "is_variable": "fvar" in font,
                    "is_color_font": any(t in font for t in _COLOR_TABLES),
                }
        except Exception as exc:
            raise ConversionError(f"字体文件解析失败（可能已损坏或非有效 SFNT 字体）：{exc}") from exc

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src = (request.source_format or request.input_path.suffix).strip().lower().lstrip(".")
        dst = request.target_format.strip().lower().lstrip(".")

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if {src, dst} == {"ttf", "otf"}:
            raise ConversionError(
                "TTF（TrueType 二次曲线）与 OTF（PostScript CFF 三次曲线）采用不同轮廓格式，"
                "当前不支持无损互转，绝不通过改后缀伪造转换结果。"
            )

        if progress_callback:
            progress_callback(20, f"正在解析 {src.upper()} 字体表与轮廓结构...")

        try:
            with TTFont(str(request.input_path)) as font:
                has_glyf = "glyf" in font
                has_cff = "CFF " in font or "CFF2" in font

                # 校验解包回 TTF/OTF 时轮廓表必须匹配，防止张冠李戴
                if dst == "ttf" and not has_glyf:
                    raise ConversionError(
                        "该字体内部轮廓为 OpenType CFF（无 glyf 表），不能伪装转换为 TTF，请选择导出为 OTF。"
                    )
                if dst == "otf" and not has_cff:
                    raise ConversionError(
                        "该字体内部轮廓为 TrueType（无 CFF 表），不能伪装转换为 OTF，请选择导出为 TTF。"
                    )

                if dst == "woff":
                    font.flavor = "woff"
                elif dst == "woff2":
                    font.flavor = "woff2"
                elif dst in {"ttf", "otf"}:
                    font.flavor = None
                else:
                    raise ConversionError(f"不支持的目标字体格式：{dst.upper()}")

                if cancel_event and cancel_event.is_set():
                    raise TaskCancelledError()

                if progress_callback:
                    progress_callback(70, f"正在保留版权表并封装为 {dst.upper()}...")

                output_path.parent.mkdir(parents=True, exist_ok=True)
                font.save(str(output_path))
        except ConversionError:
            raise
        except Exception as exc:
            raise ConversionError(f"字体转换失败：{exc}") from exc

        if progress_callback:
            progress_callback(100, "字体转换完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出字体文件不存在或为空"
        try:
            info = self.inspect_font(output_path)
            if info["glyph_count"] <= 0 or info["table_count"] < 4:
                return False, "输出字体缺少必要 SFNT 表或字形数为 0"
            return True, f"字体校验通过（{info['full_name']}, {info['glyph_count']} 字形, {info['table_count']} 表）"
        except Exception as exc:
            return False, f"字体输出校验失败：{exc}"
