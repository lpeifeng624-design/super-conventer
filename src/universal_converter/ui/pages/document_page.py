"""文档转换中心（Word / ODT / RTF / MD / HTML / TXT / PDF 互转与合并拆分）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.word_engine import WordDocumentPlugin
from universal_converter.services.settings_service import SettingsService


class DocumentPage(QWidget):
    """办公文档专页：支持格式互转、元信息与字数统计、合并/拆分/提取内嵌图片。"""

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

        title = QLabel("文档处理中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持 DOC / DOCX / RTF / ODT / WPS / MD / HTML / TXT / PDF 互转，以及 Word 合并、拆分与图片提取")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        # 顶部工具栏
        bar = QFrame()
        bar.setProperty("card", True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 10, 14, 10)
        bl.setSpacing(8)

        self.add_btn = QPushButton("选择文档...")
        self.add_btn.clicked.connect(self._choose_files)
        bl.addWidget(self.add_btn)

        self.clear_btn = QPushButton("清空列表")
        self.clear_btn.clicked.connect(self.clear_all)
        bl.addWidget(self.clear_btn)

        bl.addStretch(1)
        bl.addWidget(QLabel("目标格式："))
        self.target_combo = QComboBox()
        for fmt in ("pdf", "docx", "html", "md", "txt", "odt", "rtf", "doc"):
            self.target_combo.addItem(fmt.upper(), fmt)
        bl.addWidget(self.target_combo)

        self.ocr_fallback_cb = QCheckBox("扫描版 PDF 自动 OCR 回退")
        self.ocr_fallback_cb.setChecked(True)
        bl.addWidget(self.ocr_fallback_cb)

        self.convert_btn = QPushButton("开始转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.setEnabled(False)
        self.convert_btn.clicked.connect(self.start_conversion)
        bl.addWidget(self.convert_btn)
        layout.addWidget(bar)

        # 主体：左侧队列 + 右侧元数据与预览
        body = QHBoxLayout()
        body.setSpacing(14)

        left = QFrame()
        left.setProperty("card", True)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(14, 12, 14, 12)
        ll.addWidget(QLabel("待处理文档列表"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_row_changed)
        ll.addWidget(self.file_list, 1)

        ops_row = QHBoxLayout()
        self.merge_btn = QPushButton("合并 Word")
        self.merge_btn.setEnabled(False)
        self.merge_btn.clicked.connect(self.merge_documents)
        ops_row.addWidget(self.merge_btn)

        self.split_btn = QPushButton("按章节拆分")
        self.split_btn.setEnabled(False)
        self.split_btn.clicked.connect(self.split_document)
        ops_row.addWidget(self.split_btn)

        self.extract_img_btn = QPushButton("提取内嵌图片")
        self.extract_img_btn.setEnabled(False)
        self.extract_img_btn.clicked.connect(self.extract_images)
        ops_row.addWidget(self.extract_img_btn)
        ll.addLayout(ops_row)

        right = QFrame()
        right.setProperty("card", True)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 12, 14, 12)
        self.meta_label = QLabel("请选择文档以查看属性与字数统计")
        self.meta_label.setWordWrap(True)
        rl.addWidget(self.meta_label)

        self.preview_edit = QPlainTextEdit()
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setPlaceholderText("文档内容摘要预览...")
        rl.addWidget(self.preview_edit, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setProperty("muted", True)
        rl.addWidget(self.status_label)

        body.addWidget(left, 2)
        body.addWidget(right, 3)
        layout.addLayout(body, 1)

    def _choose_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择文档文件",
            "",
            "办公文档 (*.docx *.doc *.rtf *.odt *.wps *.md *.html *.txt *.pdf);;所有文件 (*.*)",
        )
        if files:
            self.load_documents([Path(f) for f in files])

    def load_documents(self, paths: list[Path]) -> None:
        for p in paths:
            if p.exists() and p not in self._files:
                self._files.append(p)
                self.file_list.addItem(f"{p.name} ({p.suffix.lstrip('.').upper()})")
        self._refresh_buttons()
        if self._files and self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def clear_all(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self.meta_label.setText("请选择文档以查看属性与字数统计")
        self.preview_edit.clear()
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        has_files = len(self._files) > 0
        docx_files = [f for f in self._files if f.suffix.lower() == ".docx"]
        self.convert_btn.setEnabled(has_files)
        self.merge_btn.setEnabled(len(docx_files) >= 2)
        self.split_btn.setEnabled(len(docx_files) >= 1)
        self.extract_img_btn.setEnabled(len(docx_files) >= 1)

    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        if path.suffix.lower() == ".docx":
            try:
                meta = WordDocumentPlugin.inspect_docx_metadata(path)
                self.meta_label.setText(
                    f"标题：{meta['title'] or '未设置'} | 作者：{meta['author'] or '未知'} | "
                    f"段落：{meta['paragraph_count']} | 表格：{meta['table_count']} | "
                    f"图片：{meta['image_count']} | 字数：{meta['word_count']}"
                )
                self.preview_edit.setPlainText(meta.get("preview_text", ""))
                return
            except Exception as exc:
                self.meta_label.setText(f"DOCX 元信息读取失败：{exc}")
                return
        self.meta_label.setText(f"文件：{path.name} | 大小：{path.stat().st_size / 1024:.1f} KB")
        if path.suffix.lower() in {".txt", ".md", ".html", ".rtf"}:
            self.preview_edit.setPlainText(path.read_text(encoding="utf-8", errors="replace")[:2000])
        else:
            self.preview_edit.setPlainText("该二进制文档将在转换时由兼容引擎自动解析。")

    def start_conversion(self) -> list[TaskRecord]:
        if not self._files:
            return []
        target = str(self.target_combo.currentData())
        out_dir = Path(self._settings_service.settings.output_dir)
        opts = {"ocr_fallback": self.ocr_fallback_cb.isChecked()}
        records: list[TaskRecord] = []
        for p in self._files:
            rec = self._task_manager.submit(
                ConversionRequest(
                    input_path=p,
                    target_format=target,
                    output_dir=out_dir,
                    options=dict(opts),
                )
            )
            records.append(rec)
        self.status_label.setText(f"已提交 {len(records)} 个文档转换任务 → {target.upper()}")
        return records

    def merge_documents(self) -> TaskRecord | None:
        docx_files = [f for f in self._files if f.suffix.lower() == ".docx"]
        if len(docx_files) < 2:
            QMessageBox.information(self, "提示", "合并 Word 至少需要选择 2 个 DOCX 文件。")
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=docx_files[0],
                extra_inputs=docx_files[1:],
                target_format="docx",
                output_dir=out_dir,
                output_name="merged_document",
                options={"operation": "merge"},
            )
        )
        self.status_label.setText(f"已提交合并任务（共 {len(docx_files)} 份 DOCX）")
        return rec

    def split_document(self) -> TaskRecord | None:
        docx_files = [f for f in self._files if f.suffix.lower() == ".docx"]
        if not docx_files:
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=docx_files[0],
                target_format="docx",
                output_dir=out_dir,
                options={"operation": "split"},
            )
        )
        self.status_label.setText(f"已提交拆分任务：{docx_files[0].name}")
        return rec

    def extract_images(self) -> TaskRecord | None:
        docx_files = [f for f in self._files if f.suffix.lower() == ".docx"]
        if not docx_files:
            return None
        out_dir = Path(self._settings_service.settings.output_dir)
        rec = self._task_manager.submit(
            ConversionRequest(
                input_path=docx_files[0],
                target_format="docx",
                output_dir=out_dir,
                options={"operation": "extract_images"},
            )
        )
        self.status_label.setText(f"已提交图片提取任务：{docx_files[0].name}")
        return rec
