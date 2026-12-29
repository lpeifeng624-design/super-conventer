"""Excel 与电子表格转换及高级处理引擎（openpyxl + pandas + LibreOffice + chardet）。

支持格式：XLS, XLSX, CSV, TSV, ODS, ET, JSON ↔ XLSX, XLS, CSV, TSV, ODS, PDF, JSON。
高级处理：多工作表选择与拆分、多 Excel 合并、多 CSV 合并、公式文本/缓存值区分、
UTF-8/UTF-8 BOM/GBK 编码自动检测、分隔符自动识别、大 CSV 流式写入与数据预览。
"""

from __future__ import annotations

import csv
import json
import logging
import threading
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill

from universal_converter.core.exceptions import ConversionError, TaskCancelledError
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

from .libreoffice_runner import LibreOfficeRunner
from .word_engine import read_text_with_encoding

logger = logging.getLogger(__name__)


def detect_csv_delimiter(sample_text: str, default: str = ",") -> str:
    """自动识别 CSV / TSV 分隔符。"""
    try:
        dialect = csv.Sniffer().sniff(sample_text[:4096], delimiters=",;\t|")
        return dialect.delimiter
    except Exception:
        first_line = sample_text.splitlines()[0] if sample_text.splitlines() else ""
        if "\t" in first_line and first_line.count("\t") >= first_line.count(","):
            return "\t"
        return default


class SpreadsheetEnginePlugin(ConverterPlugin):
    """电子表格全能转换与高级处理插件。"""

    _INPUTS = frozenset({"xls", "xlsx", "csv", "tsv", "ods", "et", "json"})
    _OUTPUTS = frozenset({"xlsx", "xls", "csv", "tsv", "ods", "pdf", "json"})

    @property
    def plugin_id(self) -> str:
        return "spreadsheet_engine"

    @property
    def display_name(self) -> str:
        return "电子表格引擎（XLS/XLSX/CSV/TSV/ODS/JSON ↔ PDF）"

    @property
    def category(self) -> str:
        return "spreadsheet"

    @property
    def priority(self) -> int:
        return 14

    @property
    def supported_input_formats(self) -> set[str]:
        return set(self._INPUTS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(self._OUTPUTS)

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src not in self._INPUTS or dst not in self._OUTPUTS:
            return False
        if src == "json" and dst not in {"csv", "tsv", "xlsx"}:
            return False
        if dst == "json" and src not in {"csv", "tsv", "xlsx"}:
            return False
        if src in {"csv", "tsv"} and dst in {"csv", "tsv"} and src != dst:
            return True
        needs_lo = src in {"xls", "ods", "et"} or dst in {"xls", "ods", "pdf"}
        if needs_lo:
            ok, _ = LibreOfficeRunner.is_available()
            return ok
        return True

    def is_available(self) -> tuple[bool, str]:
        lo_ok, lo_msg = LibreOfficeRunner.is_available()
        return True, f"openpyxl + {lo_msg}" if lo_ok else "openpyxl 已就绪（LibreOffice 未安装）"

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec("sheet_name", "指定工作表名", "str", "", "留空则导出活动工作表"),
            ParameterSpec(
                "sheet_strategy",
                "多工作表导出策略",
                "choice",
                "active",
                choices=("active", "all_sheets"),
            ),
            ParameterSpec(
                "formula_mode",
                "公式导出模式",
                "choice",
                "cached_value",
                "区分缓存计算值与原始公式文本，绝不伪造计算结果",
                choices=("cached_value", "formula_text"),
            ),
            ParameterSpec(
                "encoding",
                "CSV 输出编码",
                "choice",
                "utf-8-sig",
                choices=("utf-8", "utf-8-sig", "gbk"),
            ),
            ParameterSpec(
                "operation",
                "表格高级操作",
                "choice",
                "convert",
                choices=("convert", "merge_excel", "split_sheets", "merge_csv"),
            ),
        ]

    def get_quality_warnings(
        self, source_format: str, target_format: str, input_path: Path | None = None
    ) -> list[str]:
        warnings: list[str] = []
        src = source_format.lower().lstrip(".")
        dst = target_format.lower().lstrip(".")
        if src in {"xlsx", "xls", "ods"} and dst in {"csv", "tsv"}:
            warnings.append(
                "CSV/TSV 仅保存纯文本表格数据，无法保留 Excel 的样式、公式逻辑、合并单元格、图片或多工作表结构。"
            )
        return warnings

    @staticmethod
    def preview_table(file_path: Path, sheet_name: str = "", max_rows: int = 25) -> dict[str, Any]:
        """快速预览 Excel / CSV / TSV 表格元数据与前 N 行数据。"""
        ext = file_path.suffix.lower().lstrip(".")
        if ext == "xlsx":
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            try:
                sheets = list(wb.sheetnames)
                ws = wb[sheet_name] if sheet_name and sheet_name in sheets else wb.active
                rows: list[list[str]] = []
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx >= max_rows:
                        break
                    rows.append(["" if v is None else str(v) for v in row])
                return {
                    "filename": file_path.name,
                    "format": "XLSX",
                    "sheets": sheets,
                    "active_sheet": ws.title,
                    "encoding": "UTF-8 (OOXML)",
                    "delimiter": "",
                    "rows": rows,
                }
            finally:
                wb.close()

        if ext in {"csv", "tsv"}:
            text, enc = read_text_with_encoding(file_path)
            delim = "\t" if ext == "tsv" else detect_csv_delimiter(text)
            reader = csv.reader(text.splitlines(), delimiter=delim)
            rows = []
            for idx, r in enumerate(reader):
                if idx >= max_rows:
                    break
                rows.append(r)
            return {
                "filename": file_path.name,
                "format": ext.upper(),
                "sheets": [],
                "active_sheet": "",
                "encoding": enc,
                "delimiter": "\\t" if delim == "\t" else delim,
                "rows": rows,
            }

        return {
            "filename": file_path.name,
            "format": ext.upper(),
            "sheets": [],
            "active_sheet": "",
            "encoding": "binary",
            "delimiter": "",
            "rows": [],
        }

    def _xlsx_to_delimited(
        self,
        input_path: Path,
        output_path: Path,
        delimiter: str,
        target_ext: str,
        options: dict[str, Any],
    ) -> list[Path]:
        formula_mode = str(options.get("formula_mode", "cached_value"))
        data_only = formula_mode != "formula_text"
        encoding = str(options.get("encoding", "utf-8-sig"))
        sheet_strategy = str(options.get("sheet_strategy", "active"))
        sheet_name = str(options.get("sheet_name", "")).strip()

        wb = openpyxl.load_workbook(input_path, read_only=True, data_only=data_only)
        produced: list[Path] = []
        try:
            if sheet_name:
                if sheet_name not in wb.sheetnames:
                    raise ConversionError(f"工作表「{sheet_name}」不存在，可用工作表：{wb.sheetnames}")
                target_sheets = [wb[sheet_name]]
            elif sheet_strategy == "all_sheets":
                target_sheets = [wb[name] for name in wb.sheetnames]
            else:
                target_sheets = [wb.active]

            for idx, ws in enumerate(target_sheets):
                out_file = (
                    output_path
                    if len(target_sheets) == 1
                    else output_path.with_name(f"{output_path.stem}_{idx + 1}_{ws.title}.{target_ext}")
                )
                with out_file.open("w", encoding=encoding, newline="") as fh:
                    writer = csv.writer(fh, delimiter=delimiter)
                    for row in ws.iter_rows(values_only=True):
                        writer.writerow(["" if cell is None else cell for cell in row])
                produced.append(out_file)
        finally:
            wb.close()
        return produced

    def _delimited_to_xlsx(
        self,
        input_path: Path,
        output_path: Path,
        default_delimiter: str,
    ) -> list[Path]:
        file_size = input_path.stat().st_size
        # 自动检测编码和分隔符
        with input_path.open("rb") as fh:
            head_bytes = fh.read(32768)
        if head_bytes.startswith(b"\xef\xbb\xbf"):
            enc = "utf-8-sig"
        else:
            try:
                head_bytes.decode("utf-8")
                enc = "utf-8"
            except UnicodeDecodeError:
                enc = "gb18030"

        sample_text = head_bytes.decode(enc, errors="replace")
        delimiter = "\t" if default_delimiter == "\t" else detect_csv_delimiter(sample_text, default=",")

        # 大文件 (>5MB) 使用流式 write_only 模式控制内存占用
        streaming = file_size > 5 * 1024 * 1024
        wb = openpyxl.Workbook(write_only=streaming)
        ws = wb.create_sheet(title="Sheet1") if streaming else wb.active
        if not streaming:
            ws.title = "Sheet1"

        with input_path.open("r", encoding=enc, errors="replace", newline="") as fh:
            reader = csv.reader(fh, delimiter=delimiter)
            for r_idx, row in enumerate(reader):
                ws.append(row)
                if not streaming and r_idx == 0:
                    for c_idx in range(1, len(row) + 1):
                        cell = ws.cell(row=1, column=c_idx)
                        cell.font = Font(bold=True)
                        cell.fill = PatternFill("solid", fgColor="E8F1FA")

        if not streaming:
            ws.freeze_panes = "A2"
        wb.save(output_path)
        return [output_path]

    def _delimited_to_json(self, input_path: Path, output_path: Path, default_delim: str) -> list[Path]:
        text, _ = read_text_with_encoding(input_path)
        delim = "\t" if default_delim == "\t" else detect_csv_delimiter(text)
        reader = csv.DictReader(text.splitlines(), delimiter=delim)
        records = [dict(row) for row in reader]
        output_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        return [output_path]

    def _json_to_delimited_or_xlsx(
        self, input_path: Path, output_path: Path, target_fmt: str, options: dict[str, Any]
    ) -> list[Path]:
        text, _ = read_text_with_encoding(input_path)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConversionError(
                f"JSON 语法错误（第 {exc.lineno} 行，第 {exc.colno} 列）：{exc.msg}"
            ) from exc

        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ConversionError(
                "JSON 转表格要求顶层为对象数组（例如 [{...}, {...}]），当前结构无法直接映射为二维表格。"
            )

        # 扁平化一级嵌套对象以便保留数据
        flat_rows: list[dict[str, Any]] = []
        headers: list[str] = []
        seen_h: set[str] = set()
        for item in data:
            flat: dict[str, Any] = {}
            for k, v in item.items():
                if isinstance(v, (dict, list)):
                    flat[str(k)] = json.dumps(v, ensure_ascii=False)
                else:
                    flat[str(k)] = "" if v is None else v
                if str(k) not in seen_h:
                    seen_h.add(str(k))
                    headers.append(str(k))
            flat_rows.append(flat)

        if target_fmt == "xlsx":
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Data"
            ws.append(headers)
            for row in flat_rows:
                ws.append([row.get(h, "") for h in headers])
            ws.freeze_panes = "A2"
            wb.save(output_path)
            return [output_path]

        delim = "\t" if target_fmt == "tsv" else ","
        encoding = str(options.get("encoding", "utf-8-sig"))
        with output_path.open("w", encoding=encoding, newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers, delimiter=delim)
            writer.writeheader()
            writer.writerows(flat_rows)
        return [output_path]

    def _merge_excel(self, inputs: list[Path], output_path: Path) -> list[Path]:
        if len(inputs) < 2:
            raise ConversionError("合并 Excel 至少需要 2 个 XLSX 文件。")
        out_wb = openpyxl.Workbook()
        out_wb.remove(out_wb.active)
        used_names: set[str] = set()

        for path in inputs:
            src_wb = openpyxl.load_workbook(path, data_only=False)
            try:
                for name in src_wb.sheetnames:
                    src_ws = src_wb[name]
                    base_title = f"{path.stem}_{name}"[:28]
                    title = base_title
                    seq = 1
                    while title in used_names:
                        title = f"{base_title[:25]}_{seq}"
                        seq += 1
                    used_names.add(title)
                    dst_ws = out_wb.create_sheet(title=title)
                    for row in src_ws.iter_rows(values_only=True):
                        dst_ws.append(list(row))
            finally:
                src_wb.close()

        out_wb.save(output_path)
        return [output_path]

    def _split_sheets(self, input_path: Path, output_path: Path) -> list[Path]:
        src_wb = openpyxl.load_workbook(input_path, data_only=False)
        produced: list[Path] = []
        try:
            for idx, name in enumerate(src_wb.sheetnames):
                src_ws = src_wb[name]
                new_wb = openpyxl.Workbook()
                new_ws = new_wb.active
                new_ws.title = name[:31]
                for row in src_ws.iter_rows(values_only=True):
                    new_ws.append(list(row))
                part = output_path.with_name(f"{output_path.stem}_{idx + 1}_{name}.xlsx")
                new_wb.save(part)
                produced.append(part)
        finally:
            src_wb.close()
        return produced

    def _merge_csv(self, inputs: list[Path], output_path: Path, encoding: str) -> list[Path]:
        if len(inputs) < 2:
            raise ConversionError("合并 CSV 至少需要 2 个 CSV 文件。")
        all_rows: list[dict[str, str]] = []
        headers: list[str] = []
        seen: set[str] = set()
        for path in inputs:
            text, _ = read_text_with_encoding(path)
            delim = detect_csv_delimiter(text)
            reader = csv.DictReader(text.splitlines(), delimiter=delim)
            for field in reader.fieldnames or []:
                if field not in seen:
                    seen.add(field)
                    headers.append(field)
            for row in reader:
                all_rows.append(dict(row))
        with output_path.open("w", encoding=encoding, newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers)
            writer.writeheader()
            writer.writerows(all_rows)
        return [output_path]

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        def emit(pct: int, msg: str) -> None:
            if progress_callback:
                progress_callback(pct, msg)

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        src_fmt = (request.source_format or request.input_path.suffix.lstrip(".")).lower()
        dst_fmt = request.target_format.strip().lower().lstrip(".")
        op = str(request.options.get("operation", "convert")).strip().lower()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if op == "merge_excel":
            emit(40, "正在合并多个 Excel 工作簿...")
            res = self._merge_excel([request.input_path, *request.extra_inputs], output_path)
            emit(100, "Excel 合并完成")
            return res
        if op == "split_sheets":
            emit(40, "正在按工作表拆分 Excel...")
            res = self._split_sheets(request.input_path, output_path)
            emit(100, f"已拆分为 {len(res)} 个 Excel 文件")
            return res
        if op == "merge_csv":
            emit(40, "正在合并多个 CSV 文件...")
            enc = str(request.options.get("encoding", "utf-8-sig"))
            res = self._merge_csv([request.input_path, *request.extra_inputs], output_path, enc)
            emit(100, "CSV 合并完成")
            return res

        if src_fmt == "xlsx" and dst_fmt in {"csv", "tsv"}:
            emit(40, f"正在将 Excel 导出为 {dst_fmt.upper()}...")
            delim = "\t" if dst_fmt == "tsv" else ","
            res = self._xlsx_to_delimited(request.input_path, output_path, delim, dst_fmt, request.options)
            emit(100, f"XLSX → {dst_fmt.upper()} 完成")
            return res

        if src_fmt in {"csv", "tsv"} and dst_fmt == "xlsx":
            emit(40, f"正在流式读取 {src_fmt.upper()} 并生成 XLSX...")
            res = self._delimited_to_xlsx(
                request.input_path, output_path, "\t" if src_fmt == "tsv" else ","
            )
            emit(100, f"{src_fmt.upper()} → XLSX 完成")
            return res

        if src_fmt in {"csv", "tsv"} and dst_fmt in {"csv", "tsv"}:
            text, _ = read_text_with_encoding(request.input_path)
            src_delim = "\t" if src_fmt == "tsv" else detect_csv_delimiter(text)
            dst_delim = "\t" if dst_fmt == "tsv" else ","
            enc = str(request.options.get("encoding", "utf-8-sig"))
            with output_path.open("w", encoding=enc, newline="") as fh:
                writer = csv.writer(fh, delimiter=dst_delim)
                for row in csv.reader(text.splitlines(), delimiter=src_delim):
                    writer.writerow(row)
            emit(100, f"{src_fmt.upper()} → {dst_fmt.upper()} 完成")
            return [output_path]

        if src_fmt in {"csv", "tsv"} and dst_fmt == "json":
            emit(40, f"正在将 {src_fmt.upper()} 转换为 JSON...")
            res = self._delimited_to_json(
                request.input_path, output_path, "\t" if src_fmt == "tsv" else ","
            )
            emit(100, "表格转 JSON 完成")
            return res

        if src_fmt == "json" and dst_fmt in {"csv", "tsv", "xlsx"}:
            emit(40, f"正在将 JSON 转换为 {dst_fmt.upper()}...")
            res = self._json_to_delimited_or_xlsx(request.input_path, output_path, dst_fmt, request.options)
            emit(100, f"JSON → {dst_fmt.upper()} 完成")
            return res

        if src_fmt == "xlsx" and dst_fmt == "json":
            wb = openpyxl.load_workbook(request.input_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                rows = list(ws.iter_rows(values_only=True))
                if not rows:
                    records = []
                else:
                    headers = [str(h or f"col_{i+1}") for i, h in enumerate(rows[0])]
                    records = [
                        {headers[i]: ("" if i >= len(r) or r[i] is None else r[i]) for i in range(len(headers))}
                        for r in rows[1:]
                    ]
            finally:
                wb.close()
            output_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
            emit(100, "XLSX → JSON 完成")
            return [output_path]

        # 其余 XLS / XLSX / ODS / ET 互转及转 PDF 均由 LibreOffice 隔离执行
        emit(25, f"正在调用 LibreOffice 执行 {src_fmt.upper()} → {dst_fmt.upper()}...")
        LibreOfficeRunner.convert(request.input_path, dst_fmt, output_path, cancel_event=cancel_event)
        emit(100, f"{src_fmt.upper()} → {dst_fmt.upper()} 完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出文件不存在或为空"
        exp = expected_format.strip().lower().lstrip(".")
        if exp == "xlsx":
            wb = openpyxl.load_workbook(output_path, read_only=True)
            cnt = len(wb.sheetnames)
            wb.close()
            return (cnt > 0, f"XLSX 校验通过（{cnt} 个工作表）")
        if exp == "pdf":
            with output_path.open("rb") as fh:
                return (fh.read(5).startswith(b"%PDF-"), "PDF 文件头校验")
        if exp == "json":
            json.loads(output_path.read_text(encoding="utf-8"))
            return True, "JSON 校验通过"
        return True, f"{exp.upper()} 校验通过"
