"""统一运行时环境解析：安装版/便携版数据目录隔离、PyInstaller 冻结资源路径、构建元数据与磁盘空间预检。"""

from __future__ import annotations

import os
import platform
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from universal_converter import __app_name__, __version__

BUILD_DATE = "2026-12-28"
RELEASE_CHANNEL = "rc"  # "stable" | "rc" | "beta"


@dataclass(frozen=True)
class RuntimeEnvironment:
    """描述当前进程运行模式与目录布局。"""

    app_name: str
    version: str
    build_date: str
    channel: str
    is_frozen: bool
    is_portable: bool
    app_dir: Path
    resource_dir: Path
    data_dir: Path
    os_name: str
    arch: str
    python_version: str


def is_frozen_binary() -> bool:
    """判断当前是否运行于 PyInstaller 等冻结可执行文件环境。"""
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """返回程序所在目录（冻结时为可执行文件目录，开发时为项目根目录）。"""
    if is_frozen_binary():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[3]


def get_resource_dir() -> Path:
    """返回只读资源目录（冻结时优先 sys._MEIPASS，开发时为项目根目录）。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass).resolve()
    return get_app_dir()


def detect_portable_mode(app_dir: Path | None = None, force_portable: bool | None = None) -> bool:
    """判定是否启用便携模式：CLI 参数 > 环境变量 UC_PORTABLE=1 > 程序旁 portable.flag。"""
    if force_portable is not None:
        return bool(force_portable)
    if os.environ.get("UC_PORTABLE", "").strip().lower() in {"1", "true", "yes"}:
        return True
    base = app_dir or get_app_dir()
    return (base / "portable.flag").exists()


def resolve_app_data_dir(
    *,
    portable: bool | None = None,
    override_dir: Path | None = None,
) -> Path:
    """解析用户数据目录：
    - 显式 override_dir 优先（测试/CLI 自定义）；
    - 便携模式：保存在程序目录下 `<app_dir>/data/`，不污染系统目录；
    - 安装模式：Windows 写入 `%LOCALAPPDATA%\\UniversalConverter`，绝不写入程序安装目录；
      Linux/macOS 优先兼容已存在的 `~/.universal_converter`，否则写入 `~/.local/share/UniversalConverter`。
    """
    if override_dir is not None:
        target = Path(override_dir).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        return target

    app_dir = get_app_dir()
    if detect_portable_mode(app_dir=app_dir, force_portable=portable):
        target = app_dir / "data"
        target.mkdir(parents=True, exist_ok=True)
        return target

    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        base = Path(local_app_data) if local_app_data else (Path.home() / "AppData" / "Local")
        target = base / "UniversalConverter"
    else:
        legacy = Path.home() / ".universal_converter"
        if legacy.exists():
            target = legacy
        else:
            xdg = os.environ.get("XDG_DATA_HOME")
            base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
            target = base / "UniversalConverter"

    target.mkdir(parents=True, exist_ok=True)
    return target


def get_runtime_environment(
    *,
    portable: bool | None = None,
    override_data_dir: Path | None = None,
) -> RuntimeEnvironment:
    """构建当前运行时环境快照。"""
    app_dir = get_app_dir()
    is_port = detect_portable_mode(app_dir=app_dir, force_portable=portable)
    data_dir = resolve_app_data_dir(portable=is_port, override_dir=override_data_dir)
    return RuntimeEnvironment(
        app_name=__app_name__,
        version=__version__,
        build_date=BUILD_DATE,
        channel=RELEASE_CHANNEL,
        is_frozen=is_frozen_binary(),
        is_portable=is_port,
        app_dir=app_dir,
        resource_dir=get_resource_dir(),
        data_dir=data_dir,
        os_name=platform.platform(),
        arch=platform.machine(),
        python_version=platform.python_version(),
    )


def check_disk_space(target_dir: Path, required_bytes: int = 50 * 1024 * 1024) -> tuple[bool, int]:
    """预检目标输出目录剩余磁盘空间，防止大文件转换写满磁盘导致静默损坏。"""
    probe = target_dir if target_dir.exists() else target_dir.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    usage = shutil.disk_usage(probe)
    return usage.free >= required_bytes, usage.free
