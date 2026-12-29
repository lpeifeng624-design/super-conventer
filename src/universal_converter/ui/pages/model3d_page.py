"""3D 模型中心页：网格模型检测、顶点/面/材质/UV/法线诊断、三角化/简化/法线重算与批量转换。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskType
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.model3d_engine import Model3DEnginePlugin
from universal_converter.services.settings_service import SettingsService


class Model3DPage(QWidget):
    """3D 模型格式转换与网格诊断工作台。"""

    def __init__(
        self,
        dispatcher: ConversionDispatcher,
        task_manager: TaskManager,
        settings_service: SettingsService,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._dispatcher = dispatcher
        self._task_manager = task_manager
        self._settings_service = settings_service
        self._files: list[Path] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("3D 模型转换中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "原生支持 OBJ / STL / GLB / GLTF / PLY / OFF / 3MF 网格互转与拓扑诊断；FBX / DAE / USD / ABC 通过外部 Blender 或 Assimp 桥接，CAD（STEP/IGES）严格区分不伪造"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧：模型队列与网格检测报告
        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("添加 3D 模型")
        self.add_btn.setProperty("primary", True)
        self.add_btn.clicked.connect(self._browse_files)
        self.clear_btn = QPushButton("清空列表")
        self.clear_btn.clicked.connect(self._clear_files)
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        l_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_select_file)
        l_layout.addWidget(self.file_list, 1)

        l_layout.addWidget(QLabel("模型信息检测与兼容性报告："))
        self.inspect_view = QTextEdit()
        self.inspect_view.setReadOnly(True)
        self.inspect_view.setPlaceholderText("添加并选中 3D 模型后，在此展示顶点数、面数、材质、纹理、单位、坐标轴、法线与 UV 诊断。")
        l_layout.addWidget(self.inspect_view, 2)

        body.addWidget(left_card, 3)

        # 右侧：转换参数
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        r_title = QLabel("转换目标与网格处理选项")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        form = QFormLayout()
        form.setSpacing(10)

        self.target_combo = QComboBox()
        for fmt in ["glb", "obj", "stl", "ply", "3mf", "off", "gltf", "fbx", "dae"]:
            self.target_combo.addItem(fmt.upper(), fmt)
        form.addRow("目标格式：", self.target_combo)

        self.triangulate_chk = QCheckBox("强制三角化（Triangulate）")
        form.addRow(self.triangulate_chk)

        self.normals_chk = QCheckBox("重新计算顶点/面法线")
        form.addRow(self.normals_chk)

        self.simplify_spin = QDoubleSpinBox()
        self.simplify_spin.setRange(0.1, 1.0)
        self.simplify_spin.setSingleStep(0.1)
        self.simplify_spin.setValue(1.0)
        self.simplify_spin.setToolTip("1.0 表示不简化；例如 0.5 表示尝试将面数简化至约 50%")
        form.addRow("模型简化比例：", self.simplify_spin)

        r_layout.addLayout(form)

        self.note_label = QLabel(
            "提示：转换为 STL 或 OFF 时会丢失材质/UV/动画信息；转换结果会自动附带质量与属性损失报告。"
        )
        self.note_label.setProperty("muted", True)
        self.note_label.setWordWrap(True)
        r_layout.addWidget(self.note_label)
        r_layout.addStretch(1)

        self.start_btn = QPushButton("开始 3D 模型转换")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_conversion)
        r_layout.addWidget(self.start_btn)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择 3D 模型文件",
            "",
            "3D 模型 (*.obj *.stl *.glb *.gltf *.ply *.off *.3mf *.fbx *.dae *.usd *.usdz *.abc);;所有文件 (*.*)",
        )
        if paths:
            self.load_files([Path(p) for p in paths])

    def load_files(self, paths: list[Path]) -> None:
        for p in paths:
            if p not in self._files:
                self._files.append(p)
                self.file_list.addItem(str(p))
        if self._files and self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def _clear_files(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self.inspect_view.clear()

    def _on_select_file(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        try:
            info = Model3DEnginePlugin.inspect_model(path)
            lines = [
                f"文件：{path.name}（{info.get('file_size_bytes', 0):,} 字节）",
                f"格式：{str(info.get('format', '')).upper()} | 引擎：{info.get('engine', '未知')}",
                f"网格对象数：{info.get('mesh_count', 0)} | 顶点数：{info.get('vertex_count', 0):,} | 面数：{info.get('face_count', 0):,}",
                f"材质数：{info.get('material_count', 0)} | 纹理引用：{info.get('texture_files', [])}",
                f"模型单位：{info.get('units', '未知')} | 坐标轴：{info.get('axis', '未知')}",
                f"法线：{'有' if info.get('has_normals') else '无'} | UV：{'有' if info.get('has_uv') else '无'} | 封闭流形：{'是' if info.get('is_watertight') else '否'}",
            ]
            if info.get("note"):
                lines.append(f"说明：{info['note']}")
            self.inspect_view.setPlainText("\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            self.inspect_view.setPlainText(f"模型检测失败：{exc}")

    def start_conversion(self) -> list[str]:
        if not self._files:
            QMessageBox.information(self, "提示", "请先添加至少一个 3D 模型文件。")
            return []
        target_fmt = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.default_output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        options = {
            "triangulate": self.triangulate_chk.isChecked(),
            "recompute_normals": self.normals_chk.isChecked(),
            "simplify_ratio": float(self.simplify_spin.value()),
        }
        task_ids: list[str] = []
        for path in self._files:
            req = ConversionRequest(
                input_path=path,
                target_format=target_fmt,
                output_dir=out_dir,
                options=options,
                conflict_policy=self._settings_service.settings.conflict_policy,
                task_type=TaskType.MODEL3D,
            )
            record = self._task_manager.submit(req)
            task_ids.append(record.task_id)
        QMessageBox.information(self, "已提交", f"已提交 {len(task_ids)} 个 3D 模型转换任务，可在任务中心查看进度。")
        return task_ids
