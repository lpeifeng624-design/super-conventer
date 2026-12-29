"""第八阶段页面：转换前后预览与多模态文件对比中心（图片并排/差异热力图/叠加预览、PDF/文档/音视频/3D 指标对比与文本差异）。"""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from universal_converter.services.comparison_service import ComparisonReport, FileComparisonService


class ComparisonPage(QWidget):
    """转换前后多模态预览与文件对比中心页面。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._service = FileComparisonService()
        self._preview_tmp = tempfile.TemporaryDirectory(prefix="uc_cmp_ui_")

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        title = QLabel("转换前后预览与文件对比中心")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        # 文件选择区
        row1 = QHBoxLayout()
        self._src_edit = QLineEdit()
        self._src_edit.setPlaceholderText("选择转换前源文件...")
        b1 = QPushButton("选择源文件")
        b1.clicked.connect(lambda: self._pick_file(self._src_edit))
        row1.addWidget(QLabel("转换前："))
        row1.addWidget(self._src_edit, 1)
        row1.addWidget(b1)
        root.addLayout(row1)

        row2 = QHBoxLayout()
        self._dst_edit = QLineEdit()
        self._dst_edit.setPlaceholderText("选择转换后目标文件...")
        b2 = QPushButton("选择目标文件")
        b2.clicked.connect(lambda: self._pick_file(self._dst_edit))
        cmp_btn = QPushButton("开始多维度对比")
        cmp_btn.clicked.connect(self.run_compare)
        row2.addWidget(QLabel("转换后："))
        row2.addWidget(self._dst_edit, 1)
        row2.addWidget(b2)
        row2.addWidget(cmp_btn)
        root.addLayout(row2)

        self._summary_lbl = QLabel("请选择转换前与转换后的文件进行对比。")
        root.addWidget(self._summary_lbl)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        # Tab 1: 视觉预览与差异图
        vis_tab = QWidget()
        vis_lay = QHBoxLayout(vis_tab)
        self._lbl_src_img = QLabel("源文件预览")
        self._lbl_dst_img = QLabel("目标文件预览")
        self._lbl_diff_img = QLabel("像素差异热力图")
        for lbl in (self._lbl_src_img, self._lbl_dst_img, self._lbl_diff_img):
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setMinimumSize(220, 220)
            lbl.setStyleSheet("border: 1px solid #D0D7DE; background: #FAFAFA;")
            vis_lay.addWidget(lbl, 1)
        self._tabs.addTab(vis_tab, "并排预览与差异热力图")

        # Tab 2: 结构化属性指标对比表
        self._metrics_table = QTableWidget(0, 2)
        self._metrics_table.setHorizontalHeaderLabels(["对比指标", "数值"])
        self._metrics_table.horizontalHeader().setStretchLastSection(True)
        self._tabs.addTab(self._metrics_table, "属性与质量指标")

        # Tab 3: 文本差异对比
        self._diff_text = QPlainTextEdit()
        self._diff_text.setReadOnly(True)
        self._tabs.addTab(self._diff_text, "文本差异对比")

    def _pick_file(self, edit: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择文件")
        if path:
            edit.setText(path)

    def run_compare(self) -> ComparisonReport | None:
        src = self._src_edit.text().strip()
        dst = self._dst_edit.text().strip()
        if not src or not dst:
            return None
        try:
            rep = self._service.compare(src, dst, preview_dir=self._preview_tmp.name)
        except Exception as exc:
            QMessageBox.warning(self, "对比失败", str(exc))
            return None

        self._summary_lbl.setText(
            f"格式：{rep.source_format.upper()} ({rep.source_category}) → {rep.target_format.upper()} ({rep.target_category}) | "
            f"体积：{rep.source_size_bytes} B → {rep.target_size_bytes} B ({rep.size_delta_percent:+.2f}%)"
        )

        # 预览图
        for lbl, img_path, fallback in (
            (self._lbl_src_img, rep.source_preview_path, "无源文件图像预览"),
            (self._lbl_dst_img, rep.target_preview_path, "无目标文件图像预览"),
            (self._lbl_diff_img, rep.diff_image_path, "当前文件类型无像素差异图"),
        ):
            if img_path and Path(img_path).exists():
                pix = QPixmap(img_path)
                lbl.setPixmap(pix.scaled(280, 280, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                lbl.setPixmap(QPixmap())
                lbl.setText(fallback)

        # 指标表
        self._metrics_table.setRowCount(0)
        for k, v in rep.metrics.items():
            r = self._metrics_table.rowCount()
            self._metrics_table.insertRow(r)
            self._metrics_table.setItem(r, 0, QTableWidgetItem(str(k)))
            self._metrics_table.setItem(r, 1, QTableWidgetItem(str(v)))

        self._diff_text.setPlainText(rep.text_diff_preview or "（无文本差异内容或非文本类文件）")
        return rep
