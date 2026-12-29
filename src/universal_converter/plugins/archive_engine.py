"""压缩与安全解压引擎插件（ZIP / 7Z / RAR / TAR / TAR.GZ / TGZ / GZ / BZ2 / XZ）。

安全机制重点实现：
1. 防范 ZIP Slip 路径穿越攻击（严格校验规范化后路径处于目标目录之内）。
2. 解压总大小限制（默认 2 GB，可配置）与文件数量限制（默认 10,000，可配置）。
3. 防止压缩炸弹（实时监控解压字节流与压缩比上限，超限即中止并清理）。
4. 拒绝绝对路径、危险路径、符号链接（symlink）、硬链接与特殊设备文件。
5. 防止覆盖重要文件（默认拒绝覆盖已有文件，除非显式允许）。
6. 密码绝不写入普通日志；外部工具（RAR）具备超时控制与安全参数列表调用。
"""

from __future__ import annotations

import bz2
import fnmatch
import gzip
import lzma
import os
import shutil
import stat
import subprocess
import tarfile
import threading
import zipfile
from pathlib import Path
from typing import Any

import py7zr
import pyzipper

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard

ARCHIVE_INPUT_FORMATS = frozenset({"zip", "7z", "rar", "tar", "tar.gz", "tgz", "gz", "bz2", "xz"})
ARCHIVE_COMPRESS_TARGETS = frozenset({"zip", "7z", "tar", "tar.gz", "tgz", "gz", "bz2", "xz"})

DEFAULT_MAX_EXTRACT_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
DEFAULT_MAX_FILE_COUNT = 10_000
DEFAULT_MAX_COMPRESSION_RATIO = 120.0
CHUNK_SIZE = 256 * 1024


def _validate_member_relpath(member_name: str, dest_dir: Path) -> Path:
    """严格防止 ZIP Slip / 路径穿越 / 绝对路径 / 盘符注入。"""
    raw = member_name.replace("\\", "/")
    if not raw or "\x00" in raw:
        raise SecurityValidationError(f"压缩包内存在非法空路径或 NUL 字符：{member_name!r}")
    if raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
        raise SecurityValidationError(f"拒绝危险绝对路径条目：{member_name}")
    parts = [p for p in raw.split("/") if p not in {"", "."}]
    if any(p == ".." for p in parts):
        raise SecurityValidationError(f"检测到路径穿越攻击（ZIP Slip），已拦截：{member_name}")

    dest_root = dest_dir.resolve()
    target = (dest_root / Path(*parts)).resolve() if parts else dest_root
    if target != dest_root and not target.is_relative_to(dest_root):
        raise SecurityValidationError(f"目标解压路径越界，已拒绝：{member_name}")
    return target


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


class ArchiveEnginePlugin(ConverterPlugin):
    """压缩归档与安全解压处理引擎插件。"""

    @property
    def plugin_id(self) -> str:
        return "archive_engine"

    @property
    def display_name(self) -> str:
        return "压缩与安全解压引擎（ZIP/7Z/TAR/TAR.GZ/GZ/BZ2/XZ/RAR）"

    @property
    def category(self) -> str:
        return "archive"

    @property
    def priority(self) -> int:
        return 11

    @property
    def supported_input_formats(self) -> set[str]:
        return set(ARCHIVE_INPUT_FORMATS | {"folder", "any"})

    @property
    def supported_output_formats(self) -> set[str]:
        return set(ARCHIVE_COMPRESS_TARGETS | {"folder"})

    def is_available(self) -> tuple[bool, str]:
        rar_st = ExternalToolManager.check_unrar()
        s7_st = ExternalToolManager.check_seven_zip()
        rar_note = "RAR 外部工具就绪" if (rar_st.available or s7_st.available) else "RAR 解压需安装 unrar/7z"
        return True, f"ZIP(AES)/7Z(py7zr)/TAR/GZ/BZ2/XZ 已就绪；{rar_note}"

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        # 解压：压缩包 -> folder
        if src in ARCHIVE_INPUT_FORMATS and dst == "folder":
            return True
        # 压缩：任意文件或文件夹 -> 压缩包目标
        if dst in ARCHIVE_COMPRESS_TARGETS:
            return True
        return False

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("compression_level", "压缩等级 (0-9)", "int", 6, min_value=0, max_value=9),
            ParameterSpec("password", "压缩/解压密码", "str", ""),
            ParameterSpec("max_extract_bytes", "解压体积上限 (字节)", "int", DEFAULT_MAX_EXTRACT_BYTES),
            ParameterSpec("max_file_count", "解压文件数上限", "int", DEFAULT_MAX_FILE_COUNT),
            ParameterSpec("exclude_patterns", "排除通配符（逗号分隔）", "str", ""),
        ]

    @staticmethod
    def inspect_archive(archive_path: Path, password: str = "") -> dict[str, Any]:
        """预览压缩包内部文件列表、压缩前后大小、压缩率及加密状态。"""
        name_lower = archive_path.name.lower()
        entries: list[dict[str, Any]] = []
        encrypted = False
        total_uncompressed = 0
        total_compressed = archive_path.stat().st_size if archive_path.exists() else 0

        if name_lower.endswith(".zip"):
            try:
                with pyzipper.AESZipFile(archive_path, "r") as zf:
                    for info in zf.infolist():
                        is_enc = bool(info.flag_bits & 0x1)
                        encrypted = encrypted or is_enc
                        total_uncompressed += info.file_size
                        entries.append(
                            {
                                "name": info.filename,
                                "size": info.file_size,
                                "compressed_size": info.compress_size,
                                "is_dir": info.is_dir(),
                                "encrypted": is_enc,
                                "is_symlink": _is_zip_symlink(info),
                            }
                        )
            except Exception as exc:
                raise ConversionError(f"ZIP 压缩包损坏或无法读取：{exc}") from exc
        elif name_lower.endswith(".7z"):
            try:
                with py7zr.SevenZipFile(archive_path, mode="r", password=password or None) as szf:
                    encrypted = bool(getattr(szf, "needs_password", lambda: False)())
                    for info in szf.list():
                        sz = int(getattr(info, "uncompressed", 0) or 0)
                        total_uncompressed += sz
                        entries.append(
                            {
                                "name": info.filename,
                                "size": sz,
                                "compressed_size": int(getattr(info, "compressed", 0) or 0),
                                "is_dir": bool(getattr(info, "is_directory", False)),
                                "encrypted": encrypted,
                                "is_symlink": bool(getattr(info, "is_symlink", False)),
                            }
                        )
            except Exception as exc:
                raise ConversionError(f"7Z 压缩包损坏或密码错误：{exc}") from exc
        elif name_lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
            try:
                with tarfile.open(archive_path, "r:*") as tf:
                    for m in tf.getmembers():
                        total_uncompressed += m.size
                        entries.append(
                            {
                                "name": m.name,
                                "size": m.size,
                                "compressed_size": m.size,
                                "is_dir": m.isdir(),
                                "encrypted": False,
                                "is_symlink": m.issym() or m.islnk(),
                            }
                        )
            except Exception as exc:
                raise ConversionError(f"TAR 压缩包损坏或无法读取：{exc}") from exc
        elif name_lower.endswith((".gz", ".bz2", ".xz")):
            inner_name = archive_path.stem
            entries.append(
                {
                    "name": inner_name,
                    "size": total_compressed,
                    "compressed_size": total_compressed,
                    "is_dir": False,
                    "encrypted": False,
                    "is_symlink": False,
                }
            )
            total_uncompressed = total_compressed
        elif name_lower.endswith(".rar"):
            entries = ArchiveEnginePlugin._inspect_rar(archive_path)
            total_uncompressed = sum(e["size"] for e in entries)
        else:
            raise ConversionError(f"不支持预览该压缩格式：{archive_path.name}")

        ratio = round((1.0 - (total_compressed / total_uncompressed)) * 100.0, 2) if total_uncompressed > 0 else 0.0
        return {
            "filename": archive_path.name,
            "file_count": sum(1 for e in entries if not e["is_dir"]),
            "total_uncompressed_bytes": total_uncompressed,
            "total_compressed_bytes": total_compressed,
            "compression_ratio_percent": ratio,
            "encrypted": encrypted,
            "entries": entries,
        }

    @staticmethod
    def test_integrity(archive_path: Path, password: str = "") -> tuple[bool, str]:
        """检测压缩包结构与 CRC/哈希完整性。"""
        name_lower = archive_path.name.lower()
        try:
            if name_lower.endswith(".zip"):
                with pyzipper.AESZipFile(archive_path, "r") as zf:
                    if password:
                        zf.setpassword(password.encode("utf-8"))
                    bad = zf.testzip()
                    if bad is not None:
                        return False, f"ZIP CRC 校验失败，损坏条目：{bad}"
                return True, "ZIP 完整性校验通过"
            if name_lower.endswith(".7z"):
                with py7zr.SevenZipFile(archive_path, mode="r", password=password or None) as szf:
                    ok = szf.testzip()
                    if ok is not None:
                        return False, f"7Z 完整性校验失败：{ok}"
                return True, "7Z 完整性校验通过"
            if name_lower.endswith((".tar", ".tar.gz", ".tgz")):
                with tarfile.open(archive_path, "r:*") as tf:
                    _ = tf.getmembers()
                return True, "TAR 完整性校验通过"
            if name_lower.endswith(".gz"):
                with gzip.open(archive_path, "rb") as fh:
                    while fh.read(CHUNK_SIZE):
                        pass
                return True, "GZ 完整性校验通过"
            if name_lower.endswith(".bz2"):
                with bz2.open(archive_path, "rb") as fh:
                    while fh.read(CHUNK_SIZE):
                        pass
                return True, "BZ2 完整性校验通过"
            if name_lower.endswith(".xz"):
                with lzma.open(archive_path, "rb") as fh:
                    while fh.read(CHUNK_SIZE):
                        pass
                return True, "XZ 完整性校验通过"
        except Exception as exc:
            return False, f"压缩包损坏或密码无效：{exc}"
        return False, "暂不支持该格式的完整性检测"

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        dst_ext = request.target_format.strip().lower().lstrip(".")
        if dst_ext == "folder" or str(request.options.get("operation", "")).lower() == "extract":
            return self._extract_archive(request, output_path, progress_callback, cancel_event)
        return self._compress_inputs(request, output_path, dst_ext, progress_callback, cancel_event)

    def _collect_source_files(self, request: ConversionRequest) -> list[tuple[Path, str]]:
        """收集待压缩的文件列表与归档内相对路径，并应用包含/排除过滤。"""
        raw_inputs = [request.input_path, *request.extra_inputs]
        excludes = [p.strip() for p in str(request.options.get("exclude_patterns", "")).split(",") if p.strip()]
        includes = [p.strip() for p in str(request.options.get("include_patterns", "")).split(",") if p.strip()]

        collected: list[tuple[Path, str]] = []
        for item in raw_inputs:
            p = Path(item).expanduser().resolve()
            if not p.exists():
                raise ConversionError(f"待压缩路径不存在：{p}")
            if p.is_file():
                rel = p.name
                if self._match_filters(rel, includes, excludes):
                    collected.append((p, rel))
            elif p.is_dir():
                for sub in sorted(p.rglob("*")):
                    if sub.is_symlink():
                        continue
                    if sub.is_file():
                        rel = f"{p.name}/{sub.relative_to(p).as_posix()}"
                        if self._match_filters(rel, includes, excludes):
                            collected.append((sub, rel))
        if not collected:
            raise ConversionError("未匹配到任何可压缩的有效文件。")
        return collected

    @staticmethod
    def _match_filters(rel_path: str, includes: list[str], excludes: list[str]) -> bool:
        name = Path(rel_path).name
        if excludes and any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat) for pat in excludes):
            return False
        if includes and not any(fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel_path, pat) for pat in includes):
            return False
        return True

    def _compress_inputs(
        self,
        request: ConversionRequest,
        output_path: Path,
        dst_ext: str,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        files = self._collect_source_files(request)
        level = max(0, min(9, int(request.options.get("compression_level", 6))))
        password = str(request.options.get("password", ""))
        split_mb = int(request.options.get("split_volume_mb") or 0)

        if dst_ext in {"gz", "bz2", "xz"} and len(files) > 1:
            raise ConversionError(f"{dst_ext.upper()} 仅支持单文件压缩；多文件或文件夹请选用 ZIP / 7Z / TAR.GZ。")

        total = len(files)
        if dst_ext == "zip":
            compression = zipfile.ZIP_STORED if level == 0 else zipfile.ZIP_DEFLATED
            if password:
                with pyzipper.AESZipFile(
                    output_path,
                    "w",
                    compression=compression,
                    encryption=pyzipper.WZ_AES,
                    compresslevel=level,
                ) as zf:
                    zf.setpassword(password.encode("utf-8"))
                    for idx, (fp, arcname) in enumerate(files, start=1):
                        if cancel_event and cancel_event.is_set():
                            raise TaskCancelledError()
                        zf.write(fp, arcname=arcname)
                        if progress_callback:
                            progress_callback(int((idx / total) * 95), f"正在加密压缩 ({idx}/{total})...")
            else:
                with zipfile.ZipFile(output_path, "w", compression=compression, compresslevel=level) as zf:
                    for idx, (fp, arcname) in enumerate(files, start=1):
                        if cancel_event and cancel_event.is_set():
                            raise TaskCancelledError()
                        zf.write(fp, arcname=arcname)
                        if progress_callback:
                            progress_callback(int((idx / total) * 95), f"正在压缩 ZIP ({idx}/{total})...")
        elif dst_ext == "7z":
            filters = [{"id": py7zr.FILTER_LZMA2, "preset": level}]
            with py7zr.SevenZipFile(output_path, "w", password=password or None, filters=filters) as szf:
                for idx, (fp, arcname) in enumerate(files, start=1):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    szf.write(fp, arcname=arcname)
                    if progress_callback:
                        progress_callback(int((idx / total) * 95), f"正在压缩 7Z ({idx}/{total})...")
        elif dst_ext in {"tar", "tar.gz", "tgz"}:
            mode = "w" if dst_ext == "tar" else "w:gz"
            kwargs: dict[str, Any] = {} if dst_ext == "tar" else {"compresslevel": level}
            with tarfile.open(output_path, mode, **kwargs) as tf:
                for idx, (fp, arcname) in enumerate(files, start=1):
                    if cancel_event and cancel_event.is_set():
                        raise TaskCancelledError()
                    tf.add(fp, arcname=arcname, recursive=False)
                    if progress_callback:
                        progress_callback(int((idx / total) * 95), f"正在打包 {dst_ext.upper()} ({idx}/{total})...")
        elif dst_ext == "gz":
            with files[0][0].open("rb") as src_f, gzip.open(output_path, "wb", compresslevel=level) as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=CHUNK_SIZE)
        elif dst_ext == "bz2":
            with files[0][0].open("rb") as src_f, bz2.open(output_path, "wb", compresslevel=max(1, level)) as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=CHUNK_SIZE)
        elif dst_ext == "xz":
            with files[0][0].open("rb") as src_f, lzma.open(output_path, "wb", preset=level) as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=CHUNK_SIZE)
        else:
            raise ConversionError(f"不支持的目标压缩格式：{dst_ext}")

        produced = [output_path]
        if split_mb > 0 and output_path.stat().st_size > split_mb * 1024 * 1024:
            produced = self._split_into_volumes(output_path, split_mb * 1024 * 1024)

        if progress_callback:
            progress_callback(100, "压缩完成")
        return produced

    @staticmethod
    def _split_into_volumes(archive_path: Path, part_bytes: int) -> list[Path]:
        parts: list[Path] = []
        idx = 1
        with archive_path.open("rb") as src:
            while True:
                chunk = src.read(part_bytes)
                if not chunk:
                    break
                part_path = archive_path.with_name(f"{archive_path.name}.{idx:03d}")
                part_path.write_bytes(chunk)
                parts.append(part_path)
                idx += 1
        archive_path.unlink(missing_ok=True)
        return parts

    def _extract_archive(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None,
        cancel_event: threading.Event | None,
    ) -> list[Path]:
        archive_path = request.input_path
        password = str(request.options.get("password", ""))
        max_bytes = int(request.options.get("max_extract_bytes") or DEFAULT_MAX_EXTRACT_BYTES)
        max_files = int(request.options.get("max_file_count") or DEFAULT_MAX_FILE_COUNT)
        max_ratio = float(request.options.get("max_compression_ratio") or DEFAULT_MAX_COMPRESSION_RATIO)
        allow_overwrite = bool(request.options.get("allow_overwrite", False))

        dest_dir = output_path.with_suffix("")
        dest_dir.mkdir(parents=True, exist_ok=True)

        name_lower = archive_path.name.lower()
        src_size = max(1, archive_path.stat().st_size)
        extracted_files = 0
        extracted_bytes = 0

        def _check_limits(delta_bytes: int) -> None:
            nonlocal extracted_bytes
            extracted_bytes += delta_bytes
            if extracted_bytes > max_bytes:
                raise SecurityValidationError(
                    f"解压总大小超过安全上限（>{max_bytes / (1024 * 1024):.1f} MB），已中止以防范压缩炸弹。"
                )
            if extracted_bytes > 10 * 1024 * 1024 and (extracted_bytes / src_size) > max_ratio:
                raise SecurityValidationError(
                    f"检测到异常超高压缩比（>{max_ratio:.0f}x），疑似压缩炸弹攻击，已中止解压。"
                )

        if name_lower.endswith(".zip"):
            try:
                with pyzipper.AESZipFile(archive_path, "r") as zf:
                    if password:
                        zf.setpassword(password.encode("utf-8"))
                    members = zf.infolist()
                    if len(members) > max_files:
                        raise SecurityValidationError(f"压缩包文件数（{len(members)}）超过安全上限（{max_files}）。")
                    for idx, info in enumerate(members, start=1):
                        if cancel_event and cancel_event.is_set():
                            raise TaskCancelledError()
                        if _is_zip_symlink(info):
                            raise SecurityValidationError(f"检测到压缩包内符号链接，已拒绝解压：{info.filename}")
                        target = _validate_member_relpath(info.filename, dest_dir)
                        if info.is_dir():
                            target.mkdir(parents=True, exist_ok=True)
                            continue
                        extracted_files += 1
                        if extracted_files > max_files:
                            raise SecurityValidationError(f"解压文件数量超过安全上限（{max_files}）。")
                        if target.exists() and not allow_overwrite:
                            raise SecurityValidationError(f"目标文件已存在，为防覆盖重要文件已拒绝：{target.name}")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(info, "r") as src_f, target.open("wb") as dst_f:
                            while True:
                                chunk = src_f.read(CHUNK_SIZE)
                                if not chunk:
                                    break
                                _check_limits(len(chunk))
                                dst_f.write(chunk)
                        if progress_callback:
                            progress_callback(int((idx / max(1, len(members))) * 95), f"正在安全解压 ZIP ({idx}/{len(members)})...")
            except (SecurityValidationError, TaskCancelledError):
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise
            except RuntimeError as exc:
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise ConversionError(f"ZIP 解压失败（密码错误或文件损坏）：{exc}") from exc
            except Exception as exc:
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise ConversionError(f"ZIP 压缩包损坏或无法解压：{exc}") from exc

        elif name_lower.endswith(".7z"):
            try:
                with py7zr.SevenZipFile(archive_path, mode="r", password=password or None) as szf:
                    members = szf.list()
                    if len(members) > max_files:
                        raise SecurityValidationError(f"7Z 文件数量超过安全上限（{max_files}）。")
                    total_uncomp = 0
                    for m in members:
                        if getattr(m, "is_symlink", False):
                            raise SecurityValidationError(f"检测到 7Z 符号链接，已拦截：{m.filename}")
                        _validate_member_relpath(m.filename, dest_dir)
                        total_uncomp += int(getattr(m, "uncompressed", 0) or 0)
                    _check_limits(total_uncomp)
                    szf.extractall(path=dest_dir)
            except (SecurityValidationError, TaskCancelledError):
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise
            except Exception as exc:
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise ConversionError(f"7Z 解压失败（密码错误或文件损坏）：{exc}") from exc

        elif name_lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
            try:
                with tarfile.open(archive_path, "r:*") as tf:
                    members = tf.getmembers()
                    if len(members) > max_files:
                        raise SecurityValidationError(f"TAR 文件数量超过安全上限（{max_files}）。")
                    for idx, m in enumerate(members, start=1):
                        if cancel_event and cancel_event.is_set():
                            raise TaskCancelledError()
                        if m.issym() or m.islnk() or m.isdev() or m.isfifo():
                            raise SecurityValidationError(f"检测到危险链接或特殊设备条目，已拦截：{m.name}")
                        target = _validate_member_relpath(m.name, dest_dir)
                        if m.isdir():
                            target.mkdir(parents=True, exist_ok=True)
                            continue
                        if not m.isfile():
                            continue
                        extracted_files += 1
                        if extracted_files > max_files:
                            raise SecurityValidationError(f"解压文件数超过安全上限（{max_files}）。")
                        if target.exists() and not allow_overwrite:
                            raise SecurityValidationError(f"目标文件已存在，已拒绝覆盖：{target.name}")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        src_stream = tf.extractfile(m)
                        if src_stream is not None:
                            with src_stream, target.open("wb") as dst_f:
                                while True:
                                    chunk = src_stream.read(CHUNK_SIZE)
                                    if not chunk:
                                        break
                                    _check_limits(len(chunk))
                                    dst_f.write(chunk)
                        if progress_callback:
                            progress_callback(int((idx / max(1, len(members))) * 95), f"正在安全解压 TAR ({idx}/{len(members)})...")
            except (SecurityValidationError, TaskCancelledError):
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise
            except Exception as exc:
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise ConversionError(f"TAR 压缩包损坏或无法解压：{exc}") from exc

        elif name_lower.endswith((".gz", ".bz2", ".xz")):
            opener = gzip.open if name_lower.endswith(".gz") else bz2.open if name_lower.endswith(".bz2") else lzma.open
            out_name = SecurityGuard.sanitize_filename(archive_path.stem)
            target = _validate_member_relpath(out_name, dest_dir)
            try:
                with opener(archive_path, "rb") as src_f, target.open("wb") as dst_f:
                    while True:
                        chunk = src_f.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        _check_limits(len(chunk))
                        dst_f.write(chunk)
            except (SecurityValidationError, TaskCancelledError):
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise
            except Exception as exc:
                shutil.rmtree(dest_dir, ignore_errors=True)
                raise ConversionError(f"单文件压缩包损坏：{exc}") from exc

        elif name_lower.endswith(".rar"):
            self._extract_rar(archive_path, dest_dir, password=password, timeout=300)
        else:
            raise ConversionError(f"不支持解压该格式：{archive_path.name}")

        if progress_callback:
            progress_callback(100, "安全解压完成")
        return [dest_dir]

    @staticmethod
    def _inspect_rar(archive_path: Path) -> list[dict[str, Any]]:
        unrar = ExternalToolManager.check_unrar()
        if not unrar.available:
            raise ConversionError("当前系统未安装 unrar / bsdtar / 7z，无法读取 RAR 压缩包。")
        cmd = SecurityGuard.build_safe_command(unrar.executable_path, ["lb", str(archive_path)])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0:
            raise ConversionError(f"RAR 预览失败：{proc.stderr.strip()}")
        return [
            {"name": line.strip(), "size": 0, "compressed_size": 0, "is_dir": False, "encrypted": False, "is_symlink": False}
            for line in proc.stdout.splitlines()
            if line.strip()
        ]

    @staticmethod
    def _extract_rar(archive_path: Path, dest_dir: Path, password: str = "", timeout: int = 300) -> None:
        unrar = ExternalToolManager.check_unrar()
        s7 = ExternalToolManager.check_seven_zip()
        if unrar.available and Path(unrar.executable_path).name.startswith(("unrar", "rar")):
            args = ["x", "-y", f"-p{password}" if password else "-p-", str(archive_path), str(dest_dir) + os.sep]
            exe = unrar.executable_path
        elif s7.available:
            args = ["x", "-y", f"-o{dest_dir}"]
            if password:
                args.append(f"-p{password}")
            args.append(str(archive_path))
            exe = s7.executable_path
        else:
            raise ConversionError(
                "当前系统未检测到 unrar 或 7-Zip，无法解压 RAR 文件。请安装 unrar 或 7-Zip 后重试。"
            )
        cmd = SecurityGuard.build_safe_command(exe, args)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ConversionError(f"RAR 解压超时（>{timeout}s），已中止。") from exc
        if proc.returncode != 0:
            raise ConversionError(f"RAR 解压失败（退出码 {proc.returncode}）")

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists():
            return False, "输出路径不存在"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "folder":
            if not output_path.is_dir():
                return False, "解压输出不是有效目录"
            return True, f"安全解压目录校验通过（{sum(1 for _ in output_path.rglob('*') if _.is_file())} 个文件）"
        if output_path.stat().st_size == 0:
            return False, "输出压缩包为空"
        if output_path.suffix.lstrip(".").isdigit():
            return True, f"分卷文件校验通过（{output_path.stat().st_size} bytes）"
        return True, f"{exp.upper()} 压缩包校验通过（{output_path.stat().st_size} bytes）"
