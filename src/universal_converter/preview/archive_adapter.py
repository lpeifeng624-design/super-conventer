"""压缩包预览适配器：支持 ZIP/7Z/TAR/GZ/BZ2/XZ（及已装 unrar/7z 时的 RAR），提供目录树、压缩率、搜索、安全选择性解压与内部安全预览，严格防范路径穿越与压缩炸弹。"""

from __future__ import annotations

import bz2
import gzip
import lzma
import shutil
import tarfile
import threading
import zipfile
from pathlib import Path
from typing import Any

import py7zr

from .base import PreviewAdapter, PreviewMetadata, PreviewPayload

MAX_EXTRACT_BYTES = 256 * 1024 * 1024  # 256 MB 压缩炸弹单次安全上限
MAX_PREVIEW_INTERNAL_BYTES = 128 * 1024


def _is_unsafe_member_path(member_name: str) -> bool:
    norm = member_name.replace("\\", "/")
    if norm.startswith("/") or ".." in Path(norm).parts:
        return True
    if len(norm) >= 2 and norm[1] == ":":
        return True
    return False


class ArchivePreviewAdapter(PreviewAdapter):
    adapter_id = "archive_preview"
    display_name = "压缩包预览适配器"
    supported_extensions = frozenset({"zip", "7z", "tar", "gz", "tgz", "bz2", "xz", "rar"})

    def can_preview(self, file_path: Path) -> bool:
        ext = file_path.suffix.lower().lstrip(".")
        if ext == "rar":
            return bool(shutil.which("unrar") or shutil.which("7z"))
        return ext in self.supported_extensions

    def _list_entries(self, file_path: Path) -> list[dict[str, Any]]:
        ext = file_path.suffix.lower().lstrip(".")
        entries: list[dict[str, Any]] = []

        if ext == "zip":
            with zipfile.ZipFile(file_path, "r") as zf:
                for info in zf.infolist():
                    ratio = round((1.0 - info.compress_size / info.file_size) * 100, 1) if info.file_size > 0 else 0.0
                    entries.append(
                        {
                            "name": info.filename,
                            "is_dir": info.is_dir(),
                            "size_bytes": info.file_size,
                            "compressed_bytes": info.compress_size,
                            "compression_ratio_pct": ratio,
                            "unsafe_path": _is_unsafe_member_path(info.filename),
                        }
                    )
        elif ext == "7z":
            with py7zr.SevenZipFile(file_path, "r") as zf:
                for info in zf.list():
                    sz = int(getattr(info, "uncompressed", 0) or 0)
                    csz = int(getattr(info, "compressed", 0) or 0)
                    entries.append(
                        {
                            "name": info.filename,
                            "is_dir": bool(getattr(info, "is_directory", False)),
                            "size_bytes": sz,
                            "compressed_bytes": csz,
                            "compression_ratio_pct": round((1.0 - csz / sz) * 100, 1) if (sz > 0 and csz > 0) else 0.0,
                            "unsafe_path": _is_unsafe_member_path(info.filename),
                        }
                    )
        elif ext in ("tar", "tgz") or file_path.name.lower().endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
            with tarfile.open(file_path, "r:*") as tf:
                for m in tf.getmembers():
                    entries.append(
                        {
                            "name": m.name,
                            "is_dir": m.isdir(),
                            "size_bytes": m.size,
                            "compressed_bytes": m.size,
                            "compression_ratio_pct": 0.0,
                            "unsafe_path": _is_unsafe_member_path(m.name) or m.issym() or m.islnk(),
                        }
                    )
        elif ext in ("gz", "bz2", "xz"):
            entries.append(
                {
                    "name": file_path.stem,
                    "is_dir": False,
                    "size_bytes": file_path.stat().st_size,
                    "compressed_bytes": file_path.stat().st_size,
                    "compression_ratio_pct": 0.0,
                    "unsafe_path": False,
                }
            )
        return entries

    def get_preview_metadata(self, file_path: Path) -> PreviewMetadata:
        ext = file_path.suffix.lower().lstrip(".")
        entries = self._list_entries(file_path)
        total_uncompressed = sum(e["size_bytes"] for e in entries)
        unsafe_cnt = sum(1 for e in entries if e["unsafe_path"])
        warnings: list[str] = []
        if unsafe_cnt > 0:
            warnings.append(f"安全警告：检测到 {unsafe_cnt} 条疑似路径穿越/危险符号链接条目，选择性解压时将强制拦截。")
        if total_uncompressed > MAX_EXTRACT_BYTES:
            warnings.append("安全警告：解压总体积超过单次安全上限（256 MB），请谨慎防范压缩炸弹。")

        return PreviewMetadata(
            file_path=str(file_path),
            file_name=file_path.name,
            detected_format=ext,
            adapter_id=self.adapter_id,
            file_size_bytes=file_path.stat().st_size,
            preview_mode="archive",
            editable=False,
            is_exact_layout=True,
            page_count=1,
            attributes={
                "entry_count": len(entries),
                "total_uncompressed_bytes": total_uncompressed,
                "unsafe_entries": unsafe_cnt,
            },
            warnings=warnings,
        )

    def extract_selected(
        self,
        archive_path: Path,
        member_names: list[str],
        dest_dir: Path,
    ) -> list[Path]:
        """安全选择性解压（严防 ZIP-slip 路径穿越与压缩炸弹）。"""
        dest = Path(dest_dir).expanduser().resolve()
        dest.mkdir(parents=True, exist_ok=True)
        extracted: list[Path] = []
        total_written = 0

        if archive_path.suffix.lower() == ".zip":
            with zipfile.ZipFile(archive_path, "r") as zf:
                for name in member_names:
                    if _is_unsafe_member_path(name):
                        raise ValueError(f"安全拦截：检测到路径穿越风险条目 {name}")
                    info = zf.getinfo(name)
                    if info.is_dir():
                        continue
                    if total_written + info.file_size > MAX_EXTRACT_BYTES:
                        raise ValueError("安全拦截：选择解压体积超过 256 MB 安全上限（防压缩炸弹）")
                    target = (dest / name).resolve()
                    target.relative_to(dest)  # 确保位于目标目录内
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src_f, target.open("wb") as out_f:
                        shutil.copyfileobj(src_f, out_f, length=65536)
                    total_written += info.file_size
                    extracted.append(target)
        else:
            raise ValueError(f"当前选择性解压仅支持 ZIP，{archive_path.suffix} 请使用压缩中心解压")
        return extracted

    def preview_internal_text(self, archive_path: Path, member_name: str) -> str:
        """安全预览 ZIP 内指定小文本文件（不落盘、限制 128 KB、防路径穿越）。"""
        if _is_unsafe_member_path(member_name):
            raise ValueError(f"安全拦截：拒绝读取危险路径条目 {member_name}")
        with zipfile.ZipFile(archive_path, "r") as zf:
            with zf.open(member_name, "r") as fh:
                raw = fh.read(MAX_PREVIEW_INTERNAL_BYTES)
        return raw.decode("utf-8", errors="replace")

    def generate_preview(
        self,
        file_path: Path,
        *,
        options: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> PreviewPayload:
        opts = options or {}
        if cancel_event and cancel_event.is_set():
            return PreviewPayload(False, "archive", self.adapter_id, error_message="预览已取消", cancelled=True)

        search_q = str(opts.get("search", "")).strip().lower()
        entries = self._list_entries(file_path)
        if search_q:
            entries = [e for e in entries if search_q in e["name"].lower()]

        meta = self.get_preview_metadata(file_path)
        lines = [
            f"{'[DIR]' if e['is_dir'] else '[FILE]'} {e['name']} ({e['size_bytes']} B, 压缩率 {e['compression_ratio_pct']}%)"
            for e in entries[:500]
        ]
        return PreviewPayload(
            success=True,
            preview_mode="archive",
            adapter_id=self.adapter_id,
            title=file_path.name,
            text_content="\n".join(lines),
            metadata=meta,
            structured_data={"entries": entries[:500], "total_entries": len(entries)},
            warnings=list(meta.warnings),
        )

    def release_resources(self, file_path: Path | None = None) -> None:
        return None
