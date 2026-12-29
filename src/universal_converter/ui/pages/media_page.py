"""音视频处理中心页：音视频格式互转、FFprobe 元数据与首帧预览、码率/分辨率/CRF/帧率控制、音轨提取与截帧。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.external_tools import ExternalToolManager
from universal_converter.core.models import ConversionRequest, TaskRecord, TaskType
from universal_converter.core.task_manager import TaskManager
from universal_converter.plugins.ffmpeg_runner import FFmpegRunner
from universal_converter.plugins.video_engine import VideoEnginePlugin
from universal_converter.services.settings_service import SettingsService


class MediaPage(QWidget):
    """音视频转换与处理工作台。"""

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

        # 顶部标题 + FFmpeg 工具状态徽章
        top_row = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("音视频处理中心")
        title.setProperty("heading", "h1")
        subtitle = QLabel("基于 FFmpeg/FFprobe 的本地音视频转码、无损封装、压缩、音轨提取与封面截帧（异步队列执行）")
        subtitle.setProperty("muted", True)
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        top_row.addLayout(title_box, 1)

        ff_st = ExternalToolManager.check_ffmpeg()
        self.engine_badge = QLabel(
            f"FFmpeg 已就绪" if ff_st.available else "未检测到 FFmpeg（请安装或配置路径）"
        )
        self.engine_badge.setProperty("badge", "success" if ff_st.available else "warning")
        top_row.addWidget(self.engine_badge)
        layout.addLayout(top_row)

        # 主工作区：左侧文件列表与首帧/元数据预览，右侧参数配置
        body = QHBoxLayout()
        body.setSpacing(16)

        # 左侧卡片
        left_card = QFrame()
        left_card.setProperty("card", True)
        l_layout = QVBoxLayout(left_card)
        l_layout.setContentsMargins(16, 14, 16, 14)
        l_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        self.add_btn = QPushButton("添加音视频文件")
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

        # 视频首帧缩略图预览与元数据标签
        self.preview_label = QLabel("选择音视频文件后在此预览首帧画面与媒体参数")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(140)
        self.preview_label.setProperty("muted", True)
        l_layout.addWidget(self.preview_label)

        self.meta_label = QLabel("尚未加载媒体文件")
        self.meta_label.setWordWrap(True)
        self.meta_label.setProperty("muted", True)
        l_layout.addWidget(self.meta_label)

        body.addWidget(left_card, 3)

        # 右侧参数卡片
        right_card = QFrame()
        right_card.setProperty("card", True)
        r_layout = QVBoxLayout(right_card)
        r_layout.setContentsMargins(16, 14, 16, 14)
        r_layout.setSpacing(12)

        sec_title = QLabel("转码与输出参数")
        sec_title.setProperty("heading", "h2")
        r_layout.addWidget(sec_title)

        form = QFormLayout()
        form.setSpacing(10)

        self.target_combo = QComboBox()
        self.target_combo.addItems(
            ["mp4", "mkv", "mov", "webm", "avi", "mp3", "wav", "flac", "m4a", "ogg", "opus", "png"]
        )
        form.addRow("目标格式：", self.target_combo)

        self.codec_combo = QComboBox()
        self.codec_combo.addItems(["auto", "h264", "h265", "vp9", "av1"])
        form.addRow("视频编码：", self.codec_combo)

        self.stream_copy_chk = QCheckBox("兼容容器优先无损直拷（不重编码）")
        self.stream_copy_chk.setChecked(True)
        form.addRow("封装策略：", self.stream_copy_chk)

        self.res_combo = QComboBox()
        self.res_combo.addItems(["original", "1920x1080", "1280x720", "854x480", "640x360"])
        form.addRow("分辨率：", self.res_combo)

        self.fps_combo = QComboBox()
        self.fps_combo.addItems(["original", "24", "30", "60"])
        form.addRow("帧率 (FPS)：", self.fps_combo)

        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(0, 45)
        self.crf_spin.setValue(23)
        self.crf_spin.setSpecialValueText("自动")
        form.addRow("画质 CRF：", self.crf_spin)

        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItems(["128k", "192k", "256k", "320k", "96k", "64k"])
        self.bitrate_combo.setCurrentText("192k")
        form.addRow("音频比特率：", self.bitrate_combo)

        self.sample_rate_combo = QComboBox()
        self.sample_rate_combo.addItems(["original", "44100", "48000", "96000", "22050"])
        form.addRow("音频采样率：", self.sample_rate_combo)

        r_layout.addLayout(form)
        r_layout.addStretch(1)

        # 操作按钮区
        self.convert_btn = QPushButton("开始批量转换")
        self.convert_btn.setProperty("primary", True)
        self.convert_btn.clicked.connect(self.start_conversion)
        r_layout.addWidget(self.convert_btn)

        quick_row = QHBoxLayout()
        self.extract_audio_btn = QPushButton("提取 MP3 音轨")
        self.extract_audio_btn.clicked.connect(lambda: self.start_conversion(force_target="mp3"))
        self.screenshot_btn = QPushButton("截取封面 PNG")
        self.screenshot_btn.clicked.connect(lambda: self.start_conversion(force_target="png"))
        quick_row.addWidget(self.extract_audio_btn)
        quick_row.addWidget(self.screenshot_btn)
        r_layout.addLayout(quick_row)

        self.status_label = QLabel("就绪：所有音视频任务将在后台受控并发执行，不会阻塞界面。")
        self.status_label.setWordWrap(True)
        self.status_label.setProperty("muted", True)
        r_layout.addWidget(self.status_label)

        body.addWidget(right_card, 2)
        layout.addLayout(body, 1)

    def _browse_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择音视频文件",
            "",
            "音视频文件 (*.mp4 *.mkv *.mov *.avi *.wmv *.webm *.flv *.mpeg *.mpg *.ts *.m4v *.3gp "
            "*.mp3 *.wav *.flac *.aac *.m4a *.ogg *.opus *.wma *.aiff *.alac);;所有文件 (*.*)",
        )
        if files:
            self.load_media_files([Path(f) for f in files])

    def load_media_files(self, paths: list[Path]) -> None:
        for p in paths:
            rp = Path(p).expanduser().resolve()
            if rp.is_file() and rp not in self._files:
                self._files.append(rp)
                self.file_list.addItem(QListWidgetItem(rp.name))
        if self._files and self.file_list.currentRow() < 0:
            self.file_list.setCurrentRow(0)

    def _clear_files(self) -> None:
        self._files.clear()
        self.file_list.clear()
        self.preview_label.setPixmap(QPixmap())
        self.preview_label.setText("选择音视频文件后在此预览首帧画面与媒体参数")
        self.meta_label.setText("尚未加载媒体文件")

    def _on_select_file(self, row: int) -> None:
        if row < 0 or row >= len(self._files):
            return
        path = self._files[row]
        try:
            info = FFmpegRunner.probe(path)
            size_kb = info.file_size_bytes / 1024.0
            summary = (
                f"文件：{path.name} ({size_kb:.1f} KB) | 时长：{info.duration_seconds:.2f}s | "
                f"容器：{info.container_format}\n"
            )
            if info.has_video:
                summary += f"视频：{info.video_codec} {info.resolution_label} @ {info.fps:.2f}fps | "
                frame_bytes = VideoEnginePlugin.extract_first_frame_bytes(path, width=320)
                if frame_bytes:
                    pix = QPixmap()
                    pix.loadFromData(frame_bytes)
                    if not pix.isNull():
                        self.preview_label.setPixmap(
                            pix.scaled(320, 180, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                        )
            else:
                self.preview_label.setPixmap(QPixmap())
                self.preview_label.setText("🎵 纯音频文件（无视频画面）")
            if info.has_audio:
                summary += f"音频：{info.audio_codec} {info.sample_rate}Hz {info.channels}ch"
            self.meta_label.setText(summary)
        except Exception as exc:
            self.meta_label.setText(f"无法解析媒体信息：{exc}")

    def start_conversion(self, force_target: str | None = None) -> list[TaskRecord]:
        if not self._files:
            QMessageBox.information(self, "提示", "请先添加至少一个音视频文件。")
            return []
        target = force_target or self.target_combo.currentText().strip().lower()
        out_dir = Path(self._settings_service.settings.default_output_dir)

        options: dict[str, object] = {
            "video_codec": self.codec_combo.currentText(),
            "stream_copy": self.stream_copy_chk.isChecked(),
            "resolution": self.res_combo.currentText(),
            "fps": self.fps_combo.currentText(),
            "crf": self.crf_spin.value(),
            "bitrate": self.bitrate_combo.currentText(),
        }
        sr = self.sample_rate_combo.currentText()
        if sr != "original":
            options["sample_rate"] = int(sr)

        requests = [
            ConversionRequest(
                input_path=f,
                target_format=target,
                output_dir=out_dir,
                options=dict(options),
                conflict_policy=self._settings_service.settings.conflict_policy,
                task_type=TaskType.MEDIA_PROCESSING,
            )
            for f in self._files
        ]
        submitted, rejected = self._task_manager.submit_batch(requests)
        self.status_label.setText(f"已提交 {len(submitted)} 个音视频任务（拒绝 {len(rejected)} 个），可在「任务中心」查看实时进度。")
        return submitted
