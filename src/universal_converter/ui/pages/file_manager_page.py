"""Local Smart File Management & Full-Text Search workspace page (Phase 12).

Contains 6 focused tabs without cluttering existing conversion workflows:
1. 文件搜索 (Unified Search + Relations + Handoff to Preview/Converter)
2. 文件分类 (Virtual 10-category tree + custom tag rules)
3. 重复文件 (3-tier exact duplicate report + reversible recycle-bin delete)
4. 空间分析 (Real-data category/dir/large/stale/duplicate/cache breakdown)
5. 整理规则 (Plan-first dry-run preview + confirmed execute + rollback)
6. 索引设置 (Multi-root incremental background index, pause/resume, backup/wipe)
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from universal_converter.file_manager import (
    DuplicateDetector,
    DuplicateReport,
    FileIndexDatabase,
    FileRelationAnalyzer,
    FileSearchService,
    LocalFileIndexer,
    OrganizationPlanItem,
    OrganizationRule,
    SearchResultItem,
    SmartFileClassifier,
    SmartFileOrganizer,
    StorageAnalyzer,
)
from universal_converter.services.history_service import HistoryService
from universal_converter.ui.widgets.mascot_widget import MascotWidget, StickerBadge


def _fmt_bytes(num: int) -> str:
    val = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num} B"


class FileManagerPage(QWidget):
    """本地智能文件管理与全文搜索中心。"""

    send_to_preview = Signal(Path)
    send_to_converter = Signal(list)

    def __init__(
        self,
        *,
        db: Optional[FileIndexDatabase] = None,
        history_service: Optional[HistoryService] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.db = db or FileIndexDatabase()
        self.indexer = LocalFileIndexer(self.db)
        self.search_service = FileSearchService(self.db)
        self.classifier = SmartFileClassifier(self.db)
        self.deduplicator = DuplicateDetector(self.db)
        self.organizer = SmartFileOrganizer(self.db)
        self.relation_analyzer = FileRelationAnalyzer(self.db, history_service=history_service)
        self.storage_analyzer = StorageAnalyzer(self.db)

        self._last_results: list[SearchResultItem] = []
        self._last_dup_report: Optional[DuplicateReport] = None
        self._last_undo_ids: list[str] = []
        self._last_plan: list[OrganizationPlanItem] = []
        self._last_org_batch_id: str = ""
        self._compact_list_mode: bool = False

        self._build_ui()
        self.refresh_index_stats()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 10)
        root.setSpacing(10)

        # Clean minimal header
        top_bar = QHBoxLayout()
        title = QLabel("文件管理与全文搜索")
        title.setObjectName("PageTitle")
        self.index_summary_label = QLabel("本地索引：0 个文件")
        self.index_summary_label.setProperty("badge", "accent")
        top_bar.addWidget(title)
        top_bar.addStretch(1)
        top_bar.addWidget(self.index_summary_label)
        root.addLayout(top_bar)

        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            "搜索文件名或正文，支持语法：type:pdf ext:docx size:>10MB modified:7d name:合同 path:Documents"
        )
        self.search_input.returnPressed.connect(self.run_search)
        search_row.addWidget(self.search_input, 1)

        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["按修改时间", "按文件大小", "按文件名称", "按文件类别"])
        self.sort_combo.currentIndexChanged.connect(lambda _i: self.run_search())
        search_row.addWidget(self.sort_combo)

        self.search_btn = QPushButton("🔍 搜索")
        self.search_btn.clicked.connect(self.run_search)
        search_row.addWidget(self.search_btn)

        self.view_mode_btn = QPushButton("切换列表/详情视图")
        self.view_mode_btn.clicked.connect(self._toggle_view_mode)
        search_row.addWidget(self.view_mode_btn)
        root.addLayout(search_row)

        # 6 Tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_search_tab()
        self._build_classify_tab()
        self._build_duplicate_tab()
        self._build_storage_tab()
        self._build_organizer_tab()
        self._build_index_settings_tab()

    # --- Tab 1: 文件搜索 ---
    def _build_search_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)

        self.results_table = QTableWidget(0, 6)
        self.results_table.setHorizontalHeaderLabels(
            ["文件名称", "类型", "大小", "修改时间", "文件路径", "命中内容摘要"]
        )
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.results_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.results_table.cellDoubleClicked.connect(self._on_result_double_clicked)
        lay.addWidget(self.results_table, 2)

        action_row = QHBoxLayout()
        btn_open = QPushButton("打开文件")
        btn_open.clicked.connect(self._open_selected_file)
        action_row.addWidget(btn_open)

        btn_folder = QPushButton("打开所在文件夹")
        btn_folder.clicked.connect(self._open_selected_folder)
        action_row.addWidget(btn_folder)

        btn_preview = QPushButton("👁 发送至预览中心")
        btn_preview.clicked.connect(self._send_selected_to_preview)
        action_row.addWidget(btn_preview)

        btn_convert = QPushButton("🔄 发送至转换中心")
        btn_convert.clicked.connect(self._send_selected_to_converter)
        action_row.addWidget(btn_convert)

        btn_rel = QPushButton("🔗 分析关联文件")
        btn_rel.clicked.connect(self._analyze_selected_relations)
        action_row.addWidget(btn_rel)
        action_row.addStretch(1)
        lay.addLayout(action_row)

        self.relation_view = QPlainTextEdit()
        self.relation_view.setReadOnly(True)
        self.relation_view.setMaximumHeight(120)
        self.relation_view.setPlaceholderText("选中任意搜索结果点击“分析关联文件”，即可查看同目录、同名不同格式、同哈希及同批次转换关系。")
        lay.addWidget(self.relation_view)

        self.tabs.addTab(tab, "1. 文件搜索")

    # --- Tab 2: 文件分类 ---
    def _build_classify_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        top = QHBoxLayout()
        top.addWidget(QLabel("默认采用虚拟分类与标签视图，不会直接移动磁盘上的原文件。"))
        top.addStretch(1)
        btn_refresh = QPushButton("刷新虚拟分类树")
        btn_refresh.clicked.connect(self.refresh_categories)
        top.addWidget(btn_refresh)
        lay.addLayout(top)

        self.category_table = QTableWidget(0, 3)
        self.category_table.setHorizontalHeaderLabels(["虚拟分类目录 (All Files/)", "文件数量", "占用空间"])
        self.category_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.category_table, 1)
        self.tabs.addTab(tab, "2. 文件分类")

    # --- Tab 3: 重复文件 ---
    def _build_duplicate_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        bar = QHBoxLayout()
        btn_scan = QPushButton("扫描完全重复文件（大小 + SHA-256 + 内容验证）")
        btn_scan.clicked.connect(self.run_duplicate_scan)
        bar.addWidget(btn_scan)

        self.dup_summary_label = QLabel("默认仅报告不删除；删除优先移入本地可撤销回收站。")
        bar.addWidget(self.dup_summary_label, 1)

        btn_undo = QPushButton("↩ 撤销上次删除")
        btn_undo.clicked.connect(self._undo_last_duplicate_delete)
        bar.addWidget(btn_undo)
        lay.addLayout(bar)

        self.dup_view = QPlainTextEdit()
        self.dup_view.setReadOnly(True)
        lay.addWidget(self.dup_view, 1)
        self.tabs.addTab(tab, "3. 重复文件")

    # --- Tab 4: 空间分析 ---
    def _build_storage_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        bar = QHBoxLayout()
        btn_analyze = QPushButton("执行真实存储空间分析")
        btn_analyze.clicked.connect(self.run_storage_analysis)
        bar.addWidget(btn_analyze)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.storage_bars_container = QVBoxLayout()
        lay.addLayout(self.storage_bars_container)

        self.storage_report_view = QPlainTextEdit()
        self.storage_report_view.setReadOnly(True)
        lay.addWidget(self.storage_report_view, 1)
        self.tabs.addTab(tab, "4. 空间分析")

    # --- Tab 5: 整理规则 ---
    def _build_organizer_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        bar = QHBoxLayout()
        btn_plan = QPushButton("预览示例整理计划（只生成计划不移动）")
        btn_plan.clicked.connect(self._generate_sample_org_plan)
        bar.addWidget(btn_plan)

        btn_exec = QPushButton("确认并执行计划")
        btn_exec.clicked.connect(self._execute_current_plan)
        bar.addWidget(btn_exec)

        btn_rollback = QPushButton("↩ 回滚上次整理批次")
        btn_rollback.clicked.connect(self._rollback_last_org)
        bar.addWidget(btn_rollback)
        bar.addStretch(1)
        lay.addLayout(bar)

        self.plan_table = QTableWidget(0, 4)
        self.plan_table.setHorizontalHeaderLabels(["源文件", "目标位置", "操作", "状态"])
        self.plan_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.plan_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.plan_table, 1)
        self.tabs.addTab(tab, "5. 整理规则")

    # --- Tab 6: 索引设置 ---
    def _build_index_settings_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.addWidget(QLabel("隐私保护：默认不扫描整个磁盘，仅索引您明确添加的本地目录。"))

        btn_row = QHBoxLayout()
        btn_add = QPushButton("➕ 添加索引目录并增量扫描")
        btn_add.clicked.connect(self._on_add_root_dir)
        btn_row.addWidget(btn_add)

        btn_pause = QPushButton("⏸ 暂停索引")
        btn_pause.clicked.connect(self.indexer.pause)
        btn_row.addWidget(btn_pause)

        btn_resume = QPushButton("▶ 恢复索引")
        btn_resume.clicked.connect(self.indexer.resume)
        btn_row.addWidget(btn_resume)

        btn_backup = QPushButton("💾 备份索引库")
        btn_backup.clicked.connect(self._on_backup_db)
        btn_row.addWidget(btn_backup)

        btn_wipe = QPushButton("🗑 彻底清除全部索引")
        btn_wipe.clicked.connect(self._on_wipe_db)
        btn_row.addWidget(btn_wipe)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        self.roots_list = QListWidget()
        lay.addWidget(self.roots_list, 1)
        self.tabs.addTab(tab, "6. 索引设置")

    # --- Actions ---
    def refresh_index_stats(self) -> None:
        stats = self.db.get_stats()
        fts_str = "FTS5 已启用" if stats["fts5_enabled"] else "LIKE 回退模式"
        self.index_summary_label.setText(
            f"本地索引：{stats['total_files']} 文件 · {_fmt_bytes(stats['total_size_bytes'])} · "
            f"索引库 {_fmt_bytes(stats['db_size_bytes'])} · {fts_str}"
        )
        self.roots_list.clear()
        for r in self.db.list_roots():
            self.roots_list.addItem(r["root_path"])

    def run_search(self) -> list[SearchResultItem]:
        sort_map = {0: "modified_ts", 1: "size_bytes", 2: "file_name", 3: "category"}
        sort_col = sort_map.get(self.sort_combo.currentIndex(), "modified_ts")
        results = self.search_service.search(self.search_input.text().strip(), sort_by=sort_col)
        self._last_results = results
        self.results_table.setRowCount(len(results))
        for row_idx, item in enumerate(results):
            mtime_str = datetime.fromtimestamp(item.modified_ts).strftime("%Y-%m-%d %H:%M") if item.modified_ts else "-"
            self.results_table.setItem(row_idx, 0, QTableWidgetItem(item.file_name))
            self.results_table.setItem(row_idx, 1, QTableWidgetItem(item.category))
            self.results_table.setItem(row_idx, 2, QTableWidgetItem(_fmt_bytes(item.size_bytes)))
            self.results_table.setItem(row_idx, 3, QTableWidgetItem(mtime_str))
            self.results_table.setItem(row_idx, 4, QTableWidgetItem(item.file_path))
            self.results_table.setItem(row_idx, 5, QTableWidgetItem(item.snippet))
        if results:
            if hasattr(self, "mascot"):
                self.mascot.set_mood("proud", speech=f"抓到 {len(results)} 个匹配文件！双击直接扔进预览中心～", animate=True)
        else:
            if hasattr(self, "mascot"):
                self.mascot.set_mood("tongue", speech="啥也没翻到...是不是记错文件名或者还没添加索引目录？", animate=False)
        return results

    def _toggle_view_mode(self) -> None:
        self._compact_list_mode = not self._compact_list_mode
        for col in (2, 3, 5):
            self.results_table.setColumnHidden(col, self._compact_list_mode)

    def _selected_paths(self) -> list[Path]:
        rows = sorted({idx.row() for idx in self.results_table.selectionModel().selectedRows()})
        return [Path(self._last_results[r].file_path) for r in rows if 0 <= r < len(self._last_results)]

    def _on_result_double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._last_results):
            self.send_to_preview.emit(Path(self._last_results[row].file_path))

    def _open_selected_file(self) -> None:
        paths = self._selected_paths()
        if paths:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0])))

    def _open_selected_folder(self) -> None:
        paths = self._selected_paths()
        if paths:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0].parent)))

    def _send_selected_to_preview(self) -> None:
        paths = self._selected_paths()
        if paths:
            self.send_to_preview.emit(paths[0])

    def _send_selected_to_converter(self) -> None:
        paths = self._selected_paths()
        if paths:
            self.send_to_converter.emit(paths)

    def _analyze_selected_relations(self) -> None:
        paths = self._selected_paths()
        if not paths:
            return
        rel = self.relation_analyzer.analyze(paths[0])
        lines = [f"文件关联分析：{paths[0].name}"]
        labels = {
            "same_folder": "同一文件夹",
            "same_stem_different_format": "同名不同格式",
            "same_hash": "相同内容哈希",
            "same_conversion_batch": "同一批次转换",
            "same_creation_window": "同时间窗口创建",
            "same_metadata": "相同元数据",
        }
        for k, cn in labels.items():
            items = rel.get(k, [])
            lines.append(f"- {cn} ({len(items)}): {', '.join(Path(p).name for p in items[:6])}")
        self.relation_view.setPlainText("\n".join(lines))

    def refresh_categories(self) -> None:
        tree = self.classifier.get_default_category_tree()
        self.category_table.setRowCount(len(tree))
        for idx, (cat, info) in enumerate(tree.items()):
            self.category_table.setItem(idx, 0, QTableWidgetItem(f"All Files/{cat}/"))
            self.category_table.setItem(idx, 1, QTableWidgetItem(str(info["count"])))
            self.category_table.setItem(idx, 2, QTableWidgetItem(_fmt_bytes(info["size_bytes"])))

    def run_duplicate_scan(self) -> DuplicateReport:
        report = self.deduplicator.detect_exact_duplicates(verify_bytes=True)
        self._last_dup_report = report
        self.dup_summary_label.setText(
            f"发现 {len(report.groups)} 组完全重复（多余 {report.total_duplicate_files} 个，可释放 {_fmt_bytes(report.total_reclaimable_bytes)}）"
        )
        lines = []
        for idx, grp in enumerate(report.groups, 1):
            lines.append(
                f"组 #{idx} | 单文件 {_fmt_bytes(grp.size_bytes)} | 可释放 {_fmt_bytes(grp.reclaimable_bytes)} | SHA256={grp.sha256[:12]}..."
            )
            for p in grp.files:
                lines.append(f"  - {p}")
        self.dup_view.setPlainText("\n".join(lines) if lines else "未发现完全重复文件。")
        return report

    def _undo_last_duplicate_delete(self) -> None:
        restored = 0
        for uid in list(self._last_undo_ids):
            try:
                self.deduplicator.undo_delete(uid)
                restored += 1
            except Exception:
                pass
        self._last_undo_ids.clear()
        self.dup_summary_label.setText(f"已从本地回收站恢复 {restored} 个文件")

    def run_storage_analysis(self) -> dict:
        data = self.storage_analyzer.analyze()
        # Clear old progress bars
        while self.storage_bars_container.count():
            child = self.storage_bars_container.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        for item in data["by_category"][:6]:
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(round(item["percent"])))
            bar.setFormat(
                f"{item['category']}: {_fmt_bytes(item['size_bytes'])} ({item['percent']:.1f}%, {item['count']} 文件)"
            )
            self.storage_bars_container.addWidget(bar)

        lines = [
            f"总索引文件：{data['total_files']} 个，总占用：{_fmt_bytes(data['total_bytes'])}",
            f"重复文件可释放：{_fmt_bytes(data['duplicate_reclaimable_bytes'])}（{data['duplicate_groups']} 组）",
            f"缓存与临时目录占用：{_fmt_bytes(data['cache_temp_bytes'])}（{data['cache_temp_files']} 文件）",
            "\n文件夹空间排行（Top 10）：",
        ]
        for d in data["top_directories"][:10]:
            lines.append(f"- {_fmt_bytes(d['size_bytes'])} ({d['file_count']} 文件) | {d['directory']}")
        lines.append("\n大文件排行：")
        for lf in data["large_files"][:10]:
            lines.append(f"- {_fmt_bytes(lf['size_bytes'])} | {lf['file_path']}")
        self.storage_report_view.setPlainText("\n".join(lines))
        return data

    def _generate_sample_org_plan(self) -> None:
        roots = self.db.list_roots()
        if not roots:
            return
        base = Path(roots[0]["root_path"]) / "_Organized"
        rules = [
            OrganizationRule("图片按年月归类", base / "Images", mode="by_year_month", categories=["Images"]),
            OrganizationRule("视频按扩展名归类", base / "Videos", mode="by_extension", categories=["Videos"]),
            OrganizationRule("PDF 归入文档目录", base / "Documents", mode="flat", extensions=["pdf"]),
        ]
        self._last_plan = self.organizer.generate_plan(rules)
        self.plan_table.setRowCount(len(self._last_plan))
        for i, item in enumerate(self._last_plan):
            self.plan_table.setItem(i, 0, QTableWidgetItem(str(item.source_path)))
            self.plan_table.setItem(i, 1, QTableWidgetItem(str(item.target_path)))
            self.plan_table.setItem(i, 2, QTableWidgetItem(item.action))
            self.plan_table.setItem(i, 3, QTableWidgetItem(item.status))

    def _execute_current_plan(self) -> None:
        if not self._last_plan:
            return
        reply = QMessageBox.question(
            self,
            "确认执行整理计划",
            f"即将对 {len(self._last_plan)} 个文件执行移动/整理操作，确认继续吗？",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        res = self.organizer.execute_plan(self._last_plan, confirmed=True, conflict_policy="rename")
        self._last_org_batch_id = str(res["batch_id"])
        self._last_plan = []
        self.refresh_index_stats()

    def _rollback_last_org(self) -> None:
        if self._last_org_batch_id:
            self.organizer.rollback_batch(self._last_org_batch_id)
            self._last_org_batch_id = ""
            self.refresh_index_stats()

    def _on_add_root_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "选择要纳入本地索引的目录")
        if chosen:
            self.indexer.index_directory(Path(chosen))
            self.refresh_index_stats()
            self.refresh_categories()

    def _on_backup_db(self) -> None:
        dst, _ = QFileDialog.getSaveFileName(self, "备份本地索引数据库", "file_index_backup.db", "SQLite (*.db)")
        if dst:
            self.db.backup_database(Path(dst))

    def _on_wipe_db(self) -> None:
        reply = QMessageBox.question(self, "彻底清除索引", "确认彻底清除全部本地文件索引与标签数据？（不会删除您的磁盘文件）")
        if reply == QMessageBox.StandardButton.Yes:
            self.db.wipe_all_data()
            self.refresh_index_stats()
            self.results_table.setRowCount(0)
