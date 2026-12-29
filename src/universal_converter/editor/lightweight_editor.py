"""Lightweight editors for high-frequency, low-risk local file edits.

Covers 5 domains decoupled from both PreviewEngine and ConversionDispatcher:
1. ImageLightweightEditor: crop, rotate, flip, resize, compress, convert, watermark.
2. PdfLightweightEditor: delete/rotate/reorder/extract pages, merge PDFs, text watermark.
3. TextLightweightEditor: read-only default session, edit with undo/redo, find/replace,
   encoding conversion, JSON/XML formatting, external conflict detection, atomic save-as.
4. ExcelLightweightEditor: sheet switching, cell edit with undo/redo, CSV export/import
   (explicitly notes NO full Excel formula recalculation engine).
5. MediaLightweightEditor: FFmpeg-based video/audio trim, video-to-audio extract,
   volume adjust, and video frame screenshot.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import tempfile
import xml.dom.minidom as minidom
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Optional, Sequence

import chardet
import pymupdf as fitz
import openpyxl
from PIL import Image, ImageDraw, ImageFont, ImageOps

from universal_converter.editor.safety import (
    EditResult,
    FileSnapshot,
    UndoRedoStack,
    atomic_write_bytes,
    check_external_conflict,
    resolve_safe_save_path,
)


# ---------------------------------------------------------------------------
# 1. Image Lightweight Editor
# ---------------------------------------------------------------------------
class ImageLightweightEditor:
    """Low-risk Pillow-based image editing operations (always saves to new file by default)."""

    SUPPORTED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".tif", ".ico"}

    @staticmethod
    def _save_image_atomic(
        img: Image.Image,
        target_path: Path,
        *,
        quality: int = 90,
    ) -> Path:
        ext = target_path.suffix.lower()
        buf = io.BytesIO()
        save_img = img
        fmt_map = {
            ".jpg": "JPEG",
            ".jpeg": "JPEG",
            ".png": "PNG",
            ".webp": "WEBP",
            ".bmp": "BMP",
            ".gif": "GIF",
            ".tif": "TIFF",
            ".tiff": "TIFF",
            ".ico": "ICO",
        }
        fmt = fmt_map.get(ext, "PNG")
        if fmt == "JPEG" and save_img.mode not in ("RGB", "L"):
            save_img = save_img.convert("RGB")
        kwargs: dict[str, Any] = {}
        if fmt in ("JPEG", "WEBP"):
            kwargs["quality"] = max(1, min(100, int(quality)))
        if fmt == "PNG":
            kwargs["optimize"] = True
        save_img.save(buf, format=fmt, **kwargs)
        return atomic_write_bytes(target_path, buf.getvalue())

    def crop(
        self,
        source_path: Path,
        box: tuple[int, int, int, int],
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        left, top, right, bottom = box
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            w, h = img.size
            left = max(0, min(left, w - 1))
            top = max(0, min(top, h - 1))
            right = max(left + 1, min(right, w))
            bottom = max(top + 1, min(bottom, h))
            cropped = img.crop((left, top, right, bottom))
            out = resolve_safe_save_path(src, output_path, suffix_tag="_cropped")
            self._save_image_atomic(cropped, out)
        return EditResult(
            success=True,
            operation="image_crop",
            source_path=src,
            output_path=out,
            message=f"已裁剪为 {right - left}x{bottom - top} 并另存为 {out.name}",
            details={"size": [right - left, bottom - top]},
        )

    def rotate(
        self,
        source_path: Path,
        degrees: int,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            rotated = img.rotate(-degrees, expand=True)
            out = resolve_safe_save_path(src, output_path, suffix_tag=f"_rot{degrees % 360}")
            self._save_image_atomic(rotated, out)
            size = list(rotated.size)
        return EditResult(
            success=True,
            operation="image_rotate",
            source_path=src,
            output_path=out,
            message=f"已顺时针旋转 {degrees}° 并另存为 {out.name}",
            details={"size": size, "degrees": degrees},
        )

    def flip(
        self,
        source_path: Path,
        direction: str = "horizontal",
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        if direction not in ("horizontal", "vertical"):
            raise ValueError("direction must be 'horizontal' or 'vertical'")
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            flipped = (
                img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                if direction == "horizontal"
                else img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            )
            out = resolve_safe_save_path(src, output_path, suffix_tag=f"_flip_{direction[0]}")
            self._save_image_atomic(flipped, out)
        return EditResult(
            success=True,
            operation="image_flip",
            source_path=src,
            output_path=out,
            message=f"已完成{'水平' if direction == 'horizontal' else '垂直'}翻转并另存为 {out.name}",
        )

    def resize(
        self,
        source_path: Path,
        width: int,
        height: int,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        if width <= 0 or height <= 0:
            raise ValueError("width 和 height 必须大于 0")
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            resized = img.resize((int(width), int(height)), Image.Resampling.LANCZOS)
            out = resolve_safe_save_path(src, output_path, suffix_tag=f"_{width}x{height}")
            self._save_image_atomic(resized, out)
        return EditResult(
            success=True,
            operation="image_resize",
            source_path=src,
            output_path=out,
            message=f"已调整尺寸为 {width}x{height} 并另存为 {out.name}",
            details={"size": [width, height]},
        )

    def compress_and_convert(
        self,
        source_path: Path,
        *,
        quality: int = 75,
        target_ext: Optional[str] = None,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            out = resolve_safe_save_path(
                src,
                output_path,
                suffix_tag=f"_q{quality}",
                new_ext=target_ext,
            )
            self._save_image_atomic(img, out, quality=quality)
        return EditResult(
            success=True,
            operation="image_compress_convert",
            source_path=src,
            output_path=out,
            message=f"已压缩导出（质量 {quality}）为 {out.name}",
            details={"quality": quality, "output_bytes": out.stat().st_size},
        )

    def add_watermark(
        self,
        source_path: Path,
        text: str,
        *,
        opacity: int = 128,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        src = Path(source_path)
        if not text.strip():
            raise ValueError("水印文字不能为空")
        with Image.open(src) as img:
            base = ImageOps.exif_transpose(img).convert("RGBA")
            overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)
            font = ImageFont.load_default()
            bbox = draw.textbbox((0, 0), text, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            margin = max(12, min(base.width, base.height) // 30)
            x = max(8, base.width - tw - margin)
            y = max(8, base.height - th - margin)
            alpha = max(10, min(255, int(opacity)))
            # Subtle dark backdrop + bright text for legibility
            draw.rectangle((x - 6, y - 4, x + tw + 6, y + th + 4), fill=(0, 0, 0, alpha // 2))
            draw.text((x, y), text, fill=(255, 255, 255, alpha), font=font)
            merged = Image.alpha_composite(base, overlay)
            out = resolve_safe_save_path(src, output_path, suffix_tag="_watermarked")
            self._save_image_atomic(merged, out)
        return EditResult(
            success=True,
            operation="image_watermark",
            source_path=src,
            output_path=out,
            message=f"已添加文字水印并另存为 {out.name}",
        )


# ---------------------------------------------------------------------------
# 2. PDF Lightweight Editor
# ---------------------------------------------------------------------------
class PdfLightweightEditor:
    """Page-level PDF editing powered by PyMuPDF (safe copy-on-save)."""

    @staticmethod
    def _save_pdf_atomic(doc: fitz.Document, target_path: Path) -> Path:
        data = doc.tobytes(garbage=3, deflate=True)
        return atomic_write_bytes(target_path, data)

    def delete_pages(
        self,
        source_path: Path,
        pages_to_delete: Sequence[int],
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Delete 0-based page indices and save to a new PDF."""
        src = Path(source_path)
        doc = fitz.open(str(src))
        try:
            total = len(doc)
            delete_set = {p for p in pages_to_delete if 0 <= p < total}
            if not delete_set:
                raise ValueError("未指定有效的页码")
            if len(delete_set) >= total:
                raise ValueError("不能删除 PDF 的全部页面，至少需保留 1 页")
            for idx in sorted(delete_set, reverse=True):
                doc.delete_page(idx)
            out = resolve_safe_save_path(src, output_path, suffix_tag="_pages_deleted")
            self._save_pdf_atomic(doc, out)
            remaining = len(doc)
        finally:
            doc.close()
        return EditResult(
            success=True,
            operation="pdf_delete_pages",
            source_path=src,
            output_path=out,
            message=f"已删除 {len(delete_set)} 页，剩余 {remaining} 页，另存为 {out.name}",
            warnings=["删除页面会改变原文档页码结构，原文件未被修改。"],
            details={"deleted_pages": sorted(delete_set), "remaining_pages": remaining},
        )

    def rotate_pages(
        self,
        source_path: Path,
        degrees: int,
        pages: Optional[Sequence[int]] = None,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Rotate selected 0-based pages (or all pages if None) by multiple of 90°."""
        src = Path(source_path)
        doc = fitz.open(str(src))
        try:
            indices = list(range(len(doc))) if pages is None else [p for p in pages if 0 <= p < len(doc)]
            if not indices:
                raise ValueError("未指定有效的旋转页码")
            for idx in indices:
                page = doc.load_page(idx)
                page.set_rotation((page.rotation + degrees) % 360)
            out = resolve_safe_save_path(src, output_path, suffix_tag="_rotated")
            self._save_pdf_atomic(doc, out)
        finally:
            doc.close()
        return EditResult(
            success=True,
            operation="pdf_rotate_pages",
            source_path=src,
            output_path=out,
            message=f"已将 {len(indices)} 页旋转 {degrees}°，另存为 {out.name}",
            details={"rotated_pages": indices, "degrees": degrees},
        )

    def reorder_pages(
        self,
        source_path: Path,
        new_order: Sequence[int],
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Reorder pages using 0-based indices."""
        src = Path(source_path)
        doc = fitz.open(str(src))
        try:
            total = len(doc)
            order = list(new_order)
            if not order or any(p < 0 or p >= total for p in order):
                raise ValueError("新页序包含越界页码")
            doc.select(order)
            out = resolve_safe_save_path(src, output_path, suffix_tag="_reordered")
            self._save_pdf_atomic(doc, out)
        finally:
            doc.close()
        return EditResult(
            success=True,
            operation="pdf_reorder_pages",
            source_path=src,
            output_path=out,
            message=f"已按新顺序重排 {len(order)} 页，另存为 {out.name}",
            details={"new_order": order},
        )

    def extract_pages(
        self,
        source_path: Path,
        pages: Sequence[int],
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Extract 0-based page indices into a new PDF."""
        src = Path(source_path)
        doc = fitz.open(str(src))
        new_doc = fitz.open()
        try:
            total = len(doc)
            valid = [p for p in pages if 0 <= p < total]
            if not valid:
                raise ValueError("没有可提取的有效页码")
            for p in valid:
                new_doc.insert_pdf(doc, from_page=p, to_page=p)
            out = resolve_safe_save_path(src, output_path, suffix_tag="_extracted")
            self._save_pdf_atomic(new_doc, out)
        finally:
            new_doc.close()
            doc.close()
        return EditResult(
            success=True,
            operation="pdf_extract_pages",
            source_path=src,
            output_path=out,
            message=f"已提取 {len(valid)} 页并另存为 {out.name}",
            details={"extracted_pages": valid},
        )

    def merge_pdfs(
        self,
        source_paths: Sequence[Path],
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Merge multiple PDFs into a new file."""
        paths = [Path(p) for p in source_paths]
        if len(paths) < 2:
            raise ValueError("合并 PDF 至少需要 2 个文件")
        merged = fitz.open()
        total_pages = 0
        try:
            for p in paths:
                part = fitz.open(str(p))
                try:
                    merged.insert_pdf(part)
                    total_pages += len(part)
                finally:
                    part.close()
            out = resolve_safe_save_path(paths[0], output_path, suffix_tag="_merged")
            self._save_pdf_atomic(merged, out)
        finally:
            merged.close()
        return EditResult(
            success=True,
            operation="pdf_merge",
            source_path=paths[0],
            output_path=out,
            message=f"已合并 {len(paths)} 个 PDF（共 {total_pages} 页）至 {out.name}",
            details={"merged_count": len(paths), "total_pages": total_pages},
        )

    def add_watermark(
        self,
        source_path: Path,
        text: str,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        """Add a simple diagonal/header text watermark to all PDF pages."""
        src = Path(source_path)
        if not text.strip():
            raise ValueError("水印文字不能为空")
        doc = fitz.open(str(src))
        try:
            for page in doc:
                rect = page.rect
                point = fitz.Point(rect.width * 0.15, rect.height * 0.5)
                page.insert_text(
                    point,
                    text,
                    fontsize=28,
                    color=(0.65, 0.65, 0.65),
                    overlay=True,
                )
            out = resolve_safe_save_path(src, output_path, suffix_tag="_watermarked")
            self._save_pdf_atomic(doc, out)
        finally:
            doc.close()
        return EditResult(
            success=True,
            operation="pdf_watermark",
            source_path=src,
            output_path=out,
            message=f"已添加 PDF 水印并另存为 {out.name}",
        )


# ---------------------------------------------------------------------------
# 3. Text / Code Lightweight Editor (with Read-Only Default & Undo/Redo)
# ---------------------------------------------------------------------------
class TextLightweightEditor:
    """Stateful lightweight text editor with read-only lock, undo/redo, and conflict guard."""

    def __init__(self) -> None:
        self.source_path: Optional[Path] = None
        self.encoding: str = "utf-8"
        self.read_only: bool = True
        self._snapshot: Optional[FileSnapshot] = None
        self._history: UndoRedoStack[str] = UndoRedoStack(max_steps=60)

    def open(self, file_path: Path, *, encoding: Optional[str] = None, read_only: bool = True) -> str:
        path = Path(file_path).resolve()
        raw = path.read_bytes()
        if encoding:
            enc = encoding
        else:
            det = chardet.detect(raw[:65536])
            enc = det.get("encoding") or "utf-8"
            if enc.lower() == "ascii":
                enc = "utf-8"
        text = raw.decode(enc, errors="replace")
        self.source_path = path
        self.encoding = enc
        self.read_only = read_only
        self._snapshot = FileSnapshot.capture(path)
        self._history.reset(text)
        return text

    @property
    def content(self) -> str:
        return self._history.current or ""

    @property
    def can_undo(self) -> bool:
        return self._history.can_undo

    @property
    def can_redo(self) -> bool:
        return self._history.can_redo

    def unlock_editing(self) -> None:
        self.read_only = False

    def _ensure_editable(self) -> None:
        if self.read_only:
            raise PermissionError("当前处于只读预览模式，请先切换为编辑模式后再修改。")

    def set_content(self, new_text: str) -> str:
        self._ensure_editable()
        if new_text != self.content:
            self._history.push(new_text)
        return self.content

    def undo(self) -> str:
        self._ensure_editable()
        return self._history.undo() or ""

    def redo(self) -> str:
        self._ensure_editable()
        return self._history.redo() or ""

    def find_and_replace(self, find_str: str, replace_str: str, *, case_sensitive: bool = True) -> int:
        self._ensure_editable()
        if not find_str:
            return 0
        current = self.content
        if case_sensitive:
            count = current.count(find_str)
            if count > 0:
                self._history.push(current.replace(find_str, replace_str))
            return count
        import re

        pattern = re.compile(re.escape(find_str), re.IGNORECASE)
        updated, count = pattern.subn(lambda _: replace_str, current)
        if count > 0:
            self._history.push(updated)
        return count

    def format_json(self, indent: int = 2) -> str:
        self._ensure_editable()
        parsed = json.loads(self.content)
        formatted = json.dumps(parsed, ensure_ascii=False, indent=indent) + "\n"
        self._history.push(formatted)
        return formatted

    def format_xml(self) -> str:
        self._ensure_editable()
        root = ET.fromstring(self.content)
        rough = ET.tostring(root, encoding="utf-8")
        pretty = minidom.parseString(rough).toprettyxml(indent="  ")
        lines = [ln for ln in pretty.splitlines() if ln.strip()]
        formatted = "\n".join(lines) + "\n"
        self._history.push(formatted)
        return formatted

    def save(
        self,
        output_path: Optional[Path] = None,
        *,
        target_encoding: Optional[str] = None,
        allow_overwrite: bool = False,
    ) -> EditResult:
        if self.source_path is None:
            raise RuntimeError("尚未打开任何文本文件")
        self._ensure_editable()

        has_conflict, reason = check_external_conflict(self._snapshot)
        if has_conflict and allow_overwrite:
            return EditResult(
                success=False,
                operation="text_save",
                source_path=self.source_path,
                message=reason,
                warnings=[reason],
            )

        enc = target_encoding or self.encoding or "utf-8"
        encoded = self.content.encode(enc, errors="strict")
        out = resolve_safe_save_path(
            self.source_path,
            output_path,
            suffix_tag="_edited",
            allow_overwrite=allow_overwrite,
        )
        atomic_write_bytes(out, encoded)
        warnings = [reason] if has_conflict else []
        return EditResult(
            success=True,
            operation="text_save",
            source_path=self.source_path,
            output_path=out,
            message=f"已按 {enc} 编码原子保存至 {out.name}",
            warnings=warnings,
            details={"encoding": enc, "bytes": len(encoded)},
        )


# ---------------------------------------------------------------------------
# 4. Excel Lightweight Editor (Cell Edit + Sheet Switch + CSV Import/Export)
# ---------------------------------------------------------------------------
class ExcelLightweightEditor:
    """Lightweight spreadsheet editor using openpyxl.

    Explicitly does NOT implement a full Excel formula recalculation engine.
    """

    LIMITATION_NOTE = (
        "仅支持轻量单元格文本/数值编辑、工作表切换与 CSV 导入导出；"
        "不包含完整 Excel 公式实时重算引擎。"
    )

    def __init__(self) -> None:
        self.source_path: Optional[Path] = None
        self.read_only: bool = True
        self._snapshot: Optional[FileSnapshot] = None
        self._wb: Optional[openpyxl.Workbook] = None
        self._active_sheet: str = ""
        # Undo/redo stores (sheet_name, row, col, old_value, new_value)
        self._undo_ops: list[tuple[str, int, int, Any, Any]] = []
        self._redo_ops: list[tuple[str, int, int, Any, Any]] = []

    def open(self, file_path: Path, *, read_only: bool = True) -> list[str]:
        self.close()
        path = Path(file_path).resolve()
        self._wb = openpyxl.load_workbook(path)
        self.source_path = path
        self.read_only = read_only
        self._snapshot = FileSnapshot.capture(path)
        self._active_sheet = self._wb.sheetnames[0] if self._wb.sheetnames else ""
        self._undo_ops.clear()
        self._redo_ops.clear()
        return list(self._wb.sheetnames)

    def unlock_editing(self) -> None:
        self.read_only = False

    def switch_sheet(self, sheet_name: str) -> str:
        if self._wb is None or sheet_name not in self._wb.sheetnames:
            raise ValueError(f"工作表不存在：{sheet_name}")
        self._active_sheet = sheet_name
        return sheet_name

    def get_cell(self, row: int, col: int, sheet_name: Optional[str] = None) -> Any:
        if self._wb is None:
            raise RuntimeError("尚未打开工作簿")
        ws = self._wb[sheet_name or self._active_sheet]
        return ws.cell(row=row, column=col).value

    def set_cell(self, row: int, col: int, value: Any, sheet_name: Optional[str] = None) -> None:
        if self._wb is None:
            raise RuntimeError("尚未打开工作簿")
        if self.read_only:
            raise PermissionError("当前工作簿处于只读模式，请先解锁编辑。")
        sname = sheet_name or self._active_sheet
        ws = self._wb[sname]
        old_val = ws.cell(row=row, column=col).value
        ws.cell(row=row, column=col, value=value)
        self._undo_ops.append((sname, row, col, old_val, value))
        self._redo_ops.clear()

    def undo(self) -> bool:
        if self._wb is None or not self._undo_ops:
            return False
        sname, row, col, old_val, new_val = self._undo_ops.pop()
        self._wb[sname].cell(row=row, column=col, value=old_val)
        self._redo_ops.append((sname, row, col, old_val, new_val))
        return True

    def redo(self) -> bool:
        if self._wb is None or not self._redo_ops:
            return False
        sname, row, col, old_val, new_val = self._redo_ops.pop()
        self._wb[sname].cell(row=row, column=col, value=new_val)
        self._undo_ops.append((sname, row, col, old_val, new_val))
        return True

    def export_sheet_csv(
        self,
        output_path: Optional[Path] = None,
        sheet_name: Optional[str] = None,
    ) -> EditResult:
        if self._wb is None or self.source_path is None:
            raise RuntimeError("尚未打开工作簿")
        sname = sheet_name or self._active_sheet
        ws = self._wb[sname]
        buf = io.StringIO()
        writer = csv.writer(buf)
        row_count = 0
        for row in ws.iter_rows(values_only=True):
            writer.writerow(["" if v is None else v for v in row])
            row_count += 1
        out = resolve_safe_save_path(
            self.source_path,
            output_path,
            suffix_tag=f"_{sname}",
            new_ext=".csv",
        )
        atomic_write_bytes(out, buf.getvalue().encode("utf-8-sig"))
        return EditResult(
            success=True,
            operation="excel_export_csv",
            source_path=self.source_path,
            output_path=out,
            message=f"已将工作表 '{sname}'（{row_count} 行）导出为 {out.name}",
            details={"sheet": sname, "rows": row_count},
        )

    def import_csv_as_sheet(self, csv_path: Path, sheet_name: str = "CSV_Import") -> int:
        if self._wb is None:
            raise RuntimeError("尚未打开工作簿")
        if self.read_only:
            raise PermissionError("当前工作簿处于只读模式，请先解锁编辑。")
        raw = Path(csv_path).read_bytes()
        det = chardet.detect(raw[:65536])
        enc = det.get("encoding") or "utf-8-sig"
        text = raw.decode(enc, errors="replace")
        unique_name = sheet_name
        idx = 2
        while unique_name in self._wb.sheetnames:
            unique_name = f"{sheet_name}_{idx}"
            idx += 1
        ws = self._wb.create_sheet(title=unique_name)
        count = 0
        for row in csv.reader(io.StringIO(text)):
            ws.append(row)
            count += 1
        self._active_sheet = unique_name
        return count

    def save(
        self,
        output_path: Optional[Path] = None,
        *,
        allow_overwrite: bool = False,
    ) -> EditResult:
        if self._wb is None or self.source_path is None:
            raise RuntimeError("尚未打开工作簿")
        if self.read_only:
            raise PermissionError("当前工作簿处于只读模式，请先解锁编辑。")
        has_conflict, reason = check_external_conflict(self._snapshot)
        if has_conflict and allow_overwrite:
            return EditResult(
                success=False,
                operation="excel_save",
                source_path=self.source_path,
                message=reason,
                warnings=[reason],
            )
        out = resolve_safe_save_path(
            self.source_path,
            output_path,
            suffix_tag="_edited",
            new_ext=".xlsx",
            allow_overwrite=allow_overwrite,
        )
        buf = io.BytesIO()
        self._wb.save(buf)
        atomic_write_bytes(out, buf.getvalue())
        warnings = [self.LIMITATION_NOTE]
        if has_conflict:
            warnings.insert(0, reason)
        return EditResult(
            success=True,
            operation="excel_save",
            source_path=self.source_path,
            output_path=out,
            message=f"已保存工作簿至 {out.name}",
            warnings=warnings,
            details={"sheets": list(self._wb.sheetnames)},
        )

    def close(self) -> None:
        if self._wb is not None:
            try:
                self._wb.close()
            except Exception:
                pass
            self._wb = None


# ---------------------------------------------------------------------------
# 5. Media Lightweight Editor (FFmpeg Reuse)
# ---------------------------------------------------------------------------
class MediaLightweightEditor:
    """Lightweight audio/video editing reusing system FFmpeg."""

    def __init__(self, ffmpeg_bin: Optional[str] = None) -> None:
        self._ffmpeg = ffmpeg_bin or shutil.which("ffmpeg")

    def _require_ffmpeg(self) -> str:
        if not self._ffmpeg:
            raise RuntimeError("未检测到 FFmpeg，无法执行音视频轻量编辑。")
        return self._ffmpeg

    def _run_ffmpeg(self, args: list[str], timeout: float = 120.0) -> None:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or "").strip().splitlines()[-3:]
            raise RuntimeError(f"FFmpeg 执行失败：{' | '.join(err)}")

    def trim_media(
        self,
        source_path: Path,
        start_sec: float,
        duration_sec: float,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        ffmpeg = self._require_ffmpeg()
        src = Path(source_path)
        if start_sec < 0 or duration_sec <= 0:
            raise ValueError("start_sec 必须 >= 0 且 duration_sec 必须 > 0")
        out = resolve_safe_save_path(src, output_path, suffix_tag="_trimmed")
        with tempfile.NamedTemporaryFile(suffix=out.suffix, dir=str(out.parent), delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            self._run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    f"{start_sec:.3f}",
                    "-i",
                    str(src),
                    "-t",
                    f"{duration_sec:.3f}",
                    "-c",
                    "copy",
                    str(tmp_path),
                ]
            )
            tmp_path.replace(out)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return EditResult(
            success=True,
            operation="media_trim",
            source_path=src,
            output_path=out,
            message=f"已裁剪片段（{start_sec:.1f}s 起，时长 {duration_sec:.1f}s）至 {out.name}",
            details={"start_sec": start_sec, "duration_sec": duration_sec},
        )

    def extract_audio(
        self,
        source_path: Path,
        *,
        audio_ext: str = ".mp3",
        output_path: Optional[Path] = None,
    ) -> EditResult:
        ffmpeg = self._require_ffmpeg()
        src = Path(source_path)
        out = resolve_safe_save_path(src, output_path, suffix_tag="_audio", new_ext=audio_ext)
        with tempfile.NamedTemporaryFile(suffix=out.suffix, dir=str(out.parent), delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            self._run_ffmpeg(
                [ffmpeg, "-y", "-i", str(src), "-vn", str(tmp_path)]
            )
            tmp_path.replace(out)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return EditResult(
            success=True,
            operation="media_extract_audio",
            source_path=src,
            output_path=out,
            message=f"已从视频提取音频为 {out.name}",
        )

    def adjust_volume(
        self,
        source_path: Path,
        volume_factor: float,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        ffmpeg = self._require_ffmpeg()
        src = Path(source_path)
        if volume_factor <= 0 or volume_factor > 5.0:
            raise ValueError("音量倍率需在 (0, 5.0] 范围内")
        out = resolve_safe_save_path(src, output_path, suffix_tag="_vol")
        with tempfile.NamedTemporaryFile(suffix=out.suffix, dir=str(out.parent), delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            self._run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(src),
                    "-af",
                    f"volume={volume_factor:.2f}",
                    "-c:v",
                    "copy",
                    str(tmp_path),
                ]
            )
            tmp_path.replace(out)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return EditResult(
            success=True,
            operation="media_adjust_volume",
            source_path=src,
            output_path=out,
            message=f"已将音量调整为 {volume_factor:.2f}x 并另存为 {out.name}",
            details={"volume_factor": volume_factor},
        )

    def capture_screenshot(
        self,
        source_path: Path,
        timestamp_sec: float = 0.0,
        output_path: Optional[Path] = None,
    ) -> EditResult:
        ffmpeg = self._require_ffmpeg()
        src = Path(source_path)
        out = resolve_safe_save_path(src, output_path, suffix_tag="_frame", new_ext=".png")
        with tempfile.NamedTemporaryFile(suffix=".png", dir=str(out.parent), delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            self._run_ffmpeg(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    f"{max(0.0, timestamp_sec):.3f}",
                    "-i",
                    str(src),
                    "-frames:v",
                    "1",
                    str(tmp_path),
                ]
            )
            tmp_path.replace(out)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
        return EditResult(
            success=True,
            operation="media_screenshot",
            source_path=src,
            output_path=out,
            message=f"已截取 {timestamp_sec:.1f}s 视频画面为 {out.name}",
        )
