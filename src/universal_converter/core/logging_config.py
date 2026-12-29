"""统一日志系统配置：日志轮转、敏感词脱敏过滤、动态等级调整与全局未捕获崩溃转储钩子。"""

from __future__ import annotations

import logging
import re
import sys
import threading
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from universal_converter.core.runtime_env import resolve_app_data_dir

DEFAULT_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"

_SENSITIVE_PATTERN = re.compile(
    r"(?i)(password|passwd|secret|token|api_key)\s*[:=]\s*([^\s,;'\"]+)"
)


class SensitiveDataFilter(logging.Filter):
    """自动脱敏日志中的密码、密钥与令牌，防止敏感凭据落盘。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _SENSITIVE_PATTERN.sub(r"\1=***", record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    _SENSITIVE_PATTERN.sub(r"\1=***", a) if isinstance(a, str) else a
                    for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (_SENSITIVE_PATTERN.sub(r"\1=***", v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


def get_app_data_dir(portable: bool | None = None) -> Path:
    """返回本地应用数据目录（兼容旧调用签名，自动支持安装版与便携版隔离）。"""
    return resolve_app_data_dir(portable=portable)


def parse_log_level(level_name: str | int) -> int:
    """将日志等级名称安全解析为 logging 整数常量。"""
    if isinstance(level_name, int):
        return level_name
    mapping = {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
        "CRITICAL": logging.CRITICAL,
    }
    return mapping.get(str(level_name).strip().upper(), logging.INFO)


def setup_logging(
    log_dir: Path | None = None,
    level: int | str = logging.INFO,
) -> logging.Logger:
    """初始化统一应用日志器，支持轮转与脱敏，允许动态更新日志等级。"""
    numeric_level = parse_log_level(level)
    root_logger = logging.getLogger("universal_converter")
    root_logger.setLevel(numeric_level)

    if root_logger.handlers:
        for h in root_logger.handlers:
            h.setLevel(numeric_level)
        return root_logger

    formatter = logging.Formatter(DEFAULT_LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    redact_filter = SensitiveDataFilter()

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(redact_filter)
    root_logger.addHandler(stream_handler)

    target_log_dir = log_dir or (get_app_data_dir() / "logs")
    target_log_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_log_dir / "universal_converter.log"

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redact_filter)
    root_logger.addHandler(file_handler)

    root_logger.propagate = False
    return root_logger


def write_crash_report(
    log_dir: Path,
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb,
    context: str = "main_thread",
) -> Path:
    """将未捕获异常持久化为独立崩溃日志（脱敏处理）。"""
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    crash_file = log_dir / f"crash_{ts}_{context}.log"
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    tb_text = _SENSITIVE_PATTERN.sub(r"\1=***", tb_text)
    payload = (
        f"Universal Converter Crash Report\n"
        f"Time: {datetime.now().isoformat(timespec='seconds')}\n"
        f"Context: {context}\n"
        f"Python: {sys.version}\n"
        f"{'-' * 60}\n"
        f"{tb_text}\n"
    )
    crash_file.write_text(payload, encoding="utf-8")
    return crash_file


def install_crash_hooks(log_dir: Path) -> None:
    """安装主线程与子线程全局未捕获异常钩子，确保软件异常退出留存可诊断日志。"""
    orig_excepthook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            orig_excepthook(exc_type, exc_value, exc_tb)
            return
        try:
            crash_path = write_crash_report(log_dir, exc_type, exc_value, exc_tb, context="main")
            logging.getLogger("universal_converter").critical(
                "检测到未捕获主线程异常，崩溃日志已写入：%s", crash_path.name
            )
        except Exception:  # noqa: BLE001
            pass
        orig_excepthook(exc_type, exc_value, exc_tb)

    def _thread_hook(args: threading.ExceptHookArgs) -> None:
        if args.exc_type is SystemExit:
            return
        try:
            tname = args.thread.name if args.thread else "worker"
            crash_path = write_crash_report(
                log_dir, args.exc_type, args.exc_value, args.exc_traceback, context=tname
            )
            logging.getLogger("universal_converter").critical(
                "检测到后台线程 %s 未捕获异常，崩溃日志已写入：%s", tname, crash_path.name
            )
        except Exception:  # noqa: BLE001
            pass

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
