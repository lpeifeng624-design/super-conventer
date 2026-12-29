"""未实现模块的明确开发状态说明页（严禁放置假按钮或空功能）。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class RoadmapPlaceholderPage(QWidget):
    """用于尚未开发的模块（如 PDF 工具、音视频工具），透明展示开发阶段与计划引擎。"""

    return_home_requested = Signal()

    def __init__(
        self,
        *,
        title: str,
        stage_badge: str,
        planned_engine: str,
        planned_features: list[str],
        parent=None,
    ) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        header_row = QHBoxLayout()
        h1 = QLabel(title)
        h1.setProperty("heading", "h1")
        badge = QLabel(stage_badge)
        badge.setProperty("badge", "warning")
        header_row.addWidget(h1)
        header_row.addWidget(badge)
        header_row.addStretch(1)
        layout.addLayout(header_row)

        card = QFrame()
        card.setProperty("card", True)
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(22, 20, 22, 20)
        c_layout.setSpacing(10)

        desc = QLabel(
            "本模块尚未在第一阶段实现。按照项目规范，界面不提供无效按钮或模拟结果，"
            "待对应插件与自动化测试通过后即在本页解锁。"
        )
        desc.setWordWrap(True)
        desc.setProperty("muted", True)
        c_layout.addWidget(desc)

        engine_lbl = QLabel(f"规划接入引擎：{planned_engine}")
        engine_lbl.setProperty("heading", "h2")
        c_layout.addWidget(engine_lbl)

        for feat in planned_features:
            item = QLabel(f"• {feat}")
            c_layout.addWidget(item)

        c_layout.addSpacing(8)
        back_row = QHBoxLayout()
        back_btn = QPushButton("返回首页使用已就绪的图片转换功能")
        back_btn.setProperty("primary", True)
        back_btn.clicked.connect(self.return_home_requested.emit)
        back_row.addWidget(back_btn)
        back_row.addStretch(1)
        c_layout.addLayout(back_row)

        layout.addWidget(card)
        layout.addStretch(1)
