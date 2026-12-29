"""Universal Converter 桌面程序根启动脚本（含启动异常日志与 Windows 弹窗提示）。"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _report_startup_error(exc: BaseException) -> None:
    tb = traceback.format_exc()
    log_path = ROOT_DIR / "startup_error.log"
    try:
        log_path.write_text(tb, encoding="utf-8")
    except Exception:
        pass
    sys.stderr.write(tb + "\n")
    if sys.platform == "win32":
        try:
            import ctypes

            msg = (
                "Universal Converter 启动失败：\n\n"
                f"{type(exc).__name__}: {exc}\n\n"
                f"完整错误日志已保存至：\n{log_path}"
            )
            ctypes.windll.user32.MessageBoxW(0, msg, "Universal Converter 启动错误", 0x10)
        except Exception:
            pass


if __name__ == "__main__":
    try:
        from universal_converter.app import main  # noqa: E402

        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover
        _report_startup_error(exc)
        raise SystemExit(1)
