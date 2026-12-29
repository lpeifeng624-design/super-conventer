"""第三阶段：文本与结构化数据转换引擎真实文件自动化测试。"""

from __future__ import annotations

import json
import pytest
from universal_converter.core.exceptions import ConversionError
from pathlib import Path

import yaml

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.text_data_engine import TextDataEnginePlugin


def test_markdown_html_txt_and_encoding_conversions(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    # MD -> HTML -> MD -> TXT
    md_src = tmp_path / "guide.md"
    md_src.write_text("# 使用指南\n\n支持 **本地安全** 转换。\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n", encoding="utf-8")
    res_html = dispatcher.convert(ConversionRequest(input_path=md_src, output_dir=out_dir, target_format="html"))
    assert res_html.success and res_html.primary_output
    assert "<table>" in res_html.primary_output.read_text(encoding="utf-8")

    # HTML 带 script 净化 -> MD & TXT
    unsafe_html = tmp_path / "unsafe.html"
    unsafe_html.write_text(
        "<html><body><h2>干净标题</h2><script>console.log('bad')</script><p onclick='x()'>有效文本</p></body></html>",
        encoding="utf-8",
    )
    res_md = dispatcher.convert(ConversionRequest(input_path=unsafe_html, output_dir=out_dir, target_format="md"))
    assert res_md.success and res_md.primary_output
    md_out = res_md.primary_output.read_text(encoding="utf-8")
    assert "干净标题" in md_out and "bad" not in md_out

    res_txt = dispatcher.convert(ConversionRequest(input_path=unsafe_html, output_dir=out_dir, target_format="txt"))
    assert res_txt.success and res_txt.primary_output
    txt_out = res_txt.primary_output.read_text(encoding="utf-8")
    assert "有效文本" in txt_out and "bad" not in txt_out

    # TXT 编码转换：GBK -> UTF-8-BOM
    gbk_txt = tmp_path / "legacy_gbk.txt"
    gbk_txt.write_bytes("老系统导出的中文 GBK 文本".encode("gbk"))
    res_enc = dispatcher.convert(
        ConversionRequest(
            input_path=gbk_txt,
            output_dir=out_dir,
            target_format="txt",
            output_name="utf8_bom.txt",
            options={"source_encoding": "auto", "target_encoding": "utf-8-sig"},
        )
    )
    assert res_enc.success and res_enc.primary_output
    raw_bytes = res_enc.primary_output.read_bytes()
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    assert raw_bytes.decode("utf-8-sig") == "老系统导出的中文 GBK 文本"


def test_json_xml_yaml_csv_sql_and_error_handling(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    # JSON 格式化与压缩
    raw_json = tmp_path / "users.json"
    raw_json.write_text('[{"id":1,"name":"Alice","score":98.5},{"id":2,"name":"Bob","score":87.0}]', encoding="utf-8")

    res_pretty = dispatcher.convert(
        ConversionRequest(
            input_path=raw_json,
            output_dir=out_dir,
            target_format="json",
            output_name="pretty.json",
            options={"indent": 4, "sort_keys": True},
        )
    )
    assert res_pretty.success and res_pretty.primary_output
    assert "\n    " in res_pretty.primary_output.read_text(encoding="utf-8")

    # 无效 JSON 返回具体行号与列号
    bad_json = tmp_path / "broken.json"
    bad_json.write_text('{\n  "a": 1,\n  "b": [1, 2,\n}\n', encoding="utf-8")
    with pytest.raises(ConversionError, match=r"第\s*4\s*行"):
        dispatcher.convert(ConversionRequest(input_path=bad_json, output_dir=out_dir, target_format="json"))

    # JSON -> YAML -> JSON
    res_yaml = dispatcher.convert(ConversionRequest(input_path=raw_json, output_dir=out_dir, target_format="yaml"))
    assert res_yaml.success and res_yaml.primary_output
    loaded_yaml = yaml.safe_load(res_yaml.primary_output.read_text(encoding="utf-8"))
    assert len(loaded_yaml) == 2 and loaded_yaml[0]["name"] == "Alice"

    res_yaml_json = dispatcher.convert(
        ConversionRequest(
            input_path=res_yaml.primary_output,
            output_dir=out_dir,
            target_format="json",
            output_name="from_yaml.json",
        )
    )
    assert res_yaml_json.success and res_yaml_json.primary_output
    assert json.loads(res_yaml_json.primary_output.read_text(encoding="utf-8"))[1]["name"] == "Bob"

    # JSON -> XML -> JSON -> CSV
    res_xml = dispatcher.convert(ConversionRequest(input_path=raw_json, output_dir=out_dir, target_format="xml"))
    assert res_xml.success and res_xml.primary_output
    res_xml_json = dispatcher.convert(
        ConversionRequest(
            input_path=res_xml.primary_output,
            output_dir=out_dir,
            target_format="json",
            output_name="from_xml.json",
        )
    )
    assert res_xml_json.success and res_xml_json.primary_output

    res_xml_csv = dispatcher.convert(ConversionRequest(input_path=res_xml.primary_output, output_dir=out_dir, target_format="csv"))
    assert res_xml_csv.success and res_xml_csv.primary_output
    assert "Alice" in res_xml_csv.primary_output.read_text(encoding="utf-8")

    # XML XXE 防护测试（实体扩展被 defusedxml 拦截）
    xxe_xml = tmp_path / "entity_test.xml"
    xxe_xml.write_text(
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">]><root>&lol;</root>',
        encoding="utf-8",
    )
    with pytest.raises(ConversionError, match="XXE"):
        dispatcher.convert(ConversionRequest(input_path=xxe_xml, output_dir=out_dir, target_format="json"))

    # JSON -> SQL（显式 PostgreSQL 方言与警告）
    res_sql = dispatcher.convert(
        ConversionRequest(
            input_path=raw_json,
            output_dir=out_dir,
            target_format="sql",
            options={"sql_dialect": "postgresql", "table_name": "students"},
        )
    )
    assert res_sql.success and res_sql.primary_output
    sql_text = res_sql.primary_output.read_text(encoding="utf-8")
    assert "-- Target SQL Dialect: postgresql" in sql_text
    assert 'CREATE TABLE IF NOT EXISTS "students"' in sql_text
    assert "INSERT INTO" in sql_text
    assert any("方言" in w for w in res_sql.warnings)

    # 预览辅助检查
    prev = TextDataEnginePlugin.preview_text_data(bad_json)
    assert prev["valid_syntax"] is False
    assert "第" in prev["syntax_message"]
