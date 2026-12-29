"""基于 LibreOffice Headless 的 Office 文档转 PDF 插件（DOCX / DOC / ODT / RTF → PDF）。"""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.models import ConversionRequest
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback
from universal_converter.core.security import SecurityGuard


class LibreOfficePdfPlugin(ConverterPlugin):
    """通过安全参数列表调用 LibreOffice Headless 将 DOCX 等文档高质量转换为 PDF。"""

    @property
    def plugin_id(self) -> str:
        return "libreoffice_pdf"

    @property
    def display_name(self) -> str:
        return "LibreOffice 文档引擎（DOCX / DOC / ODT / RTF → PDF）"

    @property
    def category(self) -> str:
        return "document"

    @property
    def priority(self) -> int:
        return 20

    @property
    def supported_input_formats(self) -> set[str]:
        return {"docx", "doc", "odt", "rtf"}

    @property
    def supported_output_formats(self) -> set[str]:
        return {"pdf"}

    @staticmethod
    def _find_soffice() -> str | None:
        return shutil.which("soffice") or shutil.which("libreoffice")

    def is_available(self) -> tuple[bool, str]:
        exe = self._find_soffice()
        if exe:
            return True, f"LibreOffice 已就绪（{exe}）"
        return False, "未检测到 LibreOffice（soffice），请安装后使用 DOCX 转 PDF"

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        exe = self._find_soffice()
        if not exe:
            raise ConversionError("未找到 LibreOffice（soffice），无法执行 DOCX 转 PDF。")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if progress_callback:
            progress_callback(20, "正在调用 LibreOffice 转换文档为 PDF...")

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
                    f"-env:UserInstallation={profile_dir.as_uri()}",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(out_dir),
                    str(request.input_path),
                ],
            )

            try:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise ConversionError("LibreOffice 转换超时（>120s）") from exc

            if cancel_event and cancel_event.is_set():
                raise TaskCancelledError()

            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[:300]
                raise ConversionError(f"LibreOffice 转换失败（退出码 {proc.returncode}）：{detail}")

            generated = out_dir / f"{request.input_path.stem}.pdf"
            if not generated.exists():
                pdfs = list(out_dir.glob("*.pdf"))
                if not pdfs:
                    raise ConversionError("LibreOffice 未生成任何 PDF 文件")
                generated = pdfs[0]

            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(generated), str(output_path))

        if progress_callback:
            progress_callback(100, "DOCX 转 PDF 完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出 PDF 文件不存在或为空"
        with output_path.open("rb") as fh:
            if not fh.read(5).startswith(b"%PDF-"):
                return False, "输出文件头不是有效 PDF"
        return True, "PDF 校验通过"
