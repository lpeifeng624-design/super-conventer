"""Unified Preview & Lightweight Editor workspace page (Phase 11).

Decouples Preview (`PreviewEngine`), Lightweight Editing (`editor`), and
Conversion (hands off modified files via `send_to_converter` signal).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter.editor import (
    ExcelLightweightEditor,
    ImageLightweightEditor,
    MediaLightweightEditor,
    PdfLightweightEditor,
    TextLightweightEditor,
)
from universal_converter.preview import PreviewEngine, PreviewPayload, create_default_preview_engine
from universal_converter.ui.widgets.mascot_widget import MascotWidget


class PreviewEditorPage(QWidget):
    """全格式文件预览中心与轻量编辑器工作区。"""

    send_to_converter = Signal(Path)

    def __init__(self, preview_engine: Optional[PreviewEngine] = None, parent=None) -> None:
        super().__init__(parent)
        self.engine = preview_engine or create_default_preview_engine()
        self.image_editor = ImageLightweightEditor()
        self.pdf_editor = PdfLightweightEditor()
        self.text_editor = TextLightweightEditor()
        self.excel_editor = ExcelLightweightEditor()
        self.media_editor = MediaLightweightEditor()

        self._loaded_files: list[Path] = []
        self._current_file: Optional[Path] = None
        self._last_saved_file: Optional[Path] = None
        self._current_payload: Optional[PreviewPayload] = None
        self._current_page_index: int = 0
        self._current_zoom: float = 1.0
        self._current_rotation: int = 0
        self._is_editing: bool = False
        self._raw_pixmap: Optional[QPixmap] = None

        self._build_ui()
        self._bind_shortcuts()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 10)
        root.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title = QLabel("文件预览与轻量编辑")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addStretch(1)

        self.open_btn = QPushButton("打开文件 (Ctrl+O)")
        self.open_btn.clicked.connect(self._on_open_dialog)
        header.addWidget(self.open_btn)

        self.toggle_edit_btn = QPushButton("🔒 只读模式（点击启用编辑）")
        self.toggle_edit_btn.setCheckable(True)
        self.toggle_edit_btn.clicked.connect(self._on_toggle_edit_mode)
        header.addWidget(self.toggle_edit_btn)

        self.save_as_btn = QPushButton("另存为新文件 (Ctrl+Shift+S)")
        self.save_as_btn.clicked.connect(self._on_save_as)
        header.addWidget(self.save_as_btn)

        self.send_convert_btn = QPushButton("🔄 发送至格式转换")
        self.send_convert_btn.clicked.connect(self._on_send_to_converter)
        header.addWidget(self.send_convert_btn)
        root.addLayout(header)

        # Main 3-pane splitter
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # --- Left Pane: File List + Outline ---
        left_panel = QFrame()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(6, 6, 6, 6)
        left_layout.setSpacing(6)

        left_layout.addWidget(QLabel("已加载文件"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._on_file_selected)
        left_layout.addWidget(self.file_list, 1)

        left_layout.addWidget(QLabel("目录 / 页面 / 工作表"))
        self.outline_list = QListWidget()
        self.outline_list.itemClicked.connect(self._on_outline_clicked)
        left_layout.addWidget(self.outline_list, 1)
        splitter.addWidget(left_panel)

        # --- Center Pane: Toolbar + Auto-switching Preview/Editor ---
        center_panel = QFrame()
        center_layout = QVBoxLayout(center_panel)
        center_layout.setContentsMargins(6, 6, 6, 6)
        center_layout.setSpacing(6)

        toolbar = QHBoxLayout()
        self.zoom_out_btn = QPushButton("－ 缩小")
        self.zoom_out_btn.clicked.connect(lambda: self.adjust_zoom(-0.2))
        toolbar.addWidget(self.zoom_out_btn)

        self.zoom_in_btn = QPushButton("＋ 放大")
        self.zoom_in_btn.clicked.connect(lambda: self.adjust_zoom(0.2))
        toolbar.addWidget(self.zoom_in_btn)

        self.rotate_btn = QPushButton("↻ 旋转 90°")
        self.rotate_btn.clicked.connect(self._on_rotate_preview)
        toolbar.addWidget(self.rotate_btn)

        self.undo_btn = QPushButton("↩ 撤销")
        self.undo_btn.clicked.connect(self._on_undo)
        toolbar.addWidget(self.undo_btn)

        self.redo_btn = QPushButton("↪ 重做")
        self.redo_btn.clicked.connect(self._on_redo)
        toolbar.addWidget(self.redo_btn)

        self.format_json_btn = QPushButton("格式化 JSON/XML")
        self.format_json_btn.clicked.connect(self._on_format_structured_text)
        toolbar.addWidget(self.format_json_btn)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索文本 (Ctrl+F)...")
        self.search_input.returnPressed.connect(self._on_search)
        toolbar.addWidget(self.search_input, 1)
        center_layout.addLayout(toolbar)

        self.center_stack = QStackedWidget()
        # 0: Visual image/PDF/3D/keyframe canvas
        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_label = QLabel("请导入文件以开始预览")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_scroll.setWidget(self.image_label)
        self.center_stack.addWidget(self.image_scroll)

        # 1: Text / Code / Office / Archive viewer & lightweight editor
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.center_stack.addWidget(self.text_edit)

        # 2: Unsupported / Empty message view
        self.notice_label = QLabel("打开本地文件即可预览属性、内容，并在安全只读保护下进行轻量编辑。")
        self.notice_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notice_label.setWordWrap(True)
        self.center_stack.addWidget(self.notice_label)

        self.center_stack.setCurrentIndex(2)
        center_layout.addWidget(self.center_stack, 1)
        splitter.addWidget(center_panel)

        # --- Right Pane: Properties + Lightweight Edit Actions ---
        right_panel = QFrame()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 6, 6, 6)
        right_layout.setSpacing(6)

        right_layout.addWidget(QLabel("文件属性与元数据"))
        self.meta_view = QPlainTextEdit()
        self.meta_view.setReadOnly(True)
        right_layout.addWidget(self.meta_view, 2)

        right_layout.addWidget(QLabel("轻量编辑工具（默认另存新文件）"))
        self.quick_rotate_save_btn = QPushButton("图片/PDF 旋转90°并另存")
        self.quick_rotate_save_btn.clicked.connect(self._on_quick_rotate_save)
        right_layout.addWidget(self.quick_rotate_save_btn)

        self.quick_watermark_btn = QPushButton("图片/PDF 添加文字水印并另存")
        self.quick_watermark_btn.clicked.connect(self._on_quick_watermark)
        right_layout.addWidget(self.quick_watermark_btn)

        self.quick_export_csv_btn = QPushButton("Excel 导出当前工作表为 CSV")
        self.quick_export_csv_btn.clicked.connect(self._on_quick_export_csv)
        right_layout.addWidget(self.quick_export_csv_btn)

        self.quick_media_shot_btn = QPushButton("视频截取当前画面 (PNG)")
        self.quick_media_shot_btn.clicked.connect(self._on_quick_media_screenshot)
        right_layout.addWidget(self.quick_media_shot_btn)

        self.clear_cache_btn = QPushButton("🧹 清理预览缓存并释放资源")
        self.clear_cache_btn.clicked.connect(self.release_all)
        right_layout.addWidget(self.clear_cache_btn)
        splitter.addWidget(right_panel)

        splitter.setSizes([210, 620, 270])

        # Bottom Status Bar
        bottom = QHBoxLayout()
        self.status_label = QLabel("就绪 · 只读保护已开启 · 本地离线处理")
        bottom.addWidget(self.status_label, 1)
        self.zoom_label = QLabel("缩放: 100%")
        bottom.addWidget(self.zoom_label)
        root.addLayout(bottom)

    def _bind_shortcuts(self) -> None:
        self._shortcuts = [
            QShortcut(QKeySequence("Ctrl+O"), self, activated=self._on_open_dialog),
            QShortcut(QKeySequence("Ctrl+S"), self, activated=self._on_save_as),
            QShortcut(QKeySequence("Ctrl+Shift+S"), self, activated=self._on_save_as),
            QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search),
            QShortcut(QKeySequence("Ctrl++"), self, activated=lambda: self.adjust_zoom(0.2)),
            QShortcut(QKeySequence("Ctrl+="), self, activated=lambda: self.adjust_zoom(0.2)),
            QShortcut(QKeySequence("Ctrl+-"), self, activated=lambda: self.adjust_zoom(-0.2)),
            QShortcut(QKeySequence("Esc"), self, activated=self._on_escape),
        ]

    # --- Public API ---
    def load_files(self, paths: list[Path]) -> None:
        for raw in paths:
            p = Path(raw).resolve()
            if p not in self._loaded_files:
                self._loaded_files.append(p)
                item = QListWidgetItem(p.name)
                item.setToolTip(str(p))
                self.file_list.addItem(item)
        if self._loaded_files:
            self.file_list.setCurrentRow(len(self._loaded_files) - 1)

    def open_file(self, path: Path) -> PreviewPayload:
        """Open a file in read-only mode by default and render its preview."""
        resolved = Path(path).resolve()
        self._current_file = resolved
        self._last_saved_file = None
        self._current_page_index = 0
        self._current_zoom = 1.0
        self._current_rotation = 0
        self._set_edit_mode(False)
        return self._refresh_preview()

    def adjust_zoom(self, delta: float) -> None:
        self._current_zoom = max(0.25, min(4.0, round(self._current_zoom + delta, 2)))
        self.zoom_label.setText(f"缩放: {int(self._current_zoom * 100)}%")
        if self._raw_pixmap is not None and not self._raw_pixmap.isNull():
            scaled = self._raw_pixmap.scaled(
                int(self._raw_pixmap.width() * self._current_zoom),
                int(self._raw_pixmap.height() * self._current_zoom),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.image_label.setPixmap(scaled)

    def release_all(self) -> None:
        """Release all preview handles, caches, and open workbook resources."""
        self.engine.release_resources()
        self.engine.clear_cache()
        self.excel_editor.close()
        self._raw_pixmap = None
        self.status_label.setText("已清理预览缓存并释放全部文件句柄")

    # --- Internal Rendering & Events ---
    def _refresh_preview(self, **extra_opts) -> PreviewPayload:
        assert self._current_file is not None
        opts = {
            "page": self._current_page_index,
            "zoom": self._current_zoom,
            "rotate": self._current_rotation,
        }
        opts.update(extra_opts)
        payload = self.engine.generate_preview(self._current_file, options=opts)
        self._current_payload = payload
        self._populate_metadata(payload)
        self._populate_outline(payload)

        if not payload.success:
            self.center_stack.setCurrentIndex(2)
            self.notice_label.setText(payload.error_message or "当前格式不支持预览")
        elif payload.image_bytes:
            pix = QPixmap()
            pix.loadFromData(payload.image_bytes)
            self._raw_pixmap = pix
            self.image_label.setPixmap(pix)
            self.center_stack.setCurrentIndex(0)
        else:
            self.text_edit.setPlainText(payload.text_content or "")
            self.text_edit.setReadOnly(not self._is_editing)
            self.center_stack.setCurrentIndex(1)
            if payload.preview_mode == "text":
                self.text_editor.open(self._current_file, read_only=not self._is_editing)

        mode_str = "编辑模式" if self._is_editing else "只读保护"
        self.status_label.setText(
            f"{self._current_file.name} · {payload.preview_mode} · {mode_str}"
        )
        self.zoom_label.setText(f"缩放: {int(self._current_zoom * 100)}%")
        return payload

    def _populate_metadata(self, payload: PreviewPayload) -> None:
        m = payload.metadata
        if m is None:
            self.meta_view.setPlainText(payload.error_message or "无元数据")
            return
        lines = [
            f"文件名: {m.file_name}",
            f"类别: {m.preview_mode} ({m.detected_format})",
            f"大小: {m.file_size_bytes:,} 字节",
            f"适配器: {m.adapter_id}",
            f"支持轻量编辑: {'是' if m.editable else '否（只读）'}",
            f"严格排版还原: {'是' if m.is_exact_layout else '否（结构化/投影预览）'}",
        ]
        all_warnings = list(m.warnings) + list(payload.warnings)
        if all_warnings:
            lines.append("\n提示与限制:")
            for w in dict.fromkeys(all_warnings):
                lines.append(f"- {w}")
        if m.attributes:
            lines.append("\n详细信息:")
            for k, v in list(m.attributes.items())[:18]:
                lines.append(f"- {k}: {v}")
        self.meta_view.setPlainText("\n".join(lines))

    def _populate_outline(self, payload: PreviewPayload) -> None:
        self.outline_list.clear()
        m = payload.metadata
        if payload.preview_mode == "pdf" and m and m.page_count > 1:
            for i in range(m.page_count):
                item = QListWidgetItem(f"第 {i + 1} 页")
                item.setData(Qt.ItemDataRole.UserRole, ("pdf_page", i))
                self.outline_list.addItem(item)
        elif payload.preview_mode == "office":
            sheets = payload.structured_data.get("sheets") or (m.attributes.get("sheets") if m else None)
            if isinstance(sheets, list):
                for s in sheets[:100]:
                    item = QListWidgetItem(str(s))
                    item.setData(Qt.ItemDataRole.UserRole, ("sheet", str(s)))
                    self.outline_list.addItem(item)
        elif payload.preview_mode == "archive":
            entries = payload.structured_data.get("entries") or []
            for e in entries[:200]:
                name = e.get("name", "") if isinstance(e, dict) else str(e)
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, ("archive_entry", name))
                self.outline_list.addItem(item)

    def _set_edit_mode(self, enabled: bool) -> None:
        self._is_editing = enabled
        self.toggle_edit_btn.setChecked(enabled)
        self.toggle_edit_btn.setText(
            "✏ 编辑模式（默认另存新文件）" if enabled else "🔒 只读模式（点击启用编辑）"
        )
        self.text_edit.setReadOnly(not enabled)
        if enabled and self._current_file is not None:
            if self.text_editor.source_path == self._current_file:
                self.text_editor.unlock_editing()

    def _on_open_dialog(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "选择要预览或编辑的文件")
        if files:
            self.load_files([Path(f) for f in files])

    def _on_file_selected(self, row: int) -> None:
        if 0 <= row < len(self._loaded_files):
            self.open_file(self._loaded_files[row])

    def _on_outline_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data or self._current_file is None:
            return
        kind, value = data
        if kind == "pdf_page":
            self._current_page_index = int(value)
            self._refresh_preview()
        elif kind == "sheet":
            self._refresh_preview(sheet=str(value))

    def _on_toggle_edit_mode(self, checked: bool) -> None:
        if self._current_payload is not None and not self._current_payload.success:
            self._set_edit_mode(False)
            return
        self._set_edit_mode(checked)

    def _on_rotate_preview(self) -> None:
        if self._current_file is None:
            return
        self._current_rotation = (self._current_rotation + 90) % 360
        self._refresh_preview()

    def _on_undo(self) -> None:
        if self._is_editing and self.text_editor.can_undo:
            self.text_edit.setPlainText(self.text_editor.undo())
        else:
            self.text_edit.undo()

    def _on_redo(self) -> None:
        if self._is_editing and self.text_editor.can_redo:
            self.text_edit.setPlainText(self.text_editor.redo())
        else:
            self.text_edit.redo()

    def _on_format_structured_text(self) -> None:
        if self._current_file is None or not self._is_editing:
            return
        ext = self._current_file.suffix.lower()
        self.text_editor.set_content(self.text_edit.toPlainText())
        try:
            if ext == ".json":
                formatted = self.text_editor.format_json()
            elif ext == ".xml":
                formatted = self.text_editor.format_xml()
            else:
                return
            self.text_edit.setPlainText(formatted)
            self.status_label.setText(f"已格式化 {ext.upper()} 内容（尚未保存）")
        except Exception as exc:
            self.status_label.setText(f"格式化失败：{exc}")

    def _on_save_as(self) -> None:
        if self._current_file is None or not self._is_editing:
            self.status_label.setText("当前为只读模式，请先启用编辑后再保存")
            return
        if self._current_payload and self._current_payload.preview_mode == "text":
            self.text_editor.set_content(self.text_edit.toPlainText())
            res = self.text_editor.save(allow_overwrite=False)
            if res.success and res.output_path:
                self._last_saved_file = res.output_path
                self.status_label.setText(res.message)

    def _on_quick_rotate_save(self) -> None:
        if self._current_file is None or self._current_payload is None:
            return
        mode = self._current_payload.preview_mode
        try:
            if mode == "image":
                res = self.image_editor.rotate(self._current_file, 90)
            elif mode == "pdf":
                res = self.pdf_editor.rotate_pages(
                    self._current_file, 90, pages=[self._current_page_index]
                )
            else:
                self.status_label.setText("仅图片与 PDF 支持旋转保存")
                return
            self._last_saved_file = res.output_path
            self.status_label.setText(res.message)
        except Exception as exc:
            self.status_label.setText(f"旋转保存失败：{exc}")

    def _on_quick_watermark(self) -> None:
        if self._current_file is None or self._current_payload is None:
            return
        text, ok = QInputDialog.getText(self, "添加文字水印", "水印内容：", text="Universal Converter")
        if not ok or not text.strip():
            return
        mode = self._current_payload.preview_mode
        try:
            if mode == "image":
                res = self.image_editor.add_watermark(self._current_file, text.strip())
            elif mode == "pdf":
                res = self.pdf_editor.add_watermark(self._current_file, text.strip())
            else:
                self.status_label.setText("仅图片与 PDF 支持快速文字水印")
                return
            self._last_saved_file = res.output_path
            self.status_label.setText(res.message)
        except Exception as exc:
            self.status_label.setText(f"水印添加失败：{exc}")

    def _on_quick_export_csv(self) -> None:
        if self._current_file is None or self._current_file.suffix.lower() != ".xlsx":
            self.status_label.setText("请先打开 .xlsx 文件以导出 CSV")
            return
        try:
            self.excel_editor.open(self._current_file, read_only=True)
            res = self.excel_editor.export_sheet_csv()
            self._last_saved_file = res.output_path
            self.status_label.setText(res.message)
        except Exception as exc:
            self.status_label.setText(f"导出 CSV 失败：{exc}")
        finally:
            self.excel_editor.close()

    def _on_quick_media_screenshot(self) -> None:
        if self._current_file is None or self._current_payload is None:
            return
        if self._current_payload.preview_mode != "media":
            self.status_label.setText("请先打开视频文件以截取画面")
            return
        try:
            res = self.media_editor.capture_screenshot(self._current_file, timestamp_sec=0.5)
            self._last_saved_file = res.output_path
            self.status_label.setText(res.message)
        except Exception as exc:
            self.status_label.setText(f"视频截图失败：{exc}")

    def _on_send_to_converter(self) -> None:
        target = self._last_saved_file or self._current_file
        if target is None:
            QMessageBox.information(self, "提示", "请先打开或保存一个文件。")
            return
        self.send_to_converter.emit(target)
        self.status_label.setText(f"已将 {target.name} 发送至格式转换引擎")

    def _focus_search(self) -> None:
        self.search_input.setFocus()
        self.search_input.selectAll()

    def _on_search(self) -> None:
        query = self.search_input.text().strip()
        if not query or self._current_file is None:
            return
        if self.center_stack.currentIndex() == 1:
            found = self.text_edit.find(query)
            self.status_label.setText(
                f"已定位匹配项: {query}" if found else f"未找到匹配项: {query}"
            )

    def _on_escape(self) -> None:
        self.search_input.clearFocus()
        if self._is_editing:
            self._set_edit_mode(False)
            self.status_label.setText("已按 Esc 退出编辑模式，恢复只读保护")
