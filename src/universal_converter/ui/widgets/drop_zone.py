"""首页核心拖拽上传区组件（方案 A · 极简原生效率风）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)


class FileDropZone(QFrame):
    """极简原生风拖拽区：居中大留白虚线框 + 清晰格式说明 + 主按钮选择。"""

    files_selected = Signal(list)  # list[Path]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(162)
        self._set_dragging(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_row = QHBoxLayout()
        icon_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_badge = QLabel("⇄")
        self.icon_badge.setObjectName("BrandIcon")
        self.icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_badge.setFixedSize(40, 40)
        icon_row.addWidget(self.icon_badge)
        layout.addLayout(icon_row)

        self.title_label = QLabel("拖入文件或文件夹到这里")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600; background: transparent;")
        layout.addWidget(self.title_label)

        self.subtitle_label = QLabel(
            "或点击下方按钮选择 · 支持图片、PDF、Office、音视频、压缩包、3D、电子书与字体（16 大本地引擎）"
        )
        self.subtitle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.subtitle_label.setProperty("muted", True)
        self.subtitle_label.setWordWrap(True)
        layout.addWidget(self.subtitle_label)

        btn_row = QHBoxLayout()
        btn_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_row.setSpacing(10)

        self.browse_btn = QPushButton("选择文件...")
        self.browse_btn.setProperty("primary", True)
        self.browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_btn.clicked.connect(self._open_file_dialog)
        btn_row.addWidget(self.browse_btn)

        self.status_pill = QLabel("100% 本地离线处理")
        self.status_pill.setProperty("badge", "accent")
        btn_row.addWidget(self.status_pill)

        layout.addLayout(btn_row)

    def set_mascot_state(
        self,
        mood: str,
        sticker_text: str,
        *,
        bg_color: str = "",
        animate: bool = False,
    ) -> None:
        """兼容接口：将任务状态映射为极简状态胶囊文案。"""
        badge_map = {
            "working": ("正在转换...", "accent"),
            "proud": ("转换完成", "success"),
            "collapsed": ("转换失败，请查看详情", "danger"),
            "shocked": ("松开鼠标即可导入", "accent"),
        }
        text, badge_kind = badge_map.get(mood, ("100% 本地离线处理", "accent"))
        if mood == "confused" and "收到" in sticker_text:
            text, badge_kind = ("已载入文件，等待转换", "accent")
        self.status_pill.setText(text)
        self.status_pill.setProperty("badge", badge_kind)
        self.status_pill.style().unpolish(self.status_pill)
        self.status_pill.style().polish(self.status_pill)

    def _set_dragging(self, active: bool) -> None:
        self.setProperty("dragging", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def _open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择要转换的文件",
            str(Path.home()),
            "所有文件 (*.*);;图片文件 (*.png *.jpg *.jpeg *.webp)",
        )
        if paths:
            self.set_mascot_state("confused", "收到")
            self.files_selected.emit([Path(p) for p in paths])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = [u for u in event.mimeData().urls() if u.isLocalFile()]
            if urls:
                self._set_dragging(True)
                self.set_mascot_state("shocked", "松开导入")
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_dragging(False)
        self.set_mascot_state("idle", "")
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_dragging(False)
        if not event.mimeData().hasUrls():
            event.ignore()
            return
        local_files = [
            Path(url.toLocalFile())
            for url in event.mimeData().urls()
            if url.isLocalFile() and Path(url.toLocalFile()).is_file()
        ]
        if local_files:
            self.set_mascot_state("confused", "收到")
            self.files_selected.emit(local_files)
            event.acceptProposedAction()
        else:
            event.ignore()
