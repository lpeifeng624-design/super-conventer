"""工作流 DAG 执行引擎：真实调用 ConversionDispatcher、SmartFileInspector 与 ArchiveOrganizer，支持分支路由、三种错误处理模式、安全取消与步骤级日志。"""

from __future__ import annotations

import fnmatch
import json
import shutil
import tempfile
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest
from universal_converter.services.archive_organizer import ArchiveOrganizer
from universal_converter.services.smart_inspector import SmartFileInspector, SmartFileProfile
from universal_converter.workflow.schema import (
    NODE_TYPE_SPECS,
    WorkflowDefinition,
    WorkflowNode,
    validate_workflow,
)


@dataclass
class WorkflowFileToken:
    """在工作流节点之间流转的文件令牌。"""

    current_path: Path
    original_path: Path
    profile: SmartFileProfile | None = None
    last_success: bool = True
    last_error: str = ""


@dataclass
class WorkflowStepLog:
    """单个节点的执行日志。"""

    node_id: str
    node_type: str
    title: str
    status: str  # "completed" | "partial" | "failed" | "skipped" | "cancelled"
    input_count: int
    output_count: int
    failed_count: int = 0
    duration_sec: float = 0.0
    messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WorkflowRunResult:
    """一次完整工作流运行的汇总结果。"""

    workflow_id: str
    workflow_name: str
    status: str  # "completed" | "partial" | "failed" | "cancelled" | "invalid"
    elapsed_sec: float
    total_input_files: int = 0
    total_output_files: int = 0
    failed_files: int = 0
    output_paths: list[str] = field(default_factory=list)
    report_path: str = ""
    validation_errors: list[str] = field(default_factory=list)
    step_logs: list[WorkflowStepLog] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _safe_dest_file(dest_dir: Path, filename: str) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    idx = 1
    while True:
        alt = dest_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


class WorkflowEngine:
    """DAG 工作流真实执行引擎。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        inspector: SmartFileInspector | None = None,
        organizer: ArchiveOrganizer | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._inspector = inspector or SmartFileInspector()
        self._organizer = organizer or ArchiveOrganizer(self._inspector)

    def run(
        self,
        workflow: WorkflowDefinition,
        *,
        runtime_overrides: dict[str, dict[str, Any]] | None = None,
        cancel_event: threading.Event | None = None,
        step_callback: Callable[[WorkflowStepLog], None] | None = None,
    ) -> WorkflowRunResult:
        """按拓扑顺序执行工作流，返回全量步骤日志与输出清单。"""
        t0 = time.perf_counter()
        val_errors = validate_workflow(workflow)
        if val_errors:
            return WorkflowRunResult(
                workflow_id=workflow.workflow_id,
                workflow_name=workflow.name,
                status="invalid",
                elapsed_sec=round(time.perf_counter() - t0, 4),
                validation_errors=val_errors,
            )

        overrides = runtime_overrides or {}
        node_map = {n.node_id: n for n in workflow.nodes}

        # 构建拓扑顺序
        in_deg: dict[str, int] = {nid: 0 for nid in node_map}
        out_edges: dict[str, list[Any]] = {nid: [] for nid in node_map}
        for edge in workflow.edges:
            out_edges[edge.source_id].append(edge)
            in_deg[edge.target_id] += 1

        queue = deque([nid for nid, d in in_deg.items() if d == 0])
        topo_order: list[str] = []
        while queue:
            cur = queue.popleft()
            topo_order.append(cur)
            for edge in out_edges[cur]:
                in_deg[edge.target_id] -= 1
                if in_deg[edge.target_id] == 0:
                    queue.append(edge.target_id)

        # 每个节点收到的输入文件令牌列表
        node_inputs: dict[str, list[WorkflowFileToken]] = {nid: [] for nid in node_map}
        step_logs: list[WorkflowStepLog] = []
        collected_outputs: list[str] = []
        report_path = ""
        total_inputs = 0
        total_failed = 0
        aborted = False
        cancelled = False

        with tempfile.TemporaryDirectory(prefix="uc_wf_") as stage_root_str:
            stage_root = Path(stage_root_str)

            for nid in topo_order:
                node = node_map[nid]
                params = {**node.params, **overrides.get(nid, {})}

                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    log = WorkflowStepLog(
                        node_id=nid,
                        node_type=node.node_type,
                        title=node.title,
                        status="cancelled",
                        input_count=len(node_inputs[nid]),
                        output_count=0,
                        messages=["工作流已被用户取消"],
                    )
                    step_logs.append(log)
                    if step_callback:
                        step_callback(log)
                    break

                if aborted:
                    log = WorkflowStepLog(
                        node_id=nid,
                        node_type=node.node_type,
                        title=node.title,
                        status="skipped",
                        input_count=len(node_inputs[nid]),
                        output_count=0,
                        messages=["上游节点触发中断策略（abort），已跳过"],
                    )
                    step_logs.append(log)
                    if step_callback:
                        step_callback(log)
                    continue

                step_t0 = time.perf_counter()
                tokens_in = node_inputs[nid]
                port_outputs: dict[str, list[WorkflowFileToken]] = {}
                msgs: list[str] = []
                step_failed = 0

                try:
                    group = NODE_TYPE_SPECS[node.node_type]["group"]
                    if group == "input":
                        out_tokens = self._exec_input(node, params, msgs)
                        total_inputs += len(out_tokens)
                        port_outputs["out"] = out_tokens
                    elif group == "identify":
                        out_tokens = self._exec_identify(tokens_in, msgs)
                        port_outputs["out"] = out_tokens
                    elif group == "condition":
                        t_list, f_list = self._exec_condition(node, params, tokens_in, msgs)
                        port_outputs["true"] = t_list
                        port_outputs["false"] = f_list
                    elif group == "process":
                        out_tokens, step_failed = self._exec_process(
                            node=node,
                            params=params,
                            tokens=tokens_in,
                            stage_dir=stage_root / nid,
                            on_error=workflow.on_error,
                            cancel_event=cancel_event,
                            msgs=msgs,
                        )
                        port_outputs["out"] = out_tokens
                    elif group == "output":
                        out_tokens, step_failed, maybe_report = self._exec_output(
                            node=node,
                            params=params,
                            tokens=tokens_in,
                            workflow_name=workflow.name,
                            step_logs=step_logs,
                            msgs=msgs,
                        )
                        if maybe_report:
                            report_path = maybe_report
                        else:
                            for tk in out_tokens:
                                collected_outputs.append(str(tk.current_path))
                        port_outputs["out"] = out_tokens
                except Exception as exc:
                    step_failed += max(1, len(tokens_in))
                    msgs.append(f"节点执行异常：{exc}")

                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True

                total_failed += step_failed
                out_count = sum(len(v) for v in port_outputs.values())
                if cancelled:
                    st = "cancelled"
                elif step_failed > 0 and out_count == 0:
                    st = "failed"
                elif step_failed > 0:
                    st = "partial"
                else:
                    st = "completed"

                log = WorkflowStepLog(
                    node_id=nid,
                    node_type=node.node_type,
                    title=node.title,
                    status=st,
                    input_count=len(tokens_in),
                    output_count=out_count,
                    failed_count=step_failed,
                    duration_sec=round(time.perf_counter() - step_t0, 4),
                    messages=msgs,
                )
                step_logs.append(log)
                if step_callback:
                    step_callback(log)

                if step_failed > 0 and workflow.on_error == "abort":
                    aborted = True
                    continue

                # 将输出令牌分发到下游节点
                for edge in out_edges[nid]:
                    routed = port_outputs.get(edge.source_port, [])
                    if routed:
                        node_inputs[edge.target_id].extend(routed)

        if cancelled:
            final_status = "cancelled"
        elif aborted or (total_failed > 0 and not collected_outputs and not report_path):
            final_status = "failed"
        elif total_failed > 0:
            final_status = "partial"
        else:
            final_status = "completed"

        return WorkflowRunResult(
            workflow_id=workflow.workflow_id,
            workflow_name=workflow.name,
            status=final_status,
            elapsed_sec=round(time.perf_counter() - t0, 4),
            total_input_files=total_inputs,
            total_output_files=len(collected_outputs),
            failed_files=total_failed,
            output_paths=collected_outputs,
            report_path=report_path,
            step_logs=step_logs,
        )

    def _exec_input(self, node: WorkflowNode, params: dict[str, Any], msgs: list[str]) -> list[WorkflowFileToken]:
        paths: list[Path] = []
        if node.node_type == "input_files":
            for raw in params.get("files", []):
                p = Path(raw).expanduser().resolve()
                if p.exists() and p.is_file():
                    paths.append(p)
        elif node.node_type in ("input_folder", "input_recursive"):
            folder_raw = params.get("folder", "")
            if folder_raw:
                folder = Path(folder_raw).expanduser().resolve()
                if folder.exists() and folder.is_dir():
                    it = folder.rglob("*") if node.node_type == "input_recursive" else folder.glob("*")
                    for p in sorted(it):
                        if p.is_file():
                            paths.append(p)
        msgs.append(f"采集到 {len(paths)} 个输入文件")
        return [WorkflowFileToken(current_path=p, original_path=p) for p in paths]

    def _exec_identify(self, tokens: list[WorkflowFileToken], msgs: list[str]) -> list[WorkflowFileToken]:
        out: list[WorkflowFileToken] = []
        for tk in tokens:
            try:
                tk.profile = self._inspector.inspect(tk.current_path)
            except Exception as exc:
                tk.last_success = False
                tk.last_error = str(exc)
            out.append(tk)
        msgs.append(f"完成 {len(out)} 个文件的多维度智能识别")
        return out

    def _exec_condition(
        self,
        node: WorkflowNode,
        params: dict[str, Any],
        tokens: list[WorkflowFileToken],
        msgs: list[str],
    ) -> tuple[list[WorkflowFileToken], list[WorkflowFileToken]]:
        true_list: list[WorkflowFileToken] = []
        false_list: list[WorkflowFileToken] = []

        for tk in tokens:
            if tk.profile is None:
                try:
                    tk.profile = self._inspector.inspect(tk.current_path)
                except Exception:
                    pass

            matched = False
            if node.node_type == "condition_ext":
                exts = {str(e).lower().lstrip(".") for e in params.get("extensions", [])}
                ext = tk.current_path.suffix.lower().lstrip(".")
                det = tk.profile.detected_format if tk.profile else ext
                matched = (ext in exts) or (det in exts)
            elif node.node_type == "condition_size":
                size = tk.current_path.stat().st_size if tk.current_path.exists() else 0
                min_b = params.get("min_bytes")
                max_b = params.get("max_bytes")
                matched = (min_b is None or size >= int(min_b)) and (max_b is None or size <= int(max_b))
            elif node.node_type == "condition_category":
                cats = set(params.get("categories", []))
                cat = tk.profile.smart_category if tk.profile else "未知文件"
                matched = cat in cats
            elif node.node_type == "condition_name":
                pat = str(params.get("pattern", "*"))
                matched = fnmatch.fnmatch(tk.current_path.name.lower(), pat.lower())
            elif node.node_type == "condition_result":
                expect_success = bool(params.get("expect_success", True))
                matched = (tk.last_success is expect_success)

            if matched:
                true_list.append(tk)
            else:
                false_list.append(tk)

        msgs.append(f"条件分流：匹配 {len(true_list)} 个，未匹配 {len(false_list)} 个")
        return true_list, false_list

    def _exec_process(
        self,
        *,
        node: WorkflowNode,
        params: dict[str, Any],
        tokens: list[WorkflowFileToken],
        stage_dir: Path,
        on_error: str,
        cancel_event: threading.Event | None,
        msgs: list[str],
    ) -> tuple[list[WorkflowFileToken], int]:
        stage_dir.mkdir(parents=True, exist_ok=True)
        out: list[WorkflowFileToken] = []
        failed = 0

        # 特殊处理节点：批量重命名
        if node.node_type == "process_rename":
            prefix = str(params.get("prefix", ""))
            suffix_str = str(params.get("suffix", ""))
            for idx, tk in enumerate(tokens, start=1):
                new_name = f"{prefix}{tk.current_path.stem}{suffix_str}{tk.current_path.suffix}"
                dest = _safe_dest_file(stage_dir, new_name)
                shutil.copy2(tk.current_path, dest)
                out.append(WorkflowFileToken(current_path=dest, original_path=tk.original_path, profile=tk.profile))
            msgs.append(f"已按规则重命名 {len(out)} 个文件")
            return out, 0

        # 特殊处理节点：批量打包压缩
        if node.node_type == "process_archive_pack":
            if not tokens:
                return [], 0
            archive_fmt = str(params.get("target_format", "zip")).lower()
            pack_src = stage_dir / "pack_bundle"
            pack_src.mkdir(parents=True, exist_ok=True)
            for tk in tokens:
                shutil.copy2(tk.current_path, _safe_dest_file(pack_src, tk.current_path.name))
            req = ConversionRequest(
                input_path=pack_src,
                output_dir=stage_dir,
                target_format=archive_fmt,
                options=dict(params.get("options", {})),
            )
            res = self._dispatcher.convert(req, cancel_event=cancel_event)
            if res.success and res.output_files:
                out.append(WorkflowFileToken(current_path=res.output_files[0], original_path=pack_src))
                msgs.append(f"打包生成 {res.output_files[0].name}")
                return out, 0
            msgs.append(f"打包失败：{res.error_message}")
            return [], len(tokens)

        # 特殊处理节点：安全解压压缩包（输出解压后的所有文件供下游分类归档）
        if node.node_type == "process_archive_extract":
            for tk in tokens:
                if cancel_event is not None and cancel_event.is_set():
                    break
                try:
                    req = ConversionRequest(
                        input_path=tk.current_path,
                        output_dir=stage_dir,
                        target_format="folder",
                        options=dict(params.get("options", {})),
                    )
                    res = self._dispatcher.convert(req, cancel_event=cancel_event)
                    if res.success and res.output_files:
                        extracted_root = res.output_files[0]
                        if extracted_root.is_dir():
                            for child in sorted(extracted_root.rglob("*")):
                                if child.is_file():
                                    out.append(WorkflowFileToken(current_path=child, original_path=tk.original_path))
                        elif extracted_root.is_file():
                            out.append(WorkflowFileToken(current_path=extracted_root, original_path=tk.original_path))
                    else:
                        failed += 1
                        msgs.append(f"解压失败 {tk.current_path.name}：{res.error_message}")
                        if on_error == "abort":
                            break
                except Exception as exc:
                    failed += 1
                    msgs.append(f"解压异常 {tk.current_path.name}：{exc}")
                    if on_error == "abort":
                        break
            msgs.append(f"安全解压产出 {len(out)} 个文件，失败 {failed} 个")
            return out, failed

        # 通用格式转换节点：process_image / process_pdf / process_document / process_audio / process_video / process_data
        target_format = str(params.get("target_format", "")).strip().lower()
        options = dict(params.get("options", {}))
        if not target_format:
            msgs.append("处理节点缺少 target_format 参数")
            return [], len(tokens)

        for tk in tokens:
            if cancel_event is not None and cancel_event.is_set():
                break
            try:
                req = ConversionRequest(
                    input_path=tk.current_path,
                    output_dir=stage_dir,
                    target_format=target_format,
                    options=options,
                    conflict_policy="rename",
                )
                res = self._dispatcher.convert(req, cancel_event=cancel_event)
                if res.success and res.output_files:
                    for out_file in res.output_files:
                        out.append(
                            WorkflowFileToken(
                                current_path=out_file,
                                original_path=tk.original_path,
                                last_success=True,
                            )
                        )
                else:
                    failed += 1
                    tk.last_success = False
                    tk.last_error = res.error_message or "转换失败"
                    msgs.append(f"转换失败 {tk.current_path.name} -> {target_format}：{tk.last_error}")
                    if on_error == "abort":
                        break
            except Exception as exc:
                failed += 1
                tk.last_success = False
                tk.last_error = str(exc)
                msgs.append(f"转换异常 {tk.current_path.name}：{exc}")
                if on_error == "abort":
                    break

        msgs.append(f"转换完成：成功产出 {len(out)} 个文件，失败 {failed} 个")
        return out, failed

    def _exec_output(
        self,
        *,
        node: WorkflowNode,
        params: dict[str, Any],
        tokens: list[WorkflowFileToken],
        workflow_name: str,
        step_logs: list[WorkflowStepLog],
        msgs: list[str],
    ) -> tuple[list[WorkflowFileToken], int, str]:
        if node.node_type == "output_report":
            out_dir = Path(params.get("output_dir", ".")).expanduser().resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            rep_file = _safe_dest_file(out_dir, params.get("report_name", "workflow_report.json"))
            payload = {
                "workflow_name": workflow_name,
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "output_count": len(tokens),
                "outputs": [str(t.current_path) for t in tokens],
                "steps": [s.to_dict() for s in step_logs],
            }
            rep_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            msgs.append(f"已生成执行报告：{rep_file.name}")
            return tokens, 0, str(rep_file)

        out_dir_raw = params.get("output_dir", "")
        if not out_dir_raw:
            msgs.append("输出节点缺少 output_dir 参数")
            return [], len(tokens), ""
        out_dir = Path(out_dir_raw).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        if node.node_type == "output_dir":
            out: list[WorkflowFileToken] = []
            for tk in tokens:
                dest = _safe_dest_file(out_dir, tk.current_path.name)
                shutil.copy2(tk.current_path, dest)
                out.append(WorkflowFileToken(current_path=dest, original_path=tk.original_path, profile=tk.profile))
            msgs.append(f"已保存 {len(out)} 个文件至 {out_dir}")
            return out, 0, ""

        # output_categorize / output_date_dir 统一复用安全归档器（默认复制，不覆盖）
        mode = "by_category" if node.node_type == "output_categorize" else "by_date"
        batch_log = self._organizer.organize(
            [tk.current_path for tk in tokens],
            out_dir,
            mode=mode,
            operation="copy",
            workflow_name=workflow_name,
        )
        out = [
            WorkflowFileToken(current_path=Path(e.dest_path), original_path=Path(e.source_path))
            for e in batch_log.entries
            if e.status == "completed" and e.dest_path
        ]
        msgs.append(f"安全归档（{mode}）：成功 {batch_log.completed_count} 个，失败 {batch_log.failed_count} 个")
        return out, batch_log.failed_count, ""
