"""第三阶段：电子表格转换引擎真实文件自动化测试。"""

from __future__ import annotations

import json
from pathlib import Path

import openpyxl

from universal_converter.core.models import ConversionRequest
from universal_converter.plugins.spreadsheet_engine import SpreadsheetEnginePlugin


def _build_multi_sheet_xlsx(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "销售明细"
    ws1.append(["产品", "数量", "单价", "小计"])
    ws1.append(["键盘", 2, 299, "=B2*C2"])
    ws1.append(["鼠标", 3, 129, "=B3*C3"])

    ws2 = wb.create_sheet("汇总")
    ws2.append(["区域", "销售额"])
    ws2.append(["华东", 985])
    ws2.append(["华北", 720])
    wb.save(path)
    return path


def test_xlsx_csv_tsv_ods_pdf_json_roundtrips(dispatcher, tmp_path: Path) -> None:
    src = _build_multi_sheet_xlsx(tmp_path / "sales.xlsx")
    out_dir = tmp_path / "out"

    # 表格预览
    preview = SpreadsheetEnginePlugin.preview_table(src, max_rows=10)
    assert preview["sheets"] == ["销售明细", "汇总"]
    assert preview["rows"][0][0] == "产品"

    # XLSX -> CSV（全部工作表 + 公式文本模式）
    res_csv_all = dispatcher.convert(
        ConversionRequest(
            input_path=src,
            output_dir=out_dir / "csv_all",
            target_format="csv",
            options={"sheet_strategy": "all_sheets", "formula_mode": "formula_text"},
        )
    )
    assert res_csv_all.success and len(res_csv_all.output_files) == 2
    assert "=B2*C2" in res_csv_all.output_files[0].read_text(encoding="utf-8-sig")

    # XLSX -> TSV -> XLSX
    res_tsv = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="tsv"))
    assert res_tsv.success and res_tsv.primary_output
    assert "\t" in res_tsv.primary_output.read_text(encoding="utf-8-sig")

    res_tsv_xlsx = dispatcher.convert(
        ConversionRequest(
            input_path=res_tsv.primary_output,
            output_dir=out_dir,
            target_format="xlsx",
            output_name="from_tsv.xlsx",
        )
    )
    assert res_tsv_xlsx.success and res_tsv_xlsx.primary_output
    wb_back = openpyxl.load_workbook(res_tsv_xlsx.primary_output)
    assert wb_back.active.cell(2, 1).value == "键盘"

    # XLSX -> ODS -> XLSX
    res_ods = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="ods"))
    assert res_ods.success and res_ods.primary_output and res_ods.primary_output.stat().st_size > 100
    res_ods_back = dispatcher.convert(
        ConversionRequest(
            input_path=res_ods.primary_output,
            output_dir=out_dir,
            target_format="xlsx",
            output_name="from_ods.xlsx",
        )
    )
    assert res_ods_back.success and res_ods_back.primary_output

    # XLSX -> PDF
    res_pdf = dispatcher.convert(ConversionRequest(input_path=src, output_dir=out_dir, target_format="pdf"))
    assert res_pdf.success and res_pdf.primary_output and res_pdf.primary_output.stat().st_size > 500


def test_csv_gbk_delimiter_and_json_conversion(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"

    # GBK 编码分号分隔 CSV -> XLSX
    gbk_csv = tmp_path / "gbk_data.csv"
    gbk_csv.write_bytes("姓名;城市;得分\n张三;上海;95\n李四;北京;88\n".encode("gbk"))
    res_xlsx = dispatcher.convert(ConversionRequest(input_path=gbk_csv, output_dir=out_dir, target_format="xlsx"))
    assert res_xlsx.success and res_xlsx.primary_output
    wb = openpyxl.load_workbook(res_xlsx.primary_output)
    assert wb.active.cell(2, 1).value == "张三"
    assert wb.active.cell(2, 2).value == "上海"

    # CSV -> JSON -> CSV
    utf8_csv = tmp_path / "items.csv"
    utf8_csv.write_text("id,name,price\n1,Apple,5.5\n2,Banana,3.2\n", encoding="utf-8")
    res_json = dispatcher.convert(ConversionRequest(input_path=utf8_csv, output_dir=out_dir, target_format="json"))
    assert res_json.success and res_json.primary_output
    parsed = json.loads(res_json.primary_output.read_text(encoding="utf-8"))
    assert len(parsed) == 2 and parsed[0]["name"] == "Apple"

    res_csv_back = dispatcher.convert(
        ConversionRequest(
            input_path=res_json.primary_output,
            output_dir=out_dir,
            target_format="csv",
            output_name="from_json.csv",
        )
    )
    assert res_csv_back.success and res_csv_back.primary_output
    assert "Banana" in res_csv_back.primary_output.read_text(encoding="utf-8-sig")


def test_spreadsheet_advanced_merge_and_split(dispatcher, tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    wb1 = _build_multi_sheet_xlsx(tmp_path / "book1.xlsx")
    wb2 = tmp_path / "book2.xlsx"
    w2 = openpyxl.Workbook()
    w2.active.title = "库存"
    w2.active.append(["SKU", "余量"])
    w2.active.append(["KB-01", 40])
    w2.save(wb2)

    # 合并多个 Excel
    res_merge = dispatcher.convert(
        ConversionRequest(
            input_path=wb1,
            extra_inputs=[wb2],
            output_dir=out_dir,
            target_format="xlsx",
            output_name="merged_books.xlsx",
            options={"operation": "merge_excel"},
        )
    )
    assert res_merge.success and res_merge.primary_output
    merged = openpyxl.load_workbook(res_merge.primary_output)
    assert len(merged.sheetnames) == 3

    # 拆分多工作表
    res_split = dispatcher.convert(
        ConversionRequest(
            input_path=wb1,
            output_dir=out_dir / "split_sheets",
            target_format="xlsx",
            options={"operation": "split_sheets"},
        )
    )
    assert res_split.success and len(res_split.output_files) == 2

    # 合并多个 CSV
    c1 = tmp_path / "c1.csv"
    c2 = tmp_path / "c2.csv"
    c1.write_text("a,b\n1,2\n", encoding="utf-8")
    c2.write_text("a,b\n3,4\n", encoding="utf-8")
    res_mcsv = dispatcher.convert(
        ConversionRequest(
            input_path=c1,
            extra_inputs=[c2],
            output_dir=out_dir,
            target_format="csv",
            output_name="merged.csv",
            options={"operation": "merge_csv"},
        )
    )
    assert res_mcsv.success and res_mcsv.primary_output
    lines = res_mcsv.primary_output.read_text(encoding="utf-8-sig").strip().splitlines()
    assert len(lines) == 3
