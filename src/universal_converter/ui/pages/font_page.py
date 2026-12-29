"""字体工具中心页：TTF / OTF / WOFF / WOFF2 互转、版权与字形表诊断、可变/彩色字体识别。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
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
from universal_converter.plugins.font_engine import FontEnginePlugin
from universal_converter.services.settings_service import SettingsService


class FontPage(QWidget):
    """字体格式转换与元数据诊断工作台。"""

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

        title = QLabel("字体工具中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "基于 fontTools + Brotli 实现 TTF / OTF / WOFF / WOFF2 无损封装与解包，完整保留字体版权信息，拒绝伪造跨轮廓（glyf ↔ CFF）转换"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)

        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("添加字体文件")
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

        l_layout.addWidget(QLabel("字体元数据与表结构诊断："))
        self.info_view = QTextEdit()
        self.info_view.setReadOnly(True)
        self.info_view.setPlaceholderText("选中字体后查看字体家族、版本、设计师、版权声明、字形总数、轮廓类型、可变/彩色字体标记。")
        l_layout.addWidget(self.info_view, 2)

        body.addWidget(left_card, 3)

        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        r_title = QLabel("字体转换目标")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        form = QFormLayout()
        form.setSpacing(10)
        self.target_combo = QComboBox()
        for fmt in ["woff2", "woff", "ttf", "otf"]:
            self.target_combo.addItem(fmt.upper(), fmt)
        form.addRow("目标格式：", self.target_combo)
        r_layout.addLayout(form)

        note = QLabel(
            "技术规范：\n"
            "• TTF（TrueType glyf 轮廓）可与 WOFF / WOFF2 无损互转。\n"
            "• OTF（OpenType CFF 轮廓）可与 WOFF / WOFF2 无损互转。\n"
            "• 不允许通过修改后缀伪造 TTF ↔ OTF 跨轮廓转换；所有转换均严格保留原始 name 表版权信息。"
        )
        note.setProperty("muted", True)
        note.setWordWrap(True)
        r_layout.addWidget(note)
        r_layout.addStretch(1)

        self.start_btn = QPushButton("开始字体转换")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_conversion)
        r_layout.addWidget(self.start_btn)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择字体文件",
            "",
            "字体文件 (*.ttf *.otf *.woff *.woff2);;所有文件 (*.*)",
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
        self.info_view.clear()

    def _on_select_file(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        try:
            info = FontEnginePlugin.inspect_font(path)
            lines = [
                f"文件：{path.name}（{info.get('file_size_bytes', 0):,} 字节）",
                f"字体家族：{info.get('family', '未知')} | 子样式：{info.get('subfamily', '未知')}",
                f"完整名称：{info.get('full_name', '未知')} | 版本：{info.get('version', '未知')}",
                f"设计师：{info.get('designer', '未知')}",
                f"轮廓类型：{info.get('outline_type', '未知')} | 字形数：{info.get('glyph_count', 0):,} | Unicode 码位数：{info.get('unicode_count', 0):,}",
                f"字符集覆盖：{', '.join(info.get('scripts', [])) or '基础字符'}",
                f"可变字体：{'是' if info.get('is_variable') else '否'} | 彩色字体：{'是' if info.get('is_color_font') else '否'}",
                f"版权信息：{info.get('copyright', '无')}",
            ]
            self.info_view.setPlainText("\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            self.info_view.setPlainText(f"字体解析失败：{exc}")

    def start_conversion(self) -> list[str]:
        if not self._files:
            QMessageBox.information(self, "提示", "请先添加至少一个字体文件。")
            return []
        target_fmt = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.default_output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        task_ids: list[str] = []
        for path in self._files:
            req = ConversionRequest(
                input_path=path,
                target_format=target_fmt,
                output_dir=out_dir,
                conflict_policy=self._settings_service.settings.conflict_policy,
                task_type=TaskType.FONT,
            )
            record = self._task_manager.submit(req)
            task_ids.append(record.task_id)
        QMessageBox.information(self, "已提交", f"已提交 {len(task_ids)} 个字体转换任务。")
        return task_ids
