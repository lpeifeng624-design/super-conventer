"""应用装配、CLI 参数解析、便携/安装模式初始化、崩溃钩子与启动入口。"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from universal_converter import __app_name__, __version__
from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.logging_config import install_crash_hooks, setup_logging
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.runtime_env import get_runtime_environment, resolve_app_data_dir
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.history_service import HistoryService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.main_window import MainWindow

logger = logging.getLogger(__name__)


def create_application_context(
    data_dir: Path | None = None,
    *,
    portable: bool | None = None,
) -> tuple[PluginRegistry, ConversionDispatcher, TaskManager, SettingsService, HistoryService]:
    """构建核心服务与调度中心依赖图（便于桌面启动、便携版与自动化测试复用）。"""
    resolved_data_dir = resolve_app_data_dir(portable=portable, override_dir=data_dir)
    log_dir = resolved_data_dir / "logs"

    settings_service = SettingsService(config_path=resolved_data_dir / "settings.json")
    setup_logging(log_dir=log_dir, level=settings_service.settings.log_level)
    install_crash_hooks(log_dir)

    history_service = HistoryService(db_path=resolved_data_dir / "history.db")
    recovered = history_service.recover_interrupted_tasks()
    if recovered:
        logger.warning("启动恢复：已将 %d 条上次异常中断的未完成任务标记为失败。", recovered)

    registry = PluginRegistry()
    register_builtin_plugins(registry)

    # 启动依赖健康自检（记录状态，外部工具缺失绝不阻塞启动）
    dep_report = ExternalToolManager.get_dependency_center_report()
    ready_count = sum(1 for d in dep_report if d.available)
    logger.info(
        "启动环境自检完成：%s v%s | 数据目录=%s | 已注册引擎=%d | 依赖就绪=%d/%d",
        __app_name__,
        __version__,
        resolved_data_dir,
        len(registry.list_plugins()),
        ready_count,
        len(dep_report),
    )

    dispatcher = ConversionDispatcher(registry)
    task_manager = TaskManager(
        dispatcher=dispatcher,
        max_workers=settings_service.settings.max_workers,
        media_concurrency=settings_service.settings.media_concurrency,
        history_service=history_service,
    )
    return registry, dispatcher, task_manager, settings_service, history_service


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="UniversalConverter", add_help=True)
    parser.add_argument("--portable", action="store_true", help="启用便携模式（用户数据保存在程序目录 data/ 下）")
    parser.add_argument("--data-dir", type=str, default="", help="显式指定用户数据与配置目录")
    parser.add_argument("--version", action="store_true", help="输出版本与构建信息后退出")
    parser.add_argument("--self-check", action="store_true", help="运行无界面启动与依赖自检（用于打包验证）")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """启动 Universal Converter 桌面应用。"""
    args = _parse_args(sys.argv[1:] if argv is None else argv)

    if args.version:
        env = get_runtime_environment(portable=True if args.portable else None)
        print(
            f"{env.app_name} v{env.version} (build={env.build_date}, channel={env.channel}, "
            f"frozen={env.is_frozen}, portable={env.is_portable})"
        )
        return 0

    override_dir = Path(args.data_dir) if args.data_dir.strip() else None
    portable_flag = True if args.portable else None

    registry, dispatcher, task_manager, settings_service, history_service = (
        create_application_context(data_dir=override_dir, portable=portable_flag)
    )

    if args.self_check:
        env = get_runtime_environment(portable=portable_flag, override_data_dir=override_dir)
        summary = {
            "app": env.app_name,
            "version": env.version,
            "is_frozen": env.is_frozen,
            "is_portable": env.is_portable,
            "data_dir": str(settings_service.data_dir),
            "plugins": len(registry.list_plugins()),
            "dependencies": [
                {"key": d.tool_key, "available": d.available, "version": d.version}
                for d in ExternalToolManager.get_dependency_center_report()
            ],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        task_manager.shutdown(wait=False)
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)

    window = MainWindow(
        registry=registry,
        dispatcher=dispatcher,
        task_manager=task_manager,
        settings_service=settings_service,
        history_service=history_service,
    )
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
