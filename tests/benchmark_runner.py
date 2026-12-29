"""真实性能基准测试脚本：覆盖小/中/大文件、音视频、办公、3D、结构化数据与并发批量场景，输出 tests/reports/benchmark_results.json。"""

from __future__ import annotations

import json
import os
import platform
import resource
import tempfile
import time
import tracemalloc
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins import register_builtin_plugins

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAMPLES = PROJECT_ROOT / "tests" / "samples"
REPORTS_DIR = PROJECT_ROOT / "tests" / "reports"


def _create_synthetic_png(path: Path, width: int, height: int) -> None:
    img = Image.new("RGB", (width, height), (240, 245, 255))
    draw = ImageDraw.Draw(img)
    step = max(32, width // 20)
    for x in range(0, width, step):
        draw.rectangle([x, 0, x + step // 2, height // 2], fill=((x * 3) % 255, 120, 200))
    draw.ellipse([width // 8, height // 3, width // 2, height - height // 8], fill=(220, 70, 50))
    img.save(path, format="PNG")


def _measure_single(
    dispatcher: ConversionDispatcher,
    name: str,
    input_path: Path,
    source_format: str,
    target_format: str,
    out_dir: Path,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tracemalloc.start()
    t0 = time.perf_counter()
    res = dispatcher.convert(
        ConversionRequest(
            input_path=input_path,
            source_format=source_format,
            target_format=target_format,
            output_dir=out_dir,
            options=options or {},
        )
    )
    elapsed = time.perf_counter() - t0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    in_kb = round(res.input_size_bytes / 1024.0, 2)
    out_kb = round(res.output_size_bytes / 1024.0, 2)
    speed_mb_s = round((res.input_size_bytes / (1024 * 1024)) / max(elapsed, 1e-6), 3)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)

    return {
        "scenario": name,
        "source_format": source_format,
        "target_format": target_format,
        "engine": res.plugin_chain[0] if res.plugin_chain else "unknown",
        "input_size_kb": in_kb,
        "output_size_kb": out_kb,
        "elapsed_seconds": round(elapsed, 4),
        "peak_python_mem_mb": round(peak_bytes / (1024 * 1024), 2),
        "process_peak_rss_mb": rss_mb,
        "throughput_mb_s": speed_mb_s,
        "status": "passed" if res.success else "failed",
    }


def run_benchmarks() -> dict[str, Any]:
    reg = PluginRegistry()
    register_builtin_plugins(reg)
    dispatcher = ConversionDispatcher(reg)

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="uc_bench_") as tmp:
        tmp_dir = Path(tmp)
        med_png = tmp_dir / "medium_1080p.png"
        large_png = tmp_dir / "large_4k.png"
        big_json = tmp_dir / "rows_5000.json"
        _create_synthetic_png(med_png, 1920, 1080)
        _create_synthetic_png(large_png, 3840, 2160)
        big_json.write_text(
            json.dumps([{"id": i, "name": f"item_{i}", "val": round(i * 0.123, 3)} for i in range(5000)]),
            encoding="utf-8",
        )

        # Single-file scenarios
        results.append(_measure_single(dispatcher, "小图 PNG→WEBP (240×160)", SAMPLES / "images" / "sample_alpha.png", "png", "webp", tmp_dir / "b1"))
        results.append(_measure_single(dispatcher, "中图 PNG→JPG (1920×1080)", med_png, "png", "jpg", tmp_dir / "b2", {"quality": 88}))
        results.append(_measure_single(dispatcher, "大图 PNG→WEBP (3840×2160 4K)", large_png, "png", "webp", tmp_dir / "b3", {"quality": 85}))
        results.append(_measure_single(dispatcher, "办公 DOCX→PDF (LibreOffice)", SAMPLES / "office" / "sample.docx", "docx", "pdf", tmp_dir / "b4"))
        results.append(_measure_single(dispatcher, "多页 PDF→PNG (2页 150DPI)", SAMPLES / "pdf" / "sample_multipage.pdf", "pdf", "png", tmp_dir / "b5", {"dpi": 150}))
        results.append(_measure_single(dispatcher, "音频 WAV→MP3 (FFmpeg 1.5s)", SAMPLES / "media" / "sample.wav", "wav", "mp3", tmp_dir / "b6"))
        results.append(_measure_single(dispatcher, "音频 WAV→FLAC (FFmpeg 无损)", SAMPLES / "media" / "sample.wav", "wav", "flac", tmp_dir / "b7"))
        results.append(_measure_single(dispatcher, "视频 MP4→MKV (FFmpeg 320×240)", SAMPLES / "media" / "sample.mp4", "mp4", "mkv", tmp_dir / "b8"))
        results.append(_measure_single(dispatcher, "3D 模型 OBJ→GLB (trimesh)", SAMPLES / "pro" / "sample.obj", "obj", "glb", tmp_dir / "b9"))
        results.append(_measure_single(dispatcher, "结构化数据 5000行 JSON→Parquet", big_json, "json", "parquet", tmp_dir / "b10"))

        # Concurrent 20-file batch benchmark (4 workers)
        batch_in = tmp_dir / "batch_in"
        batch_out = tmp_dir / "batch_out"
        batch_in.mkdir()
        batch_out.mkdir()
        batch_files = []
        src_bytes = (SAMPLES / "images" / "sample_alpha.png").read_bytes()
        for i in range(20):
            f = batch_in / f"img_{i:02d}.png"
            f.write_bytes(src_bytes)
            batch_files.append(f)

        tm = TaskManager(dispatcher, max_workers=4)
        tracemalloc.start()
        t0 = time.perf_counter()
        reqs = [ConversionRequest(input_path=f, target_format="webp", output_dir=batch_out) for f in batch_files]
        tm.submit_batch(reqs)
        tm.wait_for_all(timeout=60)
        batch_elapsed = time.perf_counter() - t0
        _, batch_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        stats = tm.get_stats()
        tm.shutdown(wait=True)

        total_in_kb = round(len(src_bytes) * 20 / 1024.0, 2)
        total_out_kb = round(sum(p.stat().st_size for p in batch_out.glob("*.webp")) / 1024.0, 2)
        results.append({
            "scenario": "并发批量 20×PNG→WEBP (4线程)",
            "source_format": "png",
            "target_format": "webp",
            "engine": "pillow_image (4 workers)",
            "input_size_kb": total_in_kb,
            "output_size_kb": total_out_kb,
            "elapsed_seconds": round(batch_elapsed, 4),
            "peak_python_mem_mb": round(batch_peak / (1024 * 1024), 2),
            "process_peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
            "throughput_mb_s": round((len(src_bytes) * 20 / (1024 * 1024)) / max(batch_elapsed, 1e-6), 3),
            "files_per_sec": round(20.0 / max(batch_elapsed, 1e-6), 2),
            "status": "passed" if stats["completed"] == 20 else "failed",
        })

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "environment": {
            "os": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "cpu_count": os.cpu_count() or 1,
        },
        "benchmarks": results,
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "benchmark_results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return payload


if __name__ == "__main__":
    data = run_benchmarks()
    for row in data["benchmarks"]:
        print(f"{row['scenario']}: {row['elapsed_seconds']}s | peak_py={row['peak_python_mem_mb']}MB | {row['status']}")
