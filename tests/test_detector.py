"""文件格式魔数检测器单元测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from universal_converter.core.detector import FormatDetector
from universal_converter.core.exceptions import FormatDetectionError, SecurityValidationError


def test_detect_real_image_formats(sample_images: dict[str, Path]) -> None:
    png_info = FormatDetector.detect(sample_images["png"])
    assert png_info.detected_format == "png"
    assert png_info.category == "image"
    assert png_info.detection_method == "magic_bytes"
    assert not png_info.extension_mismatch

    jpg_info = FormatDetector.detect(sample_images["jpg"])
    assert jpg_info.detected_format == "jpg"
    assert not jpg_info.extension_mismatch

    webp_info = FormatDetector.detect(sample_images["webp"])
    assert webp_info.detected_format == "webp"
    assert not webp_info.extension_mismatch


def test_detect_disguised_extension(sample_images: dict[str, Path]) -> None:
    """把 PNG 改名为 .jpg 时，必须识别出真实格式为 PNG 并触发不匹配警告。"""
    info = FormatDetector.detect(sample_images["disguised"])
    assert info.detected_format == "png"
    assert info.declared_extension == "jpg"
    assert info.extension_mismatch is True
    assert "不一致" in info.warning


def test_detect_unknown_binary_raises(sample_images: dict[str, Path]) -> None:
    with pytest.raises(FormatDetectionError):
        FormatDetector.detect(sample_images["unknown"])


def test_detect_empty_file_raises(tmp_path: Path) -> None:
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(SecurityValidationError):
        FormatDetector.detect(empty)
