"""通用文件工具中心服务：魔数/MIME/一致性检测、流式哈希、编码检测、重复文件查找、完整性校验与预览式批量重命名。"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import chardet

from universal_converter.core.detector import FormatDetector
from universal_converter.core.exceptions import FormatDetectionError
from universal_converter.core.models import ConflictPolicy
from universal_converter.core.security import SecurityGuard

HASH_CHUNK_BYTES = 256 * 1024


@dataclass(frozen=True)
class RenamePlanItem:
    """单条批量重命名预览项。"""

    source: Path
    target: Path
    conflict: bool
    status: str  # "ok" | "renamed_conflict" | "skipped" | "unchanged"


class FileToolsService:
    """通用文件分析与安全批处理工具箱服务。"""

    @staticmethod
    def compute_hashes(file_path: Path) -> dict[str, str]:
        """流式计算大文件的 MD5 与 SHA-256 哈希，避免一次性读入内存。"""
        resolved = SecurityGuard.validate_input_file(file_path)
        md5 = hashlib.md5()
        sha256 = hashlib.sha256()
        with resolved.open("rb") as fh:
            while True:
                chunk = fh.read(HASH_CHUNK_BYTES)
                if not chunk:
                    break
                md5.update(chunk)
                sha256.update(chunk)
        return {"md5": md5.hexdigest(), "sha256": sha256.hexdigest()}

    @staticmethod
    def detect_encoding(file_path: Path, sample_bytes: int = 131072) -> dict[str, Any]:
        """检测文本文件字符编码与置信度。"""
        resolved = SecurityGuard.validate_input_file(file_path)
        with resolved.open("rb") as fh:
            raw = fh.read(sample_bytes)
        if b"\x00" in raw[:4096]:
            return {"is_binary": True, "encoding": "binary", "confidence": 1.0}
        res = chardet.detect(raw)
        return {
            "is_binary": False,
            "encoding": res.get("encoding") or "utf-8",
            "confidence": round(float(res.get("confidence") or 0.0), 3),
        }

    @classmethod
    def inspect_file_full(cls, file_path: Path) -> dict[str, Any]:
        """综合检测文件真实格式、MIME、后缀一致性、编码、哈希与基础元数据。"""
        resolved = SecurityGuard.validate_input_file(file_path)
        st = resolved.stat()
        try:
            fmt_info = FormatDetector.detect(resolved)
            detected_format = fmt_info.detected_format.upper()
            mime_type = fmt_info.mime_type
            category = fmt_info.category
            method = fmt_info.detection_method
            mismatch = fmt_info.extension_mismatch
            warning = fmt_info.warning
        except FormatDetectionError:
            guessed_mime, _ = mimetypes.guess_type(resolved.name)
            detected_format = "未知"
            mime_type = guessed_mime or "application/octet-stream"
            category = "other"
            method = "unknown"
            mismatch = False
            warning = "未能通过文件头魔数识别该文件类型。"

        hashes = cls.compute_hashes(resolved)
        enc = cls.detect_encoding(resolved)
        integrity_ok, integrity_msg = cls.check_integrity(resolved, detected_format.lower())

        return {
            "filename": resolved.name,
            "path": str(resolved),
            "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "declared_extension": resolved.suffix.lower().lstrip("."),
            "detected_format": detected_format,
            "mime_type": mime_type,
            "category": category,
            "detection_method": method,
            "extension_mismatch": mismatch,
            "warning": warning,
            "encoding": enc["encoding"],
            "encoding_confidence": enc["confidence"],
            "md5": hashes["md5"],
            "sha256": hashes["sha256"],
            "integrity_ok": integrity_ok,
            "integrity_message": integrity_msg,
        }

    @staticmethod
    def check_integrity(file_path: Path, detected_fmt: str = "") -> tuple[bool, str]:
        """对常见格式执行真实结构完整性检测。"""
        fmt = detected_fmt.strip().lower().lstrip(".") or file_path.suffix.lower().lstrip(".")
        try:
            if fmt in {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tiff", "ico"}:
                from PIL import Image

                with Image.open(file_path) as img:
                    img.verify()
                return True, "图片文件结构完整"
            if fmt == "pdf":
                import pymupdf

                doc = pymupdf.open(str(file_path))
                pages = len(doc)
                doc.close()
                return (pages > 0), f"PDF 结构完整（{pages} 页）"
            if fmt in {"zip", "docx", "xlsx", "pptx", "epub", "3mf"}:
                with zipfile.ZipFile(file_path, "r") as zf:
                    bad = zf.testzip()
                    if bad is not None:
                        return False, f"ZIP 容器 CRC 损坏：{bad}"
                return True, "ZIP 容器 CRC 校验通过"
            if fmt == "json":
                json.loads(file_path.read_text(encoding="utf-8"))
                return True, "JSON 语法完整"
            return True, "文件可读且非空"
        except Exception as exc:
            return False, f"完整性校验异常：{exc}"

    @classmethod
    def find_duplicates(cls, paths: list[Path]) -> list[list[Path]]:
        """检测完全重复的文件分组（先按体积初筛，再以流式 SHA-256 精确分组）。"""
        by_size: dict[int, list[Path]] = {}
        for p in paths:
            rp = Path(p).expanduser().resolve()
            if rp.is_dir():
                for sub in rp.rglob("*"):
                    if sub.is_file() and sub.stat().st_size > 0:
                        by_size.setdefault(sub.stat().st_size, []).append(sub)
            elif rp.is_file() and rp.stat().st_size > 0:
                by_size.setdefault(rp.stat().st_size, []).append(rp)

        dup_groups: list[list[Path]] = []
        for size_group in by_size.values():
            if len(size_group) < 2:
                continue
            by_hash: dict[str, list[Path]] = {}
            for f in size_group:
                digest = cls.compute_hashes(f)["sha256"]
                by_hash.setdefault(digest, []).append(f)
            for h_group in by_hash.values():
                if len(h_group) >= 2:
                    dup_groups.append(sorted(h_group))
        return dup_groups

    @staticmethod
    def preview_batch_rename(
        files: list[Path],
        *,
        find_text: str = "",
        replace_text: str = "",
        use_regex: bool = False,
        prefix: str = "",
        suffix: str = "",
        add_numbering: bool = False,
        start_index: int = 1,
        conflict_policy: ConflictPolicy = ConflictPolicy.RENAME,
    ) -> list[RenamePlanItem]:
        """生成批量重命名预览计划（不修改磁盘，清晰标示冲突与最终目标名）。"""
        plans: list[RenamePlanItem] = []
        planned_targets: set[Path] = set()

        for offset, src in enumerate(files):
            resolved = Path(src).expanduser().resolve()
            stem = resolved.stem
            ext = resolved.suffix

            if find_text:
                if use_regex:
                    stem = re.sub(find_text, replace_text, stem)
                else:
                    stem = stem.replace(find_text, replace_text)

            new_stem = f"{prefix}{stem}{suffix}"
            if add_numbering:
                new_stem = f"{new_stem}_{start_index + offset:03d}"
            new_stem = SecurityGuard.sanitize_filename(new_stem)
            candidate = resolved.with_name(f"{new_stem}{ext}")

            if candidate == resolved:
                plans.append(RenamePlanItem(resolved, candidate, False, "unchanged"))
                planned_targets.add(candidate)
                continue

            has_conflict = candidate.exists() or candidate in planned_targets
            if not has_conflict:
                plans.append(RenamePlanItem(resolved, candidate, False, "ok"))
                planned_targets.add(candidate)
            elif conflict_policy == ConflictPolicy.SKIP:
                plans.append(RenamePlanItem(resolved, candidate, True, "skipped"))
            else:
                # 默认 RENAME 策略（绝不覆盖原文件）
                idx = 1
                while True:
                    alt = resolved.with_name(f"{new_stem} ({idx}){ext}")
                    if not alt.exists() and alt not in planned_targets:
                        plans.append(RenamePlanItem(resolved, alt, True, "renamed_conflict"))
                        planned_targets.add(alt)
                        break
                    idx += 1
        return plans

    @staticmethod
    def execute_batch_rename(plans: list[RenamePlanItem]) -> list[tuple[Path, Path]]:
        """按预览计划安全执行批量重命名（绝不覆盖目标已存在文件）。"""
        completed: list[tuple[Path, Path]] = []
        for item in plans:
            if item.status in {"skipped", "unchanged"}:
                continue
            if item.target.exists():
                continue
            item.source.rename(item.target)
            completed.append((item.source, item.target))
        return completed

    @staticmethod
    def folder_size_stats(folder_path: Path | str) -> dict[str, Any]:
        """统计文件夹总大小、文件/子目录数量与按扩展名汇总（流式遍历，不读取文件内容）。"""
        root = Path(folder_path).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"文件夹不存在：{root}")
        total_bytes = 0
        file_count = 0
        dir_count = 0
        by_ext: dict[str, int] = {}
        for item in root.rglob("*"):
            try:
                if item.is_dir():
                    dir_count += 1
                elif item.is_file():
                    sz = item.stat().st_size
                    total_bytes += sz
                    file_count += 1
                    ext = item.suffix.lower().lstrip(".") or "(无扩展名)"
                    by_ext[ext] = by_ext.get(ext, 0) + sz
            except OSError:
                continue
        top_exts = sorted(by_ext.items(), key=lambda kv: -kv[1])[:10]
        return {
            "folder": str(root),
            "total_bytes": total_bytes,
            "total_mb": round(total_bytes / (1024 * 1024), 2),
            "file_count": file_count,
            "dir_count": dir_count,
            "top_extensions_bytes": dict(top_exts),
        }

    @classmethod
    def batch_convert_encoding(
        cls,
        paths: list[Path | str],
        *,
        target_encoding: str = "utf-8",
        output_dir: Path | str | None = None,
    ) -> list[dict[str, Any]]:
        """安全批量转换文本文件编码（默认输出到独立目录并防覆盖原文件）。"""
        results: list[dict[str, Any]] = []
        for raw_p in paths:
            src = Path(raw_p).expanduser().resolve()
            if not src.exists() or not src.is_file():
                results.append({"source": str(src), "success": False, "error": "文件不存在"})
                continue
            enc_info = cls.detect_encoding(src)
            if enc_info["is_binary"]:
                results.append({"source": str(src), "success": False, "error": "检测到二进制文件，已跳过"})
                continue
            src_enc = enc_info["encoding"]
            try:
                content = src.read_bytes().decode(src_enc, errors="replace")
                out_root = Path(output_dir).expanduser().resolve() if output_dir else (src.parent / "encoding_converted")
                out_root.mkdir(parents=True, exist_ok=True)
                dest = out_root / src.name
                idx = 1
                while dest.exists() or dest.resolve() == src:
                    dest = out_root / f"{src.stem} ({idx}){src.suffix}"
                    idx += 1
                dest.write_text(content, encoding=target_encoding)
                results.append({
                    "source": str(src),
                    "output": str(dest),
                    "source_encoding": src_enc,
                    "target_encoding": target_encoding,
                    "success": True,
                })
            except Exception as exc:
                results.append({"source": str(src), "success": False, "error": str(exc)})
        return results
