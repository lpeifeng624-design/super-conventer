"""第八阶段页面：可视化节点工作流编辑器（QGraphicsView 拖拽画布、连线、缩放、撤销重做、JSON 保存/导入导出）与 6 大内置模板库。"""

from __future__ import annotations

import copy
import json
import uuid
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.workflow import (
    NODE_TYPE_SPECS,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowEngine,
    WorkflowNode,
    WorkflowStore,
    get_builtin_templates,
    validate_workflow,
)

_GROUP_COLORS = {
    "input": QColor("#0078D4"),
    "identify": QColor("#038387"),
    "condition": QColor("#CA5010"),
    "process": QColor("#8764B8"),
    "output": QColor("#107C10"),
}


class _NodeRectItem(QGraphicsRectItem):
    """画布中可拖拽的工作流节点图元。"""

    def __init__(self, node: WorkflowNode, on_moved_cb=None) -> None:
        super().__init__(0, 0, 176, 62)
        self.node_id = node.node_id
        self._on_moved_cb = on_moved_cb
        group = NODE_TYPE_SPECS.get(node.node_type, {}).get("group", "process")
        color = _GROUP_COLORS.get(group, QColor("#555555"))

        self.setPos(node.x, node.y)
        self.setBrush(QBrush(QColor("#FFFFFF")))
        self.setPen(QPen(color, 2.2))
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )

        # 顶部色条
        header = QGraphicsRectItem(0, 0, 176, 18, self)
        header.setBrush(QBrush(color))
        header.setPen(QPen(Qt.PenStyle.NoPen))

        tag = QGraphicsSimpleTextItem(f"{group.upper()} · {node.node_id}", header)
        tag.setBrush(QBrush(QColor("#FFFFFF")))
        tag.setPos(6, 2)

        title = QGraphicsSimpleTextItem(node.title[:16], self)
        title.setBrush(QBrush(QColor("#1F1F1F")))
        title.setPos(8, 26)

        sub = QGraphicsSimpleTextItem(node.node_type, self)
        sub.setBrush(QBrush(QColor("#666666")))
        sub.setPos(8, 43)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged and self._on_moved_cb:
            self._on_moved_cb(self.node_id, self.pos())
        return super().itemChange(change, value)


class WorkflowPage(QWidget):
    """可视化自动化工作流编辑器与内置模板库页面。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        store_dir: Path | str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dispatcher = dispatcher
        self._engine = WorkflowEngine(dispatcher)
        default_dir = Path(store_dir) if store_dir else (Path.home() / ".universal_converter" / "workflows")
        self._store = WorkflowStore(default_dir)

        self._workflow = get_builtin_templates()[0]
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []
        self._node_items: dict[str, _NodeRectItem] = {}
        self._zoom = 1.0

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        header = QLabel("可视化工作流编辑器与模板库")
        header.setObjectName("PageTitle")
        root.addWidget(header)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        # Tab 1: 可视化编辑器
        editor_tab = QWidget()
        self._build_editor_tab(editor_tab)
        self._tabs.addTab(editor_tab, "工作流画布编辑器")

        # Tab 2: 6 大内置模板库
        tpl_tab = QWidget()
        self._build_templates_tab(tpl_tab)
        self._tabs.addTab(tpl_tab, "内置模板库（6个）")

        self._render_scene()

    def _build_editor_tab(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        lay.setSpacing(8)

        # 顶部工具栏
        bar = QHBoxLayout()
        self._wf_name_edit = QLineEdit(self._workflow.name)
        self._wf_name_edit.setPlaceholderText("工作流名称")
        bar.addWidget(QLabel("名称："))
        bar.addWidget(self._wf_name_edit, 2)

        self._err_mode_combo = QComboBox()
        self._err_mode_combo.addItems(["skip_file", "abort", "continue_branch"])
        bar.addWidget(QLabel("错误处理："))
        bar.addWidget(self._err_mode_combo)

        for text, slot in (
            ("放大", self._zoom_in),
            ("缩小", self._zoom_out),
            ("撤销", self._undo),
            ("重做", self._redo),
            ("复制节点", self._duplicate_selected),
            ("删除节点", self._delete_selected),
            ("校验", self._validate_current),
            ("保存", self._save_workflow),
            ("导入JSON", self._import_workflow),
            ("导出JSON", self._export_workflow),
            ("运行工作流", self._run_workflow),
        ):
            btn = QPushButton(text)
            btn.clicked.connect(slot)
            bar.addWidget(btn)
        lay.addLayout(bar)

        # 中间三栏：左节点库 + 中画布 + 右参数面板
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 左：节点库
        left_box = QFrame()
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(4, 4, 4, 4)
        left_lay.addWidget(QLabel("节点库（双击添加到画布）"))
        self._node_lib = QListWidget()
        for ntype, spec in NODE_TYPE_SPECS.items():
            item = QListWidgetItem(f"[{spec['group']}] {spec['label']} ({ntype})")
            item.setData(Qt.ItemDataRole.UserRole, ntype)
            self._node_lib.addItem(item)
        self._node_lib.itemDoubleClicked.connect(self._add_node_from_lib)
        left_lay.addWidget(self._node_lib)
        splitter.addWidget(left_box)

        # 中：QGraphicsView 画布
        self._scene = QGraphicsScene(self)
        self._scene.setSceneRect(0, 0, 1800, 900)
        self._scene.selectionChanged.connect(self._on_selection_changed)
        self._view = QGraphicsView(self._scene)
        self._view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        splitter.addWidget(self._view)

        # 右：属性编辑 + 连线面板
        right_box = QFrame()
        right_lay = QVBoxLayout(right_box)
        right_lay.setContentsMargins(6, 4, 6, 4)
        right_lay.addWidget(QLabel("节点参数配置"))
        form = QFormLayout()
        self._prop_id = QLabel("-")
        self._prop_type = QLabel("-")
        self._prop_title = QLineEdit()
        self._prop_params = QPlainTextEdit()
        self._prop_params.setPlaceholderText('JSON 参数，例如 {"target_format": "webp"}')
        self._prop_params.setMaximumHeight(130)
        form.addRow("节点 ID：", self._prop_id)
        form.addRow("类型：", self._prop_type)
        form.addRow("标题：", self._prop_title)
        form.addRow("参数(JSON)：", self._prop_params)
        right_lay.addLayout(form)

        apply_btn = QPushButton("应用节点参数")
        apply_btn.clicked.connect(self._apply_node_params)
        right_lay.addWidget(apply_btn)

        # 连线工具
        right_lay.addWidget(QLabel("添加节点连线"))
        conn_form = QFormLayout()
        self._edge_src = QComboBox()
        self._edge_port = QComboBox()
        self._edge_port.addItems(["out", "true", "false"])
        self._edge_dst = QComboBox()
        conn_form.addRow("源节点：", self._edge_src)
        conn_form.addRow("源端口：", self._edge_port)
        conn_form.addRow("目标节点：", self._edge_dst)
        right_lay.addLayout(conn_form)
        add_edge_btn = QPushButton("连接节点")
        add_edge_btn.clicked.connect(self._add_edge)
        right_lay.addWidget(add_edge_btn)
        right_lay.addStretch(1)
        splitter.addWidget(right_box)

        splitter.setSizes([230, 680, 270])
        lay.addWidget(splitter, 3)

        # 底部：执行日志
        lay.addWidget(QLabel("工作流校验与执行日志"))
        self._log_box = QPlainTextEdit()
        self._log_box.setReadOnly(True)
        self._log_box.setMaximumHeight(135)
        lay.addWidget(self._log_box, 1)

    def _build_templates_tab(self, parent: QWidget) -> None:
        lay = QVBoxLayout(parent)
        lay.setSpacing(8)
        lay.addWidget(QLabel("选择内置模板一键载入画布编辑器进行定制或直接运行："))
        self._tpl_list = QListWidget()
        for tpl in get_builtin_templates():
            item = QListWidgetItem(f"{tpl.name}  —  {tpl.description}  [{', '.join(tpl.tags)}]")
            item.setData(Qt.ItemDataRole.UserRole, tpl.workflow_id)
            self._tpl_list.addItem(item)
        lay.addWidget(self._tpl_list, 1)

        btn_row = QHBoxLayout()
        load_btn = QPushButton("载入选中模板到画布")
        load_btn.clicked.connect(self._load_selected_template)
        btn_row.addWidget(load_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

    def _push_undo(self) -> None:
        self._undo_stack.append(copy.deepcopy(self._workflow.to_dict()))
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(copy.deepcopy(self._workflow.to_dict()))
        self._workflow = WorkflowDefinition.from_dict(self._undo_stack.pop())
        self._render_scene()

    def _redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(copy.deepcopy(self._workflow.to_dict()))
        self._workflow = WorkflowDefinition.from_dict(self._redo_stack.pop())
        self._render_scene()

    def _zoom_in(self) -> None:
        self._zoom = min(2.0, self._zoom * 1.15)
        self._view.resetTransform()
        self._view.scale(self._zoom, self._zoom)

    def _zoom_out(self) -> None:
        self._zoom = max(0.4, self._zoom / 1.15)
        self._view.resetTransform()
        self._view.scale(self._zoom, self._zoom)

    def _render_scene(self) -> None:
        self._scene.clear()
        self._node_items.clear()
        self._wf_name_edit.setText(self._workflow.name)
        idx = self._err_mode_combo.findText(self._workflow.on_error)
        if idx >= 0:
            self._err_mode_combo.setCurrentIndex(idx)

        self._edge_src.clear()
        self._edge_dst.clear()
        for node in self._workflow.nodes:
            item = _NodeRectItem(node, on_moved_cb=self._on_node_moved)
            self._scene.addItem(item)
            self._node_items[node.node_id] = item
            self._edge_src.addItem(node.node_id)
            self._edge_dst.addItem(node.node_id)

        self._redraw_edges()

    def _redraw_edges(self) -> None:
        for item in list(self._scene.items()):
            if isinstance(item, QGraphicsLineItem):
                self._scene.removeItem(item)
        pen = QPen(QColor("#5B6B7C"), 2.0)
        for edge in self._workflow.edges:
            src_item = self._node_items.get(edge.source_id)
            dst_item = self._node_items.get(edge.target_id)
            if src_item and dst_item:
                p1 = src_item.pos() + QPointF(176, 31)
                p2 = dst_item.pos() + QPointF(0, 31)
                line = self._scene.addLine(p1.x(), p1.y(), p2.x(), p2.y(), pen)
                line.setZValue(-1)

    def _on_node_moved(self, node_id: str, pos: QPointF) -> None:
        for n in self._workflow.nodes:
            if n.node_id == node_id:
                n.x = round(pos.x(), 1)
                n.y = round(pos.y(), 1)
                break
        self._redraw_edges()

    def _add_node_from_lib(self, item: QListWidgetItem) -> None:
        ntype = item.data(Qt.ItemDataRole.UserRole)
        if not ntype:
            return
        self._push_undo()
        nid = f"n_{uuid.uuid4().hex[:6]}"
        x = 80 + (len(self._workflow.nodes) % 5) * 210
        y = 90 + (len(self._workflow.nodes) // 5) * 110
        self._workflow.nodes.append(WorkflowNode(node_id=nid, node_type=ntype, x=x, y=y))
        self._render_scene()
        self._log_box.appendPlainText(f"[添加节点] {nid} ({ntype})")

    def _selected_node_id(self) -> str | None:
        for it in self._scene.selectedItems():
            if isinstance(it, _NodeRectItem):
                return it.node_id
        return None

    def _on_selection_changed(self) -> None:
        nid = self._selected_node_id()
        if not nid:
            return
        for n in self._workflow.nodes:
            if n.node_id == nid:
                self._prop_id.setText(n.node_id)
                self._prop_type.setText(n.node_type)
                self._prop_title.setText(n.title)
                self._prop_params.setPlainText(json.dumps(n.params, ensure_ascii=False, indent=2))
                break

    def _apply_node_params(self) -> None:
        nid = self._prop_id.text().strip()
        if not nid or nid == "-":
            return
        try:
            parsed = json.loads(self._prop_params.toPlainText().strip() or "{}")
            if not isinstance(parsed, dict):
                raise ValueError("参数必须是 JSON 对象")
        except Exception as exc:
            QMessageBox.warning(self, "参数格式错误", f"JSON 解析失败：{exc}")
            return
        self._push_undo()
        for n in self._workflow.nodes:
            if n.node_id == nid:
                n.title = self._prop_title.text().strip() or n.title
                n.params = parsed
                break
        self._render_scene()
        self._log_box.appendPlainText(f"[更新节点] {nid}")

    def _add_edge(self) -> None:
        src = self._edge_src.currentText()
        dst = self._edge_dst.currentText()
        port = self._edge_port.currentText()
        if not src or not dst:
            return
        self._push_undo()
        self._workflow.edges.append(WorkflowEdge(source_id=src, target_id=dst, source_port=port))
        errs = validate_workflow(self._workflow)
        if errs:
            self._workflow.edges.pop()
            self._log_box.appendPlainText(f"[连线被拒绝] {'; '.join(errs)}")
            return
        self._render_scene()
        self._log_box.appendPlainText(f"[连线成功] {src}({port}) -> {dst}")

    def _duplicate_selected(self) -> None:
        nid = self._selected_node_id()
        if not nid:
            return
        for n in self._workflow.nodes:
            if n.node_id == nid:
                self._push_undo()
                new_n = WorkflowNode(
                    node_id=f"n_{uuid.uuid4().hex[:6]}",
                    node_type=n.node_type,
                    title=f"{n.title} 副本",
                    params=copy.deepcopy(n.params),
                    x=n.x + 30,
                    y=n.y + 30,
                )
                self._workflow.nodes.append(new_n)
                self._render_scene()
                break

    def _delete_selected(self) -> None:
        nid = self._selected_node_id()
        if not nid:
            return
        self._push_undo()
        self._workflow.nodes = [n for n in self._workflow.nodes if n.node_id != nid]
        self._workflow.edges = [e for e in self._workflow.edges if e.source_id != nid and e.target_id != nid]
        self._render_scene()

    def _validate_current(self) -> bool:
        self._workflow.name = self._wf_name_edit.text().strip() or self._workflow.name
        self._workflow.on_error = self._err_mode_combo.currentText()
        errs = validate_workflow(self._workflow)
        if errs:
            self._log_box.appendPlainText("[校验失败] " + " | ".join(errs))
            return False
        self._log_box.appendPlainText("[校验通过] 工作流结构与端口连接合法")
        return True

    def _save_workflow(self) -> None:
        if not self._validate_current():
            return
        path = self._store.save(self._workflow)
        self._log_box.appendPlainText(f"[已保存] {path.name}")

    def _export_workflow(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, "导出工作流 JSON", f"{self._workflow.workflow_id}.json", "JSON (*.json)")
        if dest:
            self._store.save(self._workflow)
            self._store.export_to(self._workflow.workflow_id, dest)
            self._log_box.appendPlainText(f"[已导出] {dest}")

    def _import_workflow(self) -> None:
        src, _ = QFileDialog.getOpenFileName(self, "导入工作流 JSON", "", "JSON (*.json)")
        if src:
            self._push_undo()
            self._workflow = self._store.import_from(src)
            self._render_scene()
            self._log_box.appendPlainText(f"[已导入] {self._workflow.name}")

    def _load_selected_template(self) -> None:
        item = self._tpl_list.currentItem()
        if not item:
            return
        tid = item.data(Qt.ItemDataRole.UserRole)
        for tpl in get_builtin_templates():
            if tpl.workflow_id == tid:
                self._push_undo()
                self._workflow = WorkflowDefinition.from_dict(tpl.to_dict())
                self._render_scene()
                self._tabs.setCurrentIndex(0)
                self._log_box.appendPlainText(f"[已载入模板] {tpl.name}")
                break

    def _run_workflow(self) -> None:
        if not self._validate_current():
            return
        self._log_box.appendPlainText(f"=== 开始运行工作流：{self._workflow.name} ===")
        res = self._engine.run(self._workflow)
        for s in res.step_logs:
            self._log_box.appendPlainText(
                f"  [{s.status}] {s.title} ({s.node_id}): 输入 {s.input_count} -> 输出 {s.output_count}, 失败 {s.failed_count} ({s.duration_sec}s)"
            )
        self._log_box.appendPlainText(
            f"=== 运行结束：状态={res.status}，输出文件={res.total_output_files}，总耗时={res.elapsed_sec}s ==="
        )
