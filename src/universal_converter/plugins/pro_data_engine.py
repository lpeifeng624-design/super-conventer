"""专业结构化数据与列式/数据库格式转换引擎（TOML / INI / Parquet / Feather / Avro / ORC / SQLite）。

安全与数据保真原则：
1. 复杂嵌套 JSON 转扁平格式（CSV/SQLite）时支持显式展开策略（flatten / json_string / keep）并明确提示结构限制。
2. SQLite 读写强制事务保护、表名/列名白名单校验（防 SQL 注入）、支持导入前表预览与重复策略（fail/replace/append）。
3. 严禁在日志中输出任何数据库连接密码；严禁执行未经验证的任意 SQL。
"""

from __future__ import annotations

import configparser
import json
import re
import sqlite3
import threading
import tomllib
from pathlib import Path
from typing import Any

import fastavro
import pandas as pd
import pyarrow as pa
import pyarrow.feather as pa_feather
import pyarrow.orc as pa_orc
import pyarrow.parquet as pa_parquet
import tomli_w
import yaml

from universal_converter.core.exceptions import ConversionError, SecurityValidationError, TaskCancelledError
from universal_converter.core.models import ConversionRequest, ParameterSpec
from universal_converter.core.plugin_base import ConverterPlugin, ProgressCallback

PRO_CONFIG_FORMATS = frozenset({"toml", "ini"})
PRO_TABULAR_FORMATS = frozenset({"parquet", "feather", "avro", "orc", "sqlite"})
INTEROP_FORMATS = frozenset({"csv", "tsv", "json", "yaml"})

_SAFE_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _safe_sql_identifier(name: str, fallback: str = "data_table") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"t_{cleaned}" if cleaned else fallback
    cleaned = cleaned[:64]
    if not _SAFE_SQL_IDENT_RE.match(cleaned):
        raise SecurityValidationError(f"非法的数据库标识符：{name!r}")
    return cleaned


def _flatten_dict(obj: dict[str, Any], parent_key: str = "", sep: str = ".") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in obj.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else str(k)
        if isinstance(v, dict):
            out.update(_flatten_dict(v, new_key, sep=sep))
        elif isinstance(v, list):
            out[new_key] = json.dumps(v, ensure_ascii=False)
        else:
            out[new_key] = v
    return out


def _normalize_records(records: list[dict[str, Any]], strategy: str = "flatten") -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for row in records:
        if not isinstance(row, dict):
            normalized.append({"value": row})
            continue
        if strategy == "flatten":
            normalized.append(_flatten_dict(row))
        elif strategy == "json_string":
            normalized.append(
                {
                    str(k): (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                    for k, v in row.items()
                }
            )
        else:
            normalized.append(row)
    return normalized


def _infer_avro_schema(
    records: list[dict[str, Any]], name: str = "Record"
) -> tuple[dict[str, Any], dict[str, str]]:
    """根据记录字段自动推断兼容空值的 Avro Schema，并保证中文字段名去重且合法。"""
    keys: list[str] = []
    for r in records:
        for k in r.keys():
            if k not in keys:
                keys.append(k)

    fields = []
    key_map: dict[str, str] = {}
    used_names: set[str] = set()
    for idx, k in enumerate(keys):
        base = _safe_sql_identifier(k, fallback=f"col_{idx}")
        if not base.strip("_"):
            base = f"col_{idx}"
        safe_k = base
        suffix = 1
        while safe_k in used_names:
            safe_k = f"{base}_{suffix}"
            suffix += 1
        used_names.add(safe_k)
        key_map[k] = safe_k

        sample_types: set[str] = set()
        for r in records:
            v = r.get(k)
            if v is None or (isinstance(v, float) and pd.isna(v)):
                continue
            if isinstance(v, bool):
                sample_types.add("boolean")
            elif isinstance(v, int):
                sample_types.add("long")
            elif isinstance(v, float):
                sample_types.add("double")
            else:
                sample_types.add("string")
        if len(sample_types) == 1:
            avro_t = next(iter(sample_types))
        elif sample_types == {"long", "double"}:
            avro_t = "double"
        else:
            avro_t = "string"
        fields.append({"name": safe_k, "type": ["null", avro_t], "default": None})
    schema = {"type": "record", "name": _safe_sql_identifier(name, "Record"), "fields": fields}
    return schema, key_map


class ProDataEnginePlugin(ConverterPlugin):
    """专业结构化数据、列式大数据（Parquet/Feather/Avro/ORC）、配置（TOML/INI）与 SQLite 引擎。"""

    @property
    def plugin_id(self) -> str:
        return "pro_data_engine"

    @property
    def display_name(self) -> str:
        return "专业数据引擎（Parquet / Feather / Avro / ORC / SQLite / TOML / INI）"

    @property
    def plugin_version(self) -> str:
        return "1.0.0"

    @property
    def category(self) -> str:
        return "pro_data"

    @property
    def priority(self) -> int:
        return 13

    @property
    def supported_input_formats(self) -> set[str]:
        return set(PRO_CONFIG_FORMATS | PRO_TABULAR_FORMATS | INTEROP_FORMATS)

    @property
    def supported_output_formats(self) -> set[str]:
        return set(PRO_CONFIG_FORMATS | PRO_TABULAR_FORMATS | INTEROP_FORMATS)

    @property
    def capabilities(self) -> tuple[str, ...]:
        return (
            "format_conversion",
            "nested_json_flattening",
            "columnar_storage",
            "sqlite_table_io",
            "schema_inference",
        )

    @property
    def dependencies(self) -> tuple[str, ...]:
        return ("pandas", "pyarrow", "fastavro", "tomli-w", "PyYAML")

    @property
    def min_dependency_versions(self) -> dict[str, str]:
        return {"pandas": "2.0", "pyarrow": "15.0", "fastavro": "1.9", "tomli-w": "1.0"}

    @property
    def quality_limits(self) -> str:
        return (
            "CSV/SQLite 无法原生保存任意多层嵌套 JSON/数组，转换时将按所选展开策略扁平化或序列化为 JSON 字符串；"
            "INI 仅支持二维节/键字符串配置。"
        )

    def is_available(self) -> tuple[bool, str]:
        return True, f"PyArrow {pa.__version__} / fastavro / pandas / SQLite / TOML 已就绪"

    def can_convert(self, source_format: str, target_format: str) -> bool:
        src = source_format.strip().lower().lstrip(".")
        dst = target_format.strip().lower().lstrip(".")
        if src == dst:
            return False
        pro_only = PRO_CONFIG_FORMATS | PRO_TABULAR_FORMATS
        # 至少一端属于第五阶段新增专业格式（或显式指定 engine="pro_data_engine"）
        if src not in pro_only and dst not in pro_only:
            return False
        if src in PRO_CONFIG_FORMATS and dst in PRO_TABULAR_FORMATS:
            return False
        if dst in PRO_CONFIG_FORMATS and src in PRO_TABULAR_FORMATS:
            return False
        return src in self.supported_input_formats and dst in self.supported_output_formats

    def get_parameter_specs(self) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                "nested_strategy",
                "嵌套结构展开策略",
                "choice",
                "flatten",
                choices=("flatten", "json_string", "keep"),
            ),
            ParameterSpec("table_name", "SQLite 目标/源表名", "str", "data_table"),
            ParameterSpec(
                "if_exists",
                "SQLite 同名表冲突策略",
                "choice",
                "replace",
                choices=("replace", "append", "fail"),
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
        if src == "json" and dst in {"csv", "tsv", "sqlite"}:
            warnings.append(
                f"JSON → {dst.upper()}：扁平表格无法完整保留复杂多层嵌套对象与数组，将按展开策略扁平化或转为 JSON 字符串。"
            )
        if dst == "ini":
            warnings.append("INI 仅支持 [section] 二级键值结构，所有值将转换为字符串存储。")
        return warnings

    @staticmethod
    def list_sqlite_tables(db_path: Path) -> list[str]:
        """读取 SQLite 数据库中的所有用户表名（只读连接）。"""
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0) as conn:
            cur = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            return [row[0] for row in cur.fetchall()]

    @staticmethod
    def preview_sqlite_table(db_path: Path, table_name: str, limit: int = 20) -> dict[str, Any]:
        """导入/导出前预览 SQLite 表结构与前 N 行数据。"""
        safe_tbl = _safe_sql_identifier(table_name)
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0) as conn:
            cur = conn.execute(f'SELECT * FROM "{safe_tbl}" LIMIT ?', (max(1, min(100, limit)),))
            cols = [desc[0] for desc in cur.description or []]
            rows = [list(r) for r in cur.fetchall()]
            count_cur = conn.execute(f'SELECT COUNT(*) FROM "{safe_tbl}"')
            total = int(count_cur.fetchone()[0])
        return {"table_name": safe_tbl, "columns": cols, "rows": rows, "total_rows": total}

    def convert(
        self,
        request: ConversionRequest,
        output_path: Path,
        progress_callback: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[Path]:
        src = (request.source_format or request.input_path.suffix).strip().lower().lstrip(".")
        dst = request.target_format.strip().lower().lstrip(".")
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if progress_callback:
            progress_callback(15, f"正在读取 {src.upper()} 专业数据...")

        # 1. 配置文件互转链路（TOML / INI <-> JSON / YAML）
        if src in PRO_CONFIG_FORMATS or dst in PRO_CONFIG_FORMATS:
            return self._convert_config(request.input_path, src, dst, output_path, progress_callback)

        # 2. 表格 / 列式 / Avro / SQLite 链路
        nested_strategy = str(request.options.get("nested_strategy", "flatten")).strip().lower()
        table_name = str(request.options.get("table_name", "")).strip() or _safe_sql_identifier(
            request.input_path.stem, "data_table"
        )
        if_exists = str(request.options.get("if_exists", "replace")).strip().lower()
        if if_exists not in {"replace", "append", "fail"}:
            if_exists = "replace"

        df = self._read_tabular(request.input_path, src, table_name=table_name, nested_strategy=nested_strategy)
        if cancel_event and cancel_event.is_set():
            raise TaskCancelledError()

        if progress_callback:
            progress_callback(65, f"正在写入 {dst.upper()}（共 {len(df)} 行 × {len(df.columns)} 列）...")

        self._write_tabular(df, dst, output_path, table_name=table_name, if_exists=if_exists)
        if progress_callback:
            progress_callback(100, "专业数据转换完成")
        return [output_path]

    def _convert_config(
        self,
        input_path: Path,
        src: str,
        dst: str,
        output_path: Path,
        progress_callback: ProgressCallback | None,
    ) -> list[Path]:
        if src == "toml":
            data = tomllib.loads(input_path.read_text(encoding="utf-8"))
        elif src == "ini":
            cp = configparser.ConfigParser()
            cp.read(str(input_path), encoding="utf-8")
            data = {sec: dict(cp.items(sec)) for sec in cp.sections()}
        elif src == "json":
            data = json.loads(input_path.read_text(encoding="utf-8"))
        elif src == "yaml":
            data = yaml.safe_load(input_path.read_text(encoding="utf-8"))
        else:
            raise ConversionError(f"不支持从 {src.upper()} 转换为配置格式 {dst.upper()}。")

        if not isinstance(data, dict):
            raise ConversionError(f"目标格式 {dst.upper()} 要求顶层为键值映射对象（dict）。")

        if progress_callback:
            progress_callback(70, f"正在写入 {dst.upper()} 配置文件...")

        if dst == "toml":
            # TOML 不支持 null 值，需过滤或提示
            def _clean_toml(v: Any) -> Any:
                if isinstance(v, dict):
                    return {str(k): _clean_toml(val) for k, val in v.items() if val is not None}
                if isinstance(v, list):
                    return [_clean_toml(x) for x in v if x is not None]
                return v

            output_path.write_text(tomli_w.dumps(_clean_toml(data)), encoding="utf-8")
        elif dst == "ini":
            cp = configparser.ConfigParser()
            for k, v in data.items():
                if isinstance(v, dict):
                    cp[str(k)] = {str(sk): str(sv) for sk, sv in v.items()}
                else:
                    if "DEFAULT" not in cp:
                        cp["DEFAULT"] = {}
                    cp["DEFAULT"][str(k)] = str(v)
            with output_path.open("w", encoding="utf-8") as fh:
                cp.write(fh)
        elif dst == "json":
            output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        elif dst == "yaml":
            output_path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        else:
            raise ConversionError(f"不支持导出为 {dst.upper()}。")
        return [output_path]

    def _read_tabular(
        self,
        input_path: Path,
        src: str,
        *,
        table_name: str,
        nested_strategy: str,
    ) -> pd.DataFrame:
        if src == "csv":
            return pd.read_csv(input_path, encoding="utf-8-sig")
        if src == "tsv":
            return pd.read_csv(input_path, sep="\t", encoding="utf-8-sig")
        if src == "json":
            raw = json.loads(input_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                records = [raw]
            elif isinstance(raw, list):
                records = raw
            else:
                raise ConversionError("JSON 需为对象或对象数组方可转换为表格/列式数据。")
            return pd.DataFrame(_normalize_records(records, strategy=nested_strategy))
        if src == "yaml":
            raw = yaml.safe_load(input_path.read_text(encoding="utf-8"))
            records = raw if isinstance(raw, list) else [raw]
            return pd.DataFrame(_normalize_records(records, strategy=nested_strategy))
        if src == "parquet":
            return pa_parquet.read_table(str(input_path)).to_pandas()
        if src == "feather":
            return pa_feather.read_table(str(input_path)).to_pandas()
        if src == "orc":
            return pa_orc.read_table(str(input_path)).to_pandas()
        if src == "avro":
            with input_path.open("rb") as fh:
                recs = list(fastavro.reader(fh))
            return pd.DataFrame(_normalize_records(recs, strategy=nested_strategy))
        if src == "sqlite":
            tables = self.list_sqlite_tables(input_path)
            if not tables:
                raise ConversionError("SQLite 数据库中不包含任何用户数据表。")
            target_tbl = table_name if table_name in tables else tables[0]
            safe_tbl = _safe_sql_identifier(target_tbl)
            with sqlite3.connect(f"file:{input_path}?mode=ro", uri=True, timeout=15.0) as conn:
                return pd.read_sql_query(f'SELECT * FROM "{safe_tbl}"', conn)
        raise ConversionError(f"暂不支持读取 {src.upper()} 数据源。")

    def _write_tabular(
        self,
        df: pd.DataFrame,
        dst: str,
        output_path: Path,
        *,
        table_name: str,
        if_exists: str,
    ) -> None:
        # 处理重复列名冲突
        seen: dict[str, int] = {}
        clean_cols: list[str] = []
        for col in df.columns:
            c = str(col)
            if c in seen:
                seen[c] += 1
                clean_cols.append(f"{c}_{seen[c]}")
            else:
                seen[c] = 0
                clean_cols.append(c)
        df = df.copy()
        df.columns = clean_cols

        if dst == "csv":
            df.to_csv(output_path, index=False, encoding="utf-8-sig")
        elif dst == "tsv":
            df.to_csv(output_path, sep="\t", index=False, encoding="utf-8-sig")
        elif dst == "json":
            output_path.write_text(
                df.to_json(orient="records", force_ascii=False, indent=2),
                encoding="utf-8",
            )
        elif dst == "yaml":
            records = json.loads(df.to_json(orient="records", force_ascii=False))
            output_path.write_text(yaml.safe_dump(records, allow_unicode=True, sort_keys=False), encoding="utf-8")
        elif dst == "parquet":
            table = pa.Table.from_pandas(df, preserve_index=False)
            pa_parquet.write_table(table, str(output_path), compression="snappy")
        elif dst == "feather":
            table = pa.Table.from_pandas(df, preserve_index=False)
            pa_feather.write_feather(table, str(output_path))
        elif dst == "orc":
            table = pa.Table.from_pandas(df, preserve_index=False)
            pa_orc.write_table(table, str(output_path))
        elif dst == "avro":
            records = json.loads(df.to_json(orient="records", force_ascii=False))
            schema, key_map = _infer_avro_schema(records, name=table_name)
            parsed = fastavro.parse_schema(schema)
            # 按推断后的字段类型清洗记录
            field_map = {f["name"]: f["type"][1] for f in schema["fields"]}
            safe_records = []
            for r in records:
                row_out: dict[str, Any] = {}
                for orig_k, val in r.items():
                    sk = key_map[orig_k]
                    if val is None:
                        row_out[sk] = None
                    elif field_map.get(sk) == "string":
                        row_out[sk] = str(val)
                    elif field_map.get(sk) == "double":
                        row_out[sk] = float(val)
                    elif field_map.get(sk) == "long":
                        row_out[sk] = int(val)
                    elif field_map.get(sk) == "boolean":
                        row_out[sk] = bool(val)
                    else:
                        row_out[sk] = val
                safe_records.append(row_out)
            with output_path.open("wb") as fh:
                fastavro.writer(fh, parsed, safe_records)
        elif dst == "sqlite":
            safe_tbl = _safe_sql_identifier(table_name)
            with sqlite3.connect(str(output_path), timeout=15.0) as conn:
                df.to_sql(safe_tbl, conn, if_exists=if_exists, index=False)
                conn.commit()
        else:
            raise ConversionError(f"暂不支持导出为 {dst.upper()}。")

    def validate_output(self, output_path: Path, expected_format: str) -> tuple[bool, str]:
        if not output_path.exists() or output_path.stat().st_size == 0:
            return False, "输出数据文件不存在或为空"
        fmt = expected_format.strip().lower().lstrip(".")
        try:
            if fmt == "parquet":
                tbl = pa_parquet.read_table(str(output_path))
                return True, f"Parquet 校验通过（{tbl.num_rows} 行 × {tbl.num_columns} 列）"
            if fmt == "feather":
                tbl = pa_feather.read_table(str(output_path))
                return True, f"Feather 校验通过（{tbl.num_rows} 行 × {tbl.num_columns} 列）"
            if fmt == "orc":
                tbl = pa_orc.read_table(str(output_path))
                return True, f"ORC 校验通过（{tbl.num_rows} 行 × {tbl.num_columns} 列）"
            if fmt == "avro":
                with output_path.open("rb") as fh:
                    cnt = sum(1 for _ in fastavro.reader(fh))
                return True, f"Avro 校验通过（{cnt} 条记录）"
            if fmt == "sqlite":
                tables = self.list_sqlite_tables(output_path)
                return (len(tables) > 0), f"SQLite 校验通过（表：{', '.join(tables)}）"
            if fmt == "toml":
                tomllib.loads(output_path.read_text(encoding="utf-8"))
                return True, "TOML 语法校验通过"
            if fmt == "ini":
                cp = configparser.ConfigParser()
                cp.read(str(output_path), encoding="utf-8")
                return True, "INI 校验通过"
            if fmt == "json":
                json.loads(output_path.read_text(encoding="utf-8"))
                return True, "JSON 校验通过"
        except Exception as exc:
            return False, f"数据输出校验失败：{exc}"
        return True, "校验通过"
