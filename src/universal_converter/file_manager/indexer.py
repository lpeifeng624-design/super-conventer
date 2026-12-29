"""Local incremental file indexer with multi-format text extraction, symlink loop guard,
network drive protection, pause/resume/cancel, and resumable batched SHA-256 hashing.
"""

from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import chardet
import docx
import openpyxl
import pptx
import pymupdf
from bs4 import BeautifulSoup

from universal_converter.file_manager.database import FileIndexDatabase, IndexedFileRecord
from universal_converter.services.file_tools_service import FileToolsService

# Default 10-category mapping (aligned with Phase 12 specification)
CATEGORY_EXT_MAP: dict[str, str] = {
    # Documents
    "pdf": "Documents", "doc": "Documents", "docx": "Documents", "rtf": "Documents",
    "odt": "Documents", "xls": "Documents", "xlsx": "Documents", "ods": "Documents",
    "ppt": "Documents", "pptx": "Documents", "odp": "Documents", "txt": "Documents",
    "md": "Documents", "epub": "Documents", "mobi": "Documents", "azw3": "Documents",
    "html": "Documents", "htm": "Documents",
    # Images
    "png": "Images", "jpg": "Images", "jpeg": "Images", "webp": "Images",
    "bmp": "Images", "gif": "Images", "tif": "Images", "tiff": "Images",
    "ico": "Images", "svg": "Images", "heic": "Images", "heif": "Images", "avif": "Images",
    # Videos
    "mp4": "Videos", "mkv": "Videos", "mov": "Videos", "avi": "Videos",
    "wmv": "Videos", "webm": "Videos", "flv": "Videos", "ts": "Videos", "m4v": "Videos",
    # Audio
    "mp3": "Audio", "wav": "Audio", "flac": "Audio", "aac": "Audio",
    "m4a": "Audio", "ogg": "Audio", "opus": "Audio", "wma": "Audio", "aiff": "Audio",
    # Archives
    "zip": "Archives", "7z": "Archives", "rar": "Archives", "tar": "Archives",
    "gz": "Archives", "tgz": "Archives", "bz2": "Archives", "xz": "Archives",
    # 3D Models
    "obj": "3D Models", "stl": "3D Models", "glb": "3D Models", "gltf": "3D Models",
    "ply": "3D Models", "3mf": "3D Models", "off": "3D Models", "fbx": "3D Models", "dae": "3D Models",
    # Data
    "csv": "Data", "tsv": "Data", "json": "Data", "xml": "Data", "yaml": "Data", "yml": "Data",
    "toml": "Data", "ini": "Data", "sql": "Data", "sqlite": "Data", "db": "Data",
    "parquet": "Data", "feather": "Data", "avro": "Data", "orc": "Data", "log": "Data",
    # Fonts
    "ttf": "Fonts", "otf": "Fonts", "woff": "Fonts", "woff2": "Fonts",
    # Executables
    "exe": "Executables", "msi": "Executables", "bat": "Executables", "cmd": "Executables",
    "sh": "Executables", "appimage": "Executables", "deb": "Executables", "dmg": "Executables",
}

FULLTEXT_SUPPORTED_EXTS = frozenset({
    "pdf", "docx", "xlsx", "pptx", "txt", "md", "html", "htm", "csv", "json", "xml",
})

METADATA_ONLY_CATEGORIES = frozenset({"Videos", "Audio", "3D Models", "Images", "Archives", "Fonts", "Executables"})

MAX_TEXT_EXTRACT_CHARS = 200_000
MAX_PLAIN_TEXT_READ_BYTES = 512 * 1024


def classify_extension_and_mime(ext: str, mime_type: str = "") -> str:
    """Return one of the 10 standard categories."""
    e = ext.lower().lstrip(".")
    if e in CATEGORY_EXT_MAP:
        return CATEGORY_EXT_MAP[e]
    m = (mime_type or "").lower()
    if m.startswith("image/"):
        return "Images"
    if m.startswith("video/"):
        return "Videos"
    if m.startswith("audio/"):
        return "Audio"
    if m.startswith("text/"):
        return "Documents"
    if m.startswith("font/"):
        return "Fonts"
    return "Others"


def is_network_path(path: Path) -> bool:
    """Detect UNC or common network mount paths so indexer never silently scans network drives."""
    raw = str(path)
    if raw.startswith("\\\\") or raw.startswith("//") or raw.startswith(("smb://", "nfs://", "ftp://")):
        return True
    # Linux /proc/mounts check for cifs/nfs/smb/sshfs
    try:
        resolved = str(path.resolve())
        proc_mounts = Path("/proc/mounts")
        if proc_mounts.exists():
            for line in proc_mounts.read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    mount_point, fs_type = parts[1], parts[2].lower()
                    if fs_type in {"cifs", "smbfs", "nfs", "nfs4", "fuse.sshfs", "davfs"}:
                        if resolved == mount_point or resolved.startswith(mount_point.rstrip("/") + "/"):
                            return True
    except OSError:
        pass
    return False


class TextContentExtractor:
    """Extracts searchable text from supported document/text formats and metadata from media/3D."""

    @staticmethod
    def _extract_pdf_text(file_path: Path, *, enable_ocr: bool = False) -> tuple[str, dict[str, object]]:
        meta: dict[str, object] = {}
        chunks: list[str] = []
        total_chars = 0
        doc = pymupdf.open(str(file_path))
        try:
            meta["page_count"] = len(doc)
            if doc.metadata:
                for k in ("title", "author", "subject"):
                    if doc.metadata.get(k):
                        meta[k] = str(doc.metadata[k])
            for page in doc:
                txt = (page.get_text("text") or "").strip()
                if not txt and enable_ocr:
                    # Only run OCR on scanned pages when explicitly enabled and RapidOCR is available
                    try:
                        from rapidocr_onnxruntime import RapidOCR

                        pix = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
                        ocr = RapidOCR()
                        res, _ = ocr(pix.tobytes("png"))
                        if res:
                            txt = "\n".join(item[1] for item in res if len(item) > 1)
                            meta["ocr_indexed"] = True
                    except Exception:
                        pass
                if txt:
                    chunks.append(txt)
                    total_chars += len(txt)
                    if total_chars >= MAX_TEXT_EXTRACT_CHARS:
                        break
        finally:
            doc.close()
        return "\n".join(chunks)[:MAX_TEXT_EXTRACT_CHARS], meta

    @staticmethod
    def extract(file_path: Path, ext: str, *, enable_ocr: bool = False) -> tuple[str, dict[str, object], str]:
        """Return (searchable_text, metadata_dict, status)."""
        e = ext.lower().lstrip(".")
        meta: dict[str, object] = {}

        try:
            if e == "pdf":
                text, meta = TextContentExtractor._extract_pdf_text(file_path, enable_ocr=enable_ocr)
                return text, meta, "indexed"

            if e == "docx":
                d = docx.Document(str(file_path))
                parts = [p.text for p in d.paragraphs if p.text.strip()]
                for tbl in d.tables:
                    for row in tbl.rows:
                        row_txt = " ".join(c.text.strip() for c in row.cells if c.text.strip())
                        if row_txt:
                            parts.append(row_txt)
                meta["paragraph_count"] = len(d.paragraphs)
                meta["table_count"] = len(d.tables)
                return "\n".join(parts)[:MAX_TEXT_EXTRACT_CHARS], meta, "indexed"

            if e == "xlsx":
                wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
                try:
                    meta["sheets"] = list(wb.sheetnames)
                    parts: list[str] = []
                    chars = 0
                    for name in wb.sheetnames:
                        ws = wb[name]
                        for row in ws.iter_rows(values_only=True):
                            vals = [str(v) for v in row if v is not None and str(v).strip()]
                            if vals:
                                line = " ".join(vals)
                                parts.append(line)
                                chars += len(line)
                                if chars >= MAX_TEXT_EXTRACT_CHARS:
                                    break
                        if chars >= MAX_TEXT_EXTRACT_CHARS:
                            break
                finally:
                    wb.close()
                return "\n".join(parts)[:MAX_TEXT_EXTRACT_CHARS], meta, "indexed"

            if e == "pptx":
                prs = pptx.Presentation(str(file_path))
                meta["slide_count"] = len(prs.slides)
                parts = []
                for slide in prs.slides:
                    for shape in slide.shapes:
                        if getattr(shape, "has_text_frame", False):
                            t = shape.text_frame.text.strip()
                            if t:
                                parts.append(t)
                return "\n".join(parts)[:MAX_TEXT_EXTRACT_CHARS], meta, "indexed"

            if e in {"txt", "md", "csv", "json", "xml"}:
                with file_path.open("rb") as fh:
                    raw = fh.read(MAX_PLAIN_TEXT_READ_BYTES)
                if not raw:
                    return "", {"empty_file": True}, "indexed"
                det = chardet.detect(raw[:32768])
                enc = det.get("encoding") or "utf-8"
                if enc.lower() == "ascii":
                    enc = "utf-8"
                text = raw.decode(enc, errors="replace")
                meta["encoding"] = enc
                return text[:MAX_TEXT_EXTRACT_CHARS], meta, "indexed"

            if e in {"html", "htm"}:
                with file_path.open("rb") as fh:
                    raw = fh.read(MAX_PLAIN_TEXT_READ_BYTES)
                det = chardet.detect(raw[:32768])
                enc = det.get("encoding") or "utf-8"
                soup = BeautifulSoup(raw.decode(enc, errors="replace"), "html.parser")
                if soup.title and soup.title.string:
                    meta["title"] = soup.title.string.strip()
                text = soup.get_text(separator="\n", strip=True)
                return text[:MAX_TEXT_EXTRACT_CHARS], meta, "indexed"

            # Audio/Video/3D/Image: metadata only, never force full-text indexing
            if e in {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff"}:
                from PIL import Image

                with Image.open(file_path) as im:
                    meta["width"], meta["height"] = im.size
                    meta["mode"] = im.mode
                return "", meta, "metadata_only"

            if e in {"mp3", "wav", "flac", "aac", "m4a", "ogg", "opus"}:
                try:
                    import mutagen

                    mf = mutagen.File(str(file_path))
                    if mf is not None and mf.info is not None:
                        meta["duration_sec"] = round(float(getattr(mf.info, "length", 0.0)), 2)
                except Exception:
                    pass
                return "", meta, "metadata_only"

            return "", meta, "metadata_only"
        except Exception as exc:
            # Never leak file content in error metadata; record class name only
            return "", {"extract_error": type(exc).__name__}, "error"


@dataclass
class IndexRunStats:
    """Summary of one scan/indexing run."""

    roots_scanned: int = 0
    files_discovered: int = 0
    files_added_or_updated: int = 0
    files_skipped_unchanged: int = 0
    files_removed_deleted: int = 0
    errors: int = 0
    cancelled: bool = False
    elapsed_seconds: float = 0.0


class LocalFileIndexer:
    """Incremental, pausable, background-safe local file indexer."""

    def __init__(self, db: FileIndexDatabase) -> None:
        self.db = db
        self._pause_event = threading.Event()
        self._pause_event.set()  # set == running, clear == paused
        self._cancel_event = threading.Event()
        self._bg_thread: Optional[threading.Thread] = None
        self._is_running = False

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._pause_event.set()

    def index_directory(
        self,
        root_dir: Path,
        *,
        excluded_dirs: Optional[list[str]] = None,
        excluded_exts: Optional[list[str]] = None,
        extract_content: bool = True,
        compute_hash: bool = False,
        enable_ocr: bool = False,
        batch_size: int = 250,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> IndexRunStats:
        """Scan and incrementally index a user-selected local directory."""
        root = Path(root_dir).resolve()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"索引目录不存在：{root}")
        if is_network_path(root):
            raise PermissionError(f"安全限制：不允许自动扫描网络驱动器或远程挂载路径：{root}")

        self._cancel_event.clear()
        self._pause_event.set()
        self._is_running = True
        t0 = time.perf_counter()
        stats = IndexRunStats(roots_scanned=1)

        excl_dir_names = {d.strip().lower() for d in (excluded_dirs or []) if d.strip()}
        excl_ext_set = {e.strip().lower().lstrip(".") for e in (excluded_exts or []) if e.strip()}
        root_str = self.db.add_root(root, excluded_dirs=list(excl_dir_names), excluded_exts=list(excl_ext_set))

        existing_map = self.db.get_root_file_snapshots(root_str)
        seen_paths: set[str] = set()
        visited_inodes: set[tuple[int, int]] = set()
        pending_batch: list[IndexedFileRecord] = []

        try:
            for dirpath, dirnames, filenames in os.walk(str(root), followlinks=False):
                if self._cancel_event.is_set():
                    stats.cancelled = True
                    break
                self._pause_event.wait()

                # Symlink & directory loop protection
                try:
                    dst = os.stat(dirpath)
                    inode_key = (dst.st_dev, dst.st_ino)
                    if inode_key in visited_inodes:
                        dirnames[:] = []
                        continue
                    visited_inodes.add(inode_key)
                except OSError:
                    stats.errors += 1
                    dirnames[:] = []
                    continue

                # Prune excluded dirs and symlinked subdirs in-place
                kept_dirs = []
                for d in dirnames:
                    d_full = os.path.join(dirpath, d)
                    if d.lower() in excl_dir_names or d_full.lower() in excl_dir_names:
                        continue
                    if os.path.islink(d_full):
                        continue
                    kept_dirs.append(d)
                dirnames[:] = kept_dirs

                for fname in filenames:
                    if self._cancel_event.is_set():
                        stats.cancelled = True
                        break
                    self._pause_event.wait()

                    full_str = os.path.join(dirpath, fname)
                    if os.path.islink(full_str):
                        continue

                    ext = Path(fname).suffix.lower().lstrip(".")
                    if ext and ext in excl_ext_set:
                        continue

                    try:
                        st = os.stat(full_str)
                    except OSError:
                        stats.errors += 1
                        continue

                    stats.files_discovered += 1
                    seen_paths.add(full_str)

                    # Incremental check: unchanged size + mtime_ns => skip re-indexing!
                    prev = existing_map.get(full_str)
                    if prev is not None and prev[0] == st.st_size and prev[1] == st.st_mtime_ns:
                        stats.files_skipped_unchanged += 1
                        continue

                    mime, _ = mimetypes.guess_type(fname)
                    mime_str = mime or "application/octet-stream"
                    category = classify_extension_and_mime(ext, mime_str)

                    content_text = ""
                    meta_dict: dict[str, object] = {}
                    status = "indexed"

                    if extract_content and ext in FULLTEXT_SUPPORTED_EXTS:
                        content_text, meta_dict, status = TextContentExtractor.extract(
                            Path(full_str), ext, enable_ocr=enable_ocr
                        )
                    elif extract_content and category in METADATA_ONLY_CATEGORIES:
                        _, meta_dict, status = TextContentExtractor.extract(Path(full_str), ext, enable_ocr=False)

                    sha256_val = ""
                    if compute_hash and st.st_size > 0:
                        try:
                            sha256_val = FileToolsService.compute_hashes(Path(full_str))["sha256"]
                        except Exception:
                            status = "pending_hash"

                    pending_batch.append(
                        IndexedFileRecord(
                            file_path=full_str,
                            file_name=fname,
                            extension=ext,
                            mime_type=mime_str,
                            size_bytes=st.st_size,
                            created_ts=getattr(st, "st_ctime", st.st_mtime),
                            modified_ts=st.st_mtime,
                            mtime_ns=st.st_mtime_ns,
                            sha256=sha256_val,
                            category=category,
                            metadata_json=json.dumps(meta_dict, ensure_ascii=False),
                            index_status=status,
                            last_indexed_ts=time.time(),
                            root_dir=root_str,
                            content_text=content_text,
                        )
                    )
                    stats.files_added_or_updated += 1

                    if len(pending_batch) >= batch_size:
                        self.db.upsert_files_batch(pending_batch)
                        pending_batch.clear()
                        if progress_cb:
                            progress_cb(stats.files_discovered, stats.files_added_or_updated)

            if pending_batch:
                self.db.upsert_files_batch(pending_batch)
                pending_batch.clear()

            # Prune deleted files only if scan completed without cancellation
            if not stats.cancelled:
                deleted_paths = [p for p in existing_map.keys() if p not in seen_paths]
                if deleted_paths:
                    stats.files_removed_deleted = self.db.delete_files_batch(deleted_paths)
                self.db.update_root_scan_time(root_str)
        finally:
            self._is_running = False
            stats.elapsed_seconds = round(time.perf_counter() - t0, 4)
        return stats

    def start_background_index(
        self,
        root_dir: Path,
        *,
        on_finished: Optional[Callable[[IndexRunStats], None]] = None,
        **kwargs,
    ) -> threading.Thread:
        """Run directory indexing on a daemon background thread without blocking GUI."""
        def _worker() -> None:
            res = self.index_directory(root_dir, **kwargs)
            if on_finished:
                on_finished(res)

        t = threading.Thread(target=_worker, name="uc-file-indexer", daemon=True)
        self._bg_thread = t
        t.start()
        return t

    def compute_missing_hashes_batched(
        self,
        *,
        batch_size: int = 100,
        only_duplicate_size_candidates: bool = True,
    ) -> int:
        """Resumable batched SHA-256 hashing (defaults to size-collision candidates for speed)."""
        updated_total = 0
        with self.db._lock, self.db._connect() as conn:
            if only_duplicate_size_candidates:
                rows = conn.execute(
                    """
                    SELECT file_path FROM indexed_files
                    WHERE sha256 = '' AND size_bytes > 0 AND size_bytes IN (
                        SELECT size_bytes FROM indexed_files WHERE size_bytes > 0
                        GROUP BY size_bytes HAVING COUNT(*) > 1
                    )
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT file_path FROM indexed_files WHERE sha256 = '' AND size_bytes > 0"
                ).fetchall()
        paths = [r["file_path"] for r in rows]
        batch: list[tuple[str, str]] = []
        for fp in paths:
            if self._cancel_event.is_set():
                break
            self._pause_event.wait()
            try:
                h = FileToolsService.compute_hashes(Path(fp))["sha256"]
                batch.append((h, fp))
            except Exception:
                continue
            if len(batch) >= batch_size:
                updated_total += self.db.update_hashes_batch(batch)
                batch.clear()
        if batch:
            updated_total += self.db.update_hashes_batch(batch)
        return updated_total
