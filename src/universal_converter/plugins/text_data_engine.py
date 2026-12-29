"""文本与结构化数据转换引擎插件（TXT/MD/HTML/JSON/XML/YAML/CSV/TSV/SQL）。

安全与质量设计：
- HTML 输入解析前强制清理 `<script>`/`<style>`/`<iframe>` 与内联事件属性。
- XML 解析统一采用 `defusedxml.ElementTree`，防范 XXE 与实体扩展攻击，并保留命名空间与属性语义。
- JSON 解析失败时明确回报具体行号与列号。
- SQL 导出强制显式声明目标方言（`sqlite` / `mysql` / `postgresql`），并在质量警告中附带兼容性提醒。
- 支持 UTF-8 / UTF-8-BOM / GBK / GB18030 / UTF-16 等多编码自动检测与互转。
"""

from __future__ import annotations

import csv
import html as html_mod
import io
import json
import re
import threading
import xml.dom.minidom as minidom
import xml.etree.ElementTree as std_et
from pathlib import Path
from typing import Any

import chardet
import defusedxml.ElementTree as SafeET
import html2text
import markdown as md_lib
import yaml
from bs4 import BeautifulSoup

from universal_converter.core.exceptions import (
    ConversionError,
    SecurityValidationError,
    TaskCancelledError,
)
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

SUPPORTED_ENCODINGS = ("utf-8", "utf-8-sig", "gbk", "gb18030", "utf-16", "latin-1")
SUPPORTED_SQL_DIALECTS = ("sqlite", "mysql", "postgresql")


def detect_text_encoding(raw_bytes: bytes) -> str:
    """自动检测文本字节流的真实字符编码。"""
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            raw_bytes.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    guessed = chardet.detect(raw_bytes[:65536])
    return (guessed.get("encoding") or "utf-8").lower()


def read_text_with_encoding(file_path: Path, encoding: str = "auto") -> tuple[str, str]:
    """读取文本文件并返回 (文本内容, 实际使用的编码)。"""
    raw = file_path.read_bytes()
    enc = detect_text_encoding(raw) if (not encoding or encoding == "auto") else encoding
    try:
        return raw.decode(enc), enc
    except UnicodeDecodeError as exc:
        raise ConversionError(f"无法使用编码 {enc} 解码文件 {file_path.name}：{exc}") from exc


def sanitize_html_fragment(raw_html: str) -> str:
    """移除脚本、样式、框架及内联事件属性，返回净化后的 HTML。"""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup.find_all(["script", "style", "iframe", "object", "embed"]):
        tag.decompose()
    for tag in soup.find_all(True):
        for attr in list(tag.attrs.keys()):
            val = tag.attrs.get(attr)
            if attr.lower().startswith("on"):
                del tag.attrs[attr]
            elif (
                attr.lower() in {"href", "src"}
                and isinstance(val, str)
                and val.strip().lower().startswith("javascript:")
            ):
                del tag.attrs[attr]
    return str(soup)


def _sanitize_xml_tag(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(name).strip())
    if not cleaned or not re.match(r"^[A-Za-z_]", cleaned):
        cleaned = f"item_{cleaned}"
    return cleaned


def _dict_to_xml_element(tag: str, value: Any) -> std_et.Element:
    elem = std_et.Element(_sanitize_xml_tag(tag))
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "@attributes" and isinstance(v, dict):
                for ak, av in v.items():
                    elem.set(_sanitize_xml_tag(ak), str(av))
            elif k == "#text":
                elem.text = "" if v is None else str(v)
            elif isinstance(v, list):
                for item in v:
                    elem.append(_dict_to_xml_element(k, item))
            else:
                elem.append(_dict_to_xml_element(k, v))
    elif isinstance(value, list):
        for item in value:
            elem.append(_dict_to_xml_element("item", item))
    elif value is not None:
        elem.text = str(value)
    return elem


def _xml_element_to_obj(elem: std_et.Element) -> Any:
    children = list(elem)
    text = (elem.text or "").strip()
    attrs = dict(elem.attrib)
    if not children and not attrs:
        return text

    result: dict[str, Any] = {}
    if attrs:
        result["@attributes"] = attrs
    if text:
        result["#text"] = text
    for child in children:
        tag = child.tag
        child_val = _xml_element_to_obj(child)
        if tag in result:
            if not isinstance(result[tag], list):
                result[tag] = [result[tag]]
            result[tag].append(child_val)
        else:
            result[tag] = child_val
    return result


def _format_xml_pretty(root: std_et.Element) -> str:
    raw_xml = std_et.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(raw_xml)
    return parsed.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")


def _quote_sql_ident(name: str, dialect: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff]", "_", str(name).strip()) or "col"
    if dialect == "mysql":
        return f"`{safe}`"
    return f'"{safe}"'


def _format_sql_value(value: Any) -> str:
    if value is None or value == "":
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"


def _infer_sql_column_type(values: list[Any], dialect: str) -> str:
    non_empty = [v for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT" if dialect != "mysql" else "VARCHAR(255)"
    all_int = True
    all_float = True
    for v in non_empty:
        s = str(v).strip()
        if not re.fullmatch(r"-?\d+", s):
            all_int = False
        if not re.fullmatch(r"-?\d+(\.\d+)?", s):
            all_float = False
    if all_int:
        return "INTEGER" if dialect != "mysql" else "BIGINT"
    if all_float:
        return (
            "REAL"
            if dialect == "sqlite"
            else "DOUBLE PRECISION"
            if dialect == "postgresql"
            else "DOUBLE"
        )
    return "TEXT"


class TextDataEnginePlugin(ConverterPlugin):
    """文本与结构化数据格式转换插件（TXT/MD/HTML/JSON/XML/YAML/CSV/TSV/SQL）。"""

    _CONVERSION_MAP: dict[str, set[str]] = {
        "txt": {"html", "md", "txt"},
        "md": {"html", "txt"},
        "html": {"md", "txt"},
        "json": {"json", "xml", "yaml", "yml", "sql"},
        "xml": {"json", "yaml", "yml", "csv"},
        "yaml": {"json", "xml", "yml"},
        "yml": {"json", "xml", "yaml"},
        "csv": {"xml", "sql", "txt"},
        "tsv": {"xml", "sql", "txt"},
    }

    @property
    def plugin_id(self) -> str:
        return "text_data_engine"

    @property
    def display_name(self) -> str:
        return "文本与结构化数据引擎（TXT/MD/HTML/JSON/XML/YAML/SQL）"

    @property
    def category(self) -> str:
        return "text"

    @property
    def priority(self) -> int:
        return 16

    @property
    def supported_input_formats(self) -> set[str]:
        return set(self._CONVERSION_MAP.keys())

    @property
    def supported_output_formats(self) -> set[str]:
        return {"txt", "md", "html", "json", "xml", "yaml", "yml", "csv", "sql"}

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        return dst in self._CONVERSION_MAP.get(src, set())

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                name="source_encoding",
                label="源文件编码",
                param_type="choice",
                default="auto",
                choices=["auto", *SUPPORTED_ENCODINGS],
                description="默认自动识别 UTF-8 / UTF-8-BOM / GBK 等编码",
            ),
            ParameterSpec(
                name="target_encoding",
                label="目标文件编码",
                param_type="choice",
                default="utf-8",
                choices=list(SUPPORTED_ENCODINGS),
                description="导出文本的字符编码",
            ),
            ParameterSpec(
                name="indent",
                label="JSON 缩进空格",
                param_type="int",
                default=2,
                min_value=0,
                max_value=8,
            ),
            ParameterSpec(
                name="minify",
                label="压缩 JSON（单行）",
                param_type="bool",
                default=False,
            ),
            ParameterSpec(
                name="sql_dialect",
                label="SQL 目标方言",
                param_type="choice",
                default="sqlite",
                choices=list(SUPPORTED_SQL_DIALECTS),
                description="导出 SQL 时显式声明目标数据库方言",
            ),
            ParameterSpec(
                name="table_name",
                label="SQL 目标表名",
                param_type="str",
                default="",
                description="留空时默认使用源文件名",
            ),
        ]

    def get_quality_warnings(
        self,
        source_format: str,
        target_format: str,
        input_path: Path | None = None,
    ) -> list[str]:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        warnings: list[str] = []
        if dst == "sql":
            warnings.append(
                "导出 SQL 将按所选目标方言（sqlite/mysql/postgresql）生成建表与插入语句，不同数据库间语法和类型存在差异，执行前请复核。"
            )
        if src == "html" and dst in {"md", "txt"}:
            warnings.append("HTML 转纯文本/Markdown 前会自动移除脚本、内嵌框架与事件属性，并忽略复杂 CSS 样式。")
        return warnings

    @staticmethod
    def preview_text_data(file_path: Path, max_chars: int = 4000) -> dict[str, Any]:
        """读取文本/数据文件基础元信息、语法校验状态与截断预览。"""
        text, detected_enc = read_text_with_encoding(file_path, "auto")
        lines = text.splitlines()
        ext = file_path.suffix.lower().lstrip(".")
        info: dict[str, Any] = {
            "encoding": detected_enc,
            "line_count": len(lines),
            "char_count": len(text),
            "size_bytes": file_path.stat().st_size,
            "preview": text[:max_chars],
            "truncated": len(text) > max_chars,
            "valid_syntax": True,
            "syntax_message": "语法校验通过",
        }
        if ext == "json":
            try:
                json.loads(text)
            except json.JSONDecodeError as exc:
                info["valid_syntax"] = False
                info["syntax_message"] = f"JSON 语法错误（第 {exc.lineno} 行，第 {exc.colno} 列）：{exc.msg}"
        elif ext == "xml":
            try:
                SafeET.fromstring(text.encode("utf-8"))
            except Exception as exc:
                info["valid_syntax"] = False
                info["syntax_message"] = f"XML 语法错误：{exc}"
        elif ext in {"yaml", "yml"}:
            try:
                yaml.safe_load(text)
            except yaml.YAMLError as exc:
                info["valid_syntax"] = False
                info["syntax_message"] = f"YAML 语法错误：{exc}"
        return info

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src_ext = request.source_format.strip().lower().lstrip(".")
        dst_ext = request.target_format.strip().lower().lstrip(".")
        if not self.can_convert(src_ext, dst_ext):
            raise ConversionError(f"文本与数据引擎不支持 {src_ext.upper()} -> {dst_ext.upper()} 转换。")

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()
        if progress_callback:
            progress_callback(15, f"正在读取 {request.input_path.name}...")

        src_encoding = str(request.options.get("source_encoding", "auto"))
        target_encoding = str(request.options.get("target_encoding", "utf-8")).lower()
        if target_encoding not in SUPPORTED_ENCODINGS:
            raise SecurityValidationError(f"不支持的目标编码：{target_encoding}")

        text, _detected_enc = read_text_with_encoding(request.input_path, src_encoding)

        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if src_ext == "txt" and dst_ext == "txt":
            output_path.write_text(text, encoding=target_encoding)
        elif src_ext == "txt" and dst_ext == "html":
            paragraphs = [
                f"<p>{html_mod.escape(line)}</p>" if line.strip() else "<br/>"
                for line in text.splitlines()
            ]
            doc_html = (
                "<!DOCTYPE html>\n<html lang='zh-CN'>\n<head><meta charset='utf-8'>"
                f"<title>{html_mod.escape(request.input_path.stem)}</title></head>\n<body>\n"
                + "\n".join(paragraphs)
                + "\n</body>\n</html>\n"
            )
            output_path.write_text(doc_html, encoding=target_encoding)
        elif src_ext == "txt" and dst_ext == "md":
            output_path.write_text(text, encoding=target_encoding)
        elif src_ext == "md" and dst_ext == "html":
            body = md_lib.markdown(text, extensions=["tables", "fenced_code", "nl2br"])
            doc_html = (
                "<!DOCTYPE html>\n<html lang='zh-CN'>\n<head><meta charset='utf-8'>"
                f"<title>{html_mod.escape(request.input_path.stem)}</title>\n"
                "<style>body{font-family:sans-serif;max-width:860px;margin:2rem auto;line-height:1.7;padding:0 1rem;}"
                "table{border-collapse:collapse;width:100%;}th,td{border:1px solid #d0d7de;padding:6px 10px;}"
                "pre{background:#f6f8fa;padding:12px;overflow:auto;border-radius:6px;}</style>\n"
                "</head>\n<body>\n"
                f"{body}\n</body>\n</html>\n"
            )
            output_path.write_text(doc_html, encoding=target_encoding)
        elif src_ext == "md" and dst_ext == "txt":
            rendered = md_lib.markdown(text, extensions=["tables", "fenced_code"])
            plain = BeautifulSoup(rendered, "html.parser").get_text("\n")
            cleaned = re.sub(r"\n{3,}", "\n\n", plain).strip() + "\n"
            output_path.write_text(cleaned, encoding=target_encoding)
        elif src_ext == "html" and dst_ext == "md":
            safe_html = sanitize_html_fragment(text)
            converter = html2text.HTML2Text()
            converter.ignore_links = False
            converter.body_width = 0
            md_out = converter.handle(safe_html)
            output_path.write_text(md_out, encoding=target_encoding)
        elif src_ext == "html" and dst_ext == "txt":
            safe_html = sanitize_html_fragment(text)
            plain = BeautifulSoup(safe_html, "html.parser").get_text("\n")
            cleaned = re.sub(r"\n{3,}", "\n\n", plain).strip() + "\n"
            output_path.write_text(cleaned, encoding=target_encoding)
        elif src_ext == "json":
            data = self._parse_json_strict(text)
            if dst_ext == "json":
                minify = bool(request.options.get("minify", False))
                indent = None if minify else int(request.options.get("indent", 2))
                sort_keys = bool(request.options.get("sort_keys", False))
                separators = (",", ":") if minify else (",", ": ")
                formatted = json.dumps(
                    data,
                    ensure_ascii=False,
                    indent=indent,
                    sort_keys=sort_keys,
                    separators=separators,
                )
                output_path.write_text(formatted + ("\n" if not minify else ""), encoding=target_encoding)
            elif dst_ext == "xml":
                root_tag = str(request.options.get("xml_root_tag", "root"))
                root_elem = _dict_to_xml_element(root_tag, data)
                output_path.write_text(_format_xml_pretty(root_elem), encoding=target_encoding)
            elif dst_ext in {"yaml", "yml"}:
                yaml_text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
                output_path.write_text(yaml_text, encoding=target_encoding)
            elif dst_ext == "sql":
                sql_text, _dialect, _row_count = self._records_to_sql(
                    data,
                    table_name=str(request.options.get("table_name") or request.input_path.stem),
                    dialect=str(request.options.get("sql_dialect", "sqlite")).lower(),
                )
                output_path.write_text(sql_text, encoding=target_encoding)
        elif src_ext == "xml":
            try:
                root = SafeET.fromstring(text.encode("utf-8"))
            except Exception as exc:
                raise ConversionError(f"XML 解析失败（已启用 XXE 安全防护）：{exc}") from exc
            parsed_obj = {root.tag: _xml_element_to_obj(root)}
            if dst_ext == "json":
                output_path.write_text(
                    json.dumps(parsed_obj, ensure_ascii=False, indent=2) + "\n",
                    encoding=target_encoding,
                )
            elif dst_ext in {"yaml", "yml"}:
                output_path.write_text(
                    yaml.safe_dump(parsed_obj, allow_unicode=True, sort_keys=False),
                    encoding=target_encoding,
                )
            elif dst_ext == "csv":
                rows = self._xml_to_flat_rows(root)
                if not rows:
                    raise ConversionError("XML 中未找到可展平为表格行的数据节点。")
                headers: list[str] = []
                for r in rows:
                    for k in r.keys():
                        if k not in headers:
                            headers.append(k)
                buf = io.StringIO()
                writer = csv.DictWriter(buf, fieldnames=headers, extrasaction="ignore")
                writer.writeheader()
                for r in rows:
                    writer.writerow(r)
                output_path.write_text(buf.getvalue(), encoding=target_encoding)
        elif src_ext in {"yaml", "yml"}:
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError as exc:
                raise ConversionError(f"YAML 解析失败：{exc}") from exc
            if dst_ext == "json":
                output_path.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding=target_encoding,
                )
            elif dst_ext == "xml":
                root_tag = str(request.options.get("xml_root_tag", "root"))
                root_elem = _dict_to_xml_element(root_tag, data)
                output_path.write_text(_format_xml_pretty(root_elem), encoding=target_encoding)
            elif dst_ext in {"yaml", "yml"}:
                output_path.write_text(
                    yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
                    encoding=target_encoding,
                )
        elif src_ext in {"csv", "tsv"}:
            delim = "\t" if src_ext == "tsv" else str(request.options.get("delimiter", ","))
            if dst_ext == "txt":
                output_path.write_text(text, encoding=target_encoding)
            else:
                reader = csv.DictReader(io.StringIO(text), delimiter=delim)
                records = [dict(row) for row in reader]
                if not records:
                    raise ConversionError(f"{src_ext.upper()} 文件中没有可转换的数据行。")
                if dst_ext == "xml":
                    root_elem = std_et.Element("records")
                    for rec in records:
                        root_elem.append(_dict_to_xml_element("record", rec))
                    output_path.write_text(_format_xml_pretty(root_elem), encoding=target_encoding)
                elif dst_ext == "sql":
                    sql_text, _dialect, _row_count = self._records_to_sql(
                        records,
                        table_name=str(request.options.get("table_name") or request.input_path.stem),
                        dialect=str(request.options.get("sql_dialect", "sqlite")).lower(),
                    )
                    output_path.write_text(sql_text, encoding=target_encoding)

        if progress_callback:
            progress_callback(100, "文本与数据转换完成")
        return [output_path]

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出文件不存在或为空"
        ext = expected_format.strip().lower().lstrip(".")
        try:
            text, _ = read_text_with_encoding(output_path, "auto")
            if ext == "json":
                json.loads(text)
            elif ext == "xml":
                SafeET.fromstring(text.encode("utf-8"))
            elif ext in {"yaml", "yml"}:
                yaml.safe_load(text)
            elif ext == "sql":
                if "CREATE TABLE" not in text.upper() or "INSERT INTO" not in text.upper():
                    return False, "SQL 输出缺少建表或插入语句"
            elif ext == "html":
                if "<html" not in text.lower() and "<p" not in text.lower() and "<body" not in text.lower():
                    return False, "HTML 输出缺少基本文档结构"
        except Exception as exc:
            return False, f"{ext.upper()} 输出校验失败：{exc}"
        return True, f"{ext.upper()} 校验通过"

    @staticmethod
    def _parse_json_strict(text: str) -> Any:
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConversionError(
                f"JSON 格式无效（第 {exc.lineno} 行，第 {exc.colno} 列）：{exc.msg}"
            ) from exc

    @staticmethod
    def _xml_to_flat_rows(root: std_et.Element) -> list[dict[str, str]]:
        rows: list[dict[str, str]] = []
        children = list(root)
        if not children:
            return []
        for child in children:
            row: dict[str, str] = {}
            for ak, av in child.attrib.items():
                row[f"@{ak}"] = av
            sub_children = list(child)
            if sub_children:
                for sub in sub_children:
                    tag = sub.tag.split("}")[-1] if "}" in sub.tag else sub.tag
                    row[tag] = (sub.text or "").strip()
            else:
                tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
                row[tag] = (child.text or "").strip()
            rows.append(row)
        return rows

    @staticmethod
    def _records_to_sql(data: Any, table_name: str, dialect: str) -> tuple[str, str, int]:
        if dialect not in SUPPORTED_SQL_DIALECTS:
            raise SecurityValidationError(
                f"不支持的 SQL 方言：{dialect}（可选：{', '.join(SUPPORTED_SQL_DIALECTS)}）"
            )
        if isinstance(data, dict):
            records = [data]
        elif isinstance(data, list) and all(isinstance(x, dict) for x in data):
            records = data
        else:
            raise ConversionError("生成 SQL 需要对象或对象数组结构的 JSON/CSV 数据。")
        if not records:
            raise ConversionError("记录集为空，无法生成 SQL 语句。")

        columns: list[str] = []
        for rec in records:
            for k in rec.keys():
                if k not in columns:
                    columns.append(str(k))

        quoted_table = _quote_sql_ident(table_name, dialect)
        col_defs: list[str] = []
        for col in columns:
            col_vals = [rec.get(col) for rec in records]
            col_type = _infer_sql_column_type(col_vals, dialect)
            col_defs.append(f"  {_quote_sql_ident(col, dialect)} {col_type}")

        lines: list[str] = [
            f"-- Target SQL Dialect: {dialect}",
            f"-- Generated by Universal Converter ({len(records)} rows)",
            f"CREATE TABLE IF NOT EXISTS {quoted_table} (",
            ",\n".join(col_defs),
            ");",
            "",
        ]
        quoted_cols = ", ".join(_quote_sql_ident(c, dialect) for c in columns)
        for rec in records:
            vals = ", ".join(_format_sql_value(rec.get(c)) for c in columns)
            lines.append(f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES ({vals});")

        return "\n".join(lines) + "\n", dialect, len(records)
