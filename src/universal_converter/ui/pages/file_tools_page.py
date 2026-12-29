"""文件工具箱页：魔数真实格式检测、MD5/SHA-256 哈希校验、编码检测、重复文件查找与预览式批量重命名。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.models import ConflictPolicy
from universal_converter.services.file_tools_service import FileToolsService, RenamePlanItem


class FileToolsPage(QWidget):
    """通用文件体检、哈希校验、查重与预览式批量重命名工具箱。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rename_files: list[Path] = []
        self._rename_plans: list[RenamePlanItem] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        title = QLabel("通用文件工具箱")
        title.setProperty("heading", "h1")
        subtitle = QLabel(
            "提供文件魔数真实格式识别、后缀伪装警告、流式 MD5/SHA-256 哈希、编码检测、目录重复文件查找与防覆盖批量重命名"
        )
        subtitle.setProperty("muted", True)
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧：文件体检与重复文件扫描
        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        l_title = QLabel("文件体检 / 哈希 / 编码 / 查重")
        l_title.setProperty("heading", "h2")
        l_layout.addWidget(l_title)

        btn_row = QHBoxLayout()
        self.inspect_btn = QPushButton("选择文件体检")
        self.inspect_btn.setProperty("primary", True)
        self.inspect_btn.clicked.connect(self._pick_inspect_file)
        self.dup_btn = QPushButton("扫描目录重复文件")
        self.dup_btn.clicked.connect(self._scan_duplicates)
        btn_row.addWidget(self.inspect_btn)
        btn_row.addWidget(self.dup_btn)
        btn_row.addStretch(1)
        l_layout.addLayout(btn_row)

        self.report_view = QTextEdit()
        self.report_view.setReadOnly(True)
        self.report_view.setPlaceholderText("选择文件后展示魔数格式、MIME、后缀是否伪装、MD5/SHA-256、文本编码及完整性校验结果。")
        l_layout.addWidget(self.report_view, 1)

        body.addWidget(left_card, 2)

        # 右侧：预览式批量重命名
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(10)

        r_title = QLabel("安全批量重命名（必须先预览，绝不静默覆盖）")
        r_title.setProperty("heading", "h2")
        r_layout.addWidget(r_title)

        pick_row = QHBoxLayout()
        self.pick_rename_btn = QPushButton("选择待重命名文件")
        self.pick_rename_btn.clicked.connect(self._pick_rename_files)
        self.preview_btn = QPushButton("生成重命名预览")
        self.preview_btn.setProperty("primary", True)
        self.preview_btn.clicked.connect(self.refresh_rename_preview)
        self.exec_rename_btn = QPushButton("执行重命名")
        self.exec_rename_btn.clicked.connect(self._execute_rename)
        pick_row.addWidget(self.pick_rename_btn)
        pick_row.addWidget(self.preview_btn)
        pick_row.addWidget(self.exec_rename_btn)
        pick_row.addStretch(1)
        r_layout.addLayout(pick_row)

        form = QFormLayout()
        form.setSpacing(8)
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("查找文本或正则表达式")
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("替换为")
        self.prefix_input = QLineEdit()
        self.prefix_input.setPlaceholderText("可选前缀，如 v2_")
        self.suffix_input = QLineEdit()
        self.suffix_input.setPlaceholderText("可选后缀，如 _final")
        self.regex_chk = QCheckBox("启用正则表达式匹配")
        form.addRow("查找：", self.find_input)
        form.addRow("替换：", self.replace_input)
        form.addRow("前缀：", self.prefix_input)
        form.addRow("后缀：", self.suffix_input)
        form.addRow(self.regex_chk)
        r_layout.addLayout(form)

        self.rename_table = QTableWidget(0, 3)
        self.rename_table.setHorizontalHeaderLabels(["原文件名", "预览新文件名", "状态"])
        self.rename_table.verticalHeader().setVisible(False)
        hdr = self.rename_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        r_layout.addWidget(self.rename_table, 1)

        body.addWidget(right_card, 3)
        layout.addLayout(body, 1)

    def _pick_inspect_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "选择需要体检的文件", "", "所有文件 (*.*)")
        if path_str:
            self.inspect_file(Path(path_str))

    def inspect_file(self, path: Path) -> dict[str, object]:
        report = FileToolsService.inspect_file_full(path)
        mismatch = "⚠ 是（扩展名与真实魔数不一致！）" if report["extension_mismatch"] else "否（一致）"
        lines = [
            f"文件名：{report['filename']}（{report['size_bytes']:,} 字节）",
            f"真实格式：{report['detected_format']}（分类：{report['category']}，识别方式：{report['detection_method']}）",
            f"声称扩展名：{report['declared_extension']} | 后缀不一致：{mismatch}",
            f"MIME 类型：{report['mime_type']}",
            f"文本编码：{report['encoding']}（置信度：{report['encoding_confidence']}）",
            f"完整性检查：{'通过' if report['integrity_ok'] else '异常'}（{report['integrity_message']}）",
            f"MD5：{report['md5']}",
            f"SHA-256：{report['sha256']}",
            f"修改时间：{report['modified_at']}",
        ]
        self.report_view.setPlainText("\n".join(lines))
        return report

    def _scan_duplicates(self) -> None:
        dir_str = QFileDialog.getExistingDirectory(self, "选择要扫描重复文件的文件夹")
        if not dir_str:
            return
        groups = FileToolsService.find_duplicates([Path(dir_str)])
        if not groups:
            self.report_view.setPlainText(f"扫描目录：{dir_str}\n未发现内容完全相同的重复文件。")
            return
        lines = [f"扫描目录：{dir_str}", f"共发现 {len(groups)} 组重复文件：", ""]
        for idx, grp in enumerate(groups, 1):
            lines.append(f"【重复组 #{idx}】（{len(grp)} 个文件，单文件 {grp[0].stat().st_size:,} 字节）")
            for p in grp:
                lines.append(f"  - {p}")
        self.report_view.setPlainText("\n".join(lines))

    def _pick_rename_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要批量重命名的文件", "", "所有文件 (*.*)")
        if paths:
            self._rename_files = [Path(p) for p in paths]
            self.refresh_rename_preview()

    def refresh_rename_preview(self) -> list[RenamePlanItem]:
        if not self._rename_files:
            return []
        try:
            self._rename_plans = FileToolsService.preview_batch_rename(
                self._rename_files,
                find_text=self.find_input.text(),
                replace_text=self.replace_input.text(),
                prefix=self.prefix_input.text(),
                suffix=self.suffix_input.text(),
                use_regex=self.regex_chk.isChecked(),
                conflict_policy=ConflictPolicy.RENAME,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "预览失败", str(exc))
            return []

        self.rename_table.setRowCount(len(self._rename_plans))
        for row, plan in enumerate(self._rename_plans):
            self.rename_table.setItem(row, 0, QTableWidgetItem(plan.source.name))
            self.rename_table.setItem(row, 1, QTableWidgetItem(plan.target.name))
            self.rename_table.setItem(row, 2, QTableWidgetItem(plan.status))
        return self._rename_plans

    def _execute_rename(self) -> None:
        if not self._rename_plans:
            QMessageBox.information(self, "提示", "请先选择文件并生成重命名预览。")
            return
        done = FileToolsService.execute_batch_rename(self._rename_plans)
        QMessageBox.information(self, "重命名完成", f"已安全完成 {len(done)} 个文件的重命名。")
        self._rename_files = [dst for _, dst in done]
        self._rename_plans = []
        self.refresh_rename_preview()
