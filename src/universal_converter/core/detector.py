"""基于文件头魔数（Magic Bytes）与扩展名交叉校验的文件格式自动识别器。"""

from __future__ import annotations

import json
from pathlib import Path

from .exceptions import FormatDetectionError
from .models import FileFormatInfo
from .security import SecurityGuard

_CATEGORY_MAP: dict[str, str] = {
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "webp": "image",
    "gif": "image",
    "bmp": "image",
    "tiff": "image",
    "tif": "image",
    "ico": "image",
    "avif": "image",
    "heic": "image",
    "heif": "image",
    "svg": "image",
    "pdf": "pdf",
    "docx": "document",
    "doc": "document",
    "odt": "document",
    "rtf": "document",
    "wps": "document",
    "xlsx": "spreadsheet",
    "xls": "spreadsheet",
    "ods": "spreadsheet",
    "et": "spreadsheet",
    "tsv": "spreadsheet",
    "pptx": "presentation",
    "ppt": "presentation",
    "pps": "presentation",
    "ppsx": "presentation",
    "odp": "presentation",
    "txt": "text",
    "md": "text",
    "html": "text",
    "json": "text",
    "xml": "text",
    "yaml": "text",
    "yml": "text",
    "sql": "text",
    "csv": "spreadsheet",
    # 音频格式
    "mp3": "audio",
    "wav": "audio",
    "flac": "audio",
    "aac": "audio",
    "m4a": "audio",
    "ogg": "audio",
    "opus": "audio",
    "wma": "audio",
    "aiff": "audio",
    "aif": "audio",
    "alac": "audio",
    # 视频格式
    "mp4": "video",
    "mkv": "video",
    "mov": "video",
    "avi": "video",
    "wmv": "video",
    "webm": "video",
    "flv": "video",
    "mpeg": "video",
    "mpg": "video",
    "ts": "video",
    "m4v": "video",
    "3gp": "video",
    # 压缩归档格式
    "zip": "archive",
    "7z": "archive",
    "rar": "archive",
    "gz": "archive",
    "tar": "archive",
    "tar.gz": "archive",
    "tgz": "archive",
    "bz2": "archive",
    "xz": "archive",
    "folder": "archive",
    # 3D 模型格式
    "obj": "model3d",
    "stl": "model3d",
    "glb": "model3d",
    "gltf": "model3d",
    "fbx": "model3d",
    "ply": "model3d",
    "dae": "model3d",
    "3mf": "model3d",
    "off": "model3d",
    "usd": "model3d",
    "usdz": "model3d",
    "abc": "model3d",
    "step": "model3d",
    "stp": "model3d",
    "iges": "model3d",
    "igs": "model3d",
    # 电子书格式
    "epub": "ebook",
    "fb2": "ebook",
    "mobi": "ebook",
    "azw3": "ebook",
    # 字体格式
    "ttf": "font",
    "otf": "font",
    "woff": "font",
    "woff2": "font",
    # 专业结构化数据格式
    "toml": "pro_data",
    "ini": "pro_data",
    "cfg": "pro_data",
    "parquet": "pro_data",
    "feather": "pro_data",
    "avro": "pro_data",
    "orc": "pro_data",
    "sqlite": "pro_data",
    "sqlite3": "pro_data",
    "db": "pro_data",
}

_MIME_MAP: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tiff": "image/tiff",
    "ico": "image/x-icon",
    "avif": "image/avif",
    "heic": "image/heic",
    "svg": "image/svg+xml",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "zip": "application/zip",
    "7z": "application/x-7z-compressed",
    "rar": "application/vnd.rar",
    "gz": "application/gzip",
    "tar": "application/x-tar",
    "tar.gz": "application/gzip",
    "tgz": "application/gzip",
    "bz2": "application/x-bzip2",
    "xz": "application/x-xz",
    "folder": "inode/directory",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "aac": "audio/aac",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
    "wma": "audio/x-ms-wma",
    "aiff": "audio/aiff",
    "alac": "audio/mp4",
    "mp4": "video/mp4",
    "mkv": "video/x-matroska",
    "mov": "video/quicktime",
    "avi": "video/x-msvideo",
    "wmv": "video/x-ms-wmv",
    "webm": "video/webm",
    "flv": "video/x-flv",
    "mpeg": "video/mpeg",
    "mpg": "video/mpeg",
    "ts": "video/mp2t",
    "m4v": "video/x-m4v",
    "3gp": "video/3gpp",
    "json": "application/json",
    "xml": "application/xml",
    "html": "text/html",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "yaml": "application/x-yaml",
    "toml": "application/toml",
    "ini": "text/plain",
    "parquet": "application/vnd.apache.parquet",
    "feather": "application/vnd.apache.arrow.file",
    "avro": "application/avro",
    "orc": "application/vnd.apache.orc",
    "sqlite": "application/vnd.sqlite3",
    "glb": "model/gltf-binary",
    "gltf": "model/gltf+json",
    "obj": "model/obj",
    "stl": "model/stl",
    "ply": "application/octet-stream",
    "dae": "model/vnd.collada+xml",
    "3mf": "model/3mf",
    "fbx": "application/octet-stream",
    "off": "text/plain",
    "step": "application/step",
    "iges": "model/iges",
    "epub": "application/epub+zip",
    "fb2": "application/x-fictionbook+xml",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "ttf": "font/ttf",
    "otf": "font/otf",
    "woff": "font/woff",
    "woff2": "font/woff2",
}

# 等价扩展名分组（不视为伪造）
_EQUIVALENT_FORMATS: dict[str, set[str]] = {
    "jpg": {"jpg", "jpeg"},
    "jpeg": {"jpg", "jpeg"},
    "tiff": {"tif", "tiff"},
    "heic": {"heic", "heif"},
    "heif": {"heic", "heif"},
    "yaml": {"yml", "yaml"},
    "html": {"htm", "html"},
    "md": {"md", "markdown"},
    "aiff": {"aif", "aiff"},
    "mpeg": {"mpg", "mpeg"},
    "mpg": {"mpg", "mpeg"},
    "tar.gz": {"tar.gz", "tgz", "gz"},
    "tgz": {"tar.gz", "tgz", "gz"},
    "m4a": {"m4a", "alac", "mp4"},
    "alac": {"m4a", "alac"},
    "mp4": {"mp4", "m4v", "m4a", "mov"},
    "ogg": {"ogg", "opus", "oga"},
    "opus": {"ogg", "opus"},
    "sqlite": {"sqlite", "sqlite3", "db"},
    "step": {"step", "stp"},
    "iges": {"iges", "igs"},
    "ini": {"ini", "cfg"},
}


class FormatDetector:
    """自动识别文件真实格式，优先基于文件头魔数，防范后缀伪造。"""

    HEADER_READ_BYTES = 4096

    @classmethod
    def canonicalize_format(cls, fmt: str) -> str:
        """统一格式别名，例如 jpeg -> jpg, tif -> tiff, heif -> heic, sqlite3 -> sqlite。"""
        cleaned = fmt.strip().lower().lstrip(".")
        aliases = {
            "jpeg": "jpg",
            "tif": "tiff",
            "heif": "heic",
            "htm": "html",
            "yml": "yaml",
            "markdown": "md",
            "aif": "aiff",
            "sqlite3": "sqlite",
            "db": "sqlite",
            "stp": "step",
            "igs": "iges",
            "cfg": "ini",
        }
        return aliases.get(cleaned, cleaned)

    @classmethod
    def _extract_declared_ext(cls, file_path: Path) -> str:
        name_lower = file_path.name.lower()
        if name_lower.endswith(".tar.gz"):
            return "tar.gz"
        return file_path.suffix.lower().lstrip(".")

    @classmethod
    def _detect_from_magic(cls, header: bytes, declared_ext: str) -> tuple[str | None, str]:
        """根据文件头魔数判断真实格式。"""
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "png", "magic_bytes"
        if header.startswith(b"\xff\xd8\xff"):
            return "jpg", "magic_bytes"
        if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            return "webp", "magic_bytes"
        if header.startswith((b"GIF87a", b"GIF89a")):
            return "gif", "magic_bytes"
        if header.startswith(b"BM"):
            return "bmp", "magic_bytes"
        if header.startswith((b"II*\x00", b"MM\x00*")):
            return "tiff", "magic_bytes"
        if header.startswith(b"\x00\x00\x01\x00"):
            return "ico", "magic_bytes"
        if header.startswith(b"%PDF-"):
            return "pdf", "magic_bytes"
        # 字体格式魔数
        if header.startswith(b"wOF2"):
            return "woff2", "magic_bytes"
        if header.startswith(b"wOFF"):
            return "woff", "magic_bytes"
        if header.startswith(b"OTTO"):
            return "otf", "magic_bytes"
        if header.startswith((b"\x00\x01\x00\x00", b"true")):
            if declared_ext in {"ttf", "otf", "woff", "woff2"} or len(header) >= 12:
                # 排除极短无关二进制，检查 sfnt numTables 合理范围
                if len(header) >= 12:
                    num_tables = int.from_bytes(header[4:6], "big")
                    if 4 <= num_tables <= 64:
                        return "ttf", "magic_bytes"
        # 专业数据格式魔数
        if header.startswith(b"SQLite format 3\x00"):
            return "sqlite", "magic_bytes"
        if header.startswith(b"PAR1"):
            return "parquet", "magic_bytes"
        if header.startswith((b"ARROW1", b"FEA1")):
            return "feather", "magic_bytes"
        if header.startswith(b"Obj\x01"):
            return "avro", "magic_bytes"
        if header.startswith(b"ORC") and declared_ext == "orc":
            return "orc", "magic_bytes+extension"
        # 3D 模型魔数
        if header.startswith(b"glTF"):
            return "glb", "magic_bytes"
        if header.startswith(b"Kaydara FBX Binary"):
            return "fbx", "magic_bytes"
        if header.startswith((b"ply\n", b"ply\r\n")):
            return "ply", "magic_bytes"
        if header.startswith((b"OFF\n", b"OFF\r\n")):
            return "off", "magic_bytes"
        if header.startswith(b"ISO-10303-21"):
            return "step", "magic_bytes"
        # 电子书 MOBI/AZW3 魔数
        if len(header) >= 68 and header[60:68] == b"BOOKMOBI":
            return ("azw3" if declared_ext == "azw3" else "mobi"), "magic_bytes"
        # 压缩格式魔数
        if header.startswith(b"7z\xbc\xaf\x27\x1c"):
            return "7z", "magic_bytes"
        if header.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
            return "rar", "magic_bytes"
        if header.startswith(b"\x1f\x8b"):
            if declared_ext in {"tar.gz", "tgz"}:
                return declared_ext, "magic_bytes+extension"
            return "gz", "magic_bytes"
        if header.startswith(b"BZh"):
            return "bz2", "magic_bytes"
        if header.startswith(b"\xfd7zXZ\x00"):
            return "xz", "magic_bytes"
        if len(header) >= 265 and header[257:262] == b"ustar":
            return "tar", "magic_bytes"
        # 音视频魔数
        if header.startswith(b"fLaC"):
            return "flac", "magic_bytes"
        if header.startswith(b"OggS"):
            if b"OpusHead" in header[:128] or declared_ext == "opus":
                return "opus", "magic_bytes"
            return "ogg", "magic_bytes"
        if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE":
            return "wav", "magic_bytes"
        if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI ":
            return "avi", "magic_bytes"
        if len(header) >= 12 and header[:4] == b"FORM" and header[8:12] in {b"AIFF", b"AIFC"}:
            return "aiff", "magic_bytes"
        if header.startswith(b"FLV\x01"):
            return "flv", "magic_bytes"
        if header.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"):
            if declared_ext == "wma":
                return "wma", "magic_bytes+extension"
            return "wmv", "magic_bytes"
        if header.startswith(b"ID3"):
            return "mp3", "magic_bytes"
        if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xF6) == 0xF0 and declared_ext == "aac":
            return "aac", "magic_bytes+extension"
        if len(header) >= 2 and header[0] == 0xFF and (header[1] & 0xE0) == 0xE0:
            return "mp3", "magic_bytes"
        if header.startswith(b"\x1a\x45\xdf\xa3"):
            if b"webm" in header[:128].lower():
                return "webm", "magic_bytes"
            return "mkv", "magic_bytes"
        if len(header) >= 12 and header[4:8] == b"ftyp":
            brand = header[8:12]
            compat = header[12:32]
            if brand in {b"avif", b"avis"} or b"avif" in compat:
                return "avif", "magic_bytes"
            if brand in {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"} or b"heic" in compat:
                return "heic", "magic_bytes"
            if brand == b"qt  " or declared_ext == "mov":
                return "mov", "magic_bytes"
            if brand.startswith(b"3gp") or declared_ext == "3gp":
                return "3gp", "magic_bytes"
            if brand == b"M4V " or declared_ext == "m4v":
                return "m4v", "magic_bytes"
            if brand == b"M4A " or declared_ext in {"m4a", "alac"}:
                return "alac" if declared_ext == "alac" else "m4a", "magic_bytes"
            return "mp4", "magic_bytes"
        if header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            if b"mimetypeapplication/epub+zip" in header[:128]:
                return "epub", "magic_bytes"
            if declared_ext in {"docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "3mf", "usdz"}:
                return declared_ext, "zip_container+extension"
            return "zip", "magic_bytes"

        # 文本结构启发式检测（仅当不含 NUL 字节时）
        if b"\x00" not in header:
            stripped = header.lstrip()
            lower_head = stripped[:512].lower()
            if b"<svg" in lower_head:
                return "svg", "text_signature"
            if lower_head.startswith((b"<!doctype html", b"<html")):
                return "html", "text_signature"
            if lower_head.startswith(b"<?xml") or lower_head.startswith(b"<fictionbook") or lower_head.startswith(b"<collada"):
                head2k = header[:2048].lower()
                if b"<svg" in head2k:
                    return "svg", "text_signature"
                if b"<fictionbook" in head2k:
                    return "fb2", "text_signature"
                if b"<collada" in head2k:
                    return "dae", "text_signature"
                return "xml", "text_signature"
            if stripped.startswith((b"{", b"[")):
                try:
                    parsed = json.loads(stripped.decode("utf-8"))
                    if isinstance(parsed, dict) and "asset" in parsed and ("meshes" in parsed or "scenes" in parsed or "nodes" in parsed):
                        return "gltf", "text_signature"
                    return "json", "text_signature"
                except Exception:
                    if declared_ext == "gltf" and b'"asset"' in header[:1024]:
                        return "gltf", "text_signature"

        return None, "unknown"

    @classmethod
    def _is_mismatch(cls, detected: str, declared_ext: str) -> bool:
        if not declared_ext:
            return False
        equivalents = _EQUIVALENT_FORMATS.get(detected, {detected})
        return declared_ext not in equivalents

    @classmethod
    def detect(cls, file_path: Path) -> FileFormatInfo:
        """检测文件或目录真实格式并返回详细识别信息。"""
        candidate = Path(file_path).expanduser().resolve()
        if candidate.is_dir():
            resolved = SecurityGuard.validate_input_path(candidate, allow_dir=True)
            total_size = sum(p.stat().st_size for p in resolved.rglob("*") if p.is_file())
            return FileFormatInfo(
                file_path=resolved,
                detected_format="folder",
                declared_extension="",
                mime_type="inode/directory",
                category="archive",
                file_size_bytes=total_size,
                detection_method="directory",
                extension_mismatch=False,
                warning="",
            )

        resolved = SecurityGuard.validate_input_file(file_path)
        declared_ext = cls._extract_declared_ext(resolved)
        file_size = resolved.stat().st_size

        with resolved.open("rb") as fh:
            header = fh.read(cls.HEADER_READ_BYTES)

        detected, method = cls._detect_from_magic(header, declared_ext)

        if detected is None:
            if declared_ext and declared_ext in _CATEGORY_MAP:
                detected = cls.canonicalize_format(declared_ext)
                method = "extension_fallback"
            else:
                raise FormatDetectionError(
                    f"无法识别文件「{resolved.name}」的真实格式，可能为不支持或已损坏的文件。"
                )

        mismatch = cls._is_mismatch(detected, declared_ext)
        warning = ""
        if mismatch:
            warning = (
                f"扩展名与真实内容不一致：文件后缀为 .{declared_ext}，"
                f"但实际文件头为 {detected.upper()}，将按真实格式处理。"
            )

        return FileFormatInfo(
            file_path=resolved,
            detected_format=detected,
            declared_extension=declared_ext,
            mime_type=_MIME_MAP.get(detected, "application/octet-stream"),
            category=_CATEGORY_MAP.get(detected, "other"),
            file_size_bytes=file_size,
            detection_method=method,
            extension_mismatch=mismatch,
            warning=warning,
        )
