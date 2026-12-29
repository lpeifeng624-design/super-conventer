"""LibreOffice Headless 安全进程执行器（独立用户配置目录、超时与取消控制）。"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from pathlib import Path

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.security import SecurityGuard

logger = logging.getLogger(__name__)


class LibreOfficeRunner:
    """安全管理并发 LibreOffice Headless 进程：隔离 Profile、轮询取消、超时强杀。"""

    @staticmethod
    def find_executable() -> str | None:
        return shutil.which("soffice") or shutil.which("libreoffice")

    @classmethod
    def is_available(cls) -> tuple[bool, str]:
        exe = cls.find_executable()
        if exe:
            return True, f"LibreOffice 已就绪（{exe}）"
        return False, "未检测到 LibreOffice（soffice），请安装 LibreOffice 以启用完整办公文档兼容转换"

    @classmethod
    def convert(
        cls,
        input_path: Path,
        target_format: str,
        output_path: Path,
        *,
        timeout: int = 120,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        """执行单次隔离的 LibreOffice 转换并将产出移动到 output_path。"""
        exe = cls.find_executable()
        if not exe:
            raise ConversionError("未找到 LibreOffice（soffice），无法执行该格式转换。")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        target_ext = target_format.strip().lower().lstrip(".")

        with SecurityGuard.isolated_temp_dir(prefix="uc_lo_") as lo_tmp:
            profile_dir = lo_tmp / "profile"
            out_dir = lo_tmp / "out"
            profile_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)

            cmd = SecurityGuard.build_safe_command(
                exe,
                [
                    "--headless",
                    "--nologo",
                    "--nodefault",
                    "--norestore",
                    "--nolockcheck",
                    f"-env:UserInstallation={profile_dir.as_uri()}",
                    "--convert-to",
                    target_ext,
                    "--outdir",
                    str(out_dir),
                    str(input_path),
                ],
            )

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = time.monotonic() + timeout

            try:
                while proc.poll() is None:
                    if cancel_event and cancel_event.is_set():
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        raise TaskCancelledError()
                    if time.monotonic() > deadline:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        raise ConversionError(f"LibreOffice 转换超时（>{timeout}s），已安全终止进程。")
                    time.sleep(0.12)

                stdout, stderr = proc.communicate(timeout=5)
            finally:
                if proc.poll() is None:
                    proc.kill()

            if proc.returncode != 0:
                detail = (stderr or stdout or "").strip()[:300]
                raise ConversionError(f"LibreOffice 转换失败（退出码 {proc.returncode}）：{detail}")

            generated = out_dir / f"{input_path.stem}.{target_ext}"
            if not generated.exists():
                candidates = list(out_dir.glob(f"*.{target_ext}"))
                if not candidates:
                    candidates = [f for f in out_dir.iterdir() if f.is_file()]
                if not candidates:
                    raise ConversionError(f"LibreOffice 未生成预期的 .{target_ext} 文件")
                generated = candidates[0]

            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(generated), str(output_path))
            return output_path
