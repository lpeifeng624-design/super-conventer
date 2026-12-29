"""可版本化工作流数据结构、严格 DAG/端口连线校验、旧版本迁移与本地 JSON 持久化管理（绝不保存用户原始文件内容）。"""

from __future__ import annotations

import copy
import json
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"

# 节点类型规范表：group ∈ {"input", "identify", "condition", "process", "output"}
NODE_TYPE_SPECS: dict[str, dict[str, Any]] = {
    # 输入节点
    "input_files": {"label": "选择文件", "group": "input", "accepts_in": False, "ports_out": ["out"]},
    "input_folder": {"label": "选择文件夹", "group": "input", "accepts_in": False, "ports_out": ["out"]},
    "input_recursive": {"label": "递归扫描文件夹", "group": "input", "accepts_in": False, "ports_out": ["out"]},
    # 识别节点
    "identify_format": {"label": "智能识别格式与属性", "group": "identify", "accepts_in": True, "ports_out": ["out"]},
    # 条件节点
    "condition_ext": {"label": "条件：按扩展名", "group": "condition", "accepts_in": True, "ports_out": ["true", "false"]},
    "condition_size": {"label": "条件：按文件大小", "group": "condition", "accepts_in": True, "ports_out": ["true", "false"]},
    "condition_category": {"label": "条件：按文件类型", "group": "condition", "accepts_in": True, "ports_out": ["true", "false"]},
    "condition_name": {"label": "条件：按名称规则", "group": "condition", "accepts_in": True, "ports_out": ["true", "false"]},
    "condition_result": {"label": "条件：按转换结果", "group": "condition", "accepts_in": True, "ports_out": ["true", "false"]},
    # 处理节点
    "process_image": {"label": "图片处理与转换", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_pdf": {"label": "PDF 转换处理", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_document": {"label": "办公文档转换", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_audio": {"label": "音频格式转换", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_video": {"label": "视频处理与音频提取", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_archive_pack": {"label": "压缩归档打包", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_archive_extract": {"label": "安全解压压缩包", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_data": {"label": "专业数据格式转换", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    "process_rename": {"label": "批量规则重命名", "group": "process", "accepts_in": True, "ports_out": ["out"]},
    # 输出节点
    "output_dir": {"label": "保存到指定目录", "group": "output", "accepts_in": True, "ports_out": ["out"]},
    "output_categorize": {"label": "按类型自动归档", "group": "output", "accepts_in": True, "ports_out": ["out"]},
    "output_date_dir": {"label": "按日期目录归档", "group": "output", "accepts_in": True, "ports_out": ["out"]},
    "output_report": {"label": "生成执行报告", "group": "output", "accepts_in": True, "ports_out": []},
}

# 允许的组间连线矩阵（执行顺序约束）
_ALLOWED_GROUP_EDGES: dict[str, set[str]] = {
    "input": {"identify", "condition", "process", "output"},
    "identify": {"condition", "process", "output"},
    "condition": {"identify", "condition", "process", "output"},
    "process": {"identify", "condition", "process", "output"},
    "output": {"output"},  # 仅允许 output -> output_report
}


@dataclass
class WorkflowNode:
    """工作流单个节点定义。"""

    node_id: str
    node_type: str
    title: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0

    def __post_init__(self) -> None:
        if not self.title and self.node_type in NODE_TYPE_SPECS:
            self.title = NODE_TYPE_SPECS[self.node_type]["label"]


@dataclass
class WorkflowEdge:
    """工作流有向连接边。"""

    source_id: str
    target_id: str
    source_port: str = "out"  # 条件节点可为 "true" / "false"
    target_port: str = "in"


@dataclass
class WorkflowDefinition:
    """可版本化保存与复用的工作流定义（仅保存结构与参数，绝不嵌入文件内容）。"""

    workflow_id: str
    name: str
    description: str = ""
    schema_version: str = SCHEMA_VERSION
    on_error: str = "skip_file"  # "abort" | "skip_file" | "continue_branch"
    nodes: list[WorkflowNode] = field(default_factory=list)
    edges: list[WorkflowEdge] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkflowDefinition":
        data = migrate_workflow_dict(raw)
        nodes = [WorkflowNode(**n) for n in data.get("nodes", [])]
        edges = [WorkflowEdge(**e) for e in data.get("edges", [])]
        return cls(
            workflow_id=data.get("workflow_id") or f"wf_{uuid.uuid4().hex[:10]}",
            name=data.get("name", "未命名工作流"),
            description=data.get("description", ""),
            schema_version=data.get("schema_version", SCHEMA_VERSION),
            on_error=data.get("on_error", "skip_file"),
            nodes=nodes,
            edges=edges,
            created_at=data.get("created_at") or datetime.now().isoformat(timespec="seconds"),
            updated_at=data.get("updated_at") or datetime.now().isoformat(timespec="seconds"),
            tags=list(data.get("tags", [])),
        )

    @classmethod
    def from_json(cls, text: str) -> "WorkflowDefinition":
        return cls.from_dict(json.loads(text))


def migrate_workflow_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """兼容旧版本工作流 JSON（如 0.9 -> 1.0）。"""
    data = copy.deepcopy(raw)
    ver = str(data.get("schema_version") or data.get("version") or "0.9")
    if ver != SCHEMA_VERSION:
        # 旧版 0.9 可能使用 "id" / "steps" / "links"
        if "workflow_id" not in data and "id" in data:
            data["workflow_id"] = data["id"]
        if "nodes" not in data and "steps" in data:
            data["nodes"] = data["steps"]
        if "edges" not in data and "links" in data:
            data["edges"] = data["links"]
        data["schema_version"] = SCHEMA_VERSION
    return data


def validate_workflow(workflow: WorkflowDefinition) -> list[str]:
    """严格校验工作流合法性：节点类型、端口兼容性、顺序规则与无环 DAG 检查。返回错误列表（空列表表示合法）。"""
    errors: list[str] = []
    if not workflow.nodes:
        errors.append("工作流至少需要包含 1 个节点")
        return errors

    if workflow.on_error not in ("abort", "skip_file", "continue_branch"):
        errors.append(f"非法错误处理策略：{workflow.on_error}")

    node_map: dict[str, WorkflowNode] = {}
    for node in workflow.nodes:
        if node.node_id in node_map:
            errors.append(f"存在重复节点 ID：{node.node_id}")
            continue
        if node.node_type not in NODE_TYPE_SPECS:
            errors.append(f"未知节点类型：{node.node_type}（节点 {node.node_id}）")
            continue
        node_map[node.node_id] = node

    has_input = any(
        NODE_TYPE_SPECS[n.node_type]["group"] == "input"
        for n in node_map.values()
    )
    if not has_input:
        errors.append("工作流缺少输入节点（input_files / input_folder / input_recursive）")

    # 边校验与入度统计（用于 Kahn 拓扑环检测）
    in_degree: dict[str, int] = {nid: 0 for nid in node_map}
    adj: dict[str, list[str]] = {nid: [] for nid in node_map}

    for edge in workflow.edges:
        if edge.source_id not in node_map:
            errors.append(f"连线源节点不存在：{edge.source_id}")
            continue
        if edge.target_id not in node_map:
            errors.append(f"连线目标节点不存在：{edge.target_id}")
            continue
        if edge.source_id == edge.target_id:
            errors.append(f"禁止节点自环连线：{edge.source_id}")
            continue

        src_node = node_map[edge.source_id]
        dst_node = node_map[edge.target_id]
        src_spec = NODE_TYPE_SPECS[src_node.node_type]
        dst_spec = NODE_TYPE_SPECS[dst_node.node_type]

        if not dst_spec["accepts_in"]:
            errors.append(f"非法连线：输入节点 {dst_node.node_id} 不能作为连线目标")
            continue

        if edge.source_port not in src_spec["ports_out"]:
            errors.append(
                f"非法端口连线：节点 {src_node.node_id}({src_node.node_type}) 不支持输出端口 '{edge.source_port}'"
            )
            continue

        allowed_targets = _ALLOWED_GROUP_EDGES.get(src_spec["group"], set())
        if dst_spec["group"] not in allowed_targets:
            errors.append(
                f"非法节点顺序：{src_node.node_type} -> {dst_node.node_type}"
            )
            continue

        # 输出节点下游仅允许连接 output_report
        if src_spec["group"] == "output" and dst_node.node_type != "output_report":
            errors.append(
                f"非法输出连线：输出节点 {src_node.node_id} 下游只能连接报告节点 output_report，不能连接 {dst_node.node_type}"
            )
            continue

        adj[edge.source_id].append(edge.target_id)
        in_degree[edge.target_id] += 1

    # Kahn 算法检测有向环
    queue = deque([nid for nid, deg in in_degree.items() if deg == 0])
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)

    if visited != len(node_map):
        errors.append("工作流存在循环依赖（环路），禁止运行")

    return errors


class WorkflowStore:
    """工作流本地 JSON 文件仓库（支持保存、加载、复制、重命名、删除、导入与导出）。"""

    def __init__(self, store_dir: Path | str) -> None:
        self._dir = Path(store_dir).expanduser().resolve()
        self._dir.mkdir(parents=True, exist_ok=True)

    def _file_for(self, workflow_id: str) -> Path:
        safe_id = "".join(c if c.isalnum() or c in ("_", "-") else "_" for c in workflow_id)
        return self._dir / f"{safe_id}.json"

    def save(self, workflow: WorkflowDefinition) -> Path:
        workflow.updated_at = datetime.now().isoformat(timespec="seconds")
        path = self._file_for(workflow.workflow_id)
        path.write_text(workflow.to_json(), encoding="utf-8")
        return path

    def load(self, workflow_id: str) -> WorkflowDefinition:
        path = self._file_for(workflow_id)
        if not path.exists():
            raise FileNotFoundError(f"工作流不存在：{workflow_id}")
        return WorkflowDefinition.from_json(path.read_text(encoding="utf-8"))

    def list_all(self) -> list[WorkflowDefinition]:
        items: list[WorkflowDefinition] = []
        for f in sorted(self._dir.glob("*.json")):
            try:
                items.append(WorkflowDefinition.from_json(f.read_text(encoding="utf-8")))
            except Exception:
                continue
        return items

    def duplicate(self, workflow_id: str, new_name: str | None = None) -> WorkflowDefinition:
        wf = self.load(workflow_id)
        dup = WorkflowDefinition.from_dict(wf.to_dict())
        dup.workflow_id = f"wf_{uuid.uuid4().hex[:10]}"
        dup.name = new_name or f"{wf.name}（副本）"
        dup.created_at = datetime.now().isoformat(timespec="seconds")
        self.save(dup)
        return dup

    def rename(self, workflow_id: str, new_name: str) -> WorkflowDefinition:
        wf = self.load(workflow_id)
        wf.name = new_name.strip() or wf.name
        self.save(wf)
        return wf

    def delete(self, workflow_id: str) -> bool:
        path = self._file_for(workflow_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def export_to(self, workflow_id: str, dest_path: Path | str) -> Path:
        wf = self.load(workflow_id)
        dest = Path(dest_path).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(wf.to_json(), encoding="utf-8")
        return dest

    def import_from(self, src_path: Path | str) -> WorkflowDefinition:
        src = Path(src_path).expanduser().resolve()
        wf = WorkflowDefinition.from_json(src.read_text(encoding="utf-8"))
        self.save(wf)
        return wf
