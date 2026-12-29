"""PDF 预览适配器：复用 PyMuPDF (pymupdf) 实现按页渲染、缩略图、缩放、文本搜索、页面旋转与文字提取，支持显式释放文档句柄。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pymupdf

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload


class PdfPreviewAdapter(PreviewAdapter):
    adapter_id = "pdf_preview"
    display_name = "PDF 预览适配器 (PyMuPDF)"
    supported_extensions = frozenset({"pdf"})

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._open_docs: dict[str, pymupdf.Document] = {}

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower() == ".pdf"

    def _get_doc(self, file_path: Path) -> pymupdf.Document:
        key = str(file_path.resolve())
        with self._lock:
            doc = self._open_docs.get(key)
            if doc is None or doc.is_closed:
                doc = pymupdf.open(key)
                # 限制同时常驻句柄数防内存泄漏
                if len(self._open_docs) >= 6:
                    oldest_key = next(iter(self._open_docs))
                    old_doc = self._open_docs.pop(oldest_key)
                    if not old_doc.is_closed:
                        old_doc.close()
                self._open_docs[key] = doc
            return doc

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        doc = self._get_doc(file_path)
        meta = doc.metadata or {}
        first_rect = doc[0].rect if len(doc) > 0 else None
        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format="pdf",
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="pdf",
            editable=True,
            is_exact_layout=True,
            page_count=len(doc),
            attributes={
                "page_count": len(doc),
                "is_encrypted": bool(doc.is_encrypted),
                "title": meta.get("title", ""),
                "author": meta.get("author", ""),
                "creator": meta.get("creator", ""),
                "page_width_pt": round(first_rect.width, 1) if first_rect else 0,
                "page_height_pt": round(first_rect.height, 1) if first_rect else 0,
            },
        )

    def search_text(self, file_path: Path, query: str) -> list[dict[str, Any]]:
        """在 PDF 全文搜索关键字，返回命中页码与出现次数。"""
        if not query.strip():
            return []
        doc = self._get_doc(file_path)
        hits: list[dict[str, Any]] = []
        for idx in range(len(doc)):
            rects = doc[idx].search_for(query)
            if rects:
                hits.append({"page": idx + 1, "matches": len(rects)})
        return hits

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "pdf", self.adapter_id, error_message="预览已取消", cancelled=True)

        doc = self._get_doc(file_path)
        if len(doc) == 0:
            return PreviewPayload(False, "pdf", self.adapter_id, error_message="PDF 文件不包含任何页面")

        page_idx = max(0, min(int(opts.get("page", 0)), len(doc) - 1))
        zoom = float(opts.get("zoom", 1.5))
        if opts.get("thumbnail_only"):
            zoom = min(zoom, 0.35)
        rotate_deg = int(opts.get("rotate", 0)) % 360
        search_q = str(opts.get("search", "")).strip()

        page = doc[page_idx]
        mat = pymupdf.Matrix(zoom, zoom).prerotate(rotate_deg)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        img_bytes = pix.tobytes("png")
        page_text = page.get_text("text")

        search_hits = self.search_text(file_path, search_q) if search_q else []
        meta = self.get_preview_metadata(file_path)

        return PreviewPayload(
            success=True,
            preview_mode="pdf",
            adapter_id=self.adapter_id,
            title=f"{file_path.name} (第 {page_idx + 1}/{len(doc)} 页)",
            image_bytes=img_bytes,
            image_format="PNG",
            text_content=page_text,
            metadata=meta,
            structured_data={
                "page_index": page_idx,
                "page_number": page_idx + 1,
                "page_count": len(doc),
                "zoom": zoom,
                "rotate": rotate_deg,
                "search_hits": search_hits,
            },
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        with self._lock:
            if file_path is None:
                for doc in self._open_docs.values():
                    if not doc.is_closed:
                        doc.close()
                self._open_docs.clear()
            else:
                key = str(file_path.resolve())
                doc = self._open_docs.pop(key, None)
                if doc is not None and not doc.is_closed:
                    doc.close()
