"""第五阶段字体格式解析与转换引擎真实文件自动化测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from universal_converter.core.exceptions import ConversionError, UnsupportedConversionError
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.font_engine import FontEnginePlugin


def _find_system_ttf() -> Path | None:
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if root.exists():
            for p in sorted(root.rglob("*.ttf")):
                if p.is_file() and 10_000 < p.stat().st_size < 2_000_000:
                    try:
                        info = FontEnginePlugin.inspect_font(p)
                        if info["has_glyf"] and not info["is_color_font"]:
                            return p
                    except Exception:
                        continue
    return None


@pytest.fixture(scope="module")
def real_ttf() -> Path:
    found = _find_system_ttf()
    if found is None:
        pytest.skip("当前系统未找到可用的真实 .ttf 字体文件")
    return found


def test_font_inspection_and_woff_woff2_roundtrip(app_context, real_ttf: Path) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("font_engine") is None:
        registry.register(FontEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. 读取真实 TTF 信息与版权声明
    info = FontEnginePlugin.inspect_font(real_ttf)
    assert info["glyph_count"] > 50
    assert info["unicode_char_count"] > 20
    assert info["has_glyf"] is True
    orig_copyright = info["copyright"]

    # 2. TTF -> WOFF
    res_woff = dispatcher.convert(
        ConversionRequest(input_path=real_ttf, target_format="woff", output_dir=out_dir, output_name="web_font")
    )
    assert res_woff.success and res_woff.primary_output is not None
    woff_info = FontEnginePlugin.inspect_font(res_woff.primary_output)
    assert woff_info["format"] == "WOFF"
    assert woff_info["glyph_count"] == info["glyph_count"]
    assert woff_info["copyright"] == orig_copyright

    # 3. TTF -> WOFF2（体积应明显小于原 TTF）
    res_woff2 = dispatcher.convert(
        ConversionRequest(input_path=real_ttf, target_format="woff2", output_dir=out_dir, output_name="web_font2")
    )
    assert res_woff2.success and res_woff2.primary_output is not None
    woff2_info = FontEnginePlugin.inspect_font(res_woff2.primary_output)
    assert woff2_info["format"] == "WOFF2"
    assert res_woff2.primary_output.stat().st_size < real_ttf.stat().st_size

    # 4. WOFF -> TTF 与 WOFF2 -> TTF 还原校验
    res_back1 = dispatcher.convert(
        ConversionRequest(
            input_path=res_woff.primary_output,
            target_format="ttf",
            output_dir=out_dir,
            output_name="restored_from_woff",
        )
    )
    assert res_back1.success and res_back1.primary_output is not None
    assert FontEnginePlugin.inspect_font(res_back1.primary_output)["glyph_count"] == info["glyph_count"]

    res_back2 = dispatcher.convert(
        ConversionRequest(
            input_path=res_woff2.primary_output,
            target_format="ttf",
            output_dir=out_dir,
            output_name="restored_from_woff2",
        )
    )
    assert res_back2.success and res_back2.primary_output is not None
    assert FontEnginePlugin.inspect_font(res_back2.primary_output)["glyph_count"] == info["glyph_count"]

    # 5. 不允许伪造 TTF -> OTF（轮廓不匹配）
    with pytest.raises((UnsupportedConversionError, ConversionError)):
        dispatcher.convert(
            ConversionRequest(input_path=real_ttf, target_format="otf", output_dir=out_dir)
        )
