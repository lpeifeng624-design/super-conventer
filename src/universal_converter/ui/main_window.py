"""Windows 11 Fluent Design 主窗口：可滚动侧边导航、27 页面栈、主题切换与跨线程任务事件分发。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter import __app_name__, __version__
from universal_converter.core.dispatcher import ConversionDispatcher
from universal_converter.core.models import TaskRecord, TaskStatus
from universal_converter.core.registry import PluginRegistry
from universal_converter.core.task_manager import TaskManager
from universal_converter.services.history_service import HistoryService
from universal_converter.services.report_center_service import ReportCenterService
from universal_converter.services.settings_service import SettingsService
from universal_converter.ui.bridge import TaskSignalBridge
from universal_converter.ui.pages import (
    ArchivePage,
    AutomationPage,
    BatchPage,
    ComparisonPage,
    ConverterPage,
    DependenciesPage,
    DocumentPage,
    EbookPage,
    FeedbackLicensePage,
    FileManagerPage,
    FileToolsPage,
    FontPage,
    HistoryPage,
    HomePage,
    ImagePage,
    MediaPage,
    Model3DPage,
    PdfPage,
    PresentationPage,
    PreviewEditorPage,
    ProDataPage,
    ReportCenterPage,
    SettingsPage,
    SpreadsheetPage,
    TasksPage,
    TextDataPage,
    WorkflowPage,
)
from universal_converter.ui.theme import build_stylesheet
from universal_converter.ui.widgets.mascot_widget import MascotWidget


class MainWindow(QMainWindow):
    """Universal Converter 主桌面窗口。"""

    def __init__(
        self,
        *,
        registry: PluginRegistry,
        dispatcher: ConversionDispatcher,
        task_manager: TaskManager,
        settings_service: SettingsService,
        history_service: HistoryService,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._dispatcher = dispatcher
        self._task_manager = task_manager
        self._settings_service = settings_service
        self._history_service = history_service

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1280, 800)
        self.setMinimumSize(980, 660)

        self._bridge = TaskSignalBridge(self)
        self._bridge.task_updated.connect(self._handle_task_updated)
        self._task_manager.add_listener(self._bridge.emit_task_updated)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 左侧 Fluent 导航栏（支持 27 项平滑滚动）
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(234)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 16, 14, 14)
        side_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_icon = QLabel("⇄")
        brand_icon.setObjectName("BrandIcon")
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setFixedSize(36, 36)
        brand_row.addWidget(brand_icon)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        brand_title = QLabel("Universal Converter")
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel(f"本地全能转换 · v{__version__}")
        brand_sub.setObjectName("BrandSub")
        brand_text.addWidget(brand_title)
        brand_text.addWidget(brand_sub)
        brand_row.addLayout(brand_text, 1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(6)

        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_container = QWidget()
        nav_layout = QVBoxLayout(nav_container)
        nav_layout.setContentsMargins(0, 0, 2, 0)
        nav_layout.setSpacing(3)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: dict[str, QPushButton] = {}

        # 右侧多页面栈
        self.stack = QStackedWidget()
        self._page_index: dict[str, int] = {}

        self.home_page = HomePage(dispatcher, task_manager, settings_service)
        self.preview_editor_page = PreviewEditorPage()
        self.file_manager_page = FileManagerPage(history_service=history_service)
        self.image_page = ImagePage(dispatcher, task_manager, settings_service)
        self.pdf_page = PdfPage(dispatcher, task_manager, settings_service)
        self.document_page = DocumentPage(dispatcher, task_manager, settings_service)
        self.spreadsheet_page = SpreadsheetPage(dispatcher, task_manager, settings_service)
        self.presentation_page = PresentationPage(dispatcher, task_manager, settings_service)
        self.text_data_page = TextDataPage(dispatcher, task_manager, settings_service)
        self.converter_page = ConverterPage(registry, dispatcher)
        self.batch_page = BatchPage(dispatcher, task_manager, settings_service)
        self.workflow_page = WorkflowPage(dispatcher)
        self.comparison_page = ComparisonPage()
        self.automation_page = AutomationPage(dispatcher)
        self.media_page = MediaPage(dispatcher, task_manager, settings_service)
        self.archive_page = ArchivePage(dispatcher, task_manager, settings_service)
        self.model3d_page = Model3DPage(dispatcher, task_manager, settings_service)
        self.ebook_page = EbookPage(dispatcher, task_manager, settings_service)
        self.font_page = FontPage(dispatcher, task_manager, settings_service)
        self.pro_data_page = ProDataPage(dispatcher, task_manager, settings_service)
        self.file_tools_page = FileToolsPage()
        self.dependencies_page = DependenciesPage(registry, settings_service=settings_service)
        self.tasks_page = TasksPage(task_manager)
        self._report_service = ReportCenterService(task_manager=task_manager)
        self.report_center_page = ReportCenterPage(self._report_service)
        self.history_page = HistoryPage(history_service)
        self.feedback_license_page = FeedbackLicensePage()
        self.settings_page = SettingsPage(settings_service, registry=registry, history_service=history_service)

        pages: list[tuple[str, str, QWidget]] = [
            ("home", "🏠  首页", self.home_page),
            ("converter", "🔄  文件转换", self.converter_page),
            ("preview_editor", "👁  文件预览", self.preview_editor_page),
            ("file_manager", "🗂  文件管理", self.file_manager_page),
            ("automation", "🤖  自动化", self.automation_page),
            ("tasks", "⚡  任务中心", self.tasks_page),
            ("history", "🕘  转换历史", self.history_page),
            ("settings", "⚙  设置", self.settings_page),
            ("image", "🖼  图片工具", self.image_page),
            ("pdf", "📄  PDF 工具 & OCR", self.pdf_page),
            ("document", "📝  文档中心", self.document_page),
            ("spreadsheet", "📊  表格中心", self.spreadsheet_page),
            ("presentation", "📽  演示文稿中心", self.presentation_page),
            ("text_data", "🧾  文本与数据", self.text_data_page),
            ("media", "🎬  音视频中心", self.media_page),
            ("archive", "🗜  压缩工具中心", self.archive_page),
            ("model3d", "🧊  3D 模型中心", self.model3d_page),
            ("ebook", "📚  电子书中心", self.ebook_page),
            ("font", "🔤  字体工具中心", self.font_page),
            ("pro_data", "🗄  专业数据中心", self.pro_data_page),
            ("file_tools", "🧰  文件工具箱", self.file_tools_page),
            ("batch", "📦  批量处理", self.batch_page),
            ("workflow", "🔀  工作流与模板", self.workflow_page),
            ("comparison", "🔍  文件对比预览", self.comparison_page),
            ("dependencies", "🧩  引擎与依赖管理", self.dependencies_page),
            ("report_center", "📈  测试报告与诊断", self.report_center_page),
            ("feedback_license", "🔑  授权、更新与反馈", self.feedback_license_page),
        ]

        core_sec = QLabel("核心工作区")
        core_sec.setProperty("navSection", True)
        nav_layout.addWidget(core_sec)

        for idx_i, (key, label, widget) in enumerate(pages):
            if idx_i == 8:
                pro_sec = QLabel("专业格式引擎")
                pro_sec.setProperty("navSection", True)
                nav_layout.addWidget(pro_sec)
            idx = self.stack.addWidget(widget)
            self._page_index[key] = idx
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("navButton", True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self.navigate_to(k))
            self._nav_group.addButton(btn)
            self._nav_buttons[key] = btn
            nav_layout.addWidget(btn)

        nav_layout.addStretch(1)
        nav_scroll.setWidget(nav_container)
        side_layout.addWidget(nav_scroll, 1)

        self.theme_toggle_btn = QPushButton()
        self.theme_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_toggle_btn.clicked.connect(self.toggle_theme)
        side_layout.addWidget(self.theme_toggle_btn)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stack, 1)

        # 页面间信号联动
        self.converter_page.files_ready_for_home.connect(self._on_route_files_selected)
        self.preview_editor_page.send_to_converter.connect(
            lambda path: self._on_route_files_selected([path], "")
        )
        self.file_manager_page.send_to_preview.connect(self._on_open_in_preview)
        self.file_manager_page.send_to_converter.connect(
            lambda paths: self._on_route_files_selected(paths, "")
        )
        self.batch_page.batch_submitted.connect(lambda _n: self.navigate_to("tasks"))
        self.settings_page.theme_changed.connect(self.apply_theme)
        self.settings_page.workers_changed.connect(self._task_manager.set_max_workers)
        self.settings_page.media_concurrency_changed.connect(self._task_manager.set_media_concurrency)
        self.settings_page.animations_changed.connect(self.apply_animations)

        # 底部全局任务状态栏（个人生产力模式：离线本地优先）
        self.status_bar_label = QLabel("就绪 · 本地优先（离线处理，不上传文件，遥测默认关闭）")
        self.statusBar().addWidget(self.status_bar_label, 1)

        self.apply_theme(self._settings_service.settings.theme)
        self.apply_animations(bool(getattr(self._settings_service.settings, 'enable_animations', True)))
        self.navigate_to("home")

    def navigate_to(self, page_key: str) -> None:
        if page_key not in self._page_index:
            return
        self.stack.setCurrentIndex(self._page_index[page_key])
        self._nav_buttons[page_key].setChecked(True)
        if page_key == "history":
            self.history_page.refresh()
        elif page_key == "dependencies":
            self.dependencies_page.refresh()
        elif page_key == "report_center":
            self.report_center_page.refresh()
        elif page_key == "feedback_license":
            self.feedback_license_page.refresh()

    def apply_animations(self, enabled: bool) -> None:
        MascotWidget.set_global_animations_enabled(enabled)
        for w in self.findChildren(MascotWidget):
            w.set_animations_enabled(enabled)

    def apply_theme(self, theme: str) -> None:
        normalized = "dark" if theme == "dark" else "light"
        qss = build_stylesheet(normalized)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)
        self.theme_toggle_btn.setText(
            "☀  切换为浅色模式" if normalized == "dark" else "🌙  切换为深色模式"
        )

    def toggle_theme(self) -> None:
        current = self._settings_service.settings.theme
        next_theme = "light" if current == "dark" else "dark"
        self._settings_service.update(theme=next_theme)
        self.apply_theme(next_theme)
        self.settings_page.theme_combo.setCurrentIndex(1 if next_theme == "dark" else 0)

    def _on_open_in_preview(self, path: Path) -> None:
        self.preview_editor_page.load_files([path])
        self.navigate_to("preview_editor")

    def _on_route_files_selected(self, paths: list[Path], target_fmt: str) -> None:
        self.home_page.load_files(paths, preferred_target=target_fmt)
        self.navigate_to("home")

    def _handle_task_updated(self, record: TaskRecord) -> None:
        self.home_page.on_task_updated(record)
        self.image_page.on_task_updated(record)
        self.tasks_page.on_task_updated(record)
        stats = self._task_manager.get_stats()
        self.status_bar_label.setText(
            f"任务：{stats['running']} 运行中 / {stats['pending']} 等待 / "
            f"{stats['completed']} 完成 / {stats['failed']} 失败 · 当前：{stats['current_task']} · 本地离线运行"
        )
        if record.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            self.history_page.refresh()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._task_manager.remove_listener(self._bridge.emit_task_updated)
        self.preview_editor_page.release_all()
        self.file_manager_page.indexer.cancel()
        self.automation_page.shutdown()
        self._task_manager.shutdown(wait=False)
        super().closeEvent(event)
