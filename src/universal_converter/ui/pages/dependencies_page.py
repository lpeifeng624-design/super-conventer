"""引擎与依赖管理中心页：集中展示所有已注册转换引擎元数据、外部工具/Python 核心依赖状态与自定义可执行路径配置。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.registry import PluginRegistry
from universal_converter.services.settings_service import SettingsService


class DependenciesPage(QWidget):
    """统一转换引擎与系统/Python 依赖状态管理页。"""

    def __init__(
        self,
        registry: PluginRegistry,
        settings_service: SettingsService | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._settings_service = settings_service

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("引擎与依赖管理中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "集中检测外部命令行工具（FFmpeg / LibreOffice / Blender / Assimp / Calibre / 7-Zip / Pandoc）与核心 Python 引擎依赖，支持手动指定便携工具路径，绝不静默下载大型软件"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)

        self.refresh_btn = QPushButton("重新检测环境")
        self.refresh_btn.setProperty("primary", True)
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        header.addWidget(self.refresh_btn)
        layout.addLayout(header)

        # 自定义外部工具路径配置条
        cfg_card = QFrame()
        cfg_card.setProperty("card", True)
        cfg_row = QHBoxLayout(cfg_card)
        cfg_row.setContentsMargins(14, 10, 14, 10)
        cfg_row.setSpacing(8)
        cfg_row.addWidget(QLabel("指定外部工具路径："))
        self.tool_combo = QComboBox()
        for key, label in [
            ("ffmpeg", "FFmpeg"),
            ("ffprobe", "FFprobe"),
            ("soffice", "LibreOffice (soffice)"),
            ("blender", "Blender"),
            ("assimp", "Assimp"),
            ("calibre", "Calibre (ebook-convert)"),
            ("pandoc", "Pandoc"),
            ("7z", "7-Zip (7z)"),
            ("unrar", "UnRAR"),
        ]:
            self.tool_combo.addItem(label, key)
        self.tool_path_input = QLineEdit()
        self.tool_path_input.setPlaceholderText("留空使用系统 PATH 自动探测，或选择可执行文件...")
        self.browse_tool_btn = QPushButton("浏览...")
        self.browse_tool_btn.clicked.connect(self._browse_tool_path)
        self.save_tool_btn = QPushButton("保存路径并重检")
        self.save_tool_btn.setProperty("primary", True)
        self.save_tool_btn.clicked.connect(self._save_tool_path)
        cfg_row.addWidget(self.tool_combo)
        cfg_row.addWidget(self.tool_path_input, 1)
        cfg_row.addWidget(self.browse_tool_btn)
        cfg_row.addWidget(self.save_tool_btn)
        layout.addWidget(cfg_card)

        # 上半区：外部工具与 Python 依赖检测表
        dep_card = QFrame()
        dep_card.setProperty("card", True)
        d_layout = QVBoxLayout(dep_card)
        d_layout.setContentsMargins(16, 12, 16, 12)
        d_layout.setSpacing(8)
        d_title = QLabel("系统外部工具与核心 Python 依赖状态")
        d_title.setProperty("heading", "h2")
        d_layout.addWidget(d_title)

        self.dep_table = QTableWidget(0, 6)
        self.dep_table.setHorizontalHeaderLabels(["依赖名称", "类型", "状态", "当前版本 / 最低要求", "支持功能", "安装指引 / 路径"])
        self.dep_table.verticalHeader().setVisible(False)
        dhdr = self.dep_table.horizontalHeader()
        dhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        dhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        dhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        dhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        dhdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        dhdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        d_layout.addWidget(self.dep_table, 1)
        layout.addWidget(dep_card, 3)

        # 下半区：已注册插件统一描述符
        plg_card = QFrame()
        plg_card.setProperty("card", True)
        p_layout = QVBoxLayout(plg_card)
        p_layout.setContentsMargins(16, 12, 16, 12)
        p_layout.setSpacing(8)
        p_title = QLabel("已注册转换引擎插件清单")
        p_title.setProperty("heading", "h2")
        p_layout.addWidget(p_title)

        self.plugin_table = QTableWidget(0, 5)
        self.plugin_table.setHorizontalHeaderLabels(["插件 ID", "引擎名称", "版本", "状态", "能力与质量边界"])
        self.plugin_table.verticalHeader().setVisible(False)
        phdr = self.plugin_table.horizontalHeader()
        phdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        phdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        phdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        p_layout.addWidget(self.plugin_table, 1)
        layout.addWidget(plg_card, 2)

        self.refresh()

    def _browse_tool_path(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(self, "选择外部工具可执行文件", "", "可执行文件 (*.exe *);;所有文件 (*.*)")
        if chosen:
            self.tool_path_input.setText(chosen)

    def _save_tool_path(self) -> None:
        key = str(self.tool_combo.currentData())
        exe_path = self.tool_path_input.text().strip()
        if self._settings_service is not None:
            self._settings_service.set_custom_tool_path(key, exe_path)
        else:
            ExternalToolManager.configure_path(key, exe_path or None)
        self.refresh()
        QMessageBox.information(self, "已保存", f"已更新 {key} 路径配置并重新检测环境。")

    def refresh(self) -> None:
        statuses = ExternalToolManager.get_dependency_center_report()
        self.dep_table.setRowCount(len(statuses))
        for row, st in enumerate(statuses):
            kind_label = "外部 CLI" if st.kind == "cli" else "Python 库"
            if st.available and st.meets_min_version:
                status_label = "✅ 已安装"
            elif st.available and not st.meets_min_version:
                status_label = "⚠ 版本不兼容"
            else:
                status_label = "⚠ 未安装"
            ver_str = f"{st.version or '未知'}"
            if st.min_version:
                ver_str += f"（最低 {st.min_version}）"
            path_or_hint = st.executable_path if st.available else st.install_hint
            self.dep_table.setItem(row, 0, QTableWidgetItem(st.display_name))
            self.dep_table.setItem(row, 1, QTableWidgetItem(kind_label))
            self.dep_table.setItem(row, 2, QTableWidgetItem(status_label))
            self.dep_table.setItem(row, 3, QTableWidgetItem(ver_str))
            self.dep_table.setItem(row, 4, QTableWidgetItem(st.supported_features))
            self.dep_table.setItem(row, 5, QTableWidgetItem(path_or_hint))

        plugins = self._registry.get_capability_summary()
        self.plugin_table.setRowCount(len(plugins))
        for row, desc in enumerate(plugins):
            state = "✅ 可用" if desc.get("available") else "❌ 不可用"
            caps = " / ".join(desc.get("capabilities") or [])
            limits = desc.get("quality_limits") or ""
            summary = f"{caps} | {limits}".strip(" |")
            self.plugin_table.setItem(row, 0, QTableWidgetItem(str(desc.get("plugin_id", ""))))
            self.plugin_table.setItem(row, 1, QTableWidgetItem(str(desc.get("display_name", ""))))
            self.plugin_table.setItem(row, 2, QTableWidgetItem(str(desc.get("version", "1.0.0"))))
            self.plugin_table.setItem(row, 3, QTableWidgetItem(state))
            self.plugin_table.setItem(row, 4, QTableWidgetItem(summary))
