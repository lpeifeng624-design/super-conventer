"""PillowImagePlugin 真实图片格式互转、透明通道、缩放与参数校验测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from universal_converter.core.exceptions import SecurityValidationError
from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.image_pillow import PillowImagePlugin


@pytest.mark.parametrize(
    ("src_key", "target_fmt", "expected_pil_fmt"),
    [
        ("png", "jpg", "JPEG"),
        ("png", "jpeg", "JPEG"),
        ("png", "webp", "WEBP"),
        ("jpg", "png", "PNG"),
        ("jpg", "webp", "WEBP"),
        ("webp", "png", "PNG"),
        ("webp", "jpg", "JPEG"),
    ],
)
def test_real_image_conversions(
    app_context,
    sample_images: dict[str, Path],
    src_key: str,
    target_fmt: str,
    expected_pil_fmt: str,
) -> None:
    """验证 PNG / JPG / JPEG / WEBP 双向真实转换，绝非改后缀。"""
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    req = ConversionRequest(
        input_path=sample_images[src_key],
        target_format=target_fmt,
        output_dir=out_dir,
        options={"quality": 85},
    )
    result = dispatcher.convert(req)
    assert result.success is True
    assert result.primary_output is not None
    assert result.primary_output.exists()
    assert result.output_size_bytes > 0

    with Image.open(result.primary_output) as img:
        assert img.format == expected_pil_fmt
        assert img.size[0] > 0 and img.size[1] > 0


def test_alpha_preservation_and_jpg_compositing_warning(
    app_context,
    sample_images: dict[str, Path],
) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # PNG (RGBA) -> WEBP 必须保留透明通道
    res_webp = dispatcher.convert(
        ConversionRequest(
            input_path=sample_images["png"],
            target_format="webp",
            output_dir=out_dir,
            options={"lossless": True},
        )
    )
    assert res_webp.primary_output is not None
    with Image.open(res_webp.primary_output) as img_webp:
        assert img_webp.format == "WEBP"
        assert img_webp.mode == "RGBA"

    # PNG (RGBA) -> JPG 必须自动合成背景并给出透明通道提示
    res_jpg = dispatcher.convert(
        ConversionRequest(
            input_path=sample_images["png"],
            target_format="jpg",
            output_dir=out_dir,
            options={"quality": 90, "background_color": "#FFFFFF"},
        )
    )
    assert res_jpg.primary_output is not None
    assert any("透明通道" in w for w in res_jpg.warnings)
    with Image.open(res_jpg.primary_output) as img_jpg:
        assert img_jpg.format == "JPEG"
        assert img_jpg.mode == "RGB"


def test_proportional_resize_option(app_context, sample_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    res = dispatcher.convert(
        ConversionRequest(
            input_path=sample_images["jpg"],  # 200x120
            target_format="png",
            output_dir=out_dir,
            options={"max_width": 100, "max_height": 0},
        )
    )
    assert res.primary_output is not None
    with Image.open(res.primary_output) as img:
        assert img.size == (100, 60)


def test_invalid_plugin_options_rejected() -> None:
    plugin = PillowImagePlugin()
    with pytest.raises(SecurityValidationError):
        plugin.validate_options({"quality": 150})
    with pytest.raises(SecurityValidationError):
        plugin.validate_options({"background_color": "not-a-color"})
    with pytest.raises(SecurityValidationError):
        plugin.validate_options({"max_width": -10})
