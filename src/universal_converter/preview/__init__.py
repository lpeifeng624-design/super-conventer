"""全格式本地文件预览引擎包（与转换引擎解耦，按需加载并可释放资源）。"""

from .archive_adapter import ArchivePreviewAdapter
from .base import (
    PreviewAdapter,
    PreviewEngine,
    PreviewMetadata,
    PreviewPayload,
    PreviewSession,
    create_default_preview_engine,
)
from .image_adapter import ImagePreviewAdapter
from .media_adapter import MediaPreviewAdapter
from .model3d_adapter import Model3DPreviewAdapter
from .office_adapter import OfficePreviewAdapter
from .pdf_adapter import PdfPreviewAdapter
from .text_adapter import TextPreviewAdapter

__all__ = [
    "ArchivePreviewAdapter",
    "ImagePreviewAdapter",
    "MediaPreviewAdapter",
    "Model3DPreviewAdapter",
    "OfficePreviewAdapter",
    "PdfPreviewAdapter",
    "PreviewAdapter",
    "PreviewEngine",
    "PreviewMetadata",
    "PreviewPayload",
    "PreviewSession",
    "TextPreviewAdapter",
    "create_default_preview_engine",
]
