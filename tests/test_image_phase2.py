"""第二阶段图片引擎全格式与高级处理真实文件测试。"""

from __future__ import annotations

from pathlib import Path

import pillow_avif  # noqa: F401
import pillow_heif
import pymupdf
import pytest
from PIL import Image

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.image_pillow import PillowImagePlugin

pillow_heif.register_heif_opener()


@pytest.fixture()
def extended_images(tmp_path: Path) -> dict[str, Path]:
    src = tmp_path / "ext_images"
    src.mkdir()

    # BMP
    bmp = src / "sample.bmp"
    Image.new("RGB", (120, 80), (180, 60, 40)).save(bmp, format="BMP")

    # Multi-page TIFF (3 pages)
    tiff = src / "multipage.tiff"
    pages = [
        Image.new("RGB", (100, 80), (200, 30, 30)),
        Image.new("RGB", (100, 80), (30, 200, 30)),
        Image.new("RGB", (100, 80), (30, 30, 200)),
    ]
    pages[0].save(tiff, format="TIFF", save_all=True, append_images=pages[1:])

    # Multi-frame GIF (2 frames)
    gif = src / "anim.gif"
    f1 = Image.new("RGB", (90, 60), (255, 0, 0))
    f2 = Image.new("RGB", (90, 60), (0, 255, 0))
    f1.save(gif, format="GIF", save_all=True, append_images=[f2], duration=100, loop=0)

    # ICO
    ico = src / "app.ico"
    Image.new("RGBA", (64, 64), (0, 103, 192, 255)).save(ico, format="ICO", sizes=[(64, 64), (32, 32)])

    # HEIC
    heic = src / "iphone_photo.heic"
    Image.new("RGB", (160, 120), (100, 150, 220)).save(heic, format="HEIF")

    # AVIF
    avif = src / "modern.avif"
    Image.new("RGB", (160, 120), (80, 190, 140)).save(avif, format="AVIF")

    # SVG
    svg = src / "vector_logo.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80">'
        '<rect width="120" height="80" fill="#0067C0"/>'
        '<circle cx="60" cy="40" r="24" fill="#FFFFFF"/>'
        "</svg>",
        encoding="utf-8",
    )

    # 中文与特殊字符路径
    cn_png = src / "测试图片 (2026) #1.png"
    Image.new("RGBA", (140, 100), (20, 100, 180, 200)).save(cn_png, format="PNG")

    return {
        "bmp": bmp,
        "tiff": tiff,
        "gif": gif,
        "ico": ico,
        "heic": heic,
        "avif": avif,
        "svg": svg,
        "cn_png": cn_png,
    }


@pytest.mark.parametrize(
    ("src_key", "target_fmt", "expected_pil"),
    [
        ("avif", "png", "PNG"),
        ("avif", "jpg", "JPEG"),
        ("bmp", "png", "PNG"),
        ("bmp", "jpg", "JPEG"),
        ("tiff", "png", "PNG"),
        ("tiff", "jpg", "JPEG"),
        ("gif", "png", "PNG"),
        ("gif", "webp", "WEBP"),
        ("ico", "png", "PNG"),
        ("heic", "jpg", "JPEG"),
        ("heic", "png", "PNG"),
        ("svg", "png", "PNG"),
        ("svg", "jpg", "JPEG"),
        ("svg", "webp", "WEBP"),
        ("cn_png", "webp", "WEBP"),
    ],
)
def test_extended_image_format_matrix(
    app_context,
    extended_images: dict[str, Path],
    src_key: str,
    target_fmt: str,
    expected_pil: str,
) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    res = dispatcher.convert(
        ConversionRequest(
            input_path=extended_images[src_key],
            target_format=target_fmt,
            output_dir=out_dir,
            options={"quality": 85},
        )
    )
    assert res.success is True
    assert res.primary_output is not None and res.primary_output.exists()
    with Image.open(res.primary_output) as im:
        assert im.format == expected_pil
        assert im.width > 0 and im.height > 0


def test_svg_scaling_and_pdf_export(app_context, extended_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    res_png = dispatcher.convert(
        ConversionRequest(
            input_path=extended_images["svg"],
            target_format="png",
            output_dir=out_dir,
            options={"scale": 2.0},
        )
    )
    assert res_png.primary_output is not None
    with Image.open(res_png.primary_output) as im:
        assert im.size == (240, 160)

    res_pdf = dispatcher.convert(
        ConversionRequest(
            input_path=extended_images["svg"],
            target_format="pdf",
            output_dir=out_dir,
        )
    )
    assert res_pdf.primary_output is not None
    with pymupdf.open(res_pdf.primary_output) as doc:
        assert len(doc) == 1


def test_multipage_tiff_and_gif_frame_selection(app_context, extended_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 多页 TIFF 全部导出 -> 3 张 PNG
    res_all = dispatcher.convert(
        ConversionRequest(
            input_path=extended_images["tiff"],
            target_format="png",
            output_dir=out_dir,
            options={"export_all_frames": True},
        )
    )
    assert len(res_all.output_files) == 3

    # GIF 选择第 2 帧 (index=1，绿色)
    res_frame = dispatcher.convert(
        ConversionRequest(
            input_path=extended_images["gif"],
            target_format="png",
            output_dir=out_dir,
            options={"frame_index": 1},
        )
    )
    assert res_frame.primary_output is not None
    with Image.open(res_frame.primary_output) as im:
        r, g, b = im.convert("RGB").getpixel((10, 10))
        assert g > r and g > b


def test_advanced_image_transforms_and_metadata(app_context, sample_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    meta = PillowImagePlugin.inspect_image_metadata(sample_images["png"])
    assert meta["width"] == 160 and meta["height"] == 100
    assert meta["has_alpha"] is True

    # 旋转 90 度 + 水平翻转 + 灰度 + 300 DPI
    res = dispatcher.convert(
        ConversionRequest(
            input_path=sample_images["jpg"],  # 200x120
            target_format="png",
            output_dir=out_dir,
            options={
                "rotate": 90,
                "flip_horizontal": True,
                "color_mode": "L",
                "dpi": 300,
                "png_compress_level": 9,
            },
        )
    )
    assert res.primary_output is not None
    with Image.open(res.primary_output) as im:
        assert im.size == (120, 200)
        assert im.mode == "L"


def test_multi_images_to_single_pdf(app_context, sample_images: dict[str, Path]) -> None:
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    res = dispatcher.convert(
        ConversionRequest(
            input_path=sample_images["png"],
            extra_inputs=[sample_images["jpg"], sample_images["webp"]],
            target_format="pdf",
            output_dir=out_dir,
            output_name="merged_album",
            options={"pdf_page_size": "A4", "pdf_margin_mm": 12.0},
        )
    )
    assert res.success is True
    assert res.primary_output is not None
    with pymupdf.open(res.primary_output) as doc:
        assert len(doc) == 3
