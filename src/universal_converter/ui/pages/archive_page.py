"""压缩与安全解压工具中心页：文件/文件夹压缩、加密、内部文件预览、完整性检测与安全解压。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import ConversionRequest, TaskRecord, TaskType
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.archive_engine import ArchiveEnginePlugin
from universal_converter.services.settings_service import SettingsService


class ArchivePage(QWidget):
    """压缩与安全解压工作台。"""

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
        self._compress_targets: list[Path] = []
        self._current_archive: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("压缩与安全解压中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("支持 ZIP (AES 加密) / 7Z / TAR / TAR.GZ / GZ / BZ2 / XZ，内置防路径穿越、防压缩炸弹与符号链接拦截")
        subtitle.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧：压缩包预览与安全解压
        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        l_header = QHBoxLayout()
        l_title = QLabel("压缩包内容预览与安全解压")
        l_title.setProperty("heading", "h2")
        l_header.addWidget(l_title)
        l_header.addStretch(1)
        self.ratio_badge = QLabel("未加载压缩包")
        self.ratio_badge.setProperty("badge", "accent")
        l_header.addWidget(self.ratio_badge)
        l_layout.addLayout(l_header)

        top_btns = QHBoxLayout()
        self.open_archive_btn = QPushButton("选择压缩包预览")
        self.open_archive_btn.setProperty("primary", True)
        self.open_archive_btn.clicked.connect(self._browse_archive)
        self.verify_btn = QPushButton("完整性校验")
        self.verify_btn.clicked.connect(self._verify_archive)
        self.extract_btn = QPushButton("安全解压到输出目录")
        self.extract_btn.clicked.connect(self.start_extract)
        top_btns.addWidget(self.open_archive_btn)
        top_btns.addWidget(self.verify_btn)
        top_btns.addWidget(self.extract_btn)
        top_btns.addStretch(1)
        l_layout.addLayout(top_btns)

        self.preview_table = QTableWidget(0, 4)
        self.preview_table.setHorizontalHeaderLabels(["内部路径", "原始大小", "压缩后", "属性"])
        self.preview_table.verticalHeader().setVisible(False)
        hdr = self.preview_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        l_layout.addWidget(self.preview_table, 1)

        body.addWidget(left_card, 3)

        # 右侧：创建压缩包与安全参数
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        r_title = QLabel("创建压缩包 / 参数设置")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        pick_row = QHBoxLayout()
        self.pick_folder_btn = QPushButton("选择文件夹")
        self.pick_folder_btn.clicked.connect(self._pick_folder)
        self.pick_files_btn = QPushButton("选择文件")
        self.pick_files_btn.clicked.connect(self._pick_files)
        pick_row.addWidget(self.pick_folder_btn)
        pick_row.addWidget(self.pick_files_btn)
        r_layout.addLayout(pick_row)

        self.source_label = QLabel("待压缩项：尚未选择")
        self.source_label.setWordWrap(True)
        self.source_label.setProperty("muted", True)
        r_layout.addWidget(self.source_label)

        form = QFormLayout()
        form.setSpacing(10)

        self.format_combo = QComboBox()
        self.format_combo.addItems(["zip", "7z", "tar.gz", "tar", "gz", "bz2", "xz"])
        form.addRow("目标格式：", self.format_combo)

        self.level_spin = QSpinBox()
        self.level_spin.setRange(0, 9)
        self.level_spin.setValue(6)
        form.addRow("压缩等级 (0-9)：", self.level_spin)

        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("可选（ZIP AES / 7Z，绝不写入日志）")
        form.addRow("加密/解压密码：", self.password_edit)

        self.exclude_edit = QLineEdit()
        self.exclude_edit.setPlaceholderText("例如：*.tmp,*.log,__pycache__")
        form.addRow("排除通配符：", self.exclude_edit)

        r_layout.addLayout(form)
        r_layout.addStretch(1)

        self.compress_btn = QPushButton("开始压缩归档")
        self.compress_btn.setProperty("primary", True)
        self.compress_btn.clicked.connect(self.start_compress)
        r_layout.addWidget(self.compress_btn)

        self.status_label = QLabel("安全护栏已启用：默认限制单次解压总量 2 GB、文件数 10,000、拦截路径穿越与符号链接。")
        self.status_label.setWordWrap(True)
        self.status_label.setProperty("muted", True)
        r_layout.addWidget(self.status_label)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_archive(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择压缩包",
            "",
            "压缩归档 (*.zip *.7z *.tar *.tar.gz *.tgz *.gz *.bz2 *.xz *.rar);;所有文件 (*.*)",
        )
        if file_path:
            self.load_archive(Path(file_path))

    def load_archive(self, archive_path: Path) -> None:
        self._current_archive = Path(archive_path).expanduser().resolve()
        try:
            info = ArchiveEnginePlugin.inspect_archive(self._current_archive, password=self.password_edit.text())
            self.preview_table.setRowCount(0)
            for entry in info["entries"][:500]:
                row = self.preview_table.rowCount()
                self.preview_table.insertRow(row)
                self.preview_table.setItem(row, 0, QTableWidgetItem(str(entry["name"])))
                self.preview_table.setItem(row, 1, QTableWidgetItem(f"{entry['size']} B"))
                self.preview_table.setItem(row, 2, QTableWidgetItem(f"{entry['compressed_size']} B"))
                flags = []
                if entry["encrypted"]:
                    flags.append("加密")
                if entry["is_symlink"]:
                    flags.append("⚠ 符号链接(将拦截)")
                if entry["is_dir"]:
                    flags.append("目录")
                self.preview_table.setItem(row, 3, QTableWidgetItem(" / ".join(flags) or "普通文件"))
            enc_tag = " · 已加密" if info["encrypted"] else ""
            self.ratio_badge.setText(
                f"{info['file_count']} 个文件 · 压缩率 {info['compression_ratio_percent']}%{enc_tag}"
            )
            self.status_label.setText(f"已预览：{self._current_archive.name}")
        except Exception as exc:
            self.status_label.setText(f"预览失败：{exc}")

    def _verify_archive(self) -> None:
        if self._current_archive is None:
            QMessageBox.information(self, "提示", "请先选择一个压缩包。")
            return
        ok, msg = ArchiveEnginePlugin.test_integrity(self._current_archive, password=self.password_edit.text())
        self.status_label.setText(f"完整性检测：{'通过' if ok else '异常'} — {msg}")

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择待压缩文件夹")
        if folder:
            self._compress_targets = [Path(folder)]
            self.source_label.setText(f"待压缩文件夹：{Path(folder).name}")

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "选择待压缩文件")
        if files:
            self._compress_targets = [Path(f) for f in files]
            self.source_label.setText(f"待压缩文件：共 {len(files)} 个（{Path(files[0]).name} 等）")

    def start_compress(self) -> TaskRecord | None:
        if not self._compress_targets:
            QMessageBox.information(self, "提示", "请先选择要压缩的文件或文件夹。")
            return None
        target = self.format_combo.currentText().strip().lower()
        out_dir = Path(self._settings_service.settings.default_output_dir)
        req = ConversionRequest(
            input_path=self._compress_targets[0],
            extra_inputs=self._compress_targets[1:],
            target_format=target,
            output_dir=out_dir,
            options={
                "operation": "compress",
                "compression_level": self.level_spin.value(),
                "password": self.password_edit.text(),
                "exclude_patterns": self.exclude_edit.text().strip(),
            },
            conflict_policy=self._settings_service.settings.conflict_policy,
            task_type=TaskType.ARCHIVE_COMPRESS,
        )
        rec = self._task_manager.submit(req)
        self.status_label.setText(f"已提交压缩任务：{self._compress_targets[0].name} → {target.upper()}")
        return rec

    def start_extract(self) -> TaskRecord | None:
        if self._current_archive is None:
            QMessageBox.information(self, "提示", "请先选择一个压缩包。")
            return None
        out_dir = Path(self._settings_service.settings.default_output_dir)
        req = ConversionRequest(
            input_path=self._current_archive,
            target_format="folder",
            output_dir=out_dir,
            options={
                "operation": "extract",
                "password": self.password_edit.text(),
            },
            conflict_policy=self._settings_service.settings.conflict_policy,
            task_type=TaskType.ARCHIVE_EXTRACT,
        )
        rec = self._task_manager.submit(req)
        self.status_label.setText(f"已提交安全解压任务：{self._current_archive.name}")
        return rec
