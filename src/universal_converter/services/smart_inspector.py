"""智能文件识别与深度属性提取中心：融合魔数、MIME、内部结构与解析引擎探测，提取全类别深度属性并执行 11 类智能分类。"""

from __future__ import annotations

import json
import shutil
import subprocess
import tarfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from universal_converter.core.detector import FormatDetector
from universal_converter.core.exceptions import FormatDetectionError

# 11 类标准智能分类
SMART_CATEGORIES: tuple[str, ...] = (
    "图片",
    "PDF",
    "办公文档",
    "音频",
    "视频",
    "压缩包",
    "3D模型",
    "电子书",
    "字体",
    "数据文件",
    "未知文件",
)

_FORMAT_TO_SMART_CATEGORY: dict[str, str] = {
    # 图片
    **{k: "图片" for k in ("jpg", "jpeg", "png", "webp", "avif", "bmp", "gif", "tiff", "tif", "ico", "heic", "heif", "svg")},
    # PDF
    "pdf": "PDF",
    # 办公文档
    **{k: "办公文档" for k in ("doc", "docx", "rtf", "odt", "wps", "xls", "xlsx", "ods", "et", "ppt", "pptx", "pps", "ppsx", "odp", "txt", "md", "html")},
    # 音频
    **{k: "音频" for k in ("mp3", "wav", "flac", "aac", "m4a", "ogg", "opus", "wma", "aiff", "alac")},
    # 视频
    **{k: "视频" for k in ("mp4", "mkv", "mov", "avi", "wmv", "webm", "flv", "mpeg", "mpg", "ts", "m4v", "3gp")},
    # 压缩包
    **{k: "压缩包" for k in ("zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz", "rar")},
    # 3D模型
    **{k: "3D模型" for k in ("obj", "stl", "glb", "gltf", "ply", "off", "3mf", "dae", "fbx", "usd", "usdz", "abc", "step", "stp", "iges", "igs")},
    # 电子书
    **{k: "电子书" for k in ("epub", "mobi", "azw3", "fb2")},
    # 字体
    **{k: "字体" for k in ("ttf", "otf", "woff", "woff2")},
    # 数据文件
    **{k: "数据文件" for k in ("csv", "tsv", "json", "xml", "yaml", "yml", "parquet", "feather", "avro", "orc", "sqlite", "toml", "ini", "sql")},
}


@dataclass
class SmartFileProfile:
    """单个文件的多维度智能识别与属性档案。"""

    file_path: str
    file_name: str
    declared_extension: str
    detected_format: str
    mime_type: str
    smart_category: str  # 11 类之一
    file_size_bytes: int
    detection_method: str
    extension_mismatch: bool = False
    warning: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def is_unknown(self) -> bool:
        return self.smart_category == "未知文件"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ffprobe_info(path: Path) -> dict[str, Any] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout)
    except Exception:
        pass
    return None


class SmartFileInspector:
    """统一离线智能文件识别中心。"""

    def __init__(self, detector: FormatDetector | None = None) -> None:
        self._detector = detector or FormatDetector()

    @staticmethod
    def classify_format(fmt: str) -> str:
        return _FORMAT_TO_SMART_CATEGORY.get(fmt.strip().lower().lstrip("."), "未知文件")

    def inspect(self, file_path: Path | str) -> SmartFileProfile:
        path = Path(file_path).expanduser().resolve()
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"输入文件不存在：{path}")

        size_bytes = path.stat().st_size
        ext = path.suffix.lower().lstrip(".")
        try:
            info = self._detector.detect(path)
            detected_fmt = info.detected_format
            mime_type = info.mime_type
            method = info.detection_method
            mismatch = info.extension_mismatch
            warning = info.warning
        except FormatDetectionError as exc:
            # 未知文件保留原始状态，绝不强制归类或伪造格式
            return SmartFileProfile(
                file_path=str(path),
                file_name=path.name,
                declared_extension=ext,
                detected_format="unknown",
                mime_type="application/octet-stream",
                smart_category="未知文件",
                file_size_bytes=size_bytes,
                detection_method="unrecognized",
                extension_mismatch=False,
                warning=exc.message,
                attributes={"note": "未知文件将保留原始文件，不强制转换"},
            )

        category = self.classify_format(detected_fmt)
        attrs = self._extract_attributes(path, detected_fmt, category)
        return SmartFileProfile(
            file_path=str(path),
            file_name=path.name,
            declared_extension=ext,
            detected_format=detected_fmt,
            mime_type=mime_type,
            smart_category=category,
            file_size_bytes=size_bytes,
            detection_method=method,
            extension_mismatch=mismatch,
            warning=warning,
            attributes=attrs,
        )

    def inspect_many(self, paths: list[Path | str]) -> list[SmartFileProfile]:
        profiles: list[SmartFileProfile] = []
        for p in paths:
            try:
                profiles.append(self.inspect(p))
            except Exception as exc:
                pp = Path(p)
                profiles.append(
                    SmartFileProfile(
                        file_path=str(pp),
                        file_name=pp.name,
                        declared_extension=pp.suffix.lower().lstrip("."),
                        detected_format="unknown",
                        mime_type="application/octet-stream",
                        smart_category="未知文件",
                        file_size_bytes=pp.stat().st_size if pp.exists() and pp.is_file() else 0,
                        detection_method="error",
                        warning=str(exc),
                    )
                )
        return profiles

    def _extract_attributes(self, path: Path, fmt: str, category: str) -> dict[str, Any]:
        if category == "图片":
            return self._extract_image_attrs(path, fmt)
        if category == "PDF":
            return self._extract_pdf_attrs(path)
        if category in {"音频", "视频"}:
            return self._extract_media_attrs(path, category)
        if category == "办公文档":
            return self._extract_office_attrs(path, fmt)
        if category == "3D模型":
            return self._extract_3d_attrs(path)
        if category == "压缩包":
            return self._extract_archive_attrs(path, fmt)
        if category == "字体":
            return self._extract_font_attrs(path)
        if category == "电子书":
            return self._extract_ebook_attrs(path, fmt)
        return {}

    @staticmethod
    def _extract_image_attrs(path: Path, fmt: str) -> dict[str, Any]:
        if fmt == "svg":
            return {"vector": True, "has_alpha": True, "frame_count": 1}
        try:
            try:
                import pillow_avif  # noqa: F401
            except Exception:
                pass
            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
            except Exception:
                pass
            with Image.open(path) as img:
                dpi_raw = img.info.get("dpi")
                dpi = [round(float(dpi_raw[0]), 1), round(float(dpi_raw[1]), 1)] if isinstance(dpi_raw, (tuple, list)) and len(dpi_raw) >= 2 else None
                return {
                    "width": img.width,
                    "height": img.height,
                    "color_mode": img.mode,
                    "dpi": dpi,
                    "has_alpha": "A" in img.getbands() or (img.mode == "P" and "transparency" in img.info),
                    "frame_count": int(getattr(img, "n_frames", 1)),
                }
        except Exception as exc:
            return {"probe_error": str(exc)}

    @staticmethod
    def _extract_pdf_attrs(path: Path) -> dict[str, Any]:
        try:
            import pymupdf
            doc = pymupdf.open(path)
            is_encrypted = bool(doc.is_encrypted)
            pages = len(doc) if not is_encrypted else 0
            page_size = None
            has_text = False
            has_images = False
            if not is_encrypted and pages > 0:
                rect = doc[0].rect
                page_size = [round(rect.width, 1), round(rect.height, 1)]
                for i in range(min(pages, 5)):
                    if doc[i].get_text("text").strip():
                        has_text = True
                    if doc[i].get_images(full=True):
                        has_images = True
            doc.close()
            likely_scanned = (not is_encrypted) and (not has_text) and has_images
            return {
                "page_count": pages,
                "page_size_pt": page_size,
                "is_encrypted": is_encrypted,
                "has_text_layer": has_text,
                "has_images": has_images,
                "likely_scanned": likely_scanned,
            }
        except Exception as exc:
            return {"probe_error": str(exc)}

    @staticmethod
    def _extract_media_attrs(path: Path, category: str) -> dict[str, Any]:
        data = _ffprobe_info(path)
        if not data:
            return {"probe_note": "FFprobe 不可用或无法解析"}
        streams = data.get("streams", [])
        fmt_info = data.get("format", {})
        v_streams = [s for s in streams if s.get("codec_type") == "video"]
        a_streams = [s for s in streams if s.get("codec_type") == "audio"]
        duration = round(float(fmt_info.get("duration") or 0.0), 3)
        attrs: dict[str, Any] = {
            "duration_sec": duration,
            "audio_track_count": len(a_streams),
        }
        if v_streams:
            vs = v_streams[0]
            attrs.update({
                "resolution": f"{vs.get('width', 0)}x{vs.get('height', 0)}",
                "width": int(vs.get("width") or 0),
                "height": int(vs.get("height") or 0),
                "video_codec": vs.get("codec_name", ""),
                "fps": vs.get("r_frame_rate", ""),
            })
        if a_streams:
            aus = a_streams[0]
            attrs.update({
                "audio_codec": aus.get("codec_name", ""),
                "sample_rate": int(aus.get("sample_rate") or 0),
                "channels": int(aus.get("channels") or 0),
            })
        return attrs

    @staticmethod
    def _extract_office_attrs(path: Path, fmt: str) -> dict[str, Any]:
        try:
            if fmt == "docx":
                from docx import Document
                doc = Document(path)
                props = doc.core_properties
                return {
                    "paragraph_count": len([p for p in doc.paragraphs if p.text.strip()]),
                    "table_count": len(doc.tables),
                    "has_tables": len(doc.tables) > 0,
                    "has_images": len(doc.inline_shapes) > 0,
                    "title": props.title or "",
                    "author": props.author or "",
                }
            if fmt == "xlsx":
                from openpyxl import load_workbook
                wb = load_workbook(path, read_only=True, data_only=True)
                sheets = len(wb.sheetnames)
                title = wb.properties.title or ""
                author = wb.properties.creator or ""
                wb.close()
                return {
                    "sheet_count": sheets,
                    "title": title,
                    "author": author,
                    "has_tables": sheets > 0,
                    "has_images": False,
                }
            if fmt == "pptx":
                from pptx import Presentation
                prs = Presentation(path)
                has_tables = any(sh.has_table for s in prs.slides for sh in s.shapes)
                has_images = any(sh.shape_type == 13 for s in prs.slides for sh in s.shapes)  # PICTURE=13
                return {
                    "slide_count": len(prs.slides),
                    "title": prs.core_properties.title or "",
                    "author": prs.core_properties.author or "",
                    "has_tables": has_tables,
                    "has_images": has_images,
                }
            if fmt in {"txt", "md", "html", "rtf"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                return {"line_count": len(text.splitlines()), "char_count": len(text)}
        except Exception as exc:
            return {"probe_error": str(exc)}
        return {}

    @staticmethod
    def _extract_3d_attrs(path: Path) -> dict[str, Any]:
        try:
            import trimesh
            loaded = trimesh.load(path)
            if isinstance(loaded, trimesh.Scene):
                geoms = list(loaded.geometry.values())
                verts = sum(len(g.vertices) for g in geoms if hasattr(g, "vertices"))
                faces = sum(len(g.faces) for g in geoms if hasattr(g, "faces"))
                mats = len({getattr(g.visual, "material", None) for g in geoms if hasattr(g, "visual") and getattr(g.visual, "material", None) is not None})
            else:
                verts = len(loaded.vertices) if hasattr(loaded, "vertices") else 0
                faces = len(loaded.faces) if hasattr(loaded, "faces") else 0
                mats = 1 if (hasattr(loaded, "visual") and getattr(loaded.visual, "material", None) is not None) else 0
            return {
                "vertex_count": int(verts),
                "face_count": int(faces),
                "material_count": int(mats),
                "texture_count": 0,
                "has_animations": False,
            }
        except Exception as exc:
            return {"probe_error": str(exc)}

    @staticmethod
    def _extract_archive_attrs(path: Path, fmt: str) -> dict[str, Any]:
        try:
            if fmt == "zip":
                with zipfile.ZipFile(path, "r") as zf:
                    infos = zf.infolist()
                    encrypted = any(bool(i.flag_bits & 0x1) for i in infos)
                    total_uncomp = sum(i.file_size for i in infos)
                    return {
                        "archive_format": "ZIP",
                        "file_count": len(infos),
                        "total_uncompressed_bytes": int(total_uncomp),
                        "is_encrypted": encrypted,
                    }
            if fmt == "7z":
                import py7zr
                with py7zr.SevenZipFile(path, "r") as sz:
                    entries = sz.list()
                    return {
                        "archive_format": "7Z",
                        "file_count": len(entries),
                        "total_uncompressed_bytes": sum(int(getattr(e, "uncompressed", 0) or 0) for e in entries),
                        "is_encrypted": bool(sz.needs_password()),
                    }
            if fmt in {"tar", "tar.gz", "tgz"}:
                with tarfile.open(path, "r:*") as tf:
                    members = tf.getmembers()
                    return {
                        "archive_format": fmt.upper(),
                        "file_count": len(members),
                        "total_uncompressed_bytes": sum(m.size for m in members),
                        "is_encrypted": False,
                    }
        except Exception as exc:
            return {"archive_format": fmt.upper(), "probe_error": str(exc)}
        return {"archive_format": fmt.upper()}

    @staticmethod
    def _extract_font_attrs(path: Path) -> dict[str, Any]:
        try:
            from fontTools.ttLib import TTFont
            f = TTFont(path)
            glyphs = len(f.getGlyphOrder())
            f.close()
            return {"glyph_count": glyphs}
        except Exception as exc:
            return {"probe_error": str(exc)}

    @staticmethod
    def _extract_ebook_attrs(path: Path, fmt: str) -> dict[str, Any]:
        if fmt == "epub":
            try:
                from ebooklib import ITEM_DOCUMENT, epub
                book = epub.read_epub(str(path))
                return {
                    "title": book.title or "",
                    "chapter_count": len(list(book.get_items_of_type(ITEM_DOCUMENT))),
                }
            except Exception as exc:
                return {"probe_error": str(exc)}
        return {}
