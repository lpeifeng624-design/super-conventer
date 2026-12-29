"""全格式真实转换组合矩阵测试：覆盖 16 大引擎、55+ 真实转换组合与边界场景，并输出可追溯的 tests/reports/matrix_results.json。"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from universal_converter.core.diagnostics import diagnose_exception
from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.core.registry import PluginRegistry
from universal_converter.plugins import register_builtin_plugins
from universal_converter.services.quality_evaluator import ConversionQualityEvaluator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = PROJECT_ROOT / "tests" / "samples"
REPORTS_DIR = PROJECT_ROOT / "tests" / "reports"

# (case_id, sample_rel_path, source_fmt, target_fmt, options, expected_outcome)
# expected_outcome: "pass" | "expected_fail" (for negative/missing-dep/corrupt/security cases)
MATRIX_CASES: list[tuple[str, str, str, str, dict[str, Any], str]] = [
    # 1. 图片转换 (pillow_image + svg_cairo)
    ("img_png_to_jpg", "images/sample_alpha.png", "png", "jpg", {"quality": 90}, "pass"),
    ("img_png_to_webp", "images/sample_alpha.png", "png", "webp", {"quality": 90}, "pass"),
    ("img_png_to_bmp", "images/sample_alpha.png", "png", "bmp", {}, "pass"),
    ("img_png_to_tiff", "images/sample_alpha.png", "png", "tiff", {}, "pass"),
    ("img_png_to_gif", "images/sample_alpha.png", "png", "gif", {}, "pass"),
    ("img_png_to_ico", "images/sample_alpha.png", "png", "ico", {}, "pass"),
    ("img_png_to_avif", "images/sample_alpha.png", "png", "avif", {"quality": 85}, "pass"),
    ("img_png_to_heic", "images/sample_alpha.png", "png", "heic", {"quality": 85}, "pass"),
    ("img_png_to_pdf", "images/sample_alpha.png", "png", "pdf", {}, "pass"),
    ("img_jpg_to_png", "images/sample.jpg", "jpg", "png", {}, "pass"),
    ("img_webp_to_png", "images/sample.webp", "webp", "png", {}, "pass"),
    ("img_avif_to_png", "images/sample.avif", "avif", "png", {}, "pass"),
    ("img_heic_to_jpg", "images/sample.heic", "heic", "jpg", {}, "pass"),
    ("img_svg_to_png", "images/sample.svg", "svg", "png", {}, "pass"),
    ("img_svg_to_pdf", "images/sample.svg", "svg", "pdf", {}, "pass"),
    # 2. PDF 与 OCR (pdf_engine + ocr_engine)
    ("pdf_to_txt", "pdf/sample_text.pdf", "pdf", "txt", {}, "pass"),
    ("pdf_to_docx", "pdf/sample_text.pdf", "pdf", "docx", {}, "pass"),
    ("pdf_to_html", "pdf/sample_text.pdf", "pdf", "html", {}, "pass"),
    ("pdf_to_png", "pdf/sample_multipage.pdf", "pdf", "png", {"dpi": 120}, "pass"),
    ("pdf_to_jpg", "pdf/sample_text.pdf", "pdf", "jpg", {"dpi": 120}, "pass"),
    ("ocr_scanned_pdf_to_txt", "pdf/sample_scanned.pdf", "pdf", "txt", {"engine": "ocr_engine"}, "pass"),
    # 3. 办公文档 (word_engine + libreoffice_pdf + spreadsheet_engine + presentation_engine + text_data_engine)
    ("docx_to_pdf", "office/sample.docx", "docx", "pdf", {}, "pass"),
    ("docx_to_html", "office/sample.docx", "docx", "html", {}, "pass"),
    ("docx_to_md", "office/sample.docx", "docx", "md", {}, "pass"),
    ("docx_to_txt", "office/sample.docx", "docx", "txt", {}, "pass"),
    ("docx_to_odt", "office/sample.docx", "docx", "odt", {}, "pass"),
    ("rtf_to_docx", "office/sample.rtf", "rtf", "docx", {}, "pass"),
    ("md_to_html", "office/sample.md", "md", "html", {}, "pass"),
    ("md_to_docx", "office/sample.md", "md", "docx", {}, "pass"),
    ("html_to_txt", "office/sample.html", "html", "txt", {}, "pass"),
    ("txt_to_pdf", "office/sample.txt", "txt", "pdf", {}, "pass"),
    ("xlsx_to_csv", "office/sample.xlsx", "xlsx", "csv", {}, "pass"),
    ("xlsx_to_json", "office/sample.xlsx", "xlsx", "json", {}, "pass"),
    ("xlsx_to_pdf", "office/sample.xlsx", "xlsx", "pdf", {}, "pass"),
    ("xlsx_to_ods", "office/sample.xlsx", "xlsx", "ods", {}, "pass"),
    ("csv_to_xlsx", "office/sample.csv", "csv", "xlsx", {}, "pass"),
    ("csv_to_json", "office/sample.csv", "csv", "json", {}, "pass"),
    ("pptx_to_pdf", "office/sample.pptx", "pptx", "pdf", {}, "pass"),
    ("pptx_to_png", "office/sample.pptx", "pptx", "png", {}, "pass"),
    ("pptx_to_html", "office/sample.pptx", "pptx", "html", {}, "pass"),
    # 4. 音频与视频 (audio_engine + video_engine)
    ("wav_to_mp3", "media/sample.wav", "wav", "mp3", {}, "pass"),
    ("wav_to_flac", "media/sample.wav", "wav", "flac", {}, "pass"),
    ("wav_to_ogg", "media/sample.wav", "wav", "ogg", {}, "pass"),
    ("wav_to_m4a", "media/sample.wav", "wav", "m4a", {}, "pass"),
    ("mp3_to_wav", "media/sample.mp3", "mp3", "wav", {}, "pass"),
    ("mp4_to_mkv", "media/sample.mp4", "mp4", "mkv", {}, "pass"),
    ("mp4_to_webm", "media/sample.mp4", "mp4", "webm", {}, "pass"),
    ("mp4_to_mp3", "media/sample.mp4", "mp4", "mp3", {}, "pass"),
    ("mp4_to_png", "media/sample.mp4", "mp4", "png", {}, "pass"),
    # 5. 压缩与安全解压 (archive_engine)
    ("zip_to_folder", "archives/sample.zip", "zip", "folder", {}, "pass"),
    ("zip_to_7z", "archives/sample.zip", "zip", "7z", {}, "pass"),
    ("zip_to_tar_gz", "archives/sample.zip", "zip", "tar.gz", {}, "pass"),
    ("7z_to_zip", "archives/sample.7z", "7z", "zip", {}, "pass"),
    ("tar_gz_to_zip", "archives/sample.tar.gz", "tar.gz", "zip", {}, "pass"),
    ("zip_password_to_folder", "archives/sample_password.zip", "zip", "folder", {"password": "pass1234"}, "pass"),
    # 6. 3D 模型、电子书、字体、专业数据 (model3d + ebook + font + pro_data)
    ("obj_to_stl", "pro/sample.obj", "obj", "stl", {}, "pass"),
    ("obj_to_glb", "pro/sample.obj", "obj", "glb", {}, "pass"),
    ("obj_to_ply", "pro/sample.obj", "obj", "ply", {}, "pass"),
    ("glb_to_obj", "pro/sample.glb", "glb", "obj", {}, "pass"),
    ("stl_to_glb", "pro/sample.stl", "stl", "glb", {}, "pass"),
    ("epub_to_html", "pro/sample.epub", "epub", "html", {}, "pass"),
    ("epub_to_txt", "pro/sample.epub", "epub", "txt", {}, "pass"),
    ("epub_to_docx", "pro/sample.epub", "epub", "docx", {}, "pass"),
    ("ttf_to_woff", "pro/sample.ttf", "ttf", "woff", {}, "pass"),
    ("ttf_to_woff2", "pro/sample.ttf", "ttf", "woff2", {}, "pass"),
    ("json_to_yaml", "pro/sample.json", "json", "yaml", {}, "pass"),
    ("json_to_xml", "pro/sample.json", "json", "xml", {}, "pass"),
    ("json_to_parquet", "pro/sample.json", "json", "parquet", {}, "pass"),
    ("json_to_sqlite", "pro/sample.json", "json", "sqlite", {}, "pass"),
    ("parquet_to_csv", "pro/sample.parquet", "parquet", "csv", {}, "pass"),
    ("sqlite_to_json", "pro/sample.sqlite", "sqlite", "json", {}, "pass"),
    ("yaml_to_json", "pro/sample.yaml", "yaml", "json", {}, "pass"),
    # 7. 中文路径与特殊字符边界
    ("edge_zh_txt_to_pdf", "edge/中文测试_报告.txt", "txt", "pdf", {}, "pass"),
    ("edge_zh_png_to_webp", "edge/中文图片_样本.png", "png", "webp", {}, "pass"),
    ("edge_special_png_to_jpg", "edge/sample (v2) [test] #1.png", "png", "jpg", {}, "pass"),
    # 8. 负向安全/损坏/缺失依赖验证（必须诚实拦截，绝不伪造成功）
    ("neg_empty_png", "edge/empty_0bytes.png", "png", "jpg", {}, "expected_fail"),
    ("neg_corrupt_jpg", "edge/corrupt_fake.jpg", "jpg", "png", {}, "expected_fail"),
    ("neg_corrupt_zip", "archives/sample_corrupt.zip", "zip", "folder", {}, "expected_fail"),
    ("neg_zipslip_security", "archives/sample_zipslip.zip", "zip", "folder", {}, "expected_fail"),
    ("neg_unsupported_wav_to_stl", "media/sample.wav", "wav", "stl", {}, "expected_fail"),
    ("neg_missing_blender_fbx", "pro/sample.obj", "obj", "fbx", {}, "expected_fail"),
    ("neg_missing_calibre_mobi", "pro/sample.epub", "epub", "mobi", {}, "expected_fail"),
]


def run_full_matrix(output_root: Path) -> dict[str, Any]:
    if not (SAMPLES / "pro" / "sample.ttf").exists():
        from fixtures.sample_builder import build_all_samples
        build_all_samples(SAMPLES)
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    dispatcher = ConversionDispatcher(reg)
    evaluator = ConversionQualityEvaluator()

    records: list[dict[str, Any]] = []
    for case_id, rel_path, sfmt, tfmt, opts, expected_outcome in MATRIX_CASES:
        src = SAMPLES / rel_path
        case_out = output_root / case_id
        case_out.mkdir(parents=True, exist_ok=True)
        t0 = time.perf_counter()

        entry: dict[str, Any] = {
            "case_id": case_id,
            "source_file": rel_path,
            "source_format": sfmt,
            "target_format": tfmt,
            "expected_outcome": expected_outcome,
            "engine_chain": [],
            "status": "failed",
            "elapsed_seconds": 0.0,
            "input_size_bytes": src.stat().st_size if src.exists() else 0,
            "output_size_bytes": 0,
            "quality_status": "not_run",
            "quality_score": 0.0,
            "quality_metrics": {},
            "attribute_losses": [],
            "warnings": [],
            "error_code": "",
            "error_message": "",
        }

        try:
            req = ConversionRequest(
                input_path=src,
                source_format=sfmt,
                target_format=tfmt,
                output_dir=case_out,
                options=dict(opts),
            )
            res = dispatcher.convert(req)
            elapsed = round(time.perf_counter() - t0, 4)
            entry["engine_chain"] = list(res.plugin_chain)
            entry["elapsed_seconds"] = elapsed
            entry["output_size_bytes"] = res.output_size_bytes
            entry["warnings"] = list(res.warnings)

            if res.primary_output is not None:
                qr = evaluator.evaluate(src, res.primary_output, sfmt, tfmt, elapsed_seconds=elapsed)
                entry["quality_status"] = qr.status
                entry["quality_score"] = qr.score
                entry["quality_metrics"] = qr.domain_metrics
                entry["attribute_losses"] = qr.attribute_losses
                entry["warnings"].extend(qr.warnings)
                if qr.status == "failed":
                    entry["status"] = "failed"
                    entry["error_code"] = "OUTPUT_VALIDATION_FAILED"
                    entry["error_message"] = "; ".join(qr.failures)
                elif qr.status == "partial":
                    entry["status"] = "partial"
                else:
                    entry["status"] = "passed"
            else:
                entry["status"] = "failed"
                entry["error_code"] = "OUTPUT_VALIDATION_FAILED"
                entry["error_message"] = "转换返回空输出列表"
        except Exception as exc:
            elapsed = round(time.perf_counter() - t0, 4)
            diag = diagnose_exception(exc, input_path=src, source_format=sfmt, target_format=tfmt)
            entry["elapsed_seconds"] = elapsed
            entry["error_code"] = diag.error_code
            entry["error_message"] = diag.key_message
            entry["status"] = "expected_blocked" if expected_outcome == "expected_fail" else "failed"

        records.append(entry)

    # 统计口径严格区分正向实测组合与负向拦截测试，绝不将未测组合计入通过率
    positive = [r for r in records if r["expected_outcome"] == "pass"]
    negative = [r for r in records if r["expected_outcome"] == "expected_fail"]

    pos_passed = sum(1 for r in positive if r["status"] == "passed")
    pos_partial = sum(1 for r in positive if r["status"] == "partial")
    pos_failed = sum(1 for r in positive if r["status"] == "failed")
    neg_blocked = sum(1 for r in negative if r["status"] == "expected_blocked")

    tested_formats = sorted({r["source_format"] for r in positive} | {r["target_format"] for r in positive})
    avg_time = round(sum(r["elapsed_seconds"] for r in positive) / len(positive), 4) if positive else 0.0
    quality_passed = sum(1 for r in positive if r["quality_status"] == "passed")

    # 按引擎统计失败率
    engine_stats: dict[str, dict[str, Any]] = {}
    for r in positive:
        eng = r["engine_chain"][0] if r["engine_chain"] else "unrouted"
        st = engine_stats.setdefault(eng, {"total": 0, "passed": 0, "partial": 0, "failed": 0})
        st["total"] += 1
        if r["status"] == "passed":
            st["passed"] += 1
        elif r["status"] == "partial":
            st["partial"] += 1
        else:
            st["failed"] += 1
    for st in engine_stats.values():
        st["pass_rate_pct"] = round(st["passed"] / st["total"] * 100.0, 2) if st["total"] else 0.0
        st["fail_rate_pct"] = round(st["failed"] / st["total"] * 100.0, 2) if st["total"] else 0.0

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "statistics_definition": "正向通过率 = 正向实测完全通过组合数 / 正向实测总组合数（不含未测组合与负向预期拦截用例）；负向拦截率单独统计。",
        "tested_format_count": len(tested_formats),
        "tested_formats": tested_formats,
        "positive_total": len(positive),
        "positive_passed": pos_passed,
        "positive_partial": pos_partial,
        "positive_failed": pos_failed,
        "positive_pass_rate_pct": round(pos_passed / len(positive) * 100.0, 2) if positive else 0.0,
        "quality_pass_rate_pct": round(quality_passed / len(positive) * 100.0, 2) if positive else 0.0,
        "avg_elapsed_seconds": avg_time,
        "negative_total": len(negative),
        "negative_blocked": neg_blocked,
        "negative_block_rate_pct": round(neg_blocked / len(negative) * 100.0, 2) if negative else 0.0,
        "engine_stats": engine_stats,
        "records": records,
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "matrix_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


def test_full_conversion_matrix_and_quality(tmp_path: Path) -> None:
    summary = run_full_matrix(tmp_path)
    failed_pos = [
        f"{r['case_id']} ({r['source_format']}->{r['target_format']}): [{r['error_code']}] {r['error_message']}"
        for r in summary["records"]
        if r["expected_outcome"] == "pass" and r["status"] == "failed"
    ]
    failed_neg = [
        f"{r['case_id']}: expected_fail but got {r['status']}"
        for r in summary["records"]
        if r["expected_outcome"] == "expected_fail" and r["status"] != "expected_blocked"
    ]
    assert not failed_neg, f"负向安全/异常拦截未生效：{failed_neg}"
    assert not failed_pos, f"正向转换矩阵存在失败项：{failed_pos}"
    assert summary["positive_total"] >= 70
    assert summary["positive_pass_rate_pct"] >= 95.0
