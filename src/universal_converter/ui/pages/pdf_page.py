"""PDF 工具箱专页：实时预览、页面缩略图、结构分类、合并拆分、导出、压缩加密与离线 OCR。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.exceptions import ConversionError
from universal_converter.core.models import ConversionRequest, TaskRecord
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.ocr_engine import OcrEnginePlugin
from universal_converter.plugins.pdf_engine import PdfEnginePlugin
from universal_converter.services.settings_service import SettingsService


class PdfPage(QWidget):
    """完整 PDF 处理、格式转换与离线 OCR 工作台。"""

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
        self._pdf_files: list[Path] = []
        self._current_pdf: Path | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        title = QLabel("PDF 工具箱与离线 OCR")
        title.setProperty("heading", "h1")
        subtitle = QLabel("自动识别原生文本/扫描件/混合型 PDF，支持预览缩略图、合并拆分、格式转换、压缩加解密与离线 OCR")
        subtitle.setProperty("muted", True)
        root.addWidget(title)
        root.addWidget(subtitle)

        # 顶部文件选择与结构识别状态栏
        top_card = QFrame()
        top_card.setProperty("card", True)
        top_row = QHBoxLayout(top_card)
        top_row.setContentsMargins(16, 10, 16, 10)
        top_row.setSpacing(10)

        self.pick_pdf_btn = QPushButton("选择 PDF 文件...")
        self.pick_pdf_btn.setProperty("primary", True)
        self.pick_pdf_btn.clicked.connect(self._pick_pdfs)
        top_row.addWidget(self.pick_pdf_btn)

        self.pdf_info_label = QLabel("尚未选择 PDF")
        self.pdf_info_label.setProperty("muted", True)
        top_row.addWidget(self.pdf_info_label, 1)

        self.type_badge = QLabel("等待检测")
        self.type_badge.setProperty("badge", "accent")
        top_row.addWidget(self.type_badge)
        root.addWidget(top_card)

        # 主体：左侧预览与缩略图，右侧多选项卡工具区
        body = QHBoxLayout()
        body.setSpacing(16)

        # 左：预览 + 页面缩略图列表
        left_card = QFrame()
        left_card.setProperty("card", True)
        left_card.setMinimumWidth(320)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(14, 12, 14, 12)
        l_layout.setSpacing(8)

        l_title = QLabel("PDF 页面预览与缩略图")
        l_title.setProperty("heading", "h2")
        l_layout.addWidget(l_title)

        self.preview_label = QLabel("选择 PDF 后显示当前页预览")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(210)
        self.preview_label.setStyleSheet("border: 1px dashed #888; border-radius: 8px;")
        l_layout.addWidget(self.preview_label, 2)

        self.thumb_list = QListWidget()
        self.thumb_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumb_list.setIconSize(QSize(64, 86))
        self.thumb_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.thumb_list.setMaximumHeight(130)
        self.thumb_list.currentRowChanged.connect(self._on_thumb_selected)
        l_layout.addWidget(self.thumb_list, 1)

        body.addWidget(left_card, 4)

        # 右：通用页码/密码 + 4个功能标签页
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        common_row = QHBoxLayout()
        common_row.addWidget(QLabel("页码范围："))
        self.pages_edit = QLineEdit("all")
        self.pages_edit.setPlaceholderText("例如 all 或 1,3-5")
        common_row.addWidget(self.pages_edit, 1)

        common_row.addWidget(QLabel("访问密码："))
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("加密 PDF 时填写")
        common_row.addWidget(self.password_edit, 1)
        r_layout.addLayout(common_row)

        self.tabs = QTabWidget()

        # Tab 1: 格式导出 (PDF -> PNG/JPG/WEBP/TXT/HTML/DOCX/XLSX)
        tab_export = QWidget()
        te_layout = QVBoxLayout(tab_export)
        te_row = QHBoxLayout()
        te_row.addWidget(QLabel("导出格式："))
        self.export_fmt_combo = QComboBox()
        for label, fmt in (
            ("PNG 图片", "png"),
            ("JPG 图片", "jpg"),
            ("WEBP 图片", "webp"),
            ("纯文本 TXT", "txt"),
            ("网页 HTML", "html"),
            ("Word 文档 DOCX（原生文本 PDF）", "docx"),
            ("Excel 表格 XLSX（表格型 PDF）", "xlsx"),
        ):
            self.export_fmt_combo.addItem(label, fmt)
        te_row.addWidget(self.export_fmt_combo, 1)

        te_row.addWidget(QLabel("DPI："))
        self.dpi_spin = QSpinBox()
        self.dpi_spin.setRange(72, 600)
        self.dpi_spin.setValue(150)
        te_row.addWidget(self.dpi_spin)
        te_layout.addLayout(te_row)

        self.export_btn = QPushButton("执行格式导出")
        self.export_btn.setProperty("primary", True)
        self.export_btn.clicked.connect(self.run_export)
        te_layout.addWidget(self.export_btn)
        te_layout.addStretch(1)
        self.tabs.addTab(tab_export, "格式导出")

        # Tab 2: 合并 / 拆分 / 页面操作
        tab_ops = QWidget()
        to_layout = QVBoxLayout(tab_ops)
        row_ms = QHBoxLayout()
        self.merge_btn = QPushButton("合并已选多个 PDF")
        self.merge_btn.clicked.connect(lambda: self.run_pdf_op("merge"))
        self.split_btn = QPushButton("按页拆分为单页 PDF")
        self.split_btn.clicked.connect(lambda: self.run_pdf_op("split"))
        self.extract_btn = QPushButton("提取指定页码")
        self.extract_btn.clicked.connect(lambda: self.run_pdf_op("extract"))
        row_ms.addWidget(self.merge_btn)
        row_ms.addWidget(self.split_btn)
        row_ms.addWidget(self.extract_btn)
        to_layout.addLayout(row_ms)

        row_ed = QHBoxLayout()
        self.delete_btn = QPushButton("删除指定页码")
        self.delete_btn.clicked.connect(lambda: self.run_pdf_op("delete"))
        self.rotate_btn = QPushButton("顺时针旋转 90°")
        self.rotate_btn.clicked.connect(lambda: self.run_pdf_op("rotate", rotate_angle=90))
        row_ed.addWidget(self.delete_btn)
        row_ed.addWidget(self.rotate_btn)
        to_layout.addLayout(row_ed)
        to_layout.addStretch(1)
        self.tabs.addTab(tab_ops, "合并与页面编辑")

        # Tab 3: 压缩与加密解密
        tab_sec = QWidget()
        ts_layout = QVBoxLayout(tab_sec)
        comp_row = QHBoxLayout()
        comp_row.addWidget(QLabel("图像重压缩质量："))
        self.comp_quality_spin = QSpinBox()
        self.comp_quality_spin.setRange(30, 95)
        self.comp_quality_spin.setValue(70)
        self.comp_quality_spin.setSuffix(" %")
        comp_row.addWidget(self.comp_quality_spin)
        self.compress_btn = QPushButton("压缩当前 PDF")
        self.compress_btn.setProperty("primary", True)
        self.compress_btn.clicked.connect(lambda: self.run_pdf_op("compress", image_quality=self.comp_quality_spin.value()))
        comp_row.addWidget(self.compress_btn)
        ts_layout.addLayout(comp_row)

        enc_row = QHBoxLayout()
        self.new_pw_edit = QLineEdit()
        self.new_pw_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.new_pw_edit.setPlaceholderText("输入新加密密码")
        enc_row.addWidget(self.new_pw_edit, 1)
        self.encrypt_btn = QPushButton("AES-256 加密")
        self.encrypt_btn.clicked.connect(lambda: self.run_pdf_op("encrypt", user_password=self.new_pw_edit.text().strip()))
        self.decrypt_btn = QPushButton("解密 PDF")
        self.decrypt_btn.clicked.connect(lambda: self.run_pdf_op("decrypt"))
        enc_row.addWidget(self.encrypt_btn)
        enc_row.addWidget(self.decrypt_btn)
        ts_layout.addLayout(enc_row)
        ts_layout.addStretch(1)
        self.tabs.addTab(tab_sec, "压缩与安全")

        # Tab 4: 离线 OCR 识别
        tab_ocr = QWidget()
        tocr_layout = QVBoxLayout(tab_ocr)
        ocr_plugin = self._dispatcher.registry.get_plugin("ocr_engine")
        model_msg = (
            ocr_plugin.check_model_status()["message"]
            if isinstance(ocr_plugin, OcrEnginePlugin)
            else "OCR 插件未加载"
        )
        self.ocr_status_label = QLabel(model_msg)
        self.ocr_status_label.setProperty("badge", "success")
        self.ocr_status_label.setWordWrap(True)
        tocr_layout.addWidget(self.ocr_status_label)

        ocr_row = QHBoxLayout()
        ocr_row.addWidget(QLabel("识别语言："))
        self.ocr_lang_combo = QComboBox()
        self.ocr_lang_combo.addItem("中英文混合（推荐）", "ch_en")
        self.ocr_lang_combo.addItem("中文", "ch")
        self.ocr_lang_combo.addItem("英文", "en")
        ocr_row.addWidget(self.ocr_lang_combo)

        ocr_row.addWidget(QLabel("输出："))
        self.ocr_out_combo = QComboBox()
        self.ocr_out_combo.addItem("纯文本 TXT", ("txt", "ocr"))
        self.ocr_out_combo.addItem("Word 文档 DOCX", ("docx", "ocr"))
        self.ocr_out_combo.addItem("可搜索 PDF（透明文字层）", ("pdf", "ocr_searchable"))
        ocr_row.addWidget(self.ocr_out_combo, 1)
        tocr_layout.addLayout(ocr_row)

        self.run_ocr_btn = QPushButton("开始扫描 PDF OCR 识别")
        self.run_ocr_btn.setProperty("primary", True)
        self.run_ocr_btn.clicked.connect(self.run_ocr)
        tocr_layout.addWidget(self.run_ocr_btn)
        tocr_layout.addStretch(1)
        self.tabs.addTab(tab_ocr, "OCR 文字识别")

        r_layout.addWidget(self.tabs, 1)
        body.addWidget(right_card, 6)
        root.addLayout(body, 1)

    def _pick_pdfs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择 PDF 文件（可多选用于合并）",
            str(Path.home()),
            "PDF 文件 (*.pdf);;所有文件 (*.*)",
        )
        if paths:
            self.load_pdfs([Path(p) for p in paths])

    def load_pdfs(self, paths: list[Path]) -> None:
        self._pdf_files = [p.expanduser().resolve() for p in paths if p.exists() and p.is_file()]
        if not self._pdf_files:
            return
        self._current_pdf = self._pdf_files[0]
        pw = self.password_edit.text()

        try:
            info = PdfEnginePlugin.analyze_pdf(self._current_pdf, password=pw)
            self.pdf_info_label.setText(
                f"{self._current_pdf.name}（共 {info['page_count']} 页，{info['file_size_bytes']/1024:.1f} KB"
                + (f"，已选 {len(self._pdf_files)} 个 PDF" if len(self._pdf_files) > 1 else "")
                + "）"
            )
            self.type_badge.setText(str(info["pdf_type_label"]))
            self._load_thumbnails(self._current_pdf, min(int(info["page_count"]), 12), pw)
        except ConversionError as exc:
            self.pdf_info_label.setText(exc.message)
            self.type_badge.setText("读取受限")

    def _load_thumbnails(self, pdf_path: Path, count: int, password: str) -> None:
        self.thumb_list.clear()
        if count <= 0:
            self.preview_label.setText("加密或空 PDF，暂无法渲染缩略图")
            return
        for i in range(count):
            try:
                png_bytes = PdfEnginePlugin.render_page_png_bytes(pdf_path, i, dpi=54, password=password)
                pix = QPixmap()
                pix.loadFromData(png_bytes)
                item = QListWidgetItem(QIcon(pix), f"第 {i + 1} 页")
                self.thumb_list.addItem(item)
            except Exception:
                break
        if self.thumb_list.count() > 0:
            self.thumb_list.setCurrentRow(0)

    def _on_thumb_selected(self, row: int) -> None:
        if row < 0 or self._current_pdf is None:
            return
        try:
            png_bytes = PdfEnginePlugin.render_page_png_bytes(
                self._current_pdf, row, dpi=96, password=self.password_edit.text()
            )
            pix = QPixmap()
            pix.loadFromData(png_bytes)
            self.preview_label.setPixmap(
                pix.scaled(280, 210, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
        except Exception:
            pass

    def run_export(self) -> list[TaskRecord]:
        if not self._pdf_files:
            return []
        target_fmt = str(self.export_fmt_combo.currentData())
        settings = self._settings_service.settings
        reqs = [
            ConversionRequest(
                input_path=p,
                source_format="pdf",
                target_format=target_fmt,
                output_dir=settings.resolved_output_dir(),
                options={
                    "pages": self.pages_edit.text().strip() or "all",
                    "dpi": self.dpi_spin.value(),
                    "password": self.password_edit.text(),
                },
                conflict_policy=settings.get_conflict_policy(),
            )
            for p in self._pdf_files
        ]
        submitted, rejected = self._task_manager.submit_batch(reqs)
        if rejected:
            QMessageBox.warning(self, "部分任务未提交", "\n".join(f"• {r.input_path.name}：{e}" for r, e in rejected))
        return submitted

    def run_pdf_op(self, operation: str, **extra_opts: object) -> TaskRecord | None:
        if not self._current_pdf:
            return None
        settings = self._settings_service.settings
        opts: dict[str, object] = {
            "operation": operation,
            "pages": self.pages_edit.text().strip() or "all",
            "password": self.password_edit.text(),
            **extra_opts,
        }
        req = ConversionRequest(
            input_path=self._current_pdf,
            extra_inputs=self._pdf_files[1:] if operation == "merge" else [],
            source_format="pdf",
            target_format="pdf",
            output_dir=settings.resolved_output_dir(),
            output_name=f"{self._current_pdf.stem}_{operation}",
            options=opts,
            conflict_policy=settings.get_conflict_policy(),
        )
        return self._task_manager.submit(req)

    def run_ocr(self) -> list[TaskRecord]:
        if not self._pdf_files:
            return []
        target_fmt, op = self.ocr_out_combo.currentData()
        settings = self._settings_service.settings
        reqs = [
            ConversionRequest(
                input_path=p,
                source_format="pdf",
                target_format=target_fmt,
                output_dir=settings.resolved_output_dir(),
                output_name=f"{p.stem}_ocr",
                options={
                    "engine": "ocr_engine",
                    "operation": op,
                    "ocr_lang": str(self.ocr_lang_combo.currentData()),
                    "dpi": 200,
                    "password": self.password_edit.text(),
                },
                conflict_policy=settings.get_conflict_policy(),
            )
            for p in self._pdf_files
        ]
        submitted, rejected = self._task_manager.submit_batch(reqs)
        if rejected:
            QMessageBox.warning(self, "OCR 提交提醒", "\n".join(f"• {r.input_path.name}：{e}" for r, e in rejected))
        return submitted
