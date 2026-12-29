"""自动化测试公共 Fixtures。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService


@pytest.fixture()
def sample_images(tmp_path: Path) -> dict[str, Path]:
    """生成真实的 PNG（含透明通道）、JPG、WEBP、伪装后缀文件和损坏文件。"""
    src_dir = tmp_path / "inputs"
    src_dir.mkdir(parents=True, exist_ok=True)

    # 1. RGBA PNG（带半透明渐变）
    png_path = src_dir / "alpha_logo.png"
    png_img = Image.new("RGBA", (160, 100), (30, 120, 220, 128))
    png_img.save(png_path, format="PNG")

    # 2. RGB JPG
    jpg_path = src_dir / "photo.jpg"
    jpg_img = Image.new("RGB", (200, 120), (210, 90, 45))
    jpg_img.save(jpg_path, format="JPEG", quality=92)

    # 3. RGBA WEBP
    webp_path = src_dir / "banner.webp"
    webp_img = Image.new("RGBA", (180, 90), (40, 180, 90, 200))
    webp_img.save(webp_path, format="WEBP", quality=90)

    # 4. 伪造扩展名：实际是 PNG 字节但命名为 .jpg
    disguised_path = src_dir / "disguised_png.jpg"
    png_img.save(disguised_path, format="PNG")

    # 5. 损坏图片文件（带 PNG 文件头但内容截断损坏）
    corrupt_path = src_dir / "corrupt.png"
    corrupt_path.write_bytes(b"\x89PNG\r\n\x1a\nINVALID_CORRUPT_PAYLOAD")

    # 6. 无法识别的随机二进制文件
    unknown_path = src_dir / "mystery.xyz"
    unknown_path.write_bytes(b"\xde\xad\xbe\xef\x01\x02\x03\x04")

    return {
        "png": png_path,
        "jpg": jpg_path,
        "webp": webp_path,
        "disguised": disguised_path,
        "corrupt": corrupt_path,
        "unknown": unknown_path,
    }


@pytest.fixture()
def app_context(tmp_path: Path):
    """隔离的测试应用上下文（独立配置与 SQLite 历史库）。"""
    data_dir = tmp_path / "app_data"
    out_dir = tmp_path / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)

    settings_service = SettingsService(config_path=data_dir / "settings.json")
    settings_service.update(output_dir=str(out_dir))
    history_service = HistoryService(db_path=data_dir / "history.db")

    registry = PluginRegistry()
    register_builtin_plugins(registry)
    dispatcher = ConversionDispatcher(registry)
    task_manager = TaskManager(dispatcher=dispatcher, max_workers=2, history_service=history_service)

    yield {
        "registry": registry,
        "dispatcher": dispatcher,
        "task_manager": task_manager,
        "settings_service": settings_service,
        "history_service": history_service,
        "output_dir": out_dir,
    }

    task_manager.shutdown(wait=True)


@pytest.fixture()
def dispatcher(app_context):
    return app_context["dispatcher"]
