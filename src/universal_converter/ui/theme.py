"""Universal Converter 极简原生效率风设计系统（方案 A · macOS / Raycast 质感）。

支持浅色（Minimal Light）与深色（Minimal Dark）双主题：
- 1px 极细浅灰描边、纯白主画布、柔和灰白侧边栏
- 克制的系统蓝主操作按钮与柔和胶囊状态标签
- 高留白、零视觉噪音，适合高频个人办公
"""

from __future__ import annotations

LIGHT_TOKENS = {
    "bg_window": "#FFFFFF",
    "bg_sidebar": "#F5F5F7",
    "bg_card": "#FFFFFF",
    "bg_subtle": "#F9F9FB",
    "bg_input": "#FFFFFF",
    "bg_hover": "#F2F2F7",
    "border": "#E5E5EA",
    "border_strong": "#D1D1D6",
    "text_primary": "#1D1D1F",
    "text_secondary": "#3A3A3C",
    "text_muted": "#6E6E73",
    "accent": "#007AFF",
    "accent_hover": "#0066D6",
    "accent_soft": "#EAF3FF",
    "accent_text": "#0066D6",
    "success": "#28A745",
    "success_bg": "#E9F7EF",
    "success_text": "#1D7A43",
    "warning": "#F59E0B",
    "warning_bg": "#FFF6E5",
    "warning_text": "#A66300",
    "danger": "#FF3B30",
    "danger_bg": "#FDECEC",
    "danger_text": "#C0392B",
    "lavender_bg": "#F3EEFF",
    "lavender_text": "#5E43C5",
    "nav_checked_bg": "#FFFFFF",
    "nav_checked_border": "#E2E2E8",
    "nav_checked_text": "#1D1D1F",
    "table_header_bg": "#F9F9FB",
    "table_alt_row": "#FCFCFD",
    "progress_track": "#ECECF0",
    "drop_hover_bg": "#F2F8FF",
}

DARK_TOKENS = {
    "bg_window": "#1C1C1E",
    "bg_sidebar": "#161618",
    "bg_card": "#242426",
    "bg_subtle": "#2C2C2E",
    "bg_input": "#1C1C1E",
    "bg_hover": "#2C2C2E",
    "border": "#38383A",
    "border_strong": "#48484A",
    "text_primary": "#F5F5F7",
    "text_secondary": "#D1D1D6",
    "text_muted": "#8E8E93",
    "accent": "#0A84FF",
    "accent_hover": "#3399FF",
    "accent_soft": "#172E4A",
    "accent_text": "#66B2FF",
    "success": "#30D158",
    "success_bg": "#183324",
    "success_text": "#52DE78",
    "warning": "#FFD60A",
    "warning_bg": "#3A2D14",
    "warning_text": "#FFD60A",
    "danger": "#FF453A",
    "danger_bg": "#3E1D1E",
    "danger_text": "#FF6961",
    "lavender_bg": "#2B2342",
    "lavender_text": "#C2A3FF",
    "nav_checked_bg": "#2C2C2E",
    "nav_checked_border": "#444448",
    "nav_checked_text": "#FFFFFF",
    "table_header_bg": "#242426",
    "table_alt_row": "#202022",
    "progress_track": "#38383A",
    "drop_hover_bg": "#1C2938",
}


def build_stylesheet(theme: str = "light") -> str:
    """生成极简原生效率风 QSS 样式表。"""
    t = DARK_TOKENS if theme == "dark" else LIGHT_TOKENS

    return f"""
    QMainWindow, QWidget {{
        background-color: {t["bg_window"]};
        color: {t["text_primary"]};
        font-family: "SF Pro Text", "PingFang SC", "Microsoft YaHei UI", "Segoe UI", "Noto Sans CJK SC", sans-serif;
        font-size: 13px;
    }}

    QFrame#Sidebar {{
        background-color: {t["bg_sidebar"]};
        border-right: 1px solid {t["border"]};
    }}

    QLabel#BrandIcon {{
        background-color: {t["bg_card"]};
        color: {t["text_primary"]};
        border: 1px solid {t["border"]};
        border-radius: 9px;
        font-size: 16px;
        font-weight: 700;
    }}

    QLabel#BrandTitle {{
        font-size: 14px;
        font-weight: 700;
        color: {t["text_primary"]};
        background: transparent;
    }}

    QLabel#BrandSub {{
        font-size: 11px;
        font-weight: 500;
        color: {t["text_muted"]};
        background: transparent;
    }}

    QLabel#PageTitle {{
        font-size: 21px;
        font-weight: 700;
        color: {t["text_primary"]};
        background: transparent;
    }}

    QLabel[heading="h1"] {{
        font-size: 21px;
        font-weight: 700;
        color: {t["text_primary"]};
        background: transparent;
    }}

    QLabel[heading="h2"] {{
        font-size: 14px;
        font-weight: 600;
        color: {t["text_primary"]};
        background: transparent;
    }}

    QLabel[muted="true"] {{
        color: {t["text_muted"]};
        font-size: 12px;
        background: transparent;
    }}

    QLabel[navSection="true"] {{
        font-size: 11px;
        font-weight: 600;
        color: {t["text_muted"]};
        padding: 8px 10px 3px 10px;
        background: transparent;
    }}

    QPushButton[navButton="true"] {{
        text-align: left;
        padding: 8px 12px;
        border-radius: 8px;
        border: 1px solid transparent;
        background-color: transparent;
        color: {t["text_secondary"]};
        font-size: 13px;
        font-weight: 500;
    }}

    QPushButton[navButton="true"]:hover {{
        background-color: {t["bg_hover"]};
        color: {t["text_primary"]};
    }}

    QPushButton[navButton="true"]:checked {{
        background-color: {t["nav_checked_bg"]};
        border: 1px solid {t["nav_checked_border"]};
        color: {t["nav_checked_text"]};
        font-weight: 600;
    }}

    QFrame[card="true"] {{
        background-color: {t["bg_card"]};
        border: 1px solid {t["border"]};
        border-radius: 12px;
    }}

    QFrame[heroCard="true"] {{
        background-color: {t["bg_subtle"]};
        border: 1px solid {t["border"]};
        border-radius: 12px;
    }}

    QFrame#DropZone {{
        background-color: {t["bg_subtle"]};
        border: 1.5px dashed {t["border_strong"]};
        border-radius: 14px;
    }}

    QFrame#DropZone:hover, QFrame#DropZone[dragging="true"] {{
        background-color: {t["drop_hover_bg"]};
        border: 1.5px dashed {t["accent"]};
    }}

    QPushButton {{
        background-color: {t["bg_card"]};
        color: {t["text_primary"]};
        border: 1px solid {t["border_strong"]};
        border-radius: 8px;
        padding: 6px 14px;
        font-weight: 500;
    }}

    QPushButton:hover {{
        background-color: {t["bg_hover"]};
        border-color: {t["border_strong"]};
    }}

    QPushButton:pressed {{
        background-color: {t["border"]};
    }}

    QPushButton:disabled {{
        color: {t["text_muted"]};
        background-color: {t["bg_subtle"]};
        border-color: {t["border"]};
    }}

    QPushButton[primary="true"] {{
        background-color: {t["accent"]};
        color: #FFFFFF;
        border: 1px solid {t["accent"]};
        font-weight: 600;
        padding: 7px 16px;
    }}

    QPushButton[primary="true"]:hover {{
        background-color: {t["accent_hover"]};
        border-color: {t["accent_hover"]};
    }}

    QPushButton[primary="true"]:disabled {{
        background-color: {t["border"]};
        border-color: {t["border"]};
        color: {t["text_muted"]};
    }}

    QPushButton[danger="true"] {{
        background-color: {t["danger_bg"]};
        color: {t["danger_text"]};
        border: 1px solid {t["danger_bg"]};
        font-weight: 600;
    }}

    QPushButton[danger="true"]:hover {{
        background-color: {t["danger"]};
        border-color: {t["danger"]};
        color: #FFFFFF;
    }}

    QLabel[badge="accent"] {{
        background-color: {t["accent_soft"]};
        color: {t["accent_text"]};
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QLabel[badge="success"] {{
        background-color: {t["success_bg"]};
        color: {t["success_text"]};
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QLabel[badge="warning"] {{
        background-color: {t["warning_bg"]};
        color: {t["warning_text"]};
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QLabel[badge="danger"] {{
        background-color: {t["danger_bg"]};
        color: {t["danger_text"]};
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QLabel[badge="lavender"] {{
        background-color: {t["lavender_bg"]};
        color: {t["lavender_text"]};
        border-radius: 10px;
        padding: 3px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
        background-color: {t["bg_input"]};
        color: {t["text_primary"]};
        border: 1px solid {t["border_strong"]};
        border-radius: 8px;
        padding: 6px 10px;
    }}

    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
        border: 1.5px solid {t["accent"]};
    }}

    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}

    QCheckBox {{
        background: transparent;
        spacing: 8px;
        font-weight: 500;
        color: {t["text_primary"]};
    }}

    QTableWidget, QTreeWidget, QListWidget {{
        background-color: {t["bg_card"]};
        alternate-background-color: {t["table_alt_row"]};
        border: 1px solid {t["border"]};
        border-radius: 10px;
        gridline-color: {t["border"]};
        selection-background-color: {t["accent_soft"]};
        selection-color: {t["text_primary"]};
    }}

    QHeaderView::section {{
        background-color: {t["table_header_bg"]};
        color: {t["text_muted"]};
        border: none;
        border-bottom: 1px solid {t["border"]};
        padding: 8px 10px;
        font-size: 12px;
        font-weight: 600;
    }}

    QProgressBar {{
        background-color: {t["progress_track"]};
        border: none;
        border-radius: 7px;
        text-align: center;
        color: {t["text_primary"]};
        font-size: 11px;
        font-weight: 600;
        min-height: 18px;
        max-height: 18px;
    }}

    QProgressBar::chunk {{
        background-color: {t["accent"]};
        border-radius: 7px;
    }}

    QTabWidget::pane {{
        border: 1px solid {t["border"]};
        border-radius: 10px;
        background-color: {t["bg_card"]};
        top: -1px;
    }}

    QTabBar::tab {{
        background-color: transparent;
        color: {t["text_muted"]};
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 6px 14px;
        margin-right: 4px;
        margin-bottom: 6px;
        font-weight: 500;
    }}

    QTabBar::tab:hover {{
        background-color: {t["bg_hover"]};
        color: {t["text_primary"]};
    }}

    QTabBar::tab:selected {{
        background-color: {t["accent_soft"]};
        color: {t["accent_text"]};
        font-weight: 600;
    }}

    QScrollArea {{
        border: none;
        background: transparent;
    }}

    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}

    QScrollBar::handle:vertical {{
        background: {t["border_strong"]};
        border-radius: 4px;
        min-height: 28px;
    }}

    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}

    QStatusBar {{
        background-color: {t["bg_sidebar"]};
        border-top: 1px solid {t["border"]};
        color: {t["text_muted"]};
        font-size: 12px;
        padding: 2px 10px;
    }}
    """
