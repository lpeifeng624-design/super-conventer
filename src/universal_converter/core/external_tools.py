"""统一外部命令行工具与核心 Python 引擎依赖检测、版本核验与自定义路径配置中心。"""

from __future__ import annotations

import importlib
import importlib.metadata
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


def _parse_ver_tuple(ver_str: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver_str)
    return tuple(int(n) for n in nums[:3]) if nums else (0,)


def _version_meets_min(current: str, minimum: str) -> bool:
    if not minimum:
        return True
    if not current:
        return False
    return _parse_ver_tuple(current) >= _parse_ver_tuple(minimum)


@dataclass(frozen=True)
class ExternalToolStatus:
    """外部 CLI 工具或 Python 引擎依赖检测结果。"""

    tool_key: str
    display_name: str
    available: bool
    executable_path: str
    version: str
    note: str = ""
    min_version: str = ""
    meets_min_version: bool = True
    supported_features: str = ""
    install_hint: str = ""
    kind: str = "cli"  # "cli" | "python"


class ExternalToolManager:
    """管理 FFmpeg、LibreOffice、Blender、Assimp、Calibre、Pandoc、7-Zip、UnRAR 及核心 Python 依赖检测。"""

    _custom_paths: dict[str, str] = {}
    _version_cache: dict[tuple[str, tuple[str, ...]], str] = {}

    @classmethod
    def clear_cache(cls) -> None:
        """清空外部工具版本检测缓存。"""
        cls._version_cache.clear()

    @classmethod
    def configure_path(cls, tool_key: str, executable_path: str | Path | None) -> None:
        """为指定外部工具配置自定义可执行文件路径。"""
        key = tool_key.strip().lower()
        cls._version_cache.clear()
        if not executable_path:
            cls._custom_paths.pop(key, None)
            return
        cls._custom_paths[key] = str(Path(executable_path).expanduser())

    @classmethod
    def resolve_executable(cls, tool_key: str, candidates: tuple[str, ...]) -> str | None:
        """按「自定义配置 > 系统 PATH」顺序解析真实可执行文件路径。"""
        key = tool_key.strip().lower()
        custom = cls._custom_paths.get(key)
        if custom:
            p = Path(custom)
            if p.exists() and p.is_file():
                return str(p.resolve())
        for name in candidates:
            found = shutil.which(name)
            if found:
                return found
        return None

    @classmethod
    def _read_version(cls, executable: str, args: list[str]) -> str:
        cache_key = (executable, tuple(args))
        cached = cls._version_cache.get(cache_key)
        if cached is not None:
            return cached
        version = "未知版本"
        try:
            proc = subprocess.run(
                [executable, *args],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            output = (proc.stdout or proc.stderr or "").strip()
            for line in output.splitlines():
                stripped = line.strip()
                if stripped:
                    version = stripped[:120]
                    break
        except Exception:
            pass
        cls._version_cache[cache_key] = version
        return version

    @classmethod
    def _check_cli(
        cls,
        *,
        tool_key: str,
        display_name: str,
        candidates: tuple[str, ...],
        version_args: list[str],
        min_version: str,
        supported_features: str,
        install_hint: str,
        missing_note: str,
    ) -> ExternalToolStatus:
        exe = cls.resolve_executable(tool_key, candidates)
        if not exe:
            return ExternalToolStatus(
                tool_key=tool_key,
                display_name=display_name,
                available=False,
                executable_path="",
                version="",
                note=missing_note,
                min_version=min_version,
                meets_min_version=False,
                supported_features=supported_features,
                install_hint=install_hint,
                kind="cli",
            )
        ver = cls._read_version(exe, version_args)
        meets = _version_meets_min(ver, min_version)
        note = "已就绪" if meets else f"版本偏低（要求 >= {min_version}）"
        return ExternalToolStatus(
            tool_key=tool_key,
            display_name=display_name,
            available=True,
            executable_path=exe,
            version=ver,
            note=note,
            min_version=min_version,
            meets_min_version=meets,
            supported_features=supported_features,
            install_hint=install_hint,
            kind="cli",
        )

    @classmethod
    def _check_python_pkg(
        cls,
        *,
        tool_key: str,
        display_name: str,
        dist_name: str,
        min_version: str,
        supported_features: str,
        install_hint: str,
    ) -> ExternalToolStatus:
        ver = ""
        try:
            ver = importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            mod_map = {"fonttools": "fontTools", "EbookLib": "ebooklib", "tomli-w": "tomli_w"}
            mod_name = mod_map.get(dist_name, dist_name.replace("-", "_"))
            try:
                mod = importlib.import_module(mod_name)
                raw_v = getattr(mod, "__version__", None) or getattr(mod, "VERSION", None)
                if isinstance(raw_v, tuple):
                    ver = ".".join(str(x) for x in raw_v)
                elif raw_v:
                    ver = str(raw_v)
                else:
                    ver = "bundled"
            except Exception:
                ver = ""
        try:
            if not ver:
                raise importlib.metadata.PackageNotFoundError(dist_name)
            meets = _version_meets_min(ver, min_version)
            return ExternalToolStatus(
                tool_key=tool_key,
                display_name=display_name,
                available=True,
                executable_path=f"python:{dist_name}",
                version=ver,
                note="已就绪" if meets else f"版本偏低（要求 >= {min_version}）",
                min_version=min_version,
                meets_min_version=meets,
                supported_features=supported_features,
                install_hint=install_hint,
                kind="python",
            )
        except importlib.metadata.PackageNotFoundError:
            return ExternalToolStatus(
                tool_key=tool_key,
                display_name=display_name,
                available=False,
                executable_path="",
                version="",
                note=f"未安装 Python 依赖 {dist_name}",
                min_version=min_version,
                meets_min_version=False,
                supported_features=supported_features,
                install_hint=install_hint,
                kind="python",
            )

    @classmethod
    def check_ffmpeg(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="ffmpeg",
            display_name="FFmpeg",
            candidates=("ffmpeg",),
            version_args=["-version"],
            min_version="4.4",
            supported_features="音频/视频格式转换、压缩、裁剪、音轨提取与截帧",
            install_hint="Windows: winget install Gyan.FFmpeg | Linux: apt install ffmpeg",
            missing_note="未检测到 FFmpeg，请在系统 PATH 安装或在设置中指定路径",
        )

    @classmethod
    def check_ffprobe(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="ffprobe",
            display_name="FFprobe",
            candidates=("ffprobe",),
            version_args=["-version"],
            min_version="4.4",
            supported_features="音视频流信息解析与输出完整性校验",
            install_hint="随 FFmpeg 一同安装",
            missing_note="未检测到 FFprobe（通常随 FFmpeg 一同安装）",
        )

    @classmethod
    def check_seven_zip(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="7z",
            display_name="7-Zip CLI",
            candidates=("7z", "7za", "7zz"),
            version_args=["-h"],
            min_version="16.0",
            supported_features="RAR 解压与高级 7Z 归档备选后端",
            install_hint="Windows: winget install 7zip.7zip | Linux: apt install p7zip-full",
            missing_note="未检测到 7z 命令行（7Z 压缩/解压已由内置 py7zr 引擎支持）",
        )

    @classmethod
    def check_unrar(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="unrar",
            display_name="UnRAR / BSDTar",
            candidates=("unrar", "rar", "bsdtar"),
            version_args=["--version"],
            min_version="",
            supported_features="RAR 压缩包预览与解压",
            install_hint="Windows: 安装 WinRAR/7-Zip | Linux: apt install unrar",
            missing_note="未检测到 unrar/rar/bsdtar（RAR 解压需安装 unrar 或 7-Zip）",
        )

    @classmethod
    def check_libreoffice(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="libreoffice",
            display_name="LibreOffice",
            candidates=("soffice", "libreoffice"),
            version_args=["--version"],
            min_version="7.0",
            supported_features="DOC/ODT/RTF/XLS/PPT/ODP 转换与办公转 PDF",
            install_hint="Windows: winget install TheDocumentFoundation.LibreOffice",
            missing_note="未检测到 LibreOffice（DOC/ODT/RTF/PPT/XLS 及办公转 PDF 受限）",
        )

    @classmethod
    def check_blender(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="blender",
            display_name="Blender",
            candidates=("blender",),
            version_args=["--version"],
            min_version="3.6",
            supported_features="FBX / DAE / USD / USDZ / Alembic (ABC) 高级 3D 场景与骨骼动画转换",
            install_hint="从 https://www.blender.org 下载安装并加入 PATH（不会自动安装）",
            missing_note="未检测到 Blender（OBJ/STL/GLB/GLTF/PLY/OFF/3MF 已由内置 trimesh 引擎支持）",
        )

    @classmethod
    def check_assimp(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="assimp",
            display_name="Assimp CLI",
            candidates=("assimp",),
            version_args=["version"],
            min_version="5.0",
            supported_features="FBX / DAE / 3DS / X 等 3D 网格转换",
            install_hint="Linux: apt install assimp-utils | Windows: 安装 Open Asset Import Library",
            missing_note="未检测到 Assimp 命令行（FBX/DAE 需安装 Blender 或 Assimp）",
        )

    @classmethod
    def check_calibre(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="calibre",
            display_name="Calibre (ebook-convert)",
            candidates=("ebook-convert",),
            version_args=["--version"],
            min_version="6.0",
            supported_features="MOBI / AZW3 电子书转换与高级排版重排",
            install_hint="从 https://calibre-ebook.com 安装 Calibre 并将 ebook-convert 加入 PATH",
            missing_note="未检测到 Calibre（EPUB/PDF/DOCX/HTML/MD/TXT/FB2 已由内置引擎支持；MOBI/AZW3 需 Calibre）",
        )

    @classmethod
    def check_pandoc(cls) -> ExternalToolStatus:
        return cls._check_cli(
            tool_key="pandoc",
            display_name="Pandoc",
            candidates=("pandoc",),
            version_args=["--version"],
            min_version="2.19",
            supported_features="Markdown / DOCX / EPUB / LaTeX 高级文档互转备选",
            install_hint="Windows: winget install JohnMacFarlane.Pandoc | Linux: apt install pandoc",
            missing_note="未检测到 Pandoc（可选增强工具）",
        )

    @classmethod
    def get_all_status(cls) -> list[ExternalToolStatus]:
        return [
            cls.check_ffmpeg(),
            cls.check_ffprobe(),
            cls.check_libreoffice(),
            cls.check_seven_zip(),
            cls.check_unrar(),
            cls.check_blender(),
            cls.check_assimp(),
            cls.check_calibre(),
            cls.check_pandoc(),
        ]

    @classmethod
    def get_dependency_center_report(cls) -> list[ExternalToolStatus]:
        """返回供「引擎与依赖管理中心」展示的完整 CLI + Python 引擎依赖报告。"""
        py_checks = [
            cls._check_python_pkg(
                tool_key="trimesh",
                display_name="trimesh (3D 引擎)",
                dist_name="trimesh",
                min_version="4.0",
                supported_features="OBJ / STL / GLB / GLTF / PLY / OFF / 3MF 读写、模型检测与网格处理",
                install_hint="pip install trimesh",
            ),
            cls._check_python_pkg(
                tool_key="fonttools",
                display_name="fontTools (字体引擎)",
                dist_name="fonttools",
                min_version="4.50",
                supported_features="TTF / OTF / WOFF / WOFF2 解析、元数据/字符集读取与格式转换",
                install_hint="pip install fonttools brotli zopfli",
            ),
            cls._check_python_pkg(
                tool_key="ebooklib",
                display_name="EbookLib (电子书引擎)",
                dist_name="EbookLib",
                min_version="0.18",
                supported_features="EPUB 读写、元数据/封面/目录/图片提取与 FB2/DOCX/HTML/MD/PDF 转换",
                install_hint="pip install EbookLib",
            ),
            cls._check_python_pkg(
                tool_key="pyarrow",
                display_name="PyArrow (列式数据引擎)",
                dist_name="pyarrow",
                min_version="15.0",
                supported_features="Parquet / Feather / ORC 高性能列式数据读写",
                install_hint="pip install pyarrow",
            ),
            cls._check_python_pkg(
                tool_key="fastavro",
                display_name="fastavro (Avro 引擎)",
                dist_name="fastavro",
                min_version="1.9",
                supported_features="Apache Avro 二进制数据与 JSON/CSV 转换",
                install_hint="pip install fastavro",
            ),
            cls._check_python_pkg(
                tool_key="tomli_w",
                display_name="tomli-w (TOML 写入)",
                dist_name="tomli-w",
                min_version="1.0",
                supported_features="TOML 配置文件读写与 JSON/YAML 互转",
                install_hint="pip install tomli-w",
            ),
        ]
        return [*cls.get_all_status(), *py_checks]
