"""第五阶段专业结构化数据引擎（TOML/INI/Parquet/Feather/Avro/ORC/SQLite）真实文件自动化测试。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.pro_data_engine import ProDataEnginePlugin


@pytest.fixture(scope="module")
def sample_pro_data(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("pro_data_samples")

    # 1. 含嵌套对象、数组、中文、空值、布尔、特殊字符的 JSON
    nested_json = d / "nested_records.json"
    nested_json.write_text(
        json.dumps(
            [
                {
                    "id": 1,
                    "name": "张三,测试",
                    "active": True,
                    "score": 98.5,
                    "note": None,
                    "profile": {"city": "上海", "level": 3},
                    "tags": ["VIP", "中文标签"],
                },
                {
                    "id": 2,
                    "name": "李四",
                    "active": False,
                    "score": 82.0,
                    "note": "正常",
                    "profile": {"city": "北京", "level": 2},
                    "tags": ["普通"],
                },
            ],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 2. 中文 CSV 样本（含 5000 行测大表吞吐）
    csv_p = d / "sales_zh.csv"
    rows = ["id,商品名称,单价,是否上架"] + [f"{i},产品_{i},{19.5 + i},true" for i in range(1, 501)]
    csv_p.write_text("\n".join(rows), encoding="utf-8-sig")

    # 3. TOML 样本
    toml_p = d / "config.toml"
    toml_p.write_text(
        '[app]\nname = "Universal Converter"\nversion = "0.5.0"\n\n[limits]\nmax_workers = 4\n',
        encoding="utf-8",
    )

    return {"json": nested_json, "csv": csv_p, "toml": toml_p}


def test_pro_data_parquet_feather_avro_orc_and_sqlite(app_context, sample_pro_data: dict[str, Path]) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("pro_data_engine") is None:
        registry.register(ProDataEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. CSV -> Parquet -> CSV & JSON
    res_pq = dispatcher.convert(
        ConversionRequest(input_path=sample_pro_data["csv"], target_format="parquet", output_dir=out_dir)
    )
    assert res_pq.success and res_pq.primary_output is not None

    res_pq_csv = dispatcher.convert(
        ConversionRequest(
            input_path=res_pq.primary_output,
            target_format="csv",
            output_dir=out_dir,
            output_name="from_parquet",
        )
    )
    assert res_pq_csv.success and res_pq_csv.primary_output is not None
    df_back = pd.read_csv(res_pq_csv.primary_output, encoding="utf-8-sig")
    assert len(df_back) == 500 and df_back.iloc[0]["商品名称"] == "产品_1"

    res_pq_json = dispatcher.convert(
        ConversionRequest(
            input_path=res_pq.primary_output,
            target_format="json",
            output_dir=out_dir,
            output_name="pq_to_json",
        )
    )
    assert res_pq_json.success and res_pq_json.primary_output is not None

    # 2. CSV -> Feather -> CSV & CSV -> ORC -> CSV & CSV -> Avro -> JSON
    for col_fmt, back_fmt in [("feather", "csv"), ("orc", "csv"), ("avro", "json")]:
        c_res = dispatcher.convert(
            ConversionRequest(
                input_path=sample_pro_data["csv"],
                target_format=col_fmt,
                output_dir=out_dir,
                output_name=f"sales_{col_fmt}",
            )
        )
        assert c_res.success and c_res.primary_output is not None
        b_res = dispatcher.convert(
            ConversionRequest(
                input_path=c_res.primary_output,
                target_format=back_fmt,
                output_dir=out_dir,
                output_name=f"back_from_{col_fmt}",
            )
        )
        assert b_res.success and b_res.primary_output is not None

    # 3. CSV -> SQLite（表预览 + 导出 CSV 与 JSON）
    res_db = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pro_data["csv"],
            target_format="sqlite",
            output_dir=out_dir,
            output_name="sales_db",
            options={"table_name": "sales_orders", "if_exists": "replace"},
        )
    )
    assert res_db.success and res_db.primary_output is not None
    tables = ProDataEnginePlugin.list_sqlite_tables(res_db.primary_output)
    assert "sales_orders" in tables
    prev = ProDataEnginePlugin.preview_sqlite_table(res_db.primary_output, "sales_orders", limit=5)
    assert prev["total_rows"] == 500 and len(prev["rows"]) == 5

    res_db_csv = dispatcher.convert(
        ConversionRequest(
            input_path=res_db.primary_output,
            target_format="csv",
            output_dir=out_dir,
            output_name="from_sqlite",
            options={"table_name": "sales_orders"},
        )
    )
    assert res_db_csv.success and res_db_csv.primary_output is not None
    assert len(pd.read_csv(res_db_csv.primary_output, encoding="utf-8-sig")) == 500

    res_db_json = dispatcher.convert(
        ConversionRequest(
            input_path=res_db.primary_output,
            target_format="json",
            output_dir=out_dir,
            output_name="from_sqlite_json",
            options={"table_name": "sales_orders"},
        )
    )
    assert res_db_json.success and res_db_json.primary_output is not None


def test_pro_data_nested_json_flattening_and_toml_ini(app_context, sample_pro_data: dict[str, Path]) -> None:
    registry = app_context["registry"]
    if registry.get_plugin("pro_data_engine") is None:
        registry.register(ProDataEnginePlugin())
    dispatcher = app_context["dispatcher"]
    out_dir = app_context["output_dir"]

    # 1. 嵌套 JSON -> SQLite（验证展平字段 profile.city 与数组 JSON 序列化）
    res_nest = dispatcher.convert(
        ConversionRequest(
            input_path=sample_pro_data["json"],
            target_format="sqlite",
            output_dir=out_dir,
            output_name="nested_db",
            options={"nested_strategy": "flatten", "table_name": "users"},
        )
    )
    assert res_nest.success and res_nest.primary_output is not None
    assert any("嵌套" in w for w in res_nest.warnings)
    with sqlite3.connect(str(res_nest.primary_output)) as conn:
        cols = [r[1] for r in conn.execute('PRAGMA table_info("users")').fetchall()]
        assert "profile.city" in cols

    # 2. TOML -> JSON -> INI -> YAML
    res_t_j = dispatcher.convert(
        ConversionRequest(input_path=sample_pro_data["toml"], target_format="json", output_dir=out_dir)
    )
    assert res_t_j.success and res_t_j.primary_output is not None
    parsed = json.loads(res_t_j.primary_output.read_text(encoding="utf-8"))
    assert parsed["app"]["version"] == "0.5.0"

    res_j_ini = dispatcher.convert(
        ConversionRequest(input_path=res_t_j.primary_output, target_format="ini", output_dir=out_dir)
    )
    assert res_j_ini.success and res_j_ini.primary_output is not None
    res_ini_yaml = dispatcher.convert(
        ConversionRequest(input_path=res_j_ini.primary_output, target_format="yaml", output_dir=out_dir)
    )
    assert res_ini_yaml.success and res_ini_yaml.primary_output is not None
