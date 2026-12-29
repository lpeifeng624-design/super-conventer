"""电子书中心页：EPUB / FB2 / DOCX / HTML / MD / TXT / PDF 互转、元数据/章节预览、图片提取与 DRM 检测。"""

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
    QLineEdit,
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
from universal_converter.plugins.ebook_engine import EbookEnginePlugin
from universal_converter.services.settings_service import SettingsService


class EbookPage(QWidget):
    """电子书格式转换与元数据解析工作台。"""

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

        title = QLabel("电子书转换中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "支持 EPUB ↔ PDF / TXT / HTML / DOCX 及 MD / FB2 → EPUB，自动解析书名、作者、章节目录与内嵌图片；严格检测 DRM 加密文件并拒绝绕过"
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
        self.add_btn = QPushButton("添加电子书 / 文档")
        self.add_btn.setProperty("primary", True)
        self.add_btn.clicked.connect(self._browse_files)
        self.extract_img_btn = QPushButton("提取 EPUB 内嵌图片")
        self.extract_img_btn.clicked.connect(self._extract_images)
        self.clear_btn = QPushButton("清空列表")
        self.clear_btn.clicked.connect(self._clear_files)
        btn_row.addWidget(self.add_btn)
        btn_row.addWidget(self.extract_img_btn)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        l_layout.addLayout(btn_row)

        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_select_file)
        l_layout.addWidget(self.file_list, 1)

        l_layout.addWidget(QLabel("元数据与章节目录预览："))
        self.meta_view = QTextEdit()
        self.meta_view.setReadOnly(True)
        self.meta_view.setPlaceholderText("选中电子书后显示书名、作者、语言、章节目录、图片数量及 DRM 状态。")
        l_layout.addWidget(self.meta_view, 2)

        body.addWidget(left_card, 3)

        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        r_title = QLabel("电子书输出配置")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        form = QFormLayout()
        form.setSpacing(10)

        self.target_combo = QComboBox()
        for fmt in ["epub", "pdf", "docx", "html", "txt", "mobi", "azw3"]:
            self.target_combo.addItem(fmt.upper(), fmt)
        form.addRow("目标格式：", self.target_combo)

        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("留空则沿用原书名或文件名")
        form.addRow("书名覆写：", self.title_input)

        self.author_input = QLineEdit()
        self.author_input.setPlaceholderText("留空则沿用原作者")
        form.addRow("作者覆写：", self.author_input)

        self.lang_combo = QComboBox()
        for code, label in [("zh-CN", "简体中文 (zh-CN)"), ("en", "English (en)"), ("ja", "日本語 (ja)")]:
            self.lang_combo.addItem(label, code)
        form.addRow("语言标记：", self.lang_combo)

        r_layout.addLayout(form)

        note = QLabel(
            "合规与排版说明：MOBI / AZW3 依赖系统安装 Calibre (ebook-convert)；PDF 转 EPUB 属于版式重排，复杂双栏/公式可能存在排版变化。"
        )
        note.setProperty("muted", True)
        note.setWordWrap(True)
        r_layout.addWidget(note)
        r_layout.addStretch(1)

        self.start_btn = QPushButton("开始电子书转换")
        self.start_btn.setProperty("primary", True)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self.start_conversion)
        r_layout.addWidget(self.start_btn)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择电子书或源文档",
            "",
            "电子书与文档 (*.epub *.fb2 *.mobi *.azw3 *.pdf *.docx *.html *.md *.txt);;所有文件 (*.*)",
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
        self.meta_view.clear()

    def _on_select_file(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        try:
            info = EbookEnginePlugin.inspect_ebook(path)
            drm_flag = "⚠ 检测到 DRM 保护（系统拒绝破解/转换）" if info.get("has_drm") else "无 DRM（正常可处理）"
            lines = [
                f"文件：{path.name}（{str(info.get('format', '')).upper()}）",
                f"书名：{info.get('title', '未知')} | 作者：{info.get('author', '未知')} | 语言：{info.get('language', '未知')}",
                f"DRM 状态：{drm_flag}",
                f"章节数：{info.get('chapter_count', 0)} | 内嵌图片数：{info.get('image_count', 0)}",
            ]
            toc = info.get("toc") or []
            if toc:
                lines.append("目录预览：")
                for idx, item in enumerate(toc[:15], 1):
                    lines.append(f"  {idx}. {item}")
            self.meta_view.setPlainText("\n".join(lines))
        except Exception as exc:  # noqa: BLE001
            self.meta_view.setPlainText(f"电子书解析失败：{exc}")

    def _extract_images(self) -> None:
        row = self.file_list.currentRow()
        if row < 0 or row >= len(self._files):
            QMessageBox.information(self, "提示", "请先选中一个 EPUB 文件。")
            return
        path = self._files[row]
        if path.suffix.lower() != ".epub":
            QMessageBox.warning(self, "提示", "仅支持从 EPUB 电子书提取内嵌图片。")
            return
        out_dir = Path(self._settings_service.settings.default_output_dir) / f"{path.stem}_images"
        try:
            extracted = EbookEnginePlugin.extract_images(path, out_dir)
            QMessageBox.information(self, "提取完成", f"共提取 {len(extracted)} 张图片至：{out_dir}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "提取失败", str(exc))

    def start_conversion(self) -> list[str]:
        if not self._files:
            QMessageBox.information(self, "提示", "请先添加至少一个电子书或源文档。")
            return []
        target_fmt = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.default_output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        options: dict[str, object] = {"language": str(self.lang_combo.currentData())}
        if self.title_input.text().strip():
            options["title"] = self.title_input.text().strip()
        if self.author_input.text().strip():
            options["author"] = self.author_input.text().strip()

        task_ids: list[str] = []
        for path in self._files:
            req = ConversionRequest(
                input_path=path,
                target_format=target_fmt,
                output_dir=out_dir,
                options=options,
                conflict_policy=self._settings_service.settings.conflict_policy,
                task_type=TaskType.EBOOK,
            )
            record = self._task_manager.submit(req)
            task_ids.append(record.task_id)
        QMessageBox.information(self, "已提交", f"已提交 {len(task_ids)} 个电子书转换任务。")
        return task_ids
