"""电子书格式转换、元数据读取、封面/图片提取与 DRM 合规检查引擎。

支持格式：
- 原生支持（ebooklib + BeautifulSoup + python-docx + PyMuPDF + defusedxml）：
  EPUB ↔ PDF / TXT / HTML / DOCX / MD，以及 FB2 → EPUB
- 扩展支持（需外部 Calibre `ebook-convert`）：
  MOBI、AZW3（缺失时明确提示安装 Calibre，绝不伪造结果）
- 版权保护合规：检测到 DRM（如 EPUB encryption.xml / rights.xml）时直接拒绝转换并明确告知，严禁绕过 DRM。
"""

from __future__ import annotations

import html
import logging
import subprocess
import threading
import zipfile
from pathlib import Path
from typing import Any

import chardet
import defusedxml.ElementTree as SafeET
import docx
import ebooklib
import markdown as md_lib
import pymupdf
from bs4 import BeautifulSoup
from ebooklib import epub

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard

logger = logging.getLogger(__name__)

EBOOK_NATIVE_INPUTS = frozenset({"epub", "pdf", "txt", "html", "docx", "md", "fb2"})
EBOOK_NATIVE_OUTPUTS = frozenset({"epub", "pdf", "txt", "html", "docx"})
CALIBRE_EXTENDED_FORMATS = frozenset({"mobi", "azw3"})

_EPUB_CSS = """
body { font-family: "Noto Sans CJK SC", "Microsoft YaHei", sans-serif; line-height: 1.65; margin: 1.2em; color: #222; }
h1, h2, h3 { color: #111; margin-top: 1.2em; }
p { margin: 0.6em 0; text-indent: 0; }
img { max-width: 100%; height: auto; }
"""


class EbookEnginePlugin(ConverterPlugin):
    """电子书格式转换与结构检测引擎插件。"""

    @property
    def plugin_id(self) -> str:
        return "ebook_engine"

    @property
    def display_name(self) -> str:
        return "电子书引擎（EPUB / FB2 ↔ PDF / DOCX / HTML / MD / TXT；MOBI/AZW3 需 Calibre）"

    @property
    def plugin_version(self) -> str:
        return "1.0.0"

    @property
    def category(self) -> str:
        return "ebook"

    @property
    def priority(self) -> int:
        return 14

    @property
    def supported_input_formats(self) -> set[str]:
        return set(EBOOK_NATIVE_INPUTS | CALIBRE_EXTENDED_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(EBOOK_NATIVE_OUTPUTS | CALIBRE_EXTENDED_FORMATS)

    @property
    def capabilities(self) -> tuple[str, ...]:
        return (
            "format_conversion",
            "metadata_read",
            "cover_extract",
            "toc_inspection",
            "image_extract",
            "drm_detection",
        )

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("EbookLib", "beautifulsoup4", "python-docx", "PyMuPDF", "defusedxml", "calibre (可选)")

    @property
    def min_dependency_versions(self) -> dict[str, str]:
        return {"EbookLib": "0.18", "PyMuPDF": "1.24", "calibre": "6.0"}

    @property
    def quality_limits(self) -> str:
        return (
            "PDF 转 EPUB 无法保证原始固定版面、分页与目录层级完全保留；"
            "受 DRM 保护的电子书不支持转换；MOBI/AZW3 依赖本机安装 Calibre。"
        )

    def is_available(self) -> tuple[bool, str]:
        cal = ExternalToolManager.check_calibre()
        cal_note = f"Calibre 就绪 ({cal.version})" if cal.available else "未安装 Calibre（MOBI/AZW3 不可用）"
        return True, f"EbookLib 原生引擎已就绪；{cal_note}"

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src == dst:
            return False
        # 至少一端为电子书专属格式，避免抢占常规 DOCX<->PDF / HTML<->PDF 路由
        ebook_specific = {"epub", "fb2", "mobi", "azw3"}
        if src not in ebook_specific and dst not in ebook_specific:
            return False
        return src in self.supported_input_formats and dst in self.supported_output_formats

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("book_title", "自定义书名（可选）", "str", ""),
            ParameterSpec("book_author", "自定义作者（可选）", "str", ""),
            ParameterSpec("language", "语言代码", "choice", "zh", choices=("zh", "en", "ja")),
        ]

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        warnings: list[str] = []
        if src == "pdf" and dst == "epub":
            warnings.append(
                "PDF → EPUB：PDF 为固定版面格式，转换为流式 EPUB 后通常无法完整保留原始分页、多栏排版及复杂目录结构。"
            )
        if src in CALIBRE_EXTENDED_FORMATS or dst in CALIBRE_EXTENDED_FORMATS:
            if not ExternalToolManager.check_calibre().available:
                warnings.append(f"{src.upper()}/{dst.upper()} 转换需要本机安装 Calibre (ebook-convert)。")
        return warnings

    @staticmethod
    def _check_epub_drm(epub_path: Path) -> bool:
        """检查 EPUB 是否存在 DRM 加密声明（encryption.xml / rights.xml）。"""
        try:
            with zipfile.ZipFile(epub_path, "r") as zf:
                names = {n.lower() for n in zf.namelist()}
                if "meta-inf/rights.xml" in names:
                    return True
                if "meta-inf/encryption.xml" in names:
                    raw = zf.read("META-INF/encryption.xml").decode("utf-8", errors="ignore").lower()
                    # 仅字体的常规混淆（font mangling）不视为内容 DRM；若加密了 xhtml/html 则为 DRM
                    if "encrypteddata" in raw and (".xhtml" in raw or ".html" in raw or "adobe" in raw or "drm" in raw):
                        return True
        except Exception:
            pass
        return False

    @classmethod
    def inspect_ebook(cls, file_path: Path) -> dict[str, Any]:
        """读取电子书元数据（书名、作者、出版社、语言）、章节目录、图片数量与 DRM 状态。"""
        ext = file_path.suffix.lower().lstrip(".")
        size = file_path.stat().st_size if file_path.exists() else 0

        if ext == "epub":
            drm = cls._check_epub_drm(file_path)
            if drm:
                return {
                    "filename": file_path.name,
                    "format": "EPUB",
                    "file_size_bytes": size,
                    "title": file_path.stem,
                    "author": "未知",
                    "publisher": "未知",
                    "language": "未知",
                    "chapters": [],
                    "chapter_count": 0,
                    "image_count": 0,
                    "has_cover": False,
                    "drm_protected": True,
                }
            try:
                book = epub.read_epub(str(file_path))
            except Exception as exc:
                raise ConversionError(f"EPUB 文件损坏或无法读取：{exc}") from exc

            def _meta(key: str, default: str = "未知") -> str:
                vals = book.get_metadata("DC", key)
                return str(vals[0][0]) if vals and vals[0] else default

            chapters: list[str] = []
            for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT):
                soup = BeautifulSoup(item.get_content(), "html.parser")
                h = soup.find(["h1", "h2", "h3", "title"])
                label = h.get_text(strip=True) if h else item.get_name()
                if label:
                    chapters.append(label)

            images = list(book.get_items_of_type(ebooklib.ITEM_IMAGE))
            covers = list(book.get_items_of_type(ebooklib.ITEM_COVER))
            has_cover = bool(covers) or any("cover" in (img.get_name() or "").lower() for img in images)

            return {
                "filename": file_path.name,
                "format": "EPUB",
                "file_size_bytes": size,
                "title": _meta("title", file_path.stem),
                "author": _meta("creator", "未知"),
                "publisher": _meta("publisher", "未知"),
                "language": _meta("language", "未知"),
                "chapters": chapters,
                "chapter_count": len(chapters),
                "image_count": len(images),
                "has_cover": has_cover,
                "drm_protected": False,
            }

        if ext == "fb2":
            try:
                root = SafeET.fromstring(file_path.read_bytes())
                ns = ""
                if root.tag.startswith("{"):
                    ns = root.tag.split("}")[0] + "}"
                title_el = root.find(f".//{ns}book-title")
                first_el = root.find(f".//{ns}author/{ns}first-name")
                last_el = root.find(f".//{ns}author/{ns}last-name")
                author = " ".join(x.text.strip() for x in (first_el, last_el) if x is not None and x.text) or "未知"
                sections = root.findall(f".//{ns}body/{ns}section")
                chapters = []
                for idx, sec in enumerate(sections, start=1):
                    t_el = sec.find(f"{ns}title")
                    chapters.append(" ".join(t_el.itertext()).strip() if t_el is not None else f"第 {idx} 章")
                return {
                    "filename": file_path.name,
                    "format": "FB2",
                    "file_size_bytes": size,
                    "title": title_el.text.strip() if title_el is not None and title_el.text else file_path.stem,
                    "author": author,
                    "publisher": "未知",
                    "language": "未知",
                    "chapters": chapters,
                    "chapter_count": len(chapters),
                    "image_count": len(root.findall(f".//{ns}binary")),
                    "has_cover": False,
                    "drm_protected": False,
                }
            except Exception as exc:
                raise ConversionError(f"FB2 文件解析失败：{exc}") from exc

        return {
            "filename": file_path.name,
            "format": ext.upper(),
            "file_size_bytes": size,
            "title": file_path.stem,
            "author": "未知",
            "publisher": "未知",
            "language": "未知",
            "chapters": [],
            "chapter_count": 0,
            "image_count": 0,
            "has_cover": False,
            "drm_protected": False,
        }

    @classmethod
    def extract_images(cls, epub_path: Path, output_dir: Path) -> list[Path]:
        """从 EPUB 提取所有内嵌图片资源（含封面）。"""
        if cls._check_epub_drm(epub_path):
            raise ConversionError("该 EPUB 受 DRM 版权保护，不支持提取内容。")
        output_dir.mkdir(parents=True, exist_ok=True)
        book = epub.read_epub(str(epub_path))
        saved: list[Path] = []
        for idx, item in enumerate(book.get_items_of_type(ebooklib.ITEM_IMAGE), start=1):
            raw_name = Path(item.get_name()).name or f"image_{idx}.png"
            safe_name = SecurityGuard.sanitize_filename(Path(raw_name).stem) + (Path(raw_name).suffix or ".png")
            out_file = output_dir / safe_name
            out_file.write_bytes(item.get_content())
            saved.append(out_file)
        return saved

    @staticmethod
    def _read_text_auto_encoding(file_path: Path) -> str:
        raw = file_path.read_bytes()
        detected = chardet.detect(raw[:65536])
        enc = detected.get("encoding") or "utf-8"
        for candidate in (enc, "utf-8-sig", "utf-8", "gb18030"):
            try:
                return raw.decode(candidate)
            except Exception:
                continue
        return raw.decode("utf-8", errors="replace")

    @staticmethod
    def _build_epub_from_chapters(
        output_path: Path,
        *,
        title: str,
        author: str,
        language: str,
        chapters: list[tuple[str, str]],
        images: list[tuple[str, str, bytes]] | None = None,
    ) -> None:
        book = epub.EpubBook()
        book.set_identifier(f"uc-ebook-{SecurityGuard.sanitize_filename(title)}")
        book.set_title(title)
        book.set_language(language)
        if author:
            book.add_author(author)

        style = epub.EpubItem(uid="style_default", file_name="style/main.css", media_type="text/css", content=_EPUB_CSS)
        book.add_item(style)

        if images:
            for idx, (fname, media_type, content) in enumerate(images, start=1):
                img_item = epub.EpubItem(uid=f"img_{idx}", file_name=f"images/{fname}", media_type=media_type, content=content)
                book.add_item(img_item)

        epub_chapters: list[epub.EpubHtml] = []
        for idx, (chap_title, body_html) in enumerate(chapters, start=1):
            c = epub.EpubHtml(title=chap_title, file_name=f"chap_{idx:03d}.xhtml", lang=language)
            c.content = f"<html><head><title>{html.escape(chap_title)}</title></head><body>{body_html}</body></html>"
            c.add_item(style)
            book.add_item(c)
            epub_chapters.append(c)

        book.toc = tuple(epub_chapters)
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = ["nav", *epub_chapters]
        epub.write_epub(str(output_path), book)

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src = (request.source_format or request.input_path.suffix).strip().lower().lstrip(".")
        dst = request.target_format.strip().lower().lstrip(".")

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if src in CALIBRE_EXTENDED_FORMATS or dst in CALIBRE_EXTENDED_FORMATS:
            return self._convert_via_calibre(request, output_path, src, dst, progress_callback)

        if src == "epub" and self._check_epub_drm(request.input_path):
            raise ConversionError(
                "检测到该电子书受 DRM 版权保护（存在加密权利声明）。"
                "Universal Converter 严格遵守版权保护规范，不支持绕过 DRM 或直接转换受保护电子书。"
            )

        title = str(request.options.get("book_title", "")).strip() or request.input_path.stem
        author = str(request.options.get("book_author", "")).strip() or "Universal Converter"
        lang = str(request.options.get("language", "zh")).strip() or "zh"

        if progress_callback:
            progress_callback(20, f"正在解析 {src.upper()} 电子书结构...")

        if src == "epub":
            return self._convert_from_epub(request.input_path, dst, output_path, progress_callback, cancel_event)

        if dst == "epub":
            return self._convert_to_epub(
                request.input_path, src, output_path, title, author, lang, progress_callback, cancel_event
            )

        raise ConversionError(f"电子书引擎暂不支持 {src.upper()} → {dst.upper()} 转换。")

    def _convert_from_epub(
        self,
        epub_path: Path,
        dst: str,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        book = epub.read_epub(str(epub_path))
        docs = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))
        if not docs:
            raise ConversionError("EPUB 中未检测到可读取的章节内容。")

        sections_html: list[str] = []
        sections_text: list[tuple[str, list[str]]] = []
        for idx, item in enumerate(docs, start=1):
            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()
            soup = BeautifulSoup(item.get_content(), "html.parser")
            for bad in soup(["script", "style"]):
                bad.decompose()
            body = soup.body or soup
            sections_html.append(str(body))
            heading_el = body.find(["h1", "h2", "h3"])
            chap_title = heading_el.get_text(strip=True) if heading_el else f"章节 {idx}"
            paras = [p.get_text(" ", strip=True) for p in body.find_all(["p", "li", "div"]) if p.get_text(strip=True)]
            if not paras:
                raw_txt = body.get_text("\n", strip=True)
                paras = [line.strip() for line in raw_txt.splitlines() if line.strip()]
            sections_text.append((chap_title, paras))

        if progress_callback:
            progress_callback(65, f"正在生成目标 {dst.upper()} 文件...")

        if dst == "txt":
            lines: list[str] = []
            for chap_title, paras in sections_text:
                lines.append(f"=== {chap_title} ===")
                lines.extend(paras)
                lines.append("")
            output_path.write_text("\n".join(lines), encoding="utf-8")
            return [output_path]

        if dst == "html":
            meta_title = self.inspect_ebook(epub_path).get("title", epub_path.stem)
            full_html = (
                "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
                f"<title>{html.escape(meta_title)}</title><style>{_EPUB_CSS}</style></head><body>"
                + "\n<hr/>\n".join(sections_html)
                + "</body></html>"
            )
            output_path.write_text(full_html, encoding="utf-8")
            return [output_path]

        if dst == "docx":
            d = docx.Document()
            info = self.inspect_ebook(epub_path)
            d.add_heading(info.get("title", epub_path.stem), level=0)
            for chap_title, paras in sections_text:
                d.add_heading(chap_title, level=1)
                for p in paras:
                    d.add_paragraph(p)
            d.save(str(output_path))
            return [output_path]

        if dst == "pdf":
            # 使用 PyMuPDF Story 流式排版渲染 HTML 为多页 PDF（原生支持中文与自动分页，且无需外部工具）
            html_content = (
                "<html><head><meta charset='utf-8'>"
                "<style>body { font-family: sans-serif; font-size: 11pt; line-height: 1.5; } h1,h2 { margin-top: 12pt; }</style>"
                "</head><body>"
                + "\n".join(sections_html)
                + "</body></html>"
            )
            story = pymupdf.Story(html=html_content)
            writer = pymupdf.DocumentWriter(str(output_path))
            mediabox = pymupdf.paper_rect("a4")
            where = mediabox + (54, 54, -54, -54)
            more = 1
            while more:
                dev = writer.begin_page(mediabox)
                more, _ = story.place(where)
                story.draw(dev)
                writer.end_page()
            writer.close()
            return [output_path]

        raise ConversionError(f"暂不支持 EPUB → {dst.upper()}。")

    def _convert_to_epub(
        self,
        input_path: Path,
        src: str,
        output_path: Path,
        title: str,
        author: str,
        lang: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        chapters: list[tuple[str, str]] = []

        if src == "txt":
            text = self._read_text_auto_encoding(input_path)
            paras = [f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip()]
            chapters.append((title, f"<h1>{html.escape(title)}</h1>" + "".join(paras)))

        elif src == "md":
            text = self._read_text_auto_encoding(input_path)
            rendered = md_lib.markdown(text, extensions=["tables", "fenced_code"])
            chapters.append((title, rendered))

        elif src == "html":
            raw_html = self._read_text_auto_encoding(input_path)
            soup = BeautifulSoup(raw_html, "html.parser")
            for bad in soup(["script", "iframe", "object"]):
                bad.decompose()
            if soup.title and soup.title.string:
                title = soup.title.string.strip() or title
            body_html = str(soup.body) if soup.body else str(soup)
            chapters.append((title, body_html))

        elif src == "docx":
            d = docx.Document(str(input_path))
            cur_title = title
            cur_parts: list[str] = []
            for para in d.paragraphs:
                txt = para.text.strip()
                if not txt:
                    continue
                style_name = (para.style.name or "").lower() if para.style else ""
                if style_name.startswith("heading 1") or style_name == "title":
                    if cur_parts:
                        chapters.append((cur_title, "".join(cur_parts)))
                        cur_parts = []
                    cur_title = txt
                    cur_parts.append(f"<h1>{html.escape(txt)}</h1>")
                elif style_name.startswith("heading"):
                    cur_parts.append(f"<h2>{html.escape(txt)}</h2>")
                else:
                    cur_parts.append(f"<p>{html.escape(txt)}</p>")
            if cur_parts:
                chapters.append((cur_title, "".join(cur_parts)))
            if not chapters:
                chapters.append((title, "<p>（空文档）</p>"))

        elif src == "fb2":
            root = SafeET.fromstring(input_path.read_bytes())
            ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
            t_el = root.find(f".//{ns}book-title")
            if t_el is not None and t_el.text:
                title = t_el.text.strip()
            sections = root.findall(f".//{ns}body/{ns}section")
            for idx, sec in enumerate(sections, start=1):
                st = sec.find(f"{ns}title")
                chap_t = " ".join(st.itertext()).strip() if st is not None else f"第 {idx} 章"
                p_html = [f"<h1>{html.escape(chap_t)}</h1>"]
                for p in sec.findall(f".//{ns}p"):
                    ptxt = "".join(p.itertext()).strip()
                    if ptxt:
                        p_html.append(f"<p>{html.escape(ptxt)}</p>")
                chapters.append((chap_t, "".join(p_html)))
            if not chapters:
                chapters.append((title, "<p>（未检测到正文段落）</p>"))

        elif src == "pdf":
            doc = pymupdf.open(str(input_path))
            if doc.is_encrypted:
                doc.close()
                raise ConversionError("该 PDF 受加密/权限保护，无法直接转换为 EPUB。")
            for page_idx, page in enumerate(doc, start=1):
                if cancel_event and cancel_event.is_set():
                    doc.close()
                    raise TaskCancelledError()
                text = page.get_text("text").strip()
                paras = [f"<p>{html.escape(ln.strip())}</p>" for ln in text.splitlines() if ln.strip()]
                chapters.append((f"第 {page_idx} 页", f"<h2>第 {page_idx} 页</h2>" + "".join(paras)))
            doc.close()
            if not chapters:
                raise ConversionError("PDF 未提取到任何可转换文本（若为扫描版请先使用 OCR 识别）。")
        else:
            raise ConversionError(f"不支持将 {src.upper()} 转换为 EPUB。")

        if progress_callback:
            progress_callback(75, "正在封装标准 EPUB 电子书...")
        self._build_epub_from_chapters(
            output_path,
            title=title,
            author=author,
            language=lang,
            chapters=chapters,
        )
        if progress_callback:
            progress_callback(100, "电子书转换完成")
        return [output_path]

    def _convert_via_calibre(
        self,
        request: ConversionRequest,
        output_path: Path,
        src: str,
        dst: str,
        progress_callback: ProgressCallback | None,
    ) -> list[Path]:
        cal = ExternalToolManager.check_calibre()
        if not cal.available:
            raise ConversionError(
                f"{src.upper()} ↔ {dst.upper()} 需要本机安装 Calibre (ebook-convert)。"
                "当前系统未检测到 Calibre，请安装后重试（系统不会伪造转换结果）。"
            )
        if progress_callback:
            progress_callback(30, f"正在调用 Calibre 转换 {src.upper()} → {dst.upper()}...")
        cmd = SecurityGuard.build_safe_command(
            cal.executable_path,
            [str(request.input_path), str(output_path)],
        )
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        if proc.returncode != 0 or not output_path.exists():
            raise ConversionError(f"Calibre 转换失败：{(proc.stderr or proc.stdout).strip()[:300]}")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出电子书文件不存在或为空"
        fmt = expected_format.strip().lower().lstrip(".")
        try:
            if fmt == "epub":
                book = epub.read_epub(str(output_path))
                docs = list(book.get_items_of_type(ebooklib.ITEM_DOCUMENT))
                if not docs:
                    return False, "生成的 EPUB 不包含章节文档"
                return True, f"EPUB 校验通过（{len(docs)} 章节）"
            if fmt == "pdf":
                doc = pymupdf.open(str(output_path))
                pages = len(doc)
                doc.close()
                return (pages > 0), f"PDF 校验通过（{pages} 页）"
            if fmt == "docx":
                d = docx.Document(str(output_path))
                return (len(d.paragraphs) > 0), "DOCX 校验通过"
            if fmt in {"txt", "html"}:
                content = output_path.read_text(encoding="utf-8")
                return (len(content.strip()) > 0), f"{fmt.upper()} 校验通过"
        except Exception as exc:
            return False, f"电子书输出校验失败：{exc}"
        return True, "文件非空"
