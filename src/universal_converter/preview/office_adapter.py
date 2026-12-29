"""Office 文档预览适配器：支持 DOCX/XLSX/PPTX/ODT/ODS/ODP，严格区分结构化内容预览与 LibreOffice 原始版式渲染，绝不将纯文本冒充原始版式。"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload


class OfficePreviewAdapter(PreviewAdapter):
    adapter_id = "office_preview"
    display_name = "Office 文档预览适配器 (python-docx / openpyxl / python-pptx)"
    supported_extensions = frozenset({"docx", "xlsx", "pptx", "odt", "ods", "odp"})

    def can_preview(self, file_path: Path) -> bool:
        return file_path.suffix.lower().lstrip(".") in self.supported_extensions

    @staticmethod
    def libreoffice_path() -> str | None:
        return shutil.which("soffice") or shutil.which("libreoffice")

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        lo_path = self.libreoffice_path()
        attrs: dict[str, Any] = {
            "libreoffice_installed": bool(lo_path),
            "libreoffice_path": lo_path or "",
        }
        editable = ext == "xlsx"
        page_count = 1
        warnings: list[str] = []

        if ext == "docx":
            import docx

            doc = docx.Document(str(file_path))
            headings = [p.text.strip() for p in doc.paragraphs if p.style and p.style.name.startswith("Heading") and p.text.strip()]
            attrs.update(
                {
                    "paragraph_count": len(doc.paragraphs),
                    "table_count": len(doc.tables),
                    "inline_image_count": len(doc.inline_shapes),
                    "headings": headings[:50],
                }
            )
            warnings.append("当前为 Word 结构化内容预览（段落、标题层级、表格与图片统计），非像素级原始打印版式。")
        elif ext == "xlsx":
            import openpyxl

            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=False)
            try:
                attrs["sheets"] = list(wb.sheetnames)
                attrs["sheet_count"] = len(wb.sheetnames)
                page_count = len(wb.sheetnames)
            finally:
                wb.close()
        elif ext == "pptx":
            from pptx import Presentation

            prs = Presentation(str(file_path))
            attrs["slide_count"] = len(prs.slides)
            page_count = len(prs.slides)
            warnings.append("当前为幻灯片结构化内容预览（标题、正文与备注），像素级排版需借助 LibreOffice 渲染。")
        else:
            warnings.append(
                f"OpenDocument 格式（.{ext}）结构预览受限；"
                + ("本机已检测到 LibreOffice，可转为 PDF 进行高保真版式查看。" if lo_path else "未检测到 LibreOffice，无法进行原始版式渲染。")
            )

        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="office",
            editable=editable,
            is_exact_layout=False,  # 诚实标明：结构化预览不冒充原始版式
            page_count=max(1, page_count),
            attributes=attrs,
            warnings=warnings,
        )

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "office", self.adapter_id, error_message="预览已取消", cancelled=True)

        ext = file_path.suffix.lower().lstrip(".")
        meta = self.get_preview_metadata(file_path)

        if ext == "docx":
            import docx

            doc = docx.Document(str(file_path))
            headings: list[dict[str, Any]] = []
            lines: list[str] = []
            for p in doc.paragraphs:
                txt = p.text.strip()
                if not txt:
                    continue
                style_name = p.style.name if p.style else ""
                if style_name.startswith("Heading"):
                    headings.append({"style": style_name, "text": txt})
                    lines.append(f"[{style_name}] {txt}")
                else:
                    lines.append(txt)
            tables_preview: list[list[list[str]]] = []
            for tbl in doc.tables[:20]:
                rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows[:50]]
                tables_preview.append(rows)
            return PreviewPayload(
                success=True,
                preview_mode="office",
                adapter_id=self.adapter_id,
                title=file_path.name,
                text_content="\n\n".join(lines),
                metadata=meta,
                structured_data={
                    "kind": "docx",
                    "headings": headings,
                    "tables": tables_preview,
                    "table_count": len(doc.tables),
                    "image_count": len(doc.inline_shapes),
                    "is_exact_layout": False,
                },
                warnings=list(meta.warnings),
            )

        if ext == "xlsx":
            import openpyxl

            max_rows = int(opts.get("max_rows", 200))
            max_cols = int(opts.get("max_cols", 30))
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=False)
            try:
                sheet_names = list(wb.sheetnames)
                target_sheet = str(opts.get("sheet") or (sheet_names[0] if sheet_names else ""))
                if target_sheet not in sheet_names and sheet_names:
                    target_sheet = sheet_names[0]
                ws = wb[target_sheet]
                rows_data: list[list[str]] = []
                for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if r_idx >= max_rows:
                        break
                    rows_data.append(["" if v is None else str(v) for v in row[:max_cols]])
            finally:
                wb.close()
            return PreviewPayload(
                success=True,
                preview_mode="office",
                adapter_id=self.adapter_id,
                title=f"{file_path.name} [{target_sheet}]",
                text_content="\n".join("\t".join(r) for r in rows_data[:50]),
                metadata=meta,
                structured_data={
                    "kind": "xlsx",
                    "sheets": sheet_names,
                    "active_sheet": target_sheet,
                    "rows": rows_data,
                    "row_count": len(rows_data),
                    "col_count": max((len(r) for r in rows_data), default=0),
                },
                warnings=list(meta.warnings),
            )

        if ext == "pptx":
            from pptx import Presentation

            prs = Presentation(str(file_path))
            slide_idx = max(0, min(int(opts.get("slide", 0)), max(0, len(prs.slides) - 1)))
            slides_outline: list[dict[str, Any]] = []
            for idx, slide in enumerate(prs.slides):
                texts = [sh.text.strip() for sh in slide.shapes if getattr(sh, "has_text_frame", False) and sh.text.strip()]
                slides_outline.append(
                    {
                        "index": idx,
                        "title": texts[0] if texts else f"幻灯片 {idx + 1}",
                        "body": "\n".join(texts[1:]) if len(texts) > 1 else "",
                    }
                )
            active_slide = slides_outline[slide_idx] if slides_outline else {"title": "", "body": ""}
            return PreviewPayload(
                success=True,
                preview_mode="office",
                adapter_id=self.adapter_id,
                title=f"{file_path.name} (幻灯片 {slide_idx + 1}/{len(prs.slides)})",
                text_content=f"{active_slide['title']}\n\n{active_slide['body']}".strip(),
                metadata=meta,
                structured_data={
                    "kind": "pptx",
                    "slide_count": len(prs.slides),
                    "active_slide": slide_idx,
                    "slides": slides_outline,
                    "is_exact_layout": False,
                },
                warnings=list(meta.warnings),
            )

        # ODT/ODS/ODP 基础结构说明
        return PreviewPayload(
            success=True,
            preview_mode="office",
            adapter_id=self.adapter_id,
            title=file_path.name,
            text_content=f"OpenDocument 文件（.{ext}），文件大小 {file_path.stat().st_size} 字节。建议使用 LibreOffice 转为 PDF 查看精确版式。",
            metadata=meta,
            structured_data={"kind": ext, "libreoffice_installed": bool(self.libreoffice_path()), "is_exact_layout": False},
            warnings=list(meta.warnings),
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        return None
