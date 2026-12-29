"""Lightweight editor package for Universal Converter (Phase 11)."""

from universal_converter.editor.lightweight_editor import (
    ExcelLightweightEditor,
    ImageLightweightEditor,
    MediaLightweightEditor,
    PdfLightweightEditor,
    TextLightweightEditor,
)
from universal_converter.editor.safety import (
    EditResult,
    FileSnapshot,
    UndoRedoStack,
    atomic_write_bytes,
    check_external_conflict,
    resolve_safe_save_path,
)

__all__ = [
    "EditResult",
    "ExcelLightweightEditor",
    "FileSnapshot",
    "ImageLightweightEditor",
    "MediaLightweightEditor",
    "PdfLightweightEditor",
    "TextLightweightEditor",
    "UndoRedoStack",
    "atomic_write_bytes",
    "check_external_conflict",
    "resolve_safe_save_path",
]
