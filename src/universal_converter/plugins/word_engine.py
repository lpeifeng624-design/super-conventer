"""Word 文档转换与高级处理引擎（python-docx + LibreOffice + markdown + BeautifulSoup）。

支持格式：DOC, DOCX, RTF, ODT, WPS, TXT, MD, HTML ↔ DOCX, DOC, RTF, ODT, TXT, MD, HTML, PDF。
高级处理：Word 合并、Word 拆分、提取内嵌图片、提取文本、属性与字数统计。
"""

from __future__ import annotations

import html as html_mod
import logging
import re
import threading
import zipfile
from pathlib import Path
from typing import Any

import chardet
import docx
import markdown as md_lib
from bs4 import BeautifulSoup
from docx.shared import Pt

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

from .libreoffice_runner import LibreOfficeRunner

logger = logging.getLogger(__name__)


def read_text_with_encoding(file_path: Path) -> tuple[str, str]:
    """自动检测 UTF-8 / UTF-8-BOM / GBK 编码并读取文本。"""
    raw = file_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig"), "utf-8-sig"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    detected = chardet.detect(raw[:32768])
    enc = (detected.get("encoding") or "gbk").lower()
    if "gb" in enc or "big5" in enc:
        enc = "gb18030"
    try:
        return raw.decode(enc), enc
    except Exception:
        return raw.decode("utf-8", errors="replace"), "utf-8 (fallback)"


def sanitize_html_content(raw_html: str) -> str:
    """移除脚本、内嵌框架与危险事件属性，防止 HTML 转换时执行恶意内容。"""
    soup = BeautifulSoup(raw_html, "lxml")
    for tag in soup(["script", "iframe", "object", "embed"]):
        tag.decompose()
    for elem in soup.find_all(True):
        for attr in list(elem.attrs.keys()):
            if attr.lower().startswith("on"):
                del elem.attrs[attr]
    return str(soup)


class WordDocumentPlugin(ConverterPlugin):
    """Word 办公文档全能转换与高级处理插件。"""

    _INPUTS = frozenset({"doc", "docx", "rtf", "odt", "wps", "txt", "md", "html"})
    _OUTPUTS = frozenset({"docx", "doc", "rtf", "odt", "txt", "md", "html", "pdf"})

    @property
    def plugin_id(self) -> str:
        return "word_engine"

    @property
    def display_name(self) -> str:
        return "Word 办公文档引擎（DOC/DOCX/RTF/ODT/MD/HTML/TXT ↔ PDF）"

    @property
    def category(self) -> str:
        return "document"

    @property
    def priority(self) -> int:
        return 14

    @property
    def supported_input_formats(self) -> set[str]:
        return set(self._INPUTS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(self._OUTPUTS)

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in self._INPUTS or dst not in self._OUTPUTS:
            return False
        # 纯文本/MD/HTML 互转交由更专精的 text_data_engine（仅处理涉及 Word/ODT/RTF/PDF 的路径）
        pure_text_set = {"txt", "md", "html"}
        if src in pure_text_set and dst in pure_text_set:
            return False
        if src == "txt" and dst == "pdf":
            return False  # 由 pdf_engine 处理
        # 需要 LibreOffice 的路径检测可用性
        needs_lo = (
            src in {"doc", "rtf", "odt", "wps"}
            or dst in {"doc", "rtf", "odt", "pdf"}
            or (src == "docx" and dst == "html")
        )
        if needs_lo:
            ok, _ = LibreOfficeRunner.is_available()
            return ok
        return True

    def is_available(self) -> tuple[bool, str]:
        lo_ok, lo_msg = LibreOfficeRunner.is_available()
        if lo_ok:
            return True, f"python-docx + {lo_msg}"
        return True, "python-docx 已就绪（LibreOffice 未安装，DOC/RTF/ODT/PDF 转换受限）"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                "operation",
                "Word 高级操作",
                "choice",
                "convert",
                choices=("convert", "merge", "split", "extract_images"),
            ),
            ParameterSpec("split_by_heading", "按一级标题拆分", "bool", True),
        ]

    @staticmethod
    def inspect_docx_metadata(file_path: Path) -> dict[str, Any]:
        """读取 DOCX 文档属性、段落数、表格数、图片数与字数统计。"""
        doc = docx.Document(str(file_path))
        props = doc.core_properties
        paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        full_text = "\n".join(paragraphs)
        # 统计中文字数 + 英文单词数
        cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", full_text))
        en_words = len(re.findall(r"[A-Za-z0-9]+", full_text))
        word_count = cjk_chars + en_words

        image_count = 0
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                image_count = sum(1 for n in zf.namelist() if n.startswith("word/media/"))
        except Exception:
            pass

        return {
            "filename": file_path.name,
            "title": props.title or "",
            "author": props.author or "",
            "subject": props.subject or "",
            "paragraph_count": len(paragraphs),
            "table_count": len(doc.tables),
            "image_count": image_count,
            "word_count": word_count,
            "char_count": len(full_text),
            "file_size_bytes": file_path.stat().st_size,
            "preview_text": full_text[:1500],
        }

    @staticmethod
    def _docx_to_txt(input_path: Path, output_path: Path) -> list[Path]:
        doc = docx.Document(str(input_path))
        lines: list[str] = []
        for para in doc.paragraphs:
            lines.append(para.text)
        for table in doc.tables:
            lines.append("")
            for row in table.rows:
                lines.append("\t".join(cell.text.strip().replace("\n", " ") for cell in row.cells))
        output_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
        return [output_path]

    @staticmethod
    def _docx_to_md(input_path: Path, output_path: Path) -> list[Path]:
        doc = docx.Document(str(input_path))
        md_lines: list[str] = []

        for para in doc.paragraphs:
            style_name = (para.style.name if para.style else "").lower()
            parts: list[str] = []
            for run in para.runs:
                t = run.text
                if not t:
                    continue
                if run.bold and run.italic:
                    t = f"***{t}***"
                elif run.bold:
                    t = f"**{t}**"
                elif run.italic:
                    t = f"*{t}*"
                parts.append(t)
            text = "".join(parts).strip() or para.text.strip()
            if not text:
                continue
            if "heading 1" in style_name or style_name == "title":
                md_lines.append(f"# {text}")
            elif "heading 2" in style_name:
                md_lines.append(f"## {text}")
            elif "heading 3" in style_name:
                md_lines.append(f"### {text}")
            elif "heading" in style_name:
                md_lines.append(f"#### {text}")
            elif "list bullet" in style_name:
                md_lines.append(f"- {text}")
            elif "list number" in style_name:
                md_lines.append(f"1. {text}")
            else:
                md_lines.append(text)
            md_lines.append("")

        for table in doc.tables:
            if not table.rows:
                continue
            rows_data = [[c.text.strip().replace("\n", " ") for c in r.cells] for r in table.rows]
            header = rows_data[0]
            md_lines.append("| " + " | ".join(header) + " |")
            md_lines.append("| " + " | ".join("---" for _ in header) + " |")
            for r in rows_data[1:]:
                md_lines.append("| " + " | ".join(r) + " |")
            md_lines.append("")

        output_path.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")
        return [output_path]

    @staticmethod
    def _html_to_docx(raw_html: str, output_path: Path) -> list[Path]:
        safe_html = sanitize_html_content(raw_html)
        soup = BeautifulSoup(safe_html, "lxml")
        body = soup.body or soup
        doc = docx.Document()

        for elem in body.children:
            name = getattr(elem, "name", None)
            if not name:
                txt = str(elem).strip()
                if txt:
                    doc.add_paragraph(txt)
                continue
            name = name.lower()
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                level = min(int(name[1]), 4)
                doc.add_heading(elem.get_text(" ", strip=True), level=level)
            elif name == "p":
                p = doc.add_paragraph()
                for child in elem.children:
                    cname = getattr(child, "name", None)
                    if not cname:
                        p.add_run(str(child))
                    elif cname in {"strong", "b"}:
                        run = p.add_run(child.get_text())
                        run.bold = True
                    elif cname in {"em", "i"}:
                        run = p.add_run(child.get_text())
                        run.italic = True
                    elif cname == "code":
                        run = p.add_run(child.get_text())
                        run.font.name = "Consolas"
                        run.font.size = Pt(10)
                    else:
                        p.add_run(child.get_text())
            elif name in {"ul", "ol"}:
                style = "List Bullet" if name == "ul" else "List Number"
                for li in elem.find_all("li", recursive=False):
                    doc.add_paragraph(li.get_text(" ", strip=True), style=style)
            elif name == "table":
                trs = elem.find_all("tr")
                if trs:
                    max_cols = max(len(tr.find_all(["th", "td"])) for tr in trs)
                    if max_cols > 0:
                        tbl = doc.add_table(rows=len(trs), cols=max_cols)
                        tbl.style = "Table Grid"
                        for r_i, tr in enumerate(trs):
                            cells = tr.find_all(["th", "td"])
                            for c_i, cell in enumerate(cells):
                                tbl.cell(r_i, c_i).text = cell.get_text(" ", strip=True)
            elif name == "pre":
                p = doc.add_paragraph()
                run = p.add_run(elem.get_text())
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)
            else:
                txt = elem.get_text(" ", strip=True)
                if txt:
                    doc.add_paragraph(txt)

        doc.save(str(output_path))
        return [output_path]

    @staticmethod
    def _txt_to_docx(input_path: Path, output_path: Path) -> list[Path]:
        text, _ = read_text_with_encoding(input_path)
        doc = docx.Document()
        for line in text.splitlines():
            doc.add_paragraph(line)
        doc.save(str(output_path))
        return [output_path]

    @staticmethod
    def _merge_docx(inputs: list[Path], output_path: Path) -> list[Path]:
        if len(inputs) < 2:
            raise ConversionError("Word 合并至少需要 2 个 DOCX 文件。")
        merged = docx.Document()
        for idx, path in enumerate(inputs):
            if idx > 0:
                merged.add_page_break()
            src = docx.Document(str(path))
            for para in src.paragraphs:
                new_p = merged.add_paragraph(style=para.style.name if para.style else None)
                for run in para.runs:
                    nr = new_p.add_run(run.text)
                    nr.bold = run.bold
                    nr.italic = run.italic
                    nr.underline = run.underline
            for tbl in src.tables:
                if not tbl.rows:
                    continue
                nt = merged.add_table(rows=len(tbl.rows), cols=len(tbl.columns))
                nt.style = "Table Grid"
                for r_i, row in enumerate(tbl.rows):
                    for c_i, cell in enumerate(row.cells):
                        nt.cell(r_i, c_i).text = cell.text
        merged.save(str(output_path))
        return [output_path]

    @staticmethod
    def _split_docx(input_path: Path, output_path: Path) -> list[Path]:
        """按一级标题（Heading 1）拆分 DOCX，若无一级标题则按每 20 段落拆分。"""
        src = docx.Document(str(input_path))
        sections: list[list[tuple[str, str]]] = []
        current: list[tuple[str, str]] = []

        has_h1 = any(
            p.style and "heading 1" in p.style.name.lower() and p.text.strip()
            for p in src.paragraphs
        )

        if has_h1:
            for p in src.paragraphs:
                if p.style and "heading 1" in p.style.name.lower() and p.text.strip():
                    if current:
                        sections.append(current)
                    current = [(p.style.name, p.text)]
                elif p.text.strip():
                    current.append((p.style.name if p.style else "Normal", p.text))
            if current:
                sections.append(current)
        else:
            non_empty = [
                (p.style.name if p.style else "Normal", p.text)
                for p in src.paragraphs
                if p.text.strip()
            ]
            chunk_size = 20
            for i in range(0, max(1, len(non_empty)), chunk_size):
                sections.append(non_empty[i : i + chunk_size])

        produced: list[Path] = []
        for idx, items in enumerate(sections):
            out_doc = docx.Document()
            for style_name, text in items:
                try:
                    out_doc.add_paragraph(text, style=style_name)
                except Exception:
                    out_doc.add_paragraph(text)
            part_path = output_path.with_name(f"{output_path.stem}_part_{idx + 1}.docx")
            out_doc.save(str(part_path))
            produced.append(part_path)
        return produced

    @staticmethod
    def _extract_docx_images(input_path: Path, output_path: Path) -> list[Path]:
        produced: list[Path] = []
        with zipfile.ZipFile(input_path, "r") as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/") and not n.endswith("/")]
            if not media:
                raise ConversionError("该 DOCX 文档中不包含内嵌图片。")
            for idx, member in enumerate(media):
                ext = Path(member).suffix or ".png"
                dest = output_path.with_name(f"{output_path.stem}_img_{idx + 1}{ext}")
                dest.write_bytes(zf.read(member))
                produced.append(dest)
        return produced

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        def emit(pct: int, msg: str) -> None:
            if progress_callback:
                progress_callback(pct, msg)

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        src_fmt = (request.source_format or request.input_path.suffix.lstrip(".")).lower()
        dst_fmt = request.target_format.strip().lower().lstrip(".")
        op = str(request.options.get("operation", "convert")).strip().lower()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # 高级 DOCX 操作
        if src_fmt == "docx" and op == "merge":
            emit(40, "正在合并多个 Word 文档...")
            res = self._merge_docx([request.input_path, *request.extra_inputs], output_path)
            emit(100, "Word 文档合并完成")
            return res
        if src_fmt == "docx" and op == "split":
            emit(40, "正在拆分 Word 文档...")
            res = self._split_docx(request.input_path, output_path)
            emit(100, f"已拆分为 {len(res)} 个 Word 文档")
            return res
        if src_fmt == "docx" and op == "extract_images":
            emit(40, "正在提取 Word 内嵌图片...")
            res = self._extract_docx_images(request.input_path, output_path)
            emit(100, f"已提取 {len(res)} 张图片")
            return res

        # 直接结构化转换路径
        if src_fmt == "docx" and dst_fmt == "txt":
            emit(40, "正在提取 DOCX 文本...")
            res = self._docx_to_txt(request.input_path, output_path)
            emit(100, "DOCX 转 TXT 完成")
            return res

        if src_fmt == "docx" and dst_fmt == "md":
            emit(40, "正在将 DOCX 结构化转换为 Markdown...")
            res = self._docx_to_md(request.input_path, output_path)
            emit(100, "DOCX 转 Markdown 完成")
            return res

        if src_fmt == "md" and dst_fmt == "docx":
            emit(35, "正在解析 Markdown 并构建 DOCX 结构...")
            md_text, _ = read_text_with_encoding(request.input_path)
            rendered_html = md_lib.markdown(md_text, extensions=["tables", "fenced_code"])
            res = self._html_to_docx(rendered_html, output_path)
            emit(100, "Markdown 转 DOCX 完成")
            return res

        if src_fmt == "html" and dst_fmt == "docx":
            emit(35, "正在清理 HTML 并转换为 DOCX...")
            raw_html, _ = read_text_with_encoding(request.input_path)
            res = self._html_to_docx(raw_html, output_path)
            emit(100, "HTML 转 DOCX 完成")
            return res

        if src_fmt == "txt" and dst_fmt == "docx":
            emit(40, "正在将 TXT 转换为 DOCX...")
            res = self._txt_to_docx(request.input_path, output_path)
            emit(100, "TXT 转 DOCX 完成")
            return res

        if src_fmt == "md" and dst_fmt == "pdf":
            emit(30, "正在将 Markdown 渲染为安全 HTML 并通过 LibreOffice 转 PDF...")
            md_text, _ = read_text_with_encoding(request.input_path)
            html_body = md_lib.markdown(md_text, extensions=["tables", "fenced_code"])
            full_html = (
                "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                "<style>body{font-family:sans-serif;line-height:1.6;padding:20px;}"
                "table{border-collapse:collapse;width:100%;}th,td{border:1px solid #999;padding:6px;}</style>"
                f"</head><body>{sanitize_html_content(html_body)}</body></html>"
            )
            tmp_html = output_path.with_suffix(".tmp.html")
            tmp_html.write_text(full_html, encoding="utf-8")
            try:
                LibreOfficeRunner.convert(tmp_html, "pdf", output_path, cancel_event=cancel_event)
            finally:
                tmp_html.unlink(missing_ok=True)
            emit(100, "Markdown 转 PDF 完成")
            return [output_path]

        if src_fmt == "html" and dst_fmt == "pdf":
            emit(30, "正在清理 HTML 脚本并通过 LibreOffice 渲染 PDF...")
            raw_html, _ = read_text_with_encoding(request.input_path)
            safe_html = sanitize_html_content(raw_html)
            tmp_html = output_path.with_suffix(".safe.html")
            tmp_html.write_text(safe_html, encoding="utf-8")
            try:
                LibreOfficeRunner.convert(tmp_html, "pdf", output_path, cancel_event=cancel_event)
            finally:
                tmp_html.unlink(missing_ok=True)
            emit(100, "HTML 转 PDF 完成")
            return [output_path]

        # 其余 DOC / DOCX / RTF / ODT / WPS 互转及转 PDF / HTML 统一由隔离 LibreOffice 执行
        emit(25, f"正在调用 LibreOffice 执行 {src_fmt.upper()} → {dst_fmt.upper()}...")
        LibreOfficeRunner.convert(
            request.input_path,
            dst_fmt,
            output_path,
            cancel_event=cancel_event,
        )
        emit(100, f"{src_fmt.upper()} → {dst_fmt.upper()} 转换完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出文件不存在或为空"
        if output_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".emf", ".wmf"}:
            return True, f"提取图片校验通过（{output_path.stat().st_size} bytes）"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "docx":
            try:
                docx.Document(str(output_path))
                return True, "DOCX 结构校验通过"
            except Exception as exc:
                return False, f"DOCX 无法打开：{exc}"
        if exp == "pdf":
            with output_path.open("rb") as fh:
                return (fh.read(5).startswith(b"%PDF-"), "PDF 文件头校验")
        if exp in {"txt", "md", "html", "rtf"}:
            output_path.read_bytes()
            return True, f"{exp.upper()} 文件校验通过"
        if exp == "odt":
            with output_path.open("rb") as fh:
                return (fh.read(2) == b"PK", "ODT 容器校验")
        return True, "校验通过"
