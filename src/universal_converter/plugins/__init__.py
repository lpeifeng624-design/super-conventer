"""转换引擎插件集合与内置插件注册入口。"""

from __future__ import annotations

from universal_converter.core.registry import PluginRegistry

from .archive_engine import ArchiveEnginePlugin
from .audio_engine import AudioEnginePlugin
from .ebook_engine import EbookEnginePlugin
from .font_engine import FontEnginePlugin
from .image_pillow import PillowImagePlugin
from .image_svg import SvgRasterPlugin
from .model3d_engine import Model3DEnginePlugin
from .ocr_engine import OcrEnginePlugin
from .office_libreoffice import LibreOfficePdfPlugin
from .pdf_engine import PdfEnginePlugin
from .presentation_engine import PresentationEnginePlugin
from .pro_data_engine import ProDataEnginePlugin
from .spreadsheet_engine import SpreadsheetEnginePlugin
from .text_data_engine import TextDataEnginePlugin
from .video_engine import VideoEnginePlugin
from .word_engine import WordDocumentPlugin


def register_builtin_plugins(registry: PluginRegistry) -> None:
    """注册已实现的内置转换插件（共 16 个引擎）。"""
    registry.register(PillowImagePlugin())
    registry.register(SvgRasterPlugin())
    registry.register(PdfEnginePlugin())
    registry.register(WordDocumentPlugin())
    registry.register(SpreadsheetEnginePlugin())
    registry.register(PresentationEnginePlugin())
    registry.register(TextDataEnginePlugin())
    registry.register(LibreOfficePdfPlugin())
    registry.register(OcrEnginePlugin())
    registry.register(AudioEnginePlugin())
    registry.register(VideoEnginePlugin())
    registry.register(ArchiveEnginePlugin())
    registry.register(Model3DEnginePlugin())
    registry.register(EbookEnginePlugin())
    registry.register(FontEnginePlugin())
    registry.register(ProDataEnginePlugin())


__all__ = [
    "ArchiveEnginePlugin",
    "AudioEnginePlugin",
    "EbookEnginePlugin",
    "FontEnginePlugin",
    "LibreOfficePdfPlugin",
    "Model3DEnginePlugin",
    "OcrEnginePlugin",
    "PdfEnginePlugin",
    "PillowImagePlugin",
    "PresentationEnginePlugin",
    "ProDataEnginePlugin",
    "SpreadsheetEnginePlugin",
    "SvgRasterPlugin",
    "TextDataEnginePlugin",
    "VideoEnginePlugin",
    "WordDocumentPlugin",
    "register_builtin_plugins",
]
