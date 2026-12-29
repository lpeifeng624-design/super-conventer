"""测试报告与失败诊断中心服务：聚合真实矩阵测试、性能基准、压力测试与运行时失败诊断，支持多维度筛选与 HTML/CSV/JSON 导出。"""

from __future__ import annotations

import csv
import html
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from universal_converter.core.diagnostics import FailureDiagnosis
from universal_converter.core.task_manager import TaskManager


class ReportCenterService:
    """加载并导出真实测试报告与结构化失败诊断记录。"""

    def __init__(
        self,
        reports_dir: Path | None = None,
        task_manager: TaskManager | None = None,
    ) -> None:
        if reports_dir is None:
            # 默认定位项目根目录下 tests/reports
            reports_dir = Path(__file__).resolve().parents[3] / "tests" / "reports"
        self._reports_dir = Path(reports_dir)
        self._task_manager = task_manager

    @property
    def reports_dir(self) -> Path:
        return self._reports_dir

    def _load_json(self, filename: str) -> dict[str, Any]:
        p = self._reports_dir / filename
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def get_matrix_report(self) -> dict[str, Any]:
        return self._load_json("matrix_results.json")

    def get_benchmark_report(self) -> dict[str, Any]:
        return self._load_json("benchmark_results.json")

    def get_stress_report(self) -> dict[str, Any]:
        return self._load_json("stress_results.json")

    def get_summary_metrics(self) -> dict[str, Any]:
        """返回报告中心顶栏核心统计指标（仅统计真实执行过的数据，绝不计入未测组合）。"""
        matrix = self.get_matrix_report()
        return {
            "generated_at": matrix.get("generated_at", "尚未运行"),
            "tested_format_count": int(matrix.get("tested_format_count", 0)),
            "positive_total": int(matrix.get("positive_total", 0)),
            "positive_passed": int(matrix.get("positive_passed", 0)),
            "positive_partial": int(matrix.get("positive_partial", 0)),
            "positive_failed": int(matrix.get("positive_failed", 0)),
            "positive_pass_rate_pct": float(matrix.get("positive_pass_rate_pct", 0.0)),
            "quality_pass_rate_pct": float(matrix.get("quality_pass_rate_pct", 0.0)),
            "avg_elapsed_seconds": float(matrix.get("avg_elapsed_seconds", 0.0)),
            "negative_total": int(matrix.get("negative_total", 0)),
            "negative_blocked": int(matrix.get("negative_blocked", 0)),
            "negative_block_rate_pct": float(matrix.get("negative_block_rate_pct", 0.0)),
            "engine_stats": matrix.get("engine_stats", {}),
        }

    def filter_matrix_records(
        self,
        *,
        format_query: str = "",
        engine_id: str = "",
        status: str = "",
    ) -> list[dict[str, Any]]:
        records = self.get_matrix_report().get("records", [])
        fq = format_query.strip().lower()
        eng = engine_id.strip().lower()
        st = status.strip().lower()
        filtered: list[dict[str, Any]] = []
        for r in records:
            if fq and fq not in r.get("source_format", "").lower() and fq not in r.get("target_format", "").lower():
                continue
            chain = [c.lower() for c in r.get("engine_chain", [])]
            if eng and eng != "all" and eng not in chain:
                continue
            if st and st != "all" and r.get("status", "").lower() != st:
                continue
            filtered.append(r)
        return filtered

    def list_failure_diagnostics(self) -> list[dict[str, Any]]:
        """汇总实时任务管理器失败诊断 + 矩阵测试中的失败/预期拦截诊断记录。"""
        items: list[dict[str, Any]] = []
        if self._task_manager is not None:
            for d in self._task_manager.list_diagnostics():
                items.append(d.to_dict() if isinstance(d, FailureDiagnosis) else dict(d))
        for r in self.get_matrix_report().get("records", []):
            if r.get("error_code"):
                items.append({
                    "error_code": r["error_code"],
                    "category_zh": "预期负向拦截" if r.get("status") == "expected_blocked" else "矩阵测试失败",
                    "engine_id": r["engine_chain"][0] if r.get("engine_chain") else "dispatcher",
                    "source_format": r.get("source_format", ""),
                    "target_format": r.get("target_format", ""),
                    "input_path": r.get("source_file", ""),
                    "key_message": r.get("error_message", ""),
                    "retryable": r.get("status") != "expected_blocked",
                    "user_suggestions": ["查看《失败诊断说明》或检查输入文件/外部引擎配置。"],
                    "timestamp": self.get_matrix_report().get("generated_at", ""),
                })
        return items

    def export_json(self, target_path: Path) -> Path:
        payload = {
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "summary": self.get_summary_metrics(),
            "matrix": self.get_matrix_report(),
            "benchmarks": self.get_benchmark_report(),
            "stress": self.get_stress_report(),
            "diagnostics": self.list_failure_diagnostics(),
        }
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return target_path

    def export_csv(self, target_path: Path) -> Path:
        records = self.get_matrix_report().get("records", [])
        target_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "case_id", "source_format", "target_format", "engine", "status",
            "quality_status", "quality_score", "elapsed_seconds",
            "input_size_bytes", "output_size_bytes", "error_code", "error_message",
        ]
        with target_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for r in records:
                writer.writerow({
                    "case_id": r.get("case_id", ""),
                    "source_format": r.get("source_format", ""),
                    "target_format": r.get("target_format", ""),
                    "engine": ",".join(r.get("engine_chain", [])),
                    "status": r.get("status", ""),
                    "quality_status": r.get("quality_status", ""),
                    "quality_score": r.get("quality_score", 0.0),
                    "elapsed_seconds": r.get("elapsed_seconds", 0.0),
                    "input_size_bytes": r.get("input_size_bytes", 0),
                    "output_size_bytes": r.get("output_size_bytes", 0),
                    "error_code": r.get("error_code", ""),
                    "error_message": r.get("error_message", ""),
                })
        return target_path

    def export_html(self, target_path: Path) -> Path:
        summary = self.get_summary_metrics()
        records = self.get_matrix_report().get("records", [])
        rows_html = []
        for r in records:
            eng = ", ".join(r.get("engine_chain", [])) or "dispatcher"
            rows_html.append(
                f"<tr><td>{html.escape(str(r.get('case_id', '')))}</td>"
                f"<td>{html.escape(str(r.get('source_format', '')).upper())} → {html.escape(str(r.get('target_format', '')).upper())}</td>"
                f"<td>{html.escape(eng)}</td>"
                f"<td>{html.escape(str(r.get('status', '')))}</td>"
                f"<td>{r.get('quality_score', 0.0)}</td>"
                f"<td>{r.get('elapsed_seconds', 0.0)}s</td>"
                f"<td>{html.escape(str(r.get('error_code', '')))}</td></tr>"
            )
        doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>Universal Converter 兼容性与质量测试报告</title>
<style>
body{{font-family:-apple-system,Segoe UI,Microsoft YaHei,sans-serif;margin:28px;color:#1e293b;background:#f8fafc}}
h1{{margin-bottom:6px}} .meta{{color:#64748b;margin-bottom:20px}}
.kpis{{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:20px}}
.kpi{{background:#fff;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px;min-width:140px}}
.kpi .v{{font-size:22px;font-weight:700;color:#0f172a}} .kpi .k{{font-size:12px;color:#64748b}}
table{{width:100%;border-collapse:collapse;background:#fff;border:1px solid #e2e8f0}}
th,td{{padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:13px}}
th{{background:#f1f5f9}}
</style></head><body>
<h1>Universal Converter 全格式兼容性与质量测试报告</h1>
<div class="meta">生成时间：{html.escape(str(summary['generated_at']))}</div>
<div class="kpis">
  <div class="kpi"><div class="v">{summary['tested_format_count']}</div><div class="k">实测格式数</div></div>
  <div class="kpi"><div class="v">{summary['positive_passed']}/{summary['positive_total']}</div><div class="k">正向组合通过</div></div>
  <div class="kpi"><div class="v">{summary['positive_pass_rate_pct']}%</div><div class="k">正向通过率</div></div>
  <div class="kpi"><div class="v">{summary['quality_pass_rate_pct']}%</div><div class="k">质量校验通过率</div></div>
  <div class="kpi"><div class="v">{summary['avg_elapsed_seconds']}s</div><div class="k">平均耗时</div></div>
  <div class="kpi"><div class="v">{summary['negative_blocked']}/{summary['negative_total']}</div><div class="k">负向安全拦截</div></div>
</div>
<table><thead><tr><th>用例 ID</th><th>转换组合</th><th>引擎</th><th>状态</th><th>质量分</th><th>耗时</th><th>诊断码</th></tr></thead>
<tbody>{''.join(rows_html)}</tbody></table></body></html>"""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(doc, encoding="utf-8")
        return target_path
