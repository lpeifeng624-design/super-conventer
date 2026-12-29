"""统一配置管理系统：拆分 settings.json / user_preferences.json / engine_config.json，支持损坏自动恢复与备份导入。"""

from __future__ import annotations

import json
import logging
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.logging_config import get_app_data_dir, setup_logging
from universal_converter.core.models import ConflictPolicy

logger = logging.getLogger(__name__)


@dataclass
class AppSettings:
    """核心应用配置模型（settings.json）。"""

    output_dir: str = ""
    theme: str = "light"  # "light" | "dark"
    language: str = "zh_CN"
    max_workers: int = 4
    media_concurrency: int = 2
    conflict_policy: str = ConflictPolicy.RENAME.value
    default_image_quality: int = 90
    log_level: str = "INFO"
    enable_animations: bool = True

    @property
    def default_output_dir(self) -> str:
        return str(self.resolved_output_dir())

    def resolved_output_dir(self) -> Path:
        if self.output_dir.strip():
            path = Path(self.output_dir).expanduser()
        else:
            path = Path.home() / "UniversalConverter_Output"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get_conflict_policy(self) -> ConflictPolicy:
        try:
            return ConflictPolicy(self.conflict_policy)
        except ValueError:
            return ConflictPolicy.RENAME


@dataclass
class UserPreferences:
    """用户交互偏好（user_preferences.json）。"""

    recent_files: list[str] = field(default_factory=list)
    last_target_format: str = "pdf"
    max_recent_files: int = 20


@dataclass
class EngineConfig:
    """外部引擎路径与插件启用配置（engine_config.json）。"""

    custom_tool_paths: dict[str, str] = field(default_factory=dict)
    disabled_plugins: list[str] = field(default_factory=list)


class SettingsService:
    """统一管理三类本地配置，支持配置损坏自愈、不破坏升级与一键备份恢复。"""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = config_path or (get_app_data_dir() / "settings.json")
        self._data_dir = self._config_path.parent
        self._prefs_path = self._data_dir / "user_preferences.json"
        self._engine_cfg_path = self._data_dir / "engine_config.json"

        self._settings = self._load_settings()
        self._preferences = self._load_preferences()
        self._engine_config = self._load_engine_config()
        self._apply_engine_paths()

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    @property
    def settings(self) -> AppSettings:
        return self._settings

    @property
    def preferences(self) -> UserPreferences:
        return self._preferences

    @property
    def engine_config(self) -> EngineConfig:
        return self._engine_config

    def _quarantine_corrupt_file(self, path: Path) -> None:
        if not path.exists():
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = path.with_name(f"{path.name}.corrupt.{ts}.bak")
        try:
            shutil.copy2(path, backup)
            logger.warning("配置文件 %s 已损坏，已备份至 %s 并恢复默认配置", path.name, backup.name)
        except OSError:
            logger.warning("配置文件 %s 已损坏，恢复默认配置", path.name)

    def _load_settings(self) -> AppSettings:
        if not self._config_path.exists():
            default = AppSettings(output_dir=str(Path.home() / "UniversalConverter_Output"))
            self._write_json(self._config_path, asdict(default))
            return default
        try:
            raw = json.loads(self._config_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("settings.json 根节点必须为 JSON 对象")
            return AppSettings(
                output_dir=str(raw.get("output_dir", "")),
                theme="dark" if raw.get("theme") == "dark" else "light",
                language=str(raw.get("language", "zh_CN")),
                max_workers=max(1, min(16, int(raw.get("max_workers", 4)))),
                media_concurrency=max(1, min(8, int(raw.get("media_concurrency", 2)))),
                conflict_policy=str(raw.get("conflict_policy", ConflictPolicy.RENAME.value)),
                default_image_quality=max(1, min(100, int(raw.get("default_image_quality", 90)))),
                log_level=str(raw.get("log_level", "INFO")).upper(),
            )
        except Exception:
            self._quarantine_corrupt_file(self._config_path)
            default = AppSettings(output_dir=str(Path.home() / "UniversalConverter_Output"))
            self._write_json(self._config_path, asdict(default))
            return default

    def _load_preferences(self) -> UserPreferences:
        if not self._prefs_path.exists():
            prefs = UserPreferences()
            self._write_json(self._prefs_path, asdict(prefs))
            return prefs
        try:
            raw = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("user_preferences.json 格式非法")
            recents = [str(p) for p in raw.get("recent_files", []) if isinstance(p, str)]
            max_r = max(5, min(100, int(raw.get("max_recent_files", 20))))
            return UserPreferences(
                recent_files=recents[:max_r],
                last_target_format=str(raw.get("last_target_format", "pdf")),
                max_recent_files=max_r,
            )
        except Exception:
            self._quarantine_corrupt_file(self._prefs_path)
            prefs = UserPreferences()
            self._write_json(self._prefs_path, asdict(prefs))
            return prefs

    def _load_engine_config(self) -> EngineConfig:
        if not self._engine_cfg_path.exists():
            cfg = EngineConfig()
            self._write_json(self._engine_cfg_path, asdict(cfg))
            return cfg
        try:
            raw = json.loads(self._engine_cfg_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("engine_config.json 格式非法")
            paths_raw = raw.get("custom_tool_paths", {})
            custom_paths = (
                {str(k): str(v) for k, v in paths_raw.items() if str(v).strip()}
                if isinstance(paths_raw, dict)
                else {}
            )
            disabled = [str(x) for x in raw.get("disabled_plugins", []) if isinstance(x, str)]
            return EngineConfig(custom_tool_paths=custom_paths, disabled_plugins=disabled)
        except Exception:
            self._quarantine_corrupt_file(self._engine_cfg_path)
            cfg = EngineConfig()
            self._write_json(self._engine_cfg_path, asdict(cfg))
            return cfg

    def _apply_engine_paths(self) -> None:
        for tool_key, exe_path in self._engine_config.custom_tool_paths.items():
            ExternalToolManager.configure_path(tool_key, exe_path)

    @staticmethod
    def _write_json(path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def update(self, **kwargs: object) -> AppSettings:
        """更新核心配置项并原子写入磁盘。"""
        data = asdict(self._settings)
        data.update(kwargs)
        data["theme"] = "dark" if data.get("theme") == "dark" else "light"
        data["max_workers"] = max(1, min(16, int(data.get("max_workers", 4))))
        data["media_concurrency"] = max(1, min(8, int(data.get("media_concurrency", 2))))
        data["default_image_quality"] = max(1, min(100, int(data.get("default_image_quality", 90))))
        lvl = str(data.get("log_level", "INFO")).upper()
        if lvl not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            lvl = "INFO"
        data["log_level"] = lvl
        self._settings = AppSettings(**data)
        self._write_json(self._config_path, asdict(self._settings))
        setup_logging(log_dir=self._data_dir / "logs", level=lvl)
        return self._settings

    def add_recent_file(self, file_path: Path) -> None:
        """记录最近使用的文件。"""
        p_str = str(file_path)
        recents = [x for x in self._preferences.recent_files if x != p_str]
        recents.insert(0, p_str)
        self._preferences.recent_files = recents[: self._preferences.max_recent_files]
        self._write_json(self._prefs_path, asdict(self._preferences))

    def set_custom_tool_path(self, tool_key: str, executable_path: str) -> EngineConfig:
        """持久化外部工具自定义路径并立即应用至 ExternalToolManager。"""
        key = tool_key.strip().lower()
        val = executable_path.strip()
        if val:
            self._engine_config.custom_tool_paths[key] = val
            ExternalToolManager.configure_path(key, val)
        else:
            self._engine_config.custom_tool_paths.pop(key, None)
            ExternalToolManager.configure_path(key, None)
        self._write_json(self._engine_cfg_path, asdict(self._engine_config))
        return self._engine_config

    def backup_config(self, backup_zip_path: Path) -> Path:
        """将当前全部配置文件打包为可恢复的 ZIP 备份。"""
        target = Path(backup_zip_path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for cfg_file in (self._config_path, self._prefs_path, self._engine_cfg_path):
                if cfg_file.exists():
                    zf.write(cfg_file, arcname=cfg_file.name)
        logger.info("已导出配置备份：%s", target.name)
        return target

    def restore_config(self, backup_zip_path: Path) -> AppSettings:
        """从配置备份 ZIP 校验并恢复配置，不接受未知恶意路径。"""
        src = Path(backup_zip_path).expanduser().resolve()
        if not src.exists() or not zipfile.is_zipfile(src):
            raise ValueError("所选备份文件不存在或不是有效的 ZIP 配置备份。")
        allowed = {"settings.json", "user_preferences.json", "engine_config.json"}
        restored_any = False
        with zipfile.ZipFile(src, "r") as zf:
            for member in zf.namelist():
                if member not in allowed:
                    continue
                raw_bytes = zf.read(member)
                # 校验为合法 JSON 对象
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError(f"备份中的 {member} 格式无效")
                dest = self._data_dir / member
                self._write_json(dest, parsed)
                restored_any = True
        if not restored_any:
            raise ValueError("备份包中未找到可恢复的配置文件。")
        self._settings = self._load_settings()
        self._preferences = self._load_preferences()
        self._engine_config = self._load_engine_config()
        self._apply_engine_paths()
        logger.info("已从备份恢复配置：%s", src.name)
        return self._settings
